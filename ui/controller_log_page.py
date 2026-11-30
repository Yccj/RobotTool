import datetime
import json
import os
import queue
import re
import shutil
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext, font as tkfont


from services.mqtt_log_service import stream_controller_log


ANSI_COLORS = (
    "#000000", "#FF5C5C", "#39E75F", "#FFD166",
    "#5577dd", "#bb55bb", "#33aaaa", "#dddddd",
    "#777777", "#ff6666", "#66ee88", "#ffee77",
    "#88aaff", "#ee88ee", "#77eeee", "#ffffff",
)

LOG_LINE_RE = re.compile(
    r"^\s*(?P<date>\d{4}-\d{2}-\d{2})[- ](?P<time>\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s+"
    r"\[(?P<level>[^\]]+)\]\s+p(?P<pid>\d+)/t(?P<tid>\d+)\s+"
    r"\[(?P<func>.*?)\]\s*(?P<msg>.*)$")

NUMERIC_LOG_LEVELS = {
    # CPS 与插件日志使用不同编号，但相同语义归入同一筛选类别。
    "0": "Debug", "10": "Debug",
    "1": "Error", "11": "Error", "22": "Error",
    "2": "Warn", "12": "Warn", "21": "Warn",
    "3": "Info", "13": "Info",
    "4": "Oprt", "14": "Oprt",
    "5": "OprtParam", "15": "OprtParam",
    "6": "Program", "16": "Program",
    "7": "Terminal",
    "20": "Event",
}

LEVEL_LABELS = {
    "Debug": "调试",
    "Error": "错误",
    "Warn": "警告",
    "Info": "信息",
    "Oprt": "操作",
    "OprtParam": "操作参数",
    "Program": "编程",
    "Terminal": "终端输出",
    "Event": "事件",
    "其他": "其他",
}


def _format_json_log(item):
    if not isinstance(item, dict) or not ("LogLevel" in item or item.get("cmdName") == "HRLog"):
        return None
    level = NUMERIC_LOG_LEVELS.get(str(item.get("LogLevel", "")).strip(), "其他")
    date = str(item.get("Date", "")).strip()
    moment = str(item.get("Time", "")).strip()
    pid = str(item.get("LogPID", "")).strip()
    tid = str(item.get("LogTID", "")).strip()
    func = str(item.get("LogFunc", "")).strip() or "-"
    line = str(item.get("LogLine", "")).strip() or "-"
    message = str(item.get("LogMsgUI") or item.get("LogMsg") or "").strip()
    func_display = func if func.endswith("()") else f"{func}()"
    text = (f"{date} {moment} [{level}] p{pid}/t{tid} "
            f"[{func_display}-{line}] {message}").rstrip()
    return level, text


def normalize_log_payload(payload):
    """解析控制器日志，只输出指定字段的整合文本。"""
    # MQTT 消息可能是带缩进和换行的完整 JSON。必须先整体解析，
    # 否则按行拆分后每一行都不是合法 JSON，界面就会显示原始 JSON。
    clean_payload = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", payload).strip()
    try:
        json_item = json.loads(clean_payload)
    except (TypeError, ValueError, json.JSONDecodeError):
        json_item = None
    formatted = _format_json_log(json_item)
    if formatted:
        return [formatted]

    records = []
    for raw in payload.replace("\r", "").splitlines():
        if not raw.strip():
            continue
        clean = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw).strip()
        try:
            item = json.loads(clean)
        except (TypeError, ValueError, json.JSONDecodeError):
            item = None
        formatted = _format_json_log(item)
        if formatted:
            records.append(formatted)
            continue
        match = LOG_LINE_RE.match(clean)
        if not match:
            records.append(("其他", clean))
            continue
        item = match.groupdict()
        # LogMsg 和 LogMsgUI 在 MQTT 日志中均为消息正文，合并为一列，
        # 避免把内部传输字段和控制码直接显示给用户。
        func_raw = item["func"].strip()
        func_match = re.match(r"^(.*?)-([0-9]+)$", func_raw)
        func = func_match.group(1) if func_match else func_raw
        line = func_match.group(2) if func_match else "-"
        func_display = func if func.endswith("()") else f"{func}()"
        text = (f"{item['date']} {item['time']} [{item['level']}] "
                f"p{item['pid']}/t{item['tid']} "
                f"[{func_display}-{line}] {item['msg'].strip()}").rstrip()
        raw_level = item["level"].strip()
        level = NUMERIC_LOG_LEVELS.get(raw_level, raw_level.capitalize())
        if level == "Warning":
            level = "Warn"
        elif level == "Fatal":
            level = "Error"
        records.append((level, text))
    return records


class AnsiLogParser:
    """跨数据块保留 SGR 状态，将文本与终端样式分离。"""

    def __init__(self):
        self.pending = ""
        self.foreground = 7
        self.background = 0
        self.bold = False

    def _sgr(self, params):
        codes = [int(value or "0") for value in params.split(";")]
        index = 0
        while index < len(codes):
            code = codes[index]
            if code == 0:
                self.foreground, self.background, self.bold = 7, 0, False
            elif code in (1, 22):
                self.bold = code == 1
            elif code == 39:
                self.foreground = 7
            elif code == 49:
                self.background = 0
            elif 30 <= code <= 37:
                self.foreground = code - 30
            elif 40 <= code <= 47:
                self.background = code - 40
            elif 90 <= code <= 97:
                self.foreground = code - 90 + 8
            elif 100 <= code <= 107:
                self.background = code - 100 + 8
            elif code in (38, 48):
                # 跳过扩展颜色参数，避免将 RGB 分量误判为独立样式。
                if index + 1 < len(codes):
                    index += {2: 4, 5: 2}.get(codes[index + 1], 1)
            index += 1

    def feed(self, text):
        text = self.pending + text
        self.pending = ""
        spans = []
        cursor = 0
        while cursor < len(text):
            escape = text.find("\x1b", cursor)
            end = len(text) if escape < 0 else escape
            plain = text[cursor:end].replace("\r", "")
            if plain:
                spans.append((plain, (self.foreground, self.background, self.bold)))
            if escape < 0:
                break
            rest = text[escape:]
            if rest == "\x1b":
                self.pending = rest
                break
            if rest.startswith("\x1b["):
                match = re.match(r"\x1b\[([0-?]*)([ -/]*)([@-~])", rest)
                if match:
                    if match[3] == "m" and re.fullmatch(r"[0-9;]*", match[1]):
                        self._sgr(match[1])
                    cursor = escape + match.end()
                    continue
                if len(rest) <= 256 and re.fullmatch(r"\x1b\[[0-?]*[ -/]*", rest):
                    self.pending = rest
                    break
            cursor = escape + 2
        return spans


class ControllerLogPage(ttk.Frame):
    def __init__(self, parent, get_controller_ip):
        super().__init__(parent, padding=12)
        self.host = None
        self.get_controller_ip = get_controller_ip
        self.connected = False
        self.running = False
        self.stop_event = threading.Event()
        self.events = queue.Queue(maxsize=256)
        self.archive = tempfile.TemporaryFile(mode="w+b")
        self.ansi = AnsiLogParser()
        self.ansi_tags = {}
        self.log_records = []
        self.search_history = self._load_search_history()
        self.level_vars = {level: tk.BooleanVar(value=True)
                           for level in ("Debug", "Error", "Warn", "Info", "Oprt",
                                         "OprtParam", "Program", "Terminal", "Event", "其他")}
        self.status = tk.StringVar(value="请先连接服务器")
        toolbar = ttk.Frame(self)
        toolbar.pack(fill=tk.X, pady=(0, 8))
        self.start_btn = ttk.Button(toolbar, text="开始查看", command=self.start, state=tk.DISABLED)
        self.start_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.stop_btn = ttk.Button(toolbar, text="停止查看", command=self.stop, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(toolbar, text="导出日志", command=self.export).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="清空日志", command=self.clear).pack(side=tk.LEFT, padx=(8, 0))
        self.follow = tk.BooleanVar(value=True)
        ttk.Checkbutton(toolbar, text="自动滚动", variable=self.follow).pack(side=tk.LEFT, padx=12)
        self.broker_info = tk.StringVar(value="MQTT：控制器 IP:1883    用户：hans    订阅：hrlog/#")
        ttk.Label(toolbar, textvariable=self.broker_info).pack(side=tk.LEFT, padx=(8, 0))
        filter_bar = ttk.Frame(self)
        filter_bar.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(filter_bar, text="日志类型筛选：").pack(side=tk.LEFT)
        for level, var in self.level_vars.items():
            ttk.Checkbutton(filter_bar, text=LEVEL_LABELS[level], variable=var,
                            command=self._filter_changed).pack(side=tk.LEFT, padx=4)
        ttk.Button(filter_bar, text="全选", command=self._select_all_levels).pack(side=tk.LEFT, padx=8)
        ttk.Button(filter_bar, text="清空筛选", command=self._clear_all_levels).pack(side=tk.LEFT)
        search_bar = ttk.Frame(self)
        search_bar.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(search_bar, text="停止后查找：").pack(side=tk.LEFT)
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Combobox(search_bar, textvariable=self.search_var, width=30,
                                         values=self.search_history, state="disabled")
        self.search_entry.pack(side=tk.LEFT, padx=(0, 8))
        self.previous_btn = ttk.Button(search_bar, text="上一个", command=lambda: self.find(-1),
                                       state=tk.DISABLED)
        self.previous_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.next_btn = ttk.Button(search_bar, text="下一个", command=self.find, state=tk.DISABLED)
        self.next_btn.pack(side=tk.LEFT)
        self.search_result = tk.StringVar(value="")
        ttk.Label(search_bar, textvariable=self.search_result).pack(side=tk.LEFT, padx=8)
        self.matches = []
        self.match_index = -1
        self.search_entry.bind("<Return>", lambda event: self.find())
        self.search_entry.bind("<Shift-Return>", lambda event: self.find(-1))
        self.search_var.trace_add("write", self._search_changed)
        # 保持文本框可选择，另行拦截键盘编辑；Tkinter 的 DISABLED 文本框无法鼠标选取。
        self.text = scrolledtext.ScrolledText(self, wrap=tk.NONE, state=tk.NORMAL, font=("Consolas", 10))
        self.text.config(background=ANSI_COLORS[0], foreground=ANSI_COLORS[7],
                         insertbackground=ANSI_COLORS[7])
        self.normal_font = tkfont.Font(font=self.text.cget("font"))
        self.bold_font = self.normal_font.copy()
        self.bold_font.configure(weight="bold")
        self.text.tag_configure("search_match", background="#ffe066", foreground="#000000")
        self.text.tag_configure("search_current", background="#ff9933", foreground="#000000")
        self.text.config(selectbackground="#3068b0", selectforeground="#ffffff", exportselection=False)
        self.copy_menu = tk.Menu(self, tearoff=False)
        self.copy_menu.add_command(label="复制选中内容", command=self.copy_selection)
        self.copy_menu.add_command(label="全选", command=self.select_all)
        self.text.bind("<Button-3>", self._show_copy_menu)
        self.text.bind("<Control-c>", self.copy_selection)
        self.text.bind("<Control-C>", self.copy_selection)
        self.text.bind("<Control-a>", self.select_all)
        self.text.bind("<Control-A>", self.select_all)
        self.text.bind("<KeyPress>", lambda event: "break")
        self.text.pack(fill=tk.BOTH, expand=True, pady=8)
        horizontal = ttk.Scrollbar(self, orient=tk.HORIZONTAL, command=self.text.xview)
        horizontal.pack(fill=tk.X)
        self.text.config(xscrollcommand=horizontal.set)
        ttk.Label(self, textvariable=self.status).pack(anchor=tk.W, pady=(6, 0))
        self.bind("<Destroy>", self._destroyed)
        self.poll_id = self.after(100, self._poll)

    def _controls(self):
        self.start_btn.config(state=tk.NORMAL if self.connected and not self.running else tk.DISABLED)
        self.stop_btn.config(state=tk.NORMAL if self.running else tk.DISABLED)
        search_state = tk.DISABLED if self.running else tk.NORMAL
        for widget in (self.search_entry, self.previous_btn, self.next_btn):
            widget.config(state=search_state)

    @staticmethod
    def _search_config_path():
        return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "backup_config.json")

    def _load_search_history(self):
        try:
            with open(self._search_config_path(), "r", encoding="utf-8") as source:
                values = json.load(source).get("controller_log_search_history", [])
            return [str(value) for value in values if str(value).strip()][:20]
        except (OSError, ValueError, TypeError):
            return []

    def _save_search_keyword(self, keyword):
        keyword = keyword.strip()
        if not keyword:
            return
        self.search_history = [keyword] + [value for value in self.search_history
                                           if value != keyword]
        self.search_history = self.search_history[:20]
        self.search_entry.configure(values=self.search_history)
        path = self._search_config_path()
        try:
            try:
                with open(path, "r", encoding="utf-8") as source:
                    config = json.load(source)
            except (OSError, ValueError):
                config = {}
            config["controller_log_search_history"] = self.search_history
            with open(path, "w", encoding="utf-8") as target:
                json.dump(config, target, ensure_ascii=False, indent=2)
        except OSError:
            pass

    def _record_level(self, text):
        if isinstance(text, dict):
            level = str(text.get("level", "")).strip().strip("[]")
            return NUMERIC_LOG_LEVELS.get(level, level)
        match = re.search(r"\[([^\]]+)\]", text)
        if not match:
            return "其他"
        raw_level = match.group(1).strip().strip("[]")
        if raw_level in NUMERIC_LOG_LEVELS:
            return NUMERIC_LOG_LEVELS[raw_level]
        level = raw_level.capitalize()
        return "Warn" if level == "Warning" else ("Error" if level == "Fatal" else level)

    def _filter_changed(self):
        if not hasattr(self, "text"):
            return
        self._render_records(keep_scroll=False)
        self._search_changed()

    def _select_all_levels(self):
        for var in self.level_vars.values():
            var.set(True)
        self._filter_changed()

    def _clear_all_levels(self):
        for var in self.level_vars.values():
            var.set(False)
        self._filter_changed()

    def _spans_for_payload(self, payload):
        if "\x1b" in payload or self.ansi.pending:
            return self.ansi.feed(payload)
        spans = []
        colors = {"info": "#39E75F", "oprt": "#33aaaa", "warn": "#FFD166", "warning": "#FFD166",
                  "error": "#FF5C5C", "fatal": "#FF5C5C", "debug": "#777777"}
        for line in payload.splitlines(keepends=True):
            level = re.search(r"\[(Info|Oprt|Warn|Warning|Warm|Error|Err|Fatal|Debug)\]", line, re.I)
            color = colors.get(level[1].lower(), 7) if level else 7
            spans.append((line.replace("\r", ""), (color, "#000000", False)))
        return spans

    def _render_records(self, keep_scroll=True):
        at_bottom = self.follow.get() if keep_scroll and hasattr(self, "follow") else True
        self.text.config(state=tk.NORMAL)
        self.text.delete("1.0", tk.END)
        parser = AnsiLogParser()
        for record in self.log_records:
            if not self.level_vars[self._record_level(record)].get():
                continue
            # 记录保存时不带换行；筛选重绘时补回行尾，避免多条日志串成一行。
            payload = record["text"]
            if not payload.endswith(("\r", "\n")):
                payload += "\n"
            # 每条 MQTT 消息单独解析，过滤后仍保留 ANSI 颜色。
            old_parser = self.ansi
            self.ansi = parser
            spans = self._spans_for_payload(payload)
            self.ansi = old_parser
            for content, style in spans:
                if style not in self.ansi_tags:
                    foreground, background, bold = style
                    tag = f"ansi_{foreground}_{background}_{int(bold)}"
                    foreground_color = foreground if isinstance(foreground, str) else ANSI_COLORS[foreground]
                    background_color = background if isinstance(background, str) else ANSI_COLORS[background]
                    self.text.tag_configure(tag, foreground=foreground_color,
                                            background=background_color,
                                            font=self.bold_font if bold else self.normal_font)
                    self.ansi_tags[style] = tag
                self.text.insert(tk.END, content, (self.ansi_tags[style],))
        if at_bottom:
            self.text.see(tk.END)
        self.text.config(state=tk.NORMAL)

    def copy_selection(self, event=None):
        try:
            content = self.text.get(tk.SEL_FIRST, tk.SEL_LAST)
        except tk.TclError:
            return "break"
        self.clipboard_clear()
        self.clipboard_append(content)
        return "break"

    def select_all(self, event=None):
        self.text.tag_add(tk.SEL, "1.0", "end-1c")
        self.text.tag_raise(tk.SEL)
        return "break"

    def _show_copy_menu(self, event):
        self.text.focus_set()
        self.copy_menu.entryconfigure(
            0, state=tk.NORMAL if self.text.tag_ranges(tk.SEL) else tk.DISABLED)
        try:
            self.copy_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.copy_menu.grab_release()
        return "break"

    def _search_changed(self, *_):
        self.matches = []
        self.match_index = -1
        self.text.tag_remove("search_match", "1.0", tk.END)
        self.text.tag_remove("search_current", "1.0", tk.END)
        self.search_result.set("")
        keyword = self.search_var.get()
        if self.running or not keyword:
            return
        cursor = "1.0"
        count = tk.IntVar(master=self)
        while True:
            start = self.text.search(keyword, cursor, stopindex=tk.END,
                                     nocase=True, regexp=False, count=count)
            if not start or count.get() <= 0:
                break
            end = self.text.index(f"{start}+{count.get()}c")
            self.matches.append((start, end))
            self.text.tag_add("search_match", start, end)
            cursor = end
        self.text.tag_raise("search_match")
        self.text.tag_raise("search_current")
        self.text.tag_raise(tk.SEL)
        self.search_result.set(f"共 {len(self.matches)} 处（当前显示日志）")

    def find(self, direction=1):
        if self.running:
            return
        self._save_search_keyword(self.search_var.get())
        if not self.matches:
            self._search_changed()
        if not self.matches:
            return
        if self.match_index < 0:
            self.match_index = 0 if direction > 0 else len(self.matches) - 1
        else:
            self.match_index = (self.match_index + direction) % len(self.matches)
        start, end = self.matches[self.match_index]
        self.text.tag_remove("search_current", "1.0", tk.END)
        self.text.tag_add("search_current", start, end)
        self.text.tag_raise("search_current")
        self.text.tag_raise(tk.SEL)
        self.text.see(start)
        self.search_result.set(f"{self.match_index + 1} / {len(self.matches)}（当前显示日志）")

    def on_connected(self, host):
        self.host = host
        self.broker_info.set(f"MQTT：{host}:1883    用户：hans    订阅：hrlog/#")
        self.connected = True
        self.status.set("已连接，点击开始查看在线日志")
        self._controls()

    def on_disconnected(self):
        self.connected = False
        self.stop()
        self.status.set("连接已断开，已接收的日志仍可导出")
        self._controls()

    def start(self):
        if self.running or not self.connected:
            return
        try:
            host = self.get_controller_ip()
            if not host:
                raise ValueError("连接管理页面的控制器IP为空")
        except Exception as exc:
            messagebox.showerror("MQTT连接失败", str(exc), parent=self)
            return
        self.host = host
        self.broker_info.set(f"MQTT：{host}:1883    用户：hans    订阅：hrlog/#")
        self.ansi = AnsiLogParser()
        self.stop_event = threading.Event()
        stop_event = self.stop_event
        self.running = True
        self._search_changed()
        self.status.set(f"正在连接 MQTT {host}:1883 并订阅 hrlog/#…")
        self._controls()

        def emit(kind, payload):
            while not stop_event.is_set():
                try:
                    self.events.put((kind, payload), timeout=0.1)
                    return
                except queue.Full:
                    pass

        def work():
            error = None
            try:
                stream_controller_log(host, stop_event, emit)
            except Exception as exc:
                if not stop_event.is_set():
                    error = str(exc)
            finally:
                # 完成事件始终投递；销毁页面后无需再等待消费者。
                while not getattr(self, "closed", False):
                    try:
                        self.events.put(("done", error), timeout=0.1)
                        break
                    except queue.Full:
                        pass

        threading.Thread(target=work, daemon=True).start()

    def stop(self):
        self.stop_event.set()
        if self.running:
            # 立即切换到可复制状态，后台订阅线程继续自行收尾。
            self.running = False
            self.status.set("正在停止日志查看…")
            self._controls()

    def _drain(self):
        chunks = []
        finished = False
        for _ in range(256):
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "text":
                parsed = normalize_log_payload(payload)
                for level, formatted in parsed:
                    record = {"level": level if level in self.level_vars else "其他",
                              "text": formatted}
                    self.log_records.append(record)
                spans = []
                all_spans = []
                for level, formatted in parsed:
                    all_spans.extend(self._spans_for_payload(formatted + "\n"))
                    if self.level_vars[level if level in self.level_vars else "其他"].get():
                        spans.extend(self._spans_for_payload(formatted + "\n"))
                self.archive.write("".join(text for text, _ in all_spans).encode("utf-8"))
                chunks.extend(spans)
            elif kind == "status":
                self.status.set(payload)
            else:
                finished = True
                self.running = False
                self.status.set(f"日志查看失败：{payload}" if payload else
                                "日志查看已停止，可导出已接收的日志")
                self._controls()
        if chunks:
            at_bottom = self.follow.get()
            self.text.config(state=tk.NORMAL)
            for content, style in chunks:
                if style not in self.ansi_tags:
                    foreground, background, bold = style
                    tag = f"ansi_{foreground}_{background}_{int(bold)}"
                    foreground_color = foreground if isinstance(foreground, str) else ANSI_COLORS[foreground]
                    background_color = background if isinstance(background, str) else ANSI_COLORS[background]
                    self.text.tag_configure(
                        tag, foreground=foreground_color,
                        background=background_color,
                        font=self.bold_font if bold else self.normal_font)
                    self.ansi_tags[style] = tag
                self.text.insert(tk.END, content, (self.ansi_tags[style],))
            # 屏幕保留最近 5000 行，导出保留本页面接收的完整内容。
            line_count = int(self.text.index("end-1c").split(".")[0])
            if line_count > 5000:
                self.text.delete("1.0", f"{line_count - 5000 + 1}.0")
            if at_bottom:
                self.text.see(tk.END)
            self.text.config(state=tk.NORMAL)
        if not self.running and (chunks or finished):
            self._search_changed()

    def _poll(self):
        self._drain()
        self.poll_id = self.after(100, self._poll)

    def clear(self):
        # 先处理已排队的输出及完成事件，避免清空后旧日志重新出现。
        self._drain()
        self.text.config(state=tk.NORMAL)
        self.text.delete("1.0", tk.END)
        self.text.config(state=tk.NORMAL)
        self.archive.seek(0)
        self.archive.truncate(0)
        self.log_records.clear()
        self._search_changed()

    def export(self):
        path = filedialog.asksaveasfilename(
            parent=self, title="导出在线控制器日志", defaultextension=".txt",
            initialfile=f"控制器日志_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt",
            filetypes=[("文本日志", "*.txt"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            self._drain()
            self.archive.seek(0)
            with open(path, "wb") as output:
                shutil.copyfileobj(self.archive, output)
            messagebox.showinfo("导出成功", f"日志已导出到：{path}", parent=self)
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc), parent=self)
        finally:
            self.archive.seek(0, 2)

    def _destroyed(self, event):
        if event.widget is self:
            self.closed = True
            self.stop_event.set()
            self.after_cancel(self.poll_id)
            self.archive.close()
