import csv
import os
import sqlite3
import json
import threading
import textwrap
import re
import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
try:
    from tkinterdnd2 import DND_FILES
except ImportError:
    DND_FILES = None


class OfflineControllerLogPage(ttk.Frame):
    """离线读取控制器 .s3db 日志。数据库通常包含多个日志表，统一合并显示。"""

    def __init__(self, parent):
        super().__init__(parent, padding=(12, 12, 12, 0))
        self.rows = []
        self.robot_info_text = ""
        self.file_var = tk.StringVar()
        self.db_path = ""
        self.log_schema = []
        self.selected_schema = None
        self.search_var = tk.StringVar()
        self.start_time_var = tk.StringVar()
        self.end_time_var = tk.StringVar()
        self.search_history = self._load_search_history()
        self.level_var = tk.StringVar(value="全部级别")
        self.level_vars = {}
        self.status_var = tk.StringVar(value="请选择 .s3db 日志文件")
        self.search_index = -1
        self.loading = False
        self.page_size = 300
        self.current_page = 0
        self.total_rows = 0
        self.all_rows = []
        self.filtered_rows = []
        self.keyword_page_filter = False
        self.cancel_event = threading.Event()
        self._build()

    LEVEL_NAMES = {
        "Debug": "调试", "Error": "错误", "Warn": "警告", "Info": "信息",
        "Oprt": "操作", "OprtParam": "操作参数", "Program": "编程",
        "Terminal": "终端输出", "Event": "事件", "其他": "其他",
    }

    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(top, text="日志文件").pack(side=tk.LEFT)
        ttk.Entry(top, textvariable=self.file_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        ttk.Button(top, text="选择文件", command=self.open_file).pack(side=tk.LEFT)
        if DND_FILES is not None and hasattr(self, "drop_target_register"):
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>", self._drop_log_file)
        ttk.Button(top, text="获取机械臂信息", command=self.show_robot_info).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(top, text="导出日志文本", command=self.export_text).pack(side=tk.LEFT, padx=(8, 0))
        self.progress = ttk.Progressbar(top, mode="determinate", maximum=100, length=130)
        self.progress.pack(side=tk.LEFT, padx=(10, 0))

        filters = ttk.Frame(self)
        filters.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(filters, text="关键词").pack(side=tk.LEFT)
        search = ttk.Combobox(filters, textvariable=self.search_var, width=28,
                              values=self.search_history)
        self.search_entry = search
        search.pack(side=tk.LEFT, padx=(8, 18))
        ttk.Button(filters, text="关键词定位", command=self.filter_current_page_keyword).pack(side=tk.LEFT, padx=(0, 8))
        search.bind("<KeyRelease>", lambda e: self._reset_search())
        search.bind("<Return>", lambda e: (self._remember_search(), self._find_next()))
        ttk.Button(filters, text="上一条", command=lambda: self._find_match(-1)).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(filters, text="下一条", command=lambda: self._find_match(1)).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Label(filters, text="级别").pack(side=tk.LEFT)
        self.level_panel = None
        self.level_button = ttk.Button(filters, text="\u7ea7\u522b\uff08\u5168\u9009\uff09", command=self._toggle_level_panel)
        self.level_button.pack(side=tk.LEFT, padx=8)
        ttk.Button(filters, text="筛选", command=self.apply_filter).pack(side=tk.LEFT)


        time_filters = ttk.Frame(self)
        time_filters.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(time_filters, text="\u8d77\u59cb\u65f6\u95f4").pack(side=tk.LEFT)
        ttk.Entry(time_filters, textvariable=self.start_time_var, width=22).pack(side=tk.LEFT, padx=(8, 2))
        ttk.Button(time_filters, text="选择日期", command=lambda: self._choose_date(self.start_time_var)).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Label(time_filters, text="\u7ed3\u675f\u65f6\u95f4").pack(side=tk.LEFT)
        ttk.Entry(time_filters, textvariable=self.end_time_var, width=22).pack(side=tk.LEFT, padx=(8, 2))
        ttk.Button(time_filters, text="选择日期", command=lambda: self._choose_date(self.end_time_var)).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Label(time_filters, text="\u683c\u5f0f\uff1aYYYY-MM-DD HH:MM:SS").pack(side=tk.LEFT, padx=8)
        ttk.Label(time_filters, text="").pack(side=tk.LEFT, expand=True, fill=tk.X)
        ttk.Button(time_filters, text="清空", command=self.clear_filters).pack(side=tk.RIGHT, padx=(8, 0))

        table_frame = ttk.Frame(self)
        table_frame.pack(fill=tk.BOTH, expand=True)
        columns = ("logTime", "levelText", "LogMsg")
        self.page_status = tk.StringVar(value="第 1 / 1 页")
        self.jump_page_var = tk.StringVar()
        pagination = ttk.Frame(self)
        pagination.pack(fill=tk.X)

        ttk.Label(pagination, textvariable=self.status_var).pack(side=tk.LEFT, padx=(4, 0))
        controls = ttk.Frame(pagination)
        controls.pack(side=tk.RIGHT)
        ttk.Button(controls, text="\u4e0a\u4e00\u9875", command=self.previous_page).pack(side=tk.LEFT)
        ttk.Button(controls, text="\u4e0b\u4e00\u9875", command=self.next_page).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Label(controls, textvariable=self.page_status).pack(side=tk.LEFT, padx=10)
        ttk.Label(controls, text="跳转到第").pack(side=tk.LEFT)
        jump_entry = ttk.Entry(controls, textvariable=self.jump_page_var, width=6)
        jump_entry.pack(side=tk.LEFT, padx=(4, 0))
        jump_entry.bind("<Return>", self.jump_to_page)
        ttk.Label(controls, text="页").pack(side=tk.LEFT, padx=(4, 0))
        ttk.Button(controls, text="跳转", command=self.jump_to_page).pack(side=tk.LEFT, padx=(6, 0))

        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="extended")
        self.tree.configure(height=18)
        ttk.Style(self).configure("Treeview", rowheight=30)
        self.tree.tag_configure("error", foreground="#FF5C5C")
        self.tree.tag_configure("warn", foreground="#FFD166")
        self.tree.tag_configure("info", foreground="#39E75F")
        self.tree.heading("logTime", text="时间")
        self.tree.heading("levelText", text="级别")
        self.tree.heading("LogMsg", text="日志内容")
        self.tree.column("logTime", width=175, anchor=tk.W, stretch=False)
        self.tree.column("levelText", width=100, anchor=tk.CENTER, stretch=False)
        self.tree.column("LogMsg", width=650, anchor=tk.W)
        yscroll = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.grid_remove()
        self.log_text = tk.Text(table_frame, wrap=tk.WORD, undo=False, padx=8, pady=6,
                                font=("Consolas", 11), background="#000000", foreground="#f5f5f5",
                                insertbackground="#ffffff", selectbackground="#46515E",
                                selectforeground="#ffffff")
        self.log_text.grid(row=0, column=0, sticky="nsew")
        self.log_text.configure(state=tk.DISABLED)
        yscroll.configure(command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=yscroll.set)
        self.log_text.bind("<Control-c>", self.copy_text_selection)
        self.log_text.bind("<Button-3>", lambda e: self.copy_menu.tk_popup(e.x_root, e.y_root))
        self.tree.bind("<Control-c>", self.copy_selection)
        self.tree.bind("<Control-C>", self.copy_selection)
        self.tree.bind("<Button-3>", self._show_copy_menu)
        self.copy_menu = tk.Menu(self, tearoff=False)
        self.copy_menu.add_command(label="复制选中日志", command=self.copy_selection)
        yscroll.grid(row=0, column=1, sticky="ns")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        # 分页控件紧贴日志区域底部，避免产生额外留白。
        pagination.pack_forget()
        pagination.pack(fill=tk.X)

    def _drop_log_file(self, event):
        paths = self.tk.splitlist(event.data)
        if not paths:
            return
        path = paths[0]
        if os.path.isfile(path):
            self.file_var.set(path)
            self.reload()

    def _toggle_level_panel(self):
        if self.level_panel and self.level_panel.winfo_exists():
            self.level_panel.destroy()
            self.level_panel = None
            return
        self.level_panel = tk.Toplevel(self)
        self.level_panel.title("日志级别")
        self.level_panel.transient(self.winfo_toplevel())
        self.level_panel.resizable(False, False)
        self.level_panel.protocol("WM_DELETE_WINDOW", self.level_panel.destroy)
        for name, var in self.level_vars.items():
            ttk.Checkbutton(self.level_panel, text=name, variable=var,
                            command=self._on_level_changed).pack(anchor=tk.W, padx=8, pady=2)
        self.level_panel.update_idletasks()
        self.level_panel.geometry(f"{self.level_panel.winfo_reqwidth()}x{self.level_panel.winfo_reqheight()}")
        x = self.level_button.winfo_rootx()
        y = self.level_button.winfo_rooty() + self.level_button.winfo_height()
        self.level_panel.geometry(f"+{x}+{y}")
        self.level_panel.focus_set()

    def copy_selection(self, event=None):
        items = self.tree.selection()
        if not items:
            return "break"
        content = "\n".join("\t".join(str(value) for value in self.tree.item(item, "values")) for item in items)
        self.clipboard_clear()
        self.clipboard_append(content)
        return "break"

    def copy_text_selection(self, event=None):
        try:
            value = self.log_text.get("sel.first", "sel.last")
        except tk.TclError:
            return "break"
        self.clipboard_clear()
        self.clipboard_append(value)
        return "break"

    def _show_copy_menu(self, event):
        item = self.tree.identify_row(event.y)
        if item and item not in self.tree.selection():
            self.tree.selection_set(item)
        self.copy_menu.entryconfigure(0, state=tk.NORMAL if self.tree.selection() else tk.DISABLED)
        try:
            self.copy_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.copy_menu.grab_release()

    def _show_detail(self, event=None):
        item = self.tree.identify_row(event.y) if event else (self.tree.selection()[0] if self.tree.selection() else "")
        if not item:
            return
        values = self.tree.item(item, "values")
        dialog = tk.Toplevel(self)
        dialog.title("日志详情")
        dialog.geometry("760x360")
        dialog.transient(self.winfo_toplevel())
        text = tk.Text(dialog, wrap=tk.WORD, padx=10, pady=10)
        text.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        text.insert("1.0", f"时间：{values[0]}\n级别：{values[1]}\n\n{values[2]}")
        text.configure(state=tk.DISABLED)

    def open_file(self):
        path = filedialog.askopenfilename(title="选择控制器日志数据库",
                                          filetypes=[("S3DB 数据库", "*.s3db"), ("SQLite 数据库", "*.db;*.sqlite"), ("所有文件", "*.*")])
        if path:
            self.file_var.set(path)
            self.reload()

    def _choose_date(self, target_var):
        dialog = tk.Toplevel(self)
        dialog.title("选择日期")
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()
        dialog.geometry(f"+{self.winfo_rootx() + 120}+{self.winfo_rooty() + 140}")
        value = target_var.get().strip()
        try:
            initial = datetime.datetime.strptime(value[:10], "%Y-%m-%d")
        except ValueError:
            initial = datetime.datetime.now()
        ttk.Label(dialog, text="请选择日期").pack(padx=12, pady=(12, 4))
        fields = ttk.Frame(dialog); fields.pack(padx=12, pady=4)
        year = ttk.Combobox(fields, width=7, state="readonly",
                            values=[str(y) for y in range(initial.year - 10, initial.year + 11)])
        month = ttk.Combobox(fields, width=4, state="readonly",
                             values=[f"{m:02d}" for m in range(1, 13)])
        day = ttk.Combobox(fields, width=4, state="readonly",
                           values=[f"{d:02d}" for d in range(1, 32)])
        year.set(str(initial.year)); month.set(f"{initial.month:02d}"); day.set(f"{initial.day:02d}")
        year.pack(side=tk.LEFT); ttk.Label(fields, text="-").pack(side=tk.LEFT)
        month.pack(side=tk.LEFT); ttk.Label(fields, text="-").pack(side=tk.LEFT); day.pack(side=tk.LEFT)
        actions = ttk.Frame(dialog); actions.pack(pady=(4, 12))
        def confirm():
            try:
                selected = datetime.date(int(year.get()), int(month.get()), int(day.get()))
            except ValueError:
                messagebox.showwarning("日期无效", "请选择有效日期", parent=dialog)
                return
            target_var.set(selected.strftime("%Y-%m-%d"))
            dialog.destroy()
        ttk.Button(actions, text="确定", command=confirm).pack(side=tk.LEFT, padx=4)
        ttk.Button(actions, text="取消", command=dialog.destroy).pack(side=tk.LEFT, padx=4)

    def reload(self):
        path = self.file_var.get().strip()
        if not path:
            self.open_file()
            return
        if not os.path.isfile(path):
            messagebox.showerror("读取失败", "文件不存在，请重新选择日志文件")
            return
        if self.loading:
            return
        self.cancel_event.clear()
        self.db_path = path
        self.log_schema = self._discover_log_schema(path)
        self.selected_schema = self.log_schema[0] if self.log_schema else None
        self.current_page = 0
        self.total_rows = 0
        self.loading = True
        self.status_var.set("正在导入日志，请稍候...")
        self.progress["value"] = 0
        self.progress.configure(mode="determinate")
        threading.Thread(target=self._load_worker, args=(path,), daemon=True).start()

    def _query_current_page(self):
        """Query only the active page from the selected read-only table."""
        if not self.db_path or not self.selected_schema:
            return []
        schema = self.selected_schema
        return self._read_database_page(
            self.db_path, schema["table"], schema["time"], schema["level"], schema["message"],
            keyword=self.search_var.get().strip(), start_time=self.start_time_var.get().strip(),
            end_time=self.end_time_var.get().strip(), level="",
            limit=self.page_size, offset=self.current_page * self.page_size,
            cancel_event=self.cancel_event)

    def _load_worker(self, path):
        try:
            rows = self._query_current_page()
            total = self._count_current_rows()
            # 日志加载完成时同步生成完整机械臂信息，后续打开窗口无需重复检索。
            progress = lambda value: self.after(0, self._update_progress, value)
            all_rows = self._read_database(path, progress=progress, cancel_event=self.cancel_event)
            self.after(0, lambda: self._load_finished(rows, None, total, all_rows))
        except Exception as exc:
            self.after(0, lambda error=exc: self._load_finished([], error, 0, None))

    def _load_finished(self, rows, error, total=0, all_rows=None):
        self.progress.stop()
        self.loading = False
        if error:
            self.rows = []
            self.robot_info_text = ""
            self._render()
            messagebox.showerror("读取失败", f"无法打开日志数据库：\n{error}")
            return
        try:
            self.all_rows = all_rows if all_rows is not None else list(rows)
            self.filtered_rows = list(self.all_rows)
            self.rows = self.all_rows[:self.page_size]
            # 分页总数必须与完整日志缓存一致（数据库可能包含多个日志表）。
            self.total_rows = len(self.filtered_rows)
            self.robot_info_text = self._build_robot_info(all_rows if all_rows is not None else rows)
            # 筛选菜单固定列出所有支持的级别，避免当前页没有某级别时选项消失。
            levels = list(dict.fromkeys(list(self.LEVEL_NAMES.values()) + ["其他"]))
            self.level_vars = {}
            for value in levels:
                var = tk.BooleanVar(value=True)
                self.level_vars[value] = var
            self._render()
        except Exception as exc:
            messagebox.showerror("读取失败", f"日志加载失败：\n{exc}")

    def cancel_current_task(self):
        """Request cancellation of the active database task."""
        self.cancel_event.set()

    def _update_progress(self, value):
        if self.loading:
            self.progress.configure(value=value)
            self.status_var.set(f"正在导入日志：{value}%")

    @staticmethod
    def _quote_identifier(value):
        """Quote a SQLite identifier; values are never interpolated as parameters."""
        return '"' + str(value).replace('"', '""') + '"'

    @staticmethod
    def _discover_log_schema(path):
        """Return selectable table/column metadata using a read-only connection."""
        schema = []
        with sqlite3.connect(f"file:{os.path.abspath(path)}?mode=ro", uri=True) as db:
            for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
                columns = [row[1] for row in db.execute(
                    f"PRAGMA table_info({OfflineControllerLogPage._quote_identifier(table)})")]
                if columns:
                    preferred_message = {"tb_log": ("logMsg", "logMsgUI"),
                                         "tb_om_log": ("logMsgUI", "logBrief")}.get(table, ())
                    message = next((c for c in preferred_message if c in columns),
                                   next((c for c in columns if c.lower() in ("logmsg", "logmsgui", "logbrief")), columns[0]))
                    schema.append({"table": table, "columns": columns,
                                   "time": next((c for c in columns if c.lower() == "logtime"), columns[0]),
                                   "level": next((c for c in columns if c.lower() == "leveltext"),
                                                 next((c for c in columns if c.lower() == "level"), columns[0])),
                                   "message": message})
        return schema

    @staticmethod
    def _read_database_page(path, table, time_column, level_column, message_column,
                            keyword="", start_time="", end_time="", level="",
                            limit=300, offset=0, cancel_event=None):
        """Read one page through a read-only, parameterized SQLite query."""
        quote = OfflineControllerLogPage._quote_identifier
        where, params = [], []
        if keyword:
            where.append(f"LOWER(CAST({quote(message_column)} AS TEXT)) LIKE ?")
            params.append("%" + keyword.lower() + "%")
        if start_time:
            where.append(f"{quote(time_column)} >= ?")
            params.append(start_time)
        if end_time:
            where.append(f"{quote(time_column)} <= ?")
            params.append(end_time)
        if level:
            where.append(f"{quote(level_column)} = ?")
            params.append(level)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        sql = (f"SELECT {quote(time_column)}, {quote(level_column)}, {quote(message_column)} "
               f"FROM {quote(table)}{clause} ORDER BY {quote(time_column)} DESC LIMIT ? OFFSET ?")
        params.extend((max(1, int(limit)), max(0, int(offset))))
        if cancel_event is not None and cancel_event.is_set():
            return []
        with sqlite3.connect(f"file:{os.path.abspath(path)}?mode=ro", uri=True) as db:
            return [(str(t or ""), OfflineControllerLogPage._normalize_level(l), str(m or ""))
                    for t, l, m in db.execute(sql, params)]

    def _count_current_rows(self):
        if not self.db_path or not self.selected_schema:
            return 0
        schema = self.selected_schema
        quote = self._quote_identifier
        where, params = [], []
        keyword = self.search_var.get().strip()
        if keyword:
            where.append(f"LOWER(CAST({quote(schema['message'])} AS TEXT)) LIKE ?")
            params.append("%" + keyword.lower() + "%")
        start_time = self.start_time_var.get().strip()
        end_time = self.end_time_var.get().strip()
        if start_time:
            where.append(f"{quote(schema['time'])} >= ?")
            params.append(start_time)
        if end_time:
            where.append(f"{quote(schema['time'])} <= ?")
            params.append(end_time)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        with sqlite3.connect(f"file:{os.path.abspath(self.db_path)}?mode=ro", uri=True) as db:
            return db.execute(f"SELECT COUNT(*) FROM {quote(schema['table'])}{clause}", params).fetchone()[0]

    @staticmethod
    def _read_database(path, progress=None, cancel_event=None):
        with sqlite3.connect(f"file:{os.path.abspath(path)}?mode=ro", uri=True) as db:
            # 控制器日志可能混入 GBK/二进制字节，使用容错 UTF-8 解码避免整库读取失败。
            db.text_factory = lambda raw: raw.decode("utf-8", errors="replace")
            tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            result = []
            total = max(1, len(tables))
            for table_index, table in enumerate(tables, 1):
                safe = '"' + table.replace('"', '""') + '"'
                cols = [r[1] for r in db.execute(f"PRAGMA table_info({safe})")]
                lookup = {c.lower(): c for c in cols}
                level_key = "level" if "level" in lookup else "levelText"
                if not all(key.lower() in lookup for key in ("logTime", level_key, "LogMsg")):
                    continue
                selected = [lookup[key.lower()] for key in ("logTime", level_key, "LogMsg")]
                query = f"SELECT {', '.join('"' + c.replace('"', '""') + '"' for c in selected)} FROM {safe}"
                for row_index, values in enumerate(db.execute(query), 1):
                    if cancel_event is not None and cancel_event.is_set():
                        return []
                    result.append((str(values[0] or ""), OfflineControllerLogPage._normalize_level(values[1]), str(values[2] or "")))
                    if progress and row_index % 5000 == 0:
                        progress(int(((table_index - 1) + 0.8) * 100 / total))
                if progress:
                    progress(int(table_index * 100 / total))
            return sorted(result, key=lambda row: row[0], reverse=True)

    @staticmethod
    def _normalize_level(value):
        raw = str(value or "").strip().strip("[]").strip()
        mapping = {"0": "Debug", "10": "Debug", "1": "Error", "11": "Error", "22": "Error",
                   "2": "Warn", "12": "Warn", "21": "Warn", "3": "Info", "13": "Info",
                   "4": "Oprt", "14": "Oprt", "5": "OprtParam", "15": "OprtParam",
                   "6": "Program", "16": "Program", "7": "Terminal", "20": "Event"}
        level = mapping.get(raw, raw.capitalize())
        if level in ("Err", "Error"):
            level = "Error"
        elif level in ("Warm", "Warn"):
            level = "Warn"
        level = "Warn" if level == "Warning" else ("Error" if level == "Fatal" else (level or "其他"))
        display = OfflineControllerLogPage.LEVEL_NAMES.get(level, level)
        return display

    @staticmethod
    def _config_path():
        return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backup_config.json")

    def _load_search_history(self):
        try:
            with open(self._config_path(), "r", encoding="utf-8") as source:
                values = json.load(source).get("controller_log_search_history", [])
            return [str(value) for value in values if str(value).strip()][:20]
        except (OSError, ValueError, TypeError):
            return []

    def _remember_search(self):
        keyword = self.search_var.get().strip()
        if not keyword:
            return
        self.search_history = [keyword] + [v for v in self.search_history if v != keyword]
        self.search_history = self.search_history[:20]
        self.search_entry["values"] = self.search_history
        try:
            try:
                with open(self._config_path(), "r", encoding="utf-8") as source:
                    config = json.load(source)
            except (OSError, ValueError):
                config = {}
            config["controller_log_search_history"] = self.search_history
            with open(self._config_path(), "w", encoding="utf-8") as target:
                json.dump(config, target, ensure_ascii=False, indent=2)
        except OSError:
            pass

    def _on_level_changed(self):
        selected = self._selected_levels()
        self.level_button.configure(text=f"\u7ea7\u522b\uff08\u5df2\u9009 {len(selected)}\uff09")

    def apply_filter(self):
        """Apply the selected levels after the user finishes choosing them."""
        # 用户点击筛选时同步记忆关键词，确保写入项目根目录 backup_config.json。
        self._remember_search()
        start_time = self.start_time_var.get().strip()
        end_time = self.end_time_var.get().strip()
        if start_time and end_time and start_time > end_time:
            messagebox.showwarning("时间范围无效", "开始时间不能晚于结束时间", parent=self)
            return
        if self.all_rows:
            selected = self._selected_levels()
            start_filter = self.start_time_var.get().strip()
            end_filter = self.end_time_var.get().strip()
            if end_filter and len(end_filter) == 10:
                end_filter += " 23:59:59"
            self.filtered_rows = [row for row in self.all_rows
                                  if (not selected or row[1] in selected)
                                  and (not start_filter or row[0] >= start_filter)
                                  and (not end_filter or row[0] <= end_filter)]
            self.total_rows = len(self.filtered_rows)
            total_pages = max(1, (self.total_rows + self.page_size - 1) // self.page_size)
            self.current_page = min(self.current_page, total_pages - 1)
            start = self.current_page * self.page_size
            self.rows = self.filtered_rows[start:start + self.page_size]
        self._render()
        # 保留当前关键词定位位置，并在筛选重绘后恢复高亮。
        if self.search_var.get().strip() and self.search_index >= 0:
            self._find_match(0)

    def filter_current_page_keyword(self):
        """Locate the first keyword on the current page without hiding rows."""
        self._remember_search()
        self.keyword_page_filter = False
        self.search_index = -1
        self._render()
        if self.search_var.get().strip():
            self._find_match(1)

    def _selected_levels(self):
        return {name for name, var in self.level_vars.items() if var.get()}

    def _matches_filter(self, row, keyword=None, level=None):
        keyword = self.search_var.get().strip().lower() if keyword is None else keyword
        level = self.level_var.get() if level is None else level
        selected = self._selected_levels()
        start = self.start_time_var.get().strip()
        end = self.end_time_var.get().strip()
        if end and len(end) == 10:
            end += " 23:59:59"
        log_time = str(row[0] or "")
        return ((not selected or row[1] in selected)
                and (not keyword or keyword in " ".join(map(str, row)).lower())
                and (not start or log_time >= start) and (not end or log_time <= end))

    def _render(self, include_keyword=True):
        self.current_page = max(0, self.current_page)
        total_pages = max(1, (self.total_rows + self.page_size - 1) // self.page_size)
        self.page_status.set(f"第 {self.current_page + 1} / {total_pages} 页")
        self.tree.delete(*self.tree.get_children())
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        keyword = self.search_var.get().strip().lower()
        level = self.level_var.get()
        start_time = self.start_time_var.get().strip()
        end_time = self.end_time_var.get().strip()
        if end_time and len(end_time) == 10:
            end_time += " 23:59:59"
        visible = [row for row in self.rows
                   if (not self._selected_levels() or row[1] in self._selected_levels())
                   and (not start_time or row[0] >= start_time)
                   and (not end_time or row[0] <= end_time)]
        if self.keyword_page_filter and keyword:
            matched_indexes = [index for index, row in enumerate(self.rows)
                               if keyword in " ".join(map(str, row)).lower()]
            nearby_indexes = {neighbor
                              for index in matched_indexes
                              for neighbor in (index - 1, index, index + 1)
                              if 0 <= neighbor < len(self.rows)}
            visible = [row for index, row in enumerate(self.rows)
                       if index in nearby_indexes
                       and (not self._selected_levels() or row[1] in self._selected_levels())
                       and (not start_time or row[0] >= start_time)
                       and (not end_time or row[0] <= end_time)]
        for row in visible:
            tag = ("error" if row[1].startswith("错误") else
                   "warn" if row[1].startswith("警告") else
                   "info" if row[1].startswith("信息") else "")
            # 普通日志不做昂贵的换行计算，仅对超长消息进行处理。
            message = row[2]
            if len(message) > 130:
                message = "\n".join(textwrap.wrap(message, width=130, break_long_words=True,
                                                     break_on_hyphens=False))
            display_row = (row[0], row[1], message)
            self.tree.insert("", tk.END, values=display_row, tags=(tag,) if tag else ())
            start = self.log_text.index("end-1c")
            self.log_text.insert(tk.END, f"{row[0]} [{row[1]}] {row[2]}\n")
            if tag:
                self.log_text.tag_configure(tag, foreground={"error": "#FF5C5C", "warn": "#FFD166", "info": "#39E75F"}[tag])
                self.log_text.tag_add(tag, start, self.log_text.index("end-1c"))
        self.log_text.configure(state=tk.DISABLED)
        total_display = self.total_rows if self.selected_schema and self.db_path else len(self.rows)
        self.status_var.set(f"共 {total_display} 条日志，当前显示 {len(visible)} 条")

    def previous_page(self):
        if self.current_page > 0:
            self.current_page -= 1
            if self.filtered_rows:
                start = self.current_page * self.page_size
                self.rows = self.filtered_rows[start:start + self.page_size]
            elif self.selected_schema and self.db_path:
                self.rows = self._query_current_page()
            self._render()

    def next_page(self):
        if self.filtered_rows:
            total_pages = max(1, (len(self.filtered_rows) + self.page_size - 1) // self.page_size)
            if self.current_page + 1 < total_pages:
                self.current_page += 1
                start = self.current_page * self.page_size
                self.rows = self.filtered_rows[start:start + self.page_size]
                self._render()
            return
        if self.selected_schema and self.db_path:
            self.current_page += 1
            page = self._query_current_page()
            if not page:
                self.current_page -= 1
                return
            self.rows = page
            self._render()
            return
        keyword = self.search_var.get().strip().lower()
        level = self.level_var.get()
        count = sum(self._matches_filter(row, keyword, level) for row in self.rows)
        if (self.current_page + 1) * self.page_size < count:
            self.current_page += 1
            self._render()

    def jump_to_page(self, event=None):
        total_pages = max(1, (self.total_rows + self.page_size - 1) // self.page_size)
        value = self.jump_page_var.get().strip()
        if not value.isdecimal() or not 1 <= int(value) <= total_pages:
            messagebox.showwarning("页码无效", f"请输入 1 到 {total_pages} 之间的页码", parent=self)
            return
        target_page = int(value) - 1
        if target_page == self.current_page:
            return
        if not self.selected_schema or not self.db_path or self.loading:
            return
        previous_page = self.current_page
        self.current_page = target_page
        try:
            if self.filtered_rows:
                start = self.current_page * self.page_size
                page = self.filtered_rows[start:start + self.page_size]
            else:
                page = self._query_current_page()
        except Exception as exc:
            self.current_page = previous_page
            messagebox.showerror("跳转失败", f"读取日志失败：\n{exc}", parent=self)
            return
        if not page and self.total_rows:
            self.current_page = previous_page
            messagebox.showwarning("跳转失败", "该页没有日志，请重新加载", parent=self)
            return
        self.rows = page
        self._render()

    def _reset_search(self):
        self.search_index = -1

    def _find_next(self):
        self._find_match(1)

    def _find_match(self, direction=1):
        keyword = self.search_var.get().strip().lower()
        if not keyword:
            return
        # 与在线日志一致：执行查找即写入历史，避免只有按回车才保存。
        self._remember_search()
        level = self.level_var.get()
        source = self.filtered_rows if self.filtered_rows else self.rows
        candidates = [(index, row) for index, row in enumerate(source)
                      if (level == "全部级别" or row[1] == level)
                      and keyword in " ".join(row).lower()]
        if not candidates:
            self.status_var.set("未找到匹配日志")
            return
        if self.search_index < 0:
            page_start = self.current_page * self.page_size
            if direction > 0:
                self.search_index = next((i for i, (index, _row) in enumerate(candidates)
                                          if index >= page_start), 0) - 1
            else:
                last_on_page = next((i for i, (index, _row) in reversed(list(enumerate(candidates)))
                                     if index < page_start + self.page_size), -1)
                self.search_index = last_on_page + 1
        target_index = candidates[(self.search_index + direction) % len(candidates)][0]
        self.search_index = (self.search_index + direction) % len(candidates)
        target_page = target_index // self.page_size
        if source and target_page != self.current_page:
            self.current_page = target_page
            self.rows = source[target_page * self.page_size:(target_page + 1) * self.page_size]
            self._render(include_keyword=False)
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.tag_remove("search_hit", "1.0", tk.END)
        matches = []
        cursor = "1.0"
        while True:
            found = self.log_text.search(keyword, cursor, stopindex=tk.END, nocase=True)
            if not found:
                break
            matches.append(found)
            cursor = f"{found}+{max(1, len(keyword))}c"
        if matches:
            # 全局匹配序号映射到当前页中的匹配位置，支持上一条/下一条定位。
            index = matches[self.search_index % len(matches)]
            end = f"{index}+{len(keyword)}c"
            self.log_text.tag_configure("search_hit", background="#ffe066", foreground="#000000")
            self.log_text.tag_add("search_hit", index, end)
            self.log_text.see(index)
        self.log_text.configure(state=tk.DISABLED)
        matched_row = candidates[self.search_index][1]
        nearby = source[max(0, target_index - 1):target_index + 2]
        dates = [row[0] for row in nearby if row[0]]
        date_hint = f"（日期范围 {dates[0]} ~ {dates[-1]}）" if dates else ""
        self.status_var.set(f"定位到第 {self.search_index + 1}/{len(candidates)} 条匹配日志：{matched_row[0]} {date_hint}")

    def clear_filter(self):
        self.search_var.set("")
        self.search_index = -1
        self.level_var.set("全部级别")
        self._render()

    def clear_filters(self):
        """清空关键词和时间范围，并恢复全部日志级别。"""
        self.search_var.set("")
        self.start_time_var.set("")
        self.end_time_var.set("")
        self.search_index = -1
        self.keyword_page_filter = False
        for var in self.level_vars.values():
            var.set(True)
        self.level_button.configure(text="级别（全选）")
        self.apply_filter()

    @staticmethod
    def _build_robot_info(rows):
        text = "\n".join(row[2] for row in rows)
        lines = []
        def sec(title, values):
            lines.append(title); lines.extend("  " + x for x in (values or ["\u672a\u5728\u65e5\u5fd7\u4e2d\u53d1\u73b0"])); lines.append("")
        times = [r[0] for r in rows if r[0]]
        sec("\u65e5\u5fd7\u8303\u56f4", [f"\u6700\u65e9={min(times) if times else '-'}  \u6700\u665a={max(times) if times else '-'}  \u884c\u6570={len(rows)}"])
        versions = []
        for m in re.finditer(r"Version\s+information:([^,\s]+),([^\n]+)", text, re.I):
            record = "\u8f6f\u4ef6\u5305=" + m.group(1) + "; " + m.group(2).strip()
            if record not in versions: versions.append(record)
        for m in re.finditer(r"Version\s+information:\s*SoftwarePackage\s*=\s*([^\s]+)([^\r\n]*)", text, re.I):
            details = m.group(2).strip()
            record = f"软件包={m.group(1).strip()}" + (f"; {details}" if details else "")
            if record not in versions:
                versions.append(record)
        sec("\u63a7\u5236\u5668\u7248\u672c\uff08\u6700\u65b0\u53ca\u7248\u672c\u5386\u53f2\uff09", versions)
        electric_box = []
        for m in re.finditer(r"The\s+electric\s+box\s+type\s+in\s+file\s+([^:：]+)\s*[:：]\s*([^\r\n]+)", text, re.I):
            value = f"电箱类型={m.group(2).strip()}"
            if value not in electric_box:
                electric_box.append(value)
        sec("电箱类型", electric_box)
        robot_applications = []
        for m in re.finditer(r"Robot\s+Model\s*\[([^\]]+)\]\.\s*([^\r\n]+)", text, re.I):
            value = f"机器人型号={m.group(1).strip()}; {m.group(2).strip()}"
            if value not in robot_applications:
                robot_applications.append(value)
        sec("机器人型号与应用", robot_applications)
        collision_levels = []
        for m in re.finditer(r"CRobotAgentSetCollideStopLevel\s*:\s*(\d+)", text, re.I):
            value = f"机械臂安全碰撞等级={m.group(1)}"
            if value not in collision_levels:
                collision_levels.append(value)
        sec("安全碰撞等级", collision_levels)
        encoder_parameters = []
        encoder_pattern = re.compile(
            r"Config\s*JointHomeEncode\s*\[([^\]]+)\]\s*Simulation\s*\[([^\]]+)\]",
            re.I)
        for m in encoder_pattern.finditer(text):
            value = f"JointHomeEncode={m.group(1).strip()}; Simulation={m.group(2).strip()}"
            if value not in encoder_parameters:
                encoder_parameters.append(value)
        output_encoder_pattern = re.compile(
            r"Config\s*HomeEncode\s*\[([^\]]+)\]\s*Simulation\s*\[([^\]]+)\]",
            re.I)
        for m in output_encoder_pattern.finditer(text):
            value = f"HomeEncode={m.group(1).strip()}; Simulation={m.group(2).strip()}"
            if value not in encoder_parameters:
                encoder_parameters.append(value)
        standalone_encoder_pattern = re.compile(
            r"(?<!Config)JointHomeEncode\s*\[([^\]]+)\]\s*Simulation\s*\[([^\]]+)\]",
            re.I)
        for m in standalone_encoder_pattern.finditer(text):
            value = f"JointHomeEncode={m.group(1).strip()}; Simulation={m.group(2).strip()}"
            if value not in encoder_parameters:
                encoder_parameters.append(value)
        home_encoder_pattern = re.compile(
            r"(?<!Config\s)(?<!Joint)HomeEncode\s*\[([^\]]+)\]\s*Simulation\s*\[([^\]]+)\]",
            re.I)
        for m in home_encoder_pattern.finditer(text):
            value = f"HomeEncode={m.group(1).strip()}; Simulation={m.group(2).strip()}"
            if value not in encoder_parameters:
                encoder_parameters.append(value)
        unique_encoder_parameters = []
        seen_encoder_names = set()
        for value in encoder_parameters:
            name = value.split("=", 1)[0]
            if name not in seen_encoder_names:
                seen_encoder_names.add(name)
                unique_encoder_parameters.append(value)
        encoder_parameters = unique_encoder_parameters
        sec("输入输出侧编码器参数", encoder_parameters)
        programs = []
        for m in re.finditer(r"(?:ApplyProgramForRun\s*\[([^]]*)\].*?)?ProgramName\s*\[([^]]*)\](?:.*?ProgramSize\s*\[([^]]*)\])?", text, re.I):
            v = f"\u7a0b\u5e8f={m.group(2).strip()}" + (f"; \u5927\u5c0f={m.group(3).strip()}" if m.group(3) else "")
            if v not in programs: programs.append(v)
        sec("\u7a0b\u5e8f\uff08\u6700\u65b0\u6d3b\u52a8\u7a0b\u5e8f\u5728\u524d\uff09", programs[:20])
        # A controller record can contain a multi-line diagnostic block (for
        # example, ``Recent cmds sent to CDS`` after a payload event).  Match
        # individual payload lines so unrelated command-history text is not
        # reported as payload information.
        payload = []
        payload_line = re.compile(
            r"^\s*(?:\d{4}[-/]\d{2}[-/]\d{2}\s+\d{2}:\d{2}:\d{2}(?:\.\d+)?\s+)?(?:SetPayload\s*:\s*Mass\s*\[[^\]]+\]\s*,\s*Center\s*\[[^\]]+\]"
            r"|(?:SetPayload|GetPayload|MaxPayload)\b(?=\s*[,(:=])[^\r\n]*$)", re.I)
        for row in rows:
            for line in str(row[2]).splitlines():
                if payload_line.search(line):
                    value = line.strip()
                    entry = f"{row[0]}  {value}"
                    if entry not in payload:
                        payload.append(entry)
        sec("\u8d1f\u8f7d\u4fe1\u606f", ["SetPayload 为负载配置值（质量 kg，重心 mm）"] + payload[:20])
        params = [f"{r[0]}  {r[2].strip()}" for r in rows if re.search(r"SimulationType|KinematicsParameters|setKinematics|GearRatio|SetGearRatio|Encode|mounting angle|MaxPayload|threshold", r[2], re.I)]
        sec("\u673a\u5668\u4eba\u53c2\u6570\uff08\u8ddd\u79bb mm\uff0c\u89d2\u5ea6\u5ea6\uff09", params[:30])
        runtime = [f"\u673a\u5668\u72b6\u6001\u4e8b\u4ef6={sum(bool(re.search(r'Current robot state|state changed',r[2],re.I)) for r in rows)}", f"\u811a\u672c\u4e8b\u4ef6={sum(bool(re.search(r'Script.*(start|exit)|script.*service',r[2],re.I)) for r in rows)}", f"\u8fde\u63a5\u4e8b\u4ef6={sum(bool(re.search(r'client (dis)?connected|connection refused|connection error',r[2],re.I)) for r in rows)}"]
        sec("\u8fd0\u884c\u4e8b\u4ef6\u7edf\u8ba1", runtime)
        groups = {}
        for r in rows:
            if r[1].startswith(("Error", "Warn", "\u9519\u8bef", "\u8b66\u544a")):
                key = r[2].strip(); groups.setdefault(key, [0, r[0]]); groups[key][0] += 1
        sec("\u9519\u8bef\u4e0e\u8b66\u544a\uff08\u6309\u6d88\u606f\u5206\u7ec4\uff09", [f"{v[0]}\u6b21 | \u9996\u6b21 {v[1]} | {k}" for k,v in sorted(groups.items(), key=lambda x:-x[1][0])[:30]])
        findings = []
        seen_findings = set()
        for row in rows:
            if re.search(r"connection refused|connection error|not calibrated|Parse SafetyConfigJson Failed|Script.*Exited|KinematicsParameters.*error|GearRatio.*not|Socket_open.*error|error is \d+", row[2], re.I):
                message = re.sub(r"\s+", " ", row[2]).strip()
                if message not in seen_findings:
                    seen_findings.add(message)
                    findings.append(f"{row[0]}  {message}")
        sec("\u53ef\u9760\u6027\u53d1\u73b0", findings[:20])
        return "\n".join(lines)

    def show_robot_info(self):
        if not self.robot_info_text:
            messagebox.showinfo("机械臂信息", "请先加载离线日志")
            return
        dialog = tk.Toplevel(self)
        dialog.title("机械臂基本信息")
        dialog.geometry("1000x720")
        dialog.transient(self.winfo_toplevel())
        frame = ttk.Frame(dialog, padding=8); frame.pack(fill=tk.BOTH, expand=True)
        scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL); scroll.pack(side=tk.RIGHT, fill=tk.Y)
        output = tk.Text(frame, wrap=tk.WORD, padx=14, pady=10, font=("Microsoft YaHei UI", 11), yscrollcommand=scroll.set)
        output.pack(side=tk.LEFT, fill=tk.BOTH, expand=True); scroll.configure(command=output.yview)
        output.tag_configure("title", font=("Microsoft YaHei UI", 12, "bold"), foreground="#0b5394", spacing1=10, spacing3=4)
        for line in self.robot_info_text.splitlines():
            # Only section labels are blue; timestamps and raw log evidence stay body text.
            is_title = bool(line and not line.startswith("  ")
                            and not re.match(r"(?:\d{4}[-/]\d{2}[-/]\d{2}|\[\d{2}:)", line))
            output.insert(tk.END, line + "\n", "title" if is_title else "body")
        output.configure(state=tk.DISABLED)

    def export_text(self):
        """Export the currently filtered offline log entries as readable text."""
        keyword = self.search_var.get().strip().lower()
        level = self.level_var.get()
        source_rows = self.all_rows if self.all_rows else self.rows
        rows = [row for row in source_rows if self._matches_filter(row, keyword, level)]
        if not rows:
            messagebox.showinfo("导出日志", "当前没有可导出的日志")
            return
        path = filedialog.asksaveasfilename(
            title="导出日志文本", defaultextension=".txt",
            filetypes=[("TXT 文本", "*.txt"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            # Keep explicit LF terminators so Windows does not add blank lines.
            with open(path, "w", encoding="utf-8-sig", newline="") as target:
                for log_time, level_text, message in rows:
                    target.write(f"{log_time} [{level_text}] {message}\n")
        except OSError as exc:
            messagebox.showerror("\u5bfc\u51fa\u5931\u8d25", f"\u65e0\u6cd5\u5199\u5165\u5bfc\u51fa\u6587\u4ef6\uff1a\n{exc}")
            return
        messagebox.showinfo("\u5bfc\u51fa\u6210\u529f", f"\u5df2\u5bfc\u51fa {len(rows)} \u6761\u65e5\u5fd7")

    def export_csv(self):
        items = self.tree.get_children()
        if not items:
            messagebox.showinfo("导出日志", "当前没有可导出的日志")
            return
        path = filedialog.asksaveasfilename(title="导出日志", defaultextension=".csv",
                                            filetypes=[("CSV 文件", "*.csv"), ("所有文件", "*.*")])
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as target:
            writer = csv.writer(target)
            writer.writerow(("logTime", "levelText", "LogMsg"))
            writer.writerows(self.tree.item(item, "values") for item in items)
        messagebox.showinfo("导出成功", f"已导出 {len(items)} 条日志")
