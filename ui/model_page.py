import json
import queue
import shlex
import stat
import threading
import time
import tkinter as tk
import uuid
from tkinter import ttk, messagebox


MODEL_PATH = "/usr/local/etc/HRCPS/HRModel.m"
HARD_DIR = "/usr/local/bin/Robot/HRCPS/hard"


def model_from_filename(filename):
    if not filename.lower().endswith(".hard"):
        return None
    name = filename[:-5]
    if name.startswith("HR_"):
        name = name[3:]
    return name or None


def read_model(content):
    data = json.loads(content.decode("utf-8-sig"))
    robot = data["HRC"]["Robot0"]
    if not all(isinstance(robot.get(key), str) for key in ("type", "typealias")):
        raise ValueError("HRModel.m 缺少字符串字段 type 或 typealias")
    return data, robot


class ModelPage(ttk.Frame):
    """从服务器 hard 目录选择机型，保存配置后手动重启生效。"""

    def __init__(self, parent, ssh_service, logger, restart_callback,
                 socket_service=None, config=None):
        super().__init__(parent, padding=24)
        self.service = ssh_service
        self.logger = logger
        self.restart_callback = restart_callback
        self.socket_service = socket_service
        self.config = config
        self.active_model = None
        self.fsm_state = None
        self.connected = False
        self.busy = False
        self.generation = 0
        self.results = queue.Queue()
        self.models = []
        self.current = tk.StringVar(value="未连接服务器")
        self.selected = tk.StringVar()
        self.status = tk.StringVar(value="请先在连接管理页面连接服务器")
        title_row = ttk.Frame(self)
        title_row.pack(fill=tk.X)
        ttk.Label(title_row, text="模型切换", font=("", 16, "bold")).pack(side=tk.LEFT)
        right_controls = ttk.Frame(title_row)
        right_controls.pack(side=tk.RIGHT, anchor=tk.NE)
        self.enable_btn = ttk.Button(right_controls, text="使能", command=self.enable_robot)
        self.enable_btn.pack(anchor=tk.E)
        speed_row = ttk.Frame(right_controls)
        speed_row.pack(anchor=tk.E, pady=(8, 0))
        ttk.Label(speed_row, text="速度比（0–100%）：").pack(side=tk.LEFT)
        self.speed_percent = tk.StringVar(value="50")
        self.speed_entry = ttk.Entry(speed_row, textvariable=self.speed_percent, width=8)
        self.speed_entry.pack(side=tk.LEFT, padx=(6, 4))
        ttk.Label(speed_row, text="%").pack(side=tk.LEFT)
        self.speed_btn = ttk.Button(speed_row, text="设置速度比", command=self.set_override)
        self.speed_btn.pack(side=tk.LEFT, padx=(12, 0))
        ttk.Label(speed_row, text="当前速度比：").pack(side=tk.LEFT, padx=(18, 0))
        self.current_speed = tk.StringVar(value="--")
        ttk.Label(speed_row, textvariable=self.current_speed, width=9).pack(side=tk.LEFT)
        self.read_speed_btn = ttk.Button(speed_row, text="读取当前值", command=self.read_override)
        self.read_speed_btn.pack(side=tk.LEFT, padx=(8, 0))
        ttk.Label(self, text=f"配置文件：{MODEL_PATH}").pack(anchor=tk.W, pady=(16, 4))
        ttk.Label(self, text=f"机型来源：{HARD_DIR}").pack(anchor=tk.W, pady=4)
        ttk.Label(self, textvariable=self.current).pack(anchor=tk.W, pady=12)
        row = ttk.Frame(self)
        row.pack(fill=tk.X, pady=12)
        ttk.Label(row, text="目标机型：").pack(side=tk.LEFT)
        self.combo = ttk.Combobox(row, textvariable=self.selected, state=tk.DISABLED, width=42)
        self.combo.pack(side=tk.LEFT, padx=8)
        self.selected.trace_add("write", self._filter_models)
        self.combo.config(postcommand=self._show_all_models)
        self.search_popup = None
        self.search_list = None
        self.combo.bind("<KeyRelease>", self._show_search_results)
        self.combo.bind("<Down>", lambda event: self._move_search(1))
        self.combo.bind("<Up>", lambda event: self._move_search(-1))
        self.combo.bind("<Return>", self._choose_search_result)
        self.combo.bind("<Escape>", self._hide_search_results)
        self.combo.bind("<FocusOut>", self._search_focus_out)
        self.combo.bind("<Button-1>", self._hide_search_results)
        self.bind("<Unmap>", self._hide_search_results)
        self.refresh_btn = ttk.Button(row, text="刷新机型", command=self.refresh)
        self.refresh_btn.pack(side=tk.LEFT)
        actions = ttk.Frame(self)
        actions.pack(fill=tk.X, pady=12)
        self.save_btn = ttk.Button(actions, text="保存模型配置", command=self.save)
        self.save_btn.pack(side=tk.LEFT, padx=(0, 12))
        self.restart_btn = ttk.Button(actions, text="重启HRCPS", command=self.restart)
        self.restart_btn.pack(side=tk.LEFT)
        self.pack_pressed = False
        self.pack_stop = threading.Event()
        self.pack_reached = False
        self.latest_actual_pose = None
        self.actual_pose_at = 0.0
        self.pack_active_axes = ()
        pose_frame = ttk.LabelFrame(self, text="关节姿态（°）", padding=10)
        pose_frame.pack(fill=tk.X, pady=(8, 4))
        self.pack_pose_vars = [tk.StringVar(value="--") for _ in range(6)]
        self.actual_pose_vars = [tk.StringVar(value="--") for _ in range(6)]
        for column, title in enumerate(("机型", "J1", "J2", "J3", "J4", "J5", "J6")):
            ttk.Label(pose_frame, text=title, font=("", 10, "bold")).grid(
                row=0, column=column, padx=9, pady=3)
        for row_index, (title, variables) in enumerate((("打包姿态", self.pack_pose_vars),
                                                        ("当前实时姿态", self.actual_pose_vars)), 1):
            ttk.Label(pose_frame, text=title).grid(row=row_index, column=0, padx=9, pady=4, sticky=tk.W)
            for column, variable in enumerate(variables, 1):
                ttk.Label(pose_frame, textvariable=variable, width=10,
                          anchor=tk.CENTER).grid(row=row_index, column=column, padx=9, pady=4)
        ttk.Label(pose_frame, text="参与回打包").grid(row=3, column=0, padx=9, pady=4, sticky=tk.W)
        self.pack_axis_vars = [tk.BooleanVar(value=True) for _ in range(6)]
        self.pack_axis_checks = []
        for index, variable in enumerate(self.pack_axis_vars):
            check = ttk.Checkbutton(pose_frame, variable=variable, command=self._update_controls)
            check.grid(row=3, column=index + 1, pady=4)
            self.pack_axis_checks.append(check)
        self.pack_btn = ttk.Button(self, text="按住回打包姿态")
        self.pack_btn.pack(anchor=tk.W, pady=(10, 4))
        self.pack_btn.bind("<ButtonPress-1>", self._pack_press)
        self.pack_btn.bind("<ButtonRelease-1>", self._pack_release)
        self.pack_btn.bind("<Leave>", self._pack_release)
        self.bind_all("<ButtonRelease-1>", self._pack_release, add="+")
        self.bind("<Unmap>", self._pack_release, add="+")
        ttk.Label(self, text="按住期间每 200 ms 发送长点动事件；松开即停止发送。操作前请确认运动范围内无人。",
                  foreground="#b45309").pack(anchor=tk.W)
        ttk.Label(self, textvariable=self.status, wraplength=850).pack(anchor=tk.W, pady=12)
        self._update_controls()
        self.after(100, self._poll)

    def _update_controls(self):
        ready = self.connected and not self.busy
        self.refresh_btn.config(state=tk.NORMAL if ready else tk.DISABLED)
        self.combo.config(state=tk.NORMAL if ready and self.models else tk.DISABLED)
        self.save_btn.config(state=tk.NORMAL if ready and self.selected.get() in self.models else tk.DISABLED)
        self.restart_btn.config(state=tk.NORMAL if ready else tk.DISABLED)
        self.enable_btn.config(state=(tk.NORMAL if ready and self.socket_service
                                      and self.socket_service.is_connected else tk.DISABLED))
        self.pack_btn.config(state=(tk.NORMAL if ready and self.active_model
                                    and self.fsm_state == "33"
                                    and self.socket_service and self.socket_service.is_connected
                                    and self.config and self.active_model in self.config.config.get("packing_poses", {})
                                    and any(self.pack_axis_vars[i].get() for i in range(
                                        len(self.config.config.get("packing_poses", {}).get(self.active_model, []))))
                                    else tk.DISABLED))
        pose_length = len(self.config.config.get("packing_poses", {}).get(self.active_model, [])) if self.config else 0
        for index, check in enumerate(self.pack_axis_checks):
            check.config(state=tk.NORMAL if ready and index < pose_length else tk.DISABLED)
        self.speed_btn.config(state=(tk.NORMAL if ready and self.socket_service
                                     and self.socket_service.is_connected else tk.DISABLED))
        self.read_speed_btn.config(state=(tk.NORMAL if ready and self.socket_service
                                          and self.socket_service.is_connected else tk.DISABLED))

    def _filter_models(self, *_):
        keyword = self.selected.get().strip().casefold()
        self.combo.config(values=[model for model in self.models
                                  if keyword in model.casefold()])
        self._update_controls()

    def _show_all_models(self):
        """点击下拉箭头时列出 hard 目录全部机型，不受当前输入影响。"""
        self._hide_search_results()
        self.combo.config(values=self.models)

    def _hide_search_results(self, event=None):
        if self.search_popup is not None:
            self.search_popup.destroy()
            self.search_popup = None
            self.search_list = None

    def _show_search_results(self, event=None):
        if event is not None and event.keysym in (
                "Up", "Down", "Return", "Escape", "Tab", "Shift_L", "Shift_R"):
            return
        if not self.connected or self.busy:
            self._hide_search_results()
            return
        keyword = self.selected.get().strip().casefold()
        matches = [model for model in self.models if keyword in model.casefold()]
        if not matches:
            self._hide_search_results()
            return
        if self.search_popup is None:
            # 自定义候选列表不抢走输入框焦点，允许连续输入检索。
            self.search_popup = tk.Toplevel(self)
            self.search_popup.overrideredirect(True)
            self.search_popup.transient(self.winfo_toplevel())
            scrollbar = ttk.Scrollbar(self.search_popup, orient=tk.VERTICAL)
            scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
            self.search_list = tk.Listbox(
                self.search_popup, exportselection=False, takefocus=False,
                yscrollcommand=scrollbar.set)
            self.search_list.pack(fill=tk.BOTH, expand=True)
            scrollbar.config(command=self.search_list.yview)
            self.search_list.bind("<ButtonRelease-1>", self._choose_search_result)
            self.search_list.bind("<Return>", self._choose_search_result)
            self.search_list.bind("<Escape>", self._hide_search_results)
        self.search_list.delete(0, tk.END)
        for model in matches:
            self.search_list.insert(tk.END, model)
        self.search_list.config(height=min(8, len(matches)))
        self.search_list.selection_set(0)
        self.search_list.activate(0)
        self.search_popup.update_idletasks()
        width = max(self.combo.winfo_width(), self.search_popup.winfo_reqwidth())
        height = self.search_popup.winfo_reqheight()
        x = self.combo.winfo_rootx()
        y = self.combo.winfo_rooty() + self.combo.winfo_height()
        if y + height > self.winfo_screenheight():
            y = self.combo.winfo_rooty() - height
        self.search_popup.geometry(f"{width}x{height}+{x}+{y}")
        self.search_popup.lift()

    def _move_search(self, direction):
        if self.search_popup is None:
            self._show_search_results()
            return "break"
        selection = self.search_list.curselection()
        index = selection[0] if selection else 0
        index = max(0, min(self.search_list.size() - 1, index + direction))
        self.search_list.selection_clear(0, tk.END)
        self.search_list.selection_set(index)
        self.search_list.activate(index)
        self.search_list.see(index)
        return "break"

    def _choose_search_result(self, event=None):
        if self.search_list is not None:
            selection = self.search_list.curselection()
            if selection:
                self.selected.set(self.search_list.get(selection[0]))
                self._hide_search_results()
                self.combo.focus_set()
                self.combo.icursor(tk.END)
        return "break"

    def _search_focus_out(self, event=None):
        def close_if_outside():
            if self.search_popup is None:
                return
            try:
                # Combobox 的原生 popdown 没有对应的 Python Widget，
                # focus_get() 会在 _nametowidget 中抛出 KeyError。
                focused = str(self.tk.call("focus"))
            except tk.TclError:
                return  # 页面或 Tcl 窗口已销毁。
            popup_path = str(self.search_popup)
            if (focused != str(self.combo) and focused != popup_path
                    and not focused.startswith(popup_path + ".")):
                self._hide_search_results()
        self.after(150, close_if_outside)

    def on_connected(self):
        self.connected = True
        self.refresh()

    def on_disconnected(self):
        self._pack_release()
        self._hide_search_results()
        self.generation += 1
        self.connected = False
        self.busy = False
        self.models = []
        self.combo.config(values=())
        self.selected.set("")
        self.current.set("未连接服务器")
        self.active_model = None
        self.fsm_state = None
        self.latest_actual_pose = None
        self.actual_pose_at = 0.0
        self._show_pack_pose()
        self.update_act_pos(["--"] * 6)
        self.current_speed.set("--")
        self.status.set("请先连接服务器")
        self._update_controls()

    def update_fsm_state(self, state):
        self.fsm_state = str(state) if state is not None else None
        # 33 是起动许可；运动开始后控制器转为 26（长点动运动中）。
        if self.fsm_state not in ("33", "26") and self.pack_pressed:
            self._pack_release()
        self._update_controls()

    def _start(self, work, done):
        self._hide_search_results()
        self.busy = True
        self._update_controls()
        generation = self.generation

        def run():
            try:
                result, error = work(), None
            except Exception as exc:
                result, error = None, str(exc)
            self.results.put((generation, done, result, error))

        threading.Thread(target=run, daemon=True).start()

    def _poll(self):
        try:
            while True:
                generation, done, result, error = self.results.get_nowait()
                if generation != self.generation:
                    continue
                self.busy = False
                if error:
                    self.status.set(f"操作失败：{error}")
                    self.logger.log(f"[ModelSwitch] {error}")
                    messagebox.showerror("模型切换", error, parent=self)
                else:
                    done(result)
                self._update_controls()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def refresh(self):
        if not self.connected or self.busy:
            return
        self.status.set("正在读取机型和当前配置…")

        def work():
            models = sorted({model_from_filename(item.filename)
                             for item in self.service.sftp.listdir_attr(HARD_DIR)
                             if stat.S_ISREG(item.st_mode) and model_from_filename(item.filename)})
            _, robot = read_model(self.service.read_file_content(MODEL_PATH))
            return models, robot["type"], robot["typealias"]

        def done(result):
            self.models, model_type, alias = result
            self.combo.config(values=self.models)
            self.selected.set(alias if alias in self.models else "")
            self.current.set(f"配置中的 type：{model_type}    typealias：{alias}")
            self.active_model = alias
            self._show_pack_pose()
            self.status.set(f"已读取 {len(self.models)} 个机型。保存配置后，点击重启HRCPS生效。"
                            if self.models else "hard 目录中没有可用的 .hard 文件")
            if self.socket_service and self.socket_service.is_connected:
                self.read_override()

        self._start(work, done)

    def _show_pack_pose(self):
        pose = (self.config.config.get("packing_poses", {}).get(self.active_model, [])
                if self.config else [])
        for index, variable in enumerate(self.pack_pose_vars):
            variable.set(f"{pose[index]}°" if index < len(pose) else "--")

    def update_act_pos(self, values):
        """使用连接管理页面已有的实时关节位置，不另发读取指令。"""
        self.latest_actual_pose = list(values)
        self.actual_pose_at = time.monotonic() if values and values[0] != "--" else 0.0
        for index, variable in enumerate(self.actual_pose_vars):
            value = values[index] if index < len(values) else "--"
            variable.set(f"{value}°" if value not in (None, "", "--") else "--")
        if self.pack_pressed and not self.pack_stop.is_set():
            pose = (self.config.config.get("packing_poses", {}).get(self.active_model)
                    if self.config else None)
            try:
                if pose and self.pack_active_axes and len(values) >= len(pose) and all(
                    abs(float(values[index]) - float(target)) <= 0.5
                    for index, target in enumerate(pose) if index in self.pack_active_axes
                ):
                    self.pack_reached = True
                    self.pack_stop.set()
            except (TypeError, ValueError):
                pass

    def _pack_press(self, event=None):
        if self.fsm_state != "33" or str(self.pack_btn.cget("state")) != str(tk.NORMAL) or self.pack_pressed:
            return
        self.pack_pressed = True
        self.pack_reached = False
        self.pack_stop.clear()
        self.move_to_pack_pose()

    def _pack_release(self, event=None):
        self.pack_pressed = False
        self.pack_stop.set()

    def move_to_pack_pose(self):
        """按下发送 MoveJTo，成功后按 200 ms 周期发送 LongMoveEvent。"""
        model = self.active_model
        pose = (self.config.config.get("packing_poses", {}).get(model)
                if self.config else None)
        if self.fsm_state != "33" or not self.pack_pressed or not self.connected or self.busy or not self.socket_service or not self.socket_service.is_connected or not pose:
            return
        if len(pose) not in (5, 6) or any(type(angle) not in (int, float) for angle in pose):
            messagebox.showerror("回打包姿态", f"{model} 的打包姿态配置无效", parent=self)
            return
        axes = tuple(index for index in range(len(pose)) if self.pack_axis_vars[index].get())
        if not axes:
            self._pack_release()
            return
        if not self.latest_actual_pose or time.monotonic() - self.actual_pose_at > 2:
            self._pack_release()
            messagebox.showerror("回打包姿态", "实时关节角尚未读取或已过期，请等待刷新后重试", parent=self)
            return
        try:
            target_pose = [pose[index] if index in axes else float(self.latest_actual_pose[index])
                           for index in range(len(pose))]
        except (IndexError, TypeError, ValueError):
            self._pack_release()
            messagebox.showerror("回打包姿态", "未勾选轴缺少有效实时角度", parent=self)
            return
        self.pack_active_axes = axes
        angles = ", ".join(f"J{i + 1}={target_pose[i]}°" for i in range(len(pose)))
        command = "MoveJTo,0," + ",".join(str(angle) for angle in target_pose) + ",;"
        self.status.set(f"正在发送 {model} 打包姿态（{angles}）…")

        def work():
            with self.socket_service.command_lock:
                reply = self.socket_service.send_and_recv(command, timeout_ms=3000, silent=True)
                if reply.strip() != "MoveJTo,OK,;":
                    raise RuntimeError(f"MoveJTo 返回：{reply}")
                if self.pack_stop.is_set():
                    return
                event_reply = self.socket_service.send_and_recv("LongMoveEvent,0,;", timeout_ms=3000, silent=True)
                if event_reply.strip() != "LongMoveEvent,OK,;":
                    raise RuntimeError(f"LongMoveEvent 返回：{event_reply}")
            while not self.pack_stop.wait(0.2):
                with self.socket_service.command_lock:
                    if self.pack_stop.is_set():
                        break
                    event_reply = self.socket_service.send_and_recv("LongMoveEvent,0,;", timeout_ms=3000, silent=True)
                    if event_reply.strip() != "LongMoveEvent,OK,;":
                        raise RuntimeError(f"LongMoveEvent 返回：{event_reply}")

        def done(_):
            if self.pack_reached:
                self.status.set(f"{model} 回打包姿态到位，已停止发送长点动事件。")
                self.logger.log(f"[ModelSwitch] {model} 回打包姿态到位")
                messagebox.showinfo("回打包姿态", "回打包姿态到位", parent=self)
            else:
                self.status.set(f"{model} 打包姿态长点动已结束。")
                self.logger.log(f"[ModelSwitch] {model} 打包姿态长点动已结束")

        self._start(work, done)

    def enable_robot(self):
        """发送机器人使能指令并检查控制器返回。"""
        if not self.connected or self.busy or not self.socket_service or not self.socket_service.is_connected:
            return
        self.status.set("正在发送机器人使能指令…")

        def work():
            reply = self.socket_service.send_and_recv("GrpEnable,0,;", timeout_ms=3000)
            if reply.strip() != "GrpEnable,OK,;":
                raise RuntimeError(f"GrpEnable 返回：{reply}")

        def done(_):
            self.status.set("机器人使能指令已成功执行")
            self.logger.log("[ModelSwitch] 机器人使能成功")

        self._start(work, done)

    def set_override(self):
        """点击按钮后才把输入的百分比换算为控制器速度比。"""
        if not self.connected or self.busy or not self.socket_service or not self.socket_service.is_connected:
            return
        try:
            percent = float(self.speed_percent.get().strip())
            if not 0 <= percent <= 100:
                raise ValueError
        except ValueError:
            messagebox.showerror("设置速度比", "请输入 0 到 100 之间的百分比", parent=self)
            return
        ratio = format(percent / 100, ".10g")
        command = f"SetOverride,0,{ratio},;"
        self.status.set(f"正在设置速度比为 {percent:g}%…")

        def work():
            reply = self.socket_service.send_and_recv(command, timeout_ms=3000)
            if reply.strip() != "SetOverride,OK,;":
                raise RuntimeError(f"SetOverride 返回：{reply}")

        def done(_):
            self.status.set(f"速度比已设置为 {percent:g}%")
            self.logger.log(f"[ModelSwitch] 速度比已设置为 {percent:g}%")
            self.read_override()

        self._start(work, done)

    def read_override(self):
        """读取控制器当前速度比并显示为百分比。"""
        if not self.connected or self.busy or not self.socket_service or not self.socket_service.is_connected:
            return
        self.status.set("正在读取当前速度比…")

        def work():
            reply = self.socket_service.send_and_recv("ReadOverride,0,;", timeout_ms=3000)
            parts = reply.strip().rstrip(";").split(",")
            if len(parts) < 3 or parts[0] != "ReadOverride" or parts[1] != "OK":
                raise RuntimeError(f"ReadOverride 返回：{reply}")
            ratio = float(parts[2])
            if not 0 <= ratio <= 1:
                raise ValueError(f"当前速度比超出范围：{ratio}")
            return ratio

        def done(ratio):
            self.current_speed.set(f"{ratio * 100:g}%")
            self.status.set(f"当前速度比：{ratio * 100:g}%")

        self._start(work, done)

    def save(self):
        model = self.selected.get()
        if not self.connected or self.busy or model not in self.models:
            return
        self.status.set("正在保存模型配置…")

        def work():
            # 保存时重新读取，保留其他配置字段的最新值。
            available = {model_from_filename(item.filename)
                         for item in self.service.sftp.listdir_attr(HARD_DIR)
                         if stat.S_ISREG(item.st_mode)}
            if model not in available:
                raise ValueError("目标机型的 hard 文件已不存在，请刷新机型列表")
            data, robot = read_model(self.service.read_file_content(MODEL_PATH))
            robot["type"] = model
            robot["typealias"] = model
            content = (json.dumps(data, ensure_ascii=False, indent=4) + "\n").encode("utf-8")
            token = uuid.uuid4().hex
            upload = f"/tmp/robo_model_{token}"
            staged = f"{MODEL_PATH}.tmp_{token}"
            q = shlex.quote
            try:
                self.service.write_file_content(upload, content)
                command = (f"cp -p {q(MODEL_PATH)} {q(staged)} && "
                           f"cat {q(upload)} > {q(staged)} && mv -f {q(staged)} {q(MODEL_PATH)}")
                out, err, code = self.service.execute_command_with_sudo_fallback(command)
                if code != 0:
                    raise RuntimeError(f"保存模型配置失败：{err or out or code}")
                _, saved = read_model(self.service.read_file_content(MODEL_PATH))
                if saved["type"] != model or saved["typealias"] != model:
                    raise RuntimeError("保存后校验失败，请刷新配置后重试")
            finally:
                try:
                    self.service.execute_command_with_sudo_fallback(
                        f"rm -f {q(upload)} {q(staged)}")
                except Exception:
                    pass

        def done(_):
            self.current.set(f"配置中的 type：{model}    typealias：{model}")
            self.status.set(f"已保存 {model}，点击重启HRCPS后生效。")
            self.logger.log(f"[ModelSwitch] 已保存机型 {model}，等待重启HRCPS")

        self._start(work, done)

    def restart(self):
        if self.connected and not self.busy:
            self.restart_callback()
