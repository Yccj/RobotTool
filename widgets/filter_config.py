import tkinter as tk
from tkinter import ttk, messagebox
import json
from typing import Dict, List


class FilterConfigDialog:
    """筛选配置对话框（可视化表格编辑）"""

    COLS = ("model", "keywords")

    def __init__(self, parent, config, on_save=None):
        self.parent = parent
        self.config = config
        self.on_save = on_save

        self._create_dialog()

    # ---------- UI ----------
    def _create_dialog(self):
        self.dialog = tk.Toplevel(self.parent)
        self.dialog.title("模型筛选配置")
        self.dialog.geometry("560x480")
        self.dialog.transient(self.parent)
        self.dialog.grab_set()

        main_frame = ttk.Frame(self.dialog, padding=16)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # 标题 + 说明
        ttk.Label(main_frame, text="模型筛选配置",
                  font=("Arial", 14, "bold")).pack(anchor=tk.W, pady=(0, 8))

        info = (
            "启用模型筛选时，将根据当前连接机械臂的模型自动筛选匹配的文件。\n"
            "  • 对 .hard 配置文件：即使关键词列表为空，也会按模型名进行智能匹配。\n"
            "  • 对其他文件：使用关键词进行文件名子串匹配（关键词之间是 OR 关系）。\n"
            "  • default 用于模型未在下表中列出时的兜底关键词（可为空）。\n"
        )
        ttk.Label(main_frame, text=info, justify=tk.LEFT,
                  foreground="#555").pack(anchor=tk.W, pady=(0, 12))

        # 表格区域
        table_frame = ttk.LabelFrame(main_frame, text="模型 → 筛选关键词（多个用英文逗号分隔）", padding=8)
        table_frame.pack(fill=tk.BOTH, expand=True)

        self.tree = ttk.Treeview(table_frame, columns=self.COLS, show="headings", height=12)
        self.tree.heading("model", text="模型名")
        self.tree.heading("keywords", text="筛选关键词（逗号分隔）")
        self.tree.column("model", width=140, anchor=tk.W)
        self.tree.column("keywords", width=360, anchor=tk.W)

        vsb = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

        # 行编辑（双击）
        self.tree.bind("<Double-1>", self._on_edit_row)

        # 行操作按钮
        btn_row = ttk.Frame(main_frame)
        btn_row.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(btn_row, text="➕ 新增模型", command=self._add_row, width=14).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_row, text="✏️ 编辑选中", command=self._edit_selected, width=14).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_row, text="➖ 删除选中", command=self._delete_selected, width=14).pack(side=tk.LEFT, padx=2)

        # 底部按钮
        footer = ttk.Frame(main_frame)
        footer.pack(fill=tk.X, pady=(16, 0))
        ttk.Button(footer, text="取消", command=self.dialog.destroy, width=10).pack(side=tk.RIGHT, padx=6)
        ttk.Button(footer, text="保存", command=self._on_save, width=10).pack(side=tk.RIGHT, padx=6)

        # 高级：查看/编辑原始 JSON
        adv_frame = ttk.LabelFrame(main_frame, text="高级：JSON 原始配置", padding=6)
        adv_frame.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(adv_frame, text="查看/编辑 JSON", command=self._open_json_editor).pack(anchor=tk.W)

        # 初始化数据
        self._load_from_config()

    # ---------- 数据加载 ----------
    def _load_from_config(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        model_filters: Dict[str, List[str]] = self.config.get_model_filters_config()
        # 先放 default，再放其他（保持稳定顺序）
        items = list(model_filters.items())
        items.sort(key=lambda kv: (0 if kv[0] == "default" else 1, kv[0]))
        for model, keywords in items:
            self.tree.insert("", tk.END, values=(model, ", ".join(keywords)))

    # ---------- 行操作 ----------
    def _selected_item(self):
        sel = self.tree.selection()
        return sel[0] if sel else None

    def _add_row(self):
        self._open_row_editor(None)

    def _edit_selected(self):
        item = self._selected_item()
        if not item:
            messagebox.showinfo("提示", "请先选中一行", parent=self.dialog)
            return
        self._open_row_editor(item)

    def _on_edit_row(self, event):
        region = self.tree.identify("region", event.x, event.y)
        if region == "cell":
            rowid = self.tree.identify_row(event.y)
            if rowid:
                self.tree.selection_set(rowid)
                self._open_row_editor(rowid)

    def _delete_selected(self):
        item = self._selected_item()
        if not item:
            messagebox.showinfo("提示", "请先选中一行", parent=self.dialog)
            return
        model = self.tree.item(item, "values")[0]
        if messagebox.askyesno("确认删除", f"删除模型 '{model}' 的筛选配置？", parent=self.dialog):
            self.tree.delete(item)

    # ---------- 行编辑弹窗 ----------
    def _open_row_editor(self, item):
        top = tk.Toplevel(self.dialog)
        top.title("编辑模型筛选")
        top.geometry("420x200")
        top.transient(self.dialog)
        top.grab_set()

        frm = ttk.Frame(top, padding=16)
        frm.pack(fill=tk.BOTH, expand=True)

        cur_model = ""
        cur_kws = ""
        if item:
            cur_model, cur_kws = self.tree.item(item, "values")

        ttk.Label(frm, text="模型名（如 E05-L / S20-1300 / default）:").pack(anchor=tk.W)
        model_var = tk.StringVar(value=cur_model)
        model_entry = ttk.Entry(frm, textvariable=model_var)
        model_entry.pack(fill=tk.X, pady=(4, 12))
        if item:  # 已有行，不允许改模型名以避免重复
            model_entry.config(state="readonly")

        ttk.Label(frm, text="筛选关键词（英文逗号分隔，可留空以仅使用智能匹配）:").pack(anchor=tk.W)
        kws_var = tk.StringVar(value=cur_kws)
        ttk.Entry(frm, textvariable=kws_var).pack(fill=tk.X, pady=(4, 16))

        btnf = ttk.Frame(frm)
        btnf.pack(fill=tk.X)

        def do_save():
            m = model_var.get().strip()
            if not m:
                messagebox.showerror("错误", "模型名不能为空", parent=top)
                return
            # 关键词解析：支持中英文逗号、空格分隔
            raw = kws_var.get().replace("，", ",")
            kws = [k.strip() for k in raw.split(",") if k.strip()]
            # 查重（新增时）
            if not item:
                for existing in self.tree.get_children():
                    if self.tree.item(existing, "values")[0] == m:
                        messagebox.showerror("错误", f"模型 '{m}' 已存在", parent=top)
                        return
            if item:
                self.tree.item(item, values=(m, ", ".join(kws)))
            else:
                self.tree.insert("", tk.END, values=(m, ", ".join(kws)))
            top.destroy()

        ttk.Button(btnf, text="取消", command=top.destroy, width=10).pack(side=tk.RIGHT, padx=4)
        ttk.Button(btnf, text="确定", command=do_save, width=10).pack(side=tk.RIGHT, padx=4)

    # ---------- JSON 编辑器 ----------
    def _open_json_editor(self):
        top = tk.Toplevel(self.dialog)
        top.title("JSON 原始配置")
        top.geometry("560x460")
        top.transient(self.dialog)
        top.grab_set()

        frm = ttk.Frame(top, padding=12)
        frm.pack(fill=tk.BOTH, expand=True)

        hint = ("JSON 格式：{'模型名': ['关键词1', '关键词2'], ...}\n"
                "修改后点击「同步到表格」将解析并覆盖表格内容。")
        ttk.Label(frm, text=hint, foreground="#555", justify=tk.LEFT).pack(anchor=tk.W, pady=(0, 6))

        from tkinter import scrolledtext
        text = scrolledtext.ScrolledText(frm, wrap=tk.WORD, height=18)
        text.pack(fill=tk.BOTH, expand=True)

        config_str = json.dumps(self._collect_config_from_tree(), indent=2, ensure_ascii=False)
        text.insert(1.0, config_str)

        btnf = ttk.Frame(frm)
        btnf.pack(fill=tk.X, pady=(8, 0))

        def apply_json():
            try:
                data = json.loads(text.get("1.0", tk.END))
                if not isinstance(data, dict):
                    raise ValueError("根节点必须是对象")
                # 校验格式
                cleaned: Dict[str, List[str]] = {}
                for k, v in data.items():
                    if not isinstance(k, str):
                        raise ValueError(f"模型名必须是字符串: {k!r}")
                    if v is None:
                        cleaned[k] = []
                        continue
                    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                        raise ValueError(f"模型 '{k}' 的值必须是字符串列表")
                    cleaned[k] = [x.strip() for x in v if x and x.strip()]
                # 覆盖表格
                for i in self.tree.get_children():
                    self.tree.delete(i)
                items = list(cleaned.items())
                items.sort(key=lambda kv: (0 if kv[0] == "default" else 1, kv[0]))
                for m, kws in items:
                    self.tree.insert("", tk.END, values=(m, ", ".join(kws)))
                top.destroy()
                messagebox.showinfo("成功", "JSON 已同步到表格，记得点击主窗口的「保存」以持久化", parent=self.dialog)
            except Exception as e:
                messagebox.showerror("JSON 格式错误", str(e), parent=top)

        ttk.Button(btnf, text="取消", command=top.destroy, width=14).pack(side=tk.RIGHT, padx=4)
        ttk.Button(btnf, text="同步到表格", command=apply_json, width=14).pack(side=tk.RIGHT, padx=4)

    # ---------- 收集 & 保存 ----------
    def _collect_config_from_tree(self) -> Dict[str, List[str]]:
        result: Dict[str, List[str]] = {}
        for rowid in self.tree.get_children():
            model, kws_str = self.tree.item(rowid, "values")
            model = model.strip()
            if not model:
                continue
            raw = kws_str.replace("，", ",") if isinstance(kws_str, str) else ""
            kws = [k.strip() for k in raw.split(",") if k.strip()]
            result[model] = kws
        return result

    def _on_save(self):
        try:
            new_config = self._collect_config_from_tree()
            # 写回 config 对象并持久化
            self.config.config["model_filters"] = new_config
            self.config.save_config()
            if self.on_save:
                try:
                    self.on_save(new_config)
                except Exception:
                    pass
            messagebox.showinfo("保存成功", "模型筛选配置已保存", parent=self.dialog)
            self.dialog.destroy()
        except Exception as e:
            messagebox.showerror("保存失败", str(e), parent=self.dialog)
