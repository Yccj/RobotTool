import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import re
import json
import threading
from datetime import datetime
from typing import Callable, Optional, Dict, List
from models import ServerConnection
from utils import ModelHelper, FileHelper
from ui.log_area import LogArea
from ui.origin_page import (
    format_encode_type, format_fsm_state, FSM_STATE_MAP, FSM_REQUIRED_STATE,
)


class ConnectionPage(ttk.Frame):
    """统一连接管理页面

    统一管理 SSH + Socket 连接，显示机器模型、编码器类型、状态机状态。
    目标路径选择、重启HRCPS、目录授权按钮已移至「备份工具」选项卡，
    由本页面提供公共方法供外部 Tab 调用。
    """

    def __init__(self, parent, config, logger, ssh_service, socket_service,
                 on_connect_callback, on_disconnect_callback,
                 on_model_update, on_fsm_update, on_act_pos_update=None):
        super().__init__(parent)
        self.config = config
        self.logger_obj = logger
        self._log_fn = logger.log if hasattr(logger, 'log') else logger
        self.ssh_service = ssh_service
        self.socket_service = socket_service

        # --- 回调 ---
        self.on_connect_callback = on_connect_callback
        self.on_disconnect_callback = on_disconnect_callback
        self.on_model_update = on_model_update          # 更新主窗口右上角模型
        self.on_fsm_update = on_fsm_update              # 更新主窗口右上角状态机
        self.on_act_pos_update = on_act_pos_update      # 更新原点页面实时关节位置

        # 备份工具回调
        self.on_path_changed_callback: Optional[Callable] = None
        self.refresh_files_callback: Optional[Callable] = None
        self.on_server_selected_callback: Optional[Callable] = None
        self.on_path_validation_cb: Optional[Callable[[str, str], None]] = None

        # 原点页面回调
        self.on_origin_connected: Optional[Callable] = None
        self.on_origin_disconnected: Optional[Callable] = None
        self.on_origin_standards_reload: Optional[Callable] = None

        # 阈值修改页面回调
        self.on_threshold_connected: Optional[Callable] = None
        self.on_threshold_disconnected: Optional[Callable] = None
        self.on_threshold_reload: Optional[Callable] = None

        # --- 状态 ---
        self._connected_ip: Optional[str] = None
        self._fsm_polling_id = None
        self._fsm_polling_ms = 1000
        self._fsm_current_state: Optional[str] = None

        # 刷新按钮（由 main_window 共享注入；右上角机械臂状态下方）
        self.refresh_info_btn = None
        import threading
        # CDS 日志打印启停切换状态：False=未运行(按钮显示"6版本CDS日志打印")，True=运行中(显示"停止CDS日志打印")
        self._cds_log_running = False
        # CDS 操作锁：acquire(blocking=False) 失败直接返回，绝对防止重复触发
        self._cds_op_lock = threading.Lock()
        # CDS 操作进行中标志（Lock持有期间为True，用于连接状态变更时跳过按钮修改）
        self._cds_busy = False
        # HRC 日志打印启停切换状态：False=未运行(按钮显示"8版本HRC日志打印")，True=运行中(显示"停止HRC日志打印")
        self._hrc_log_running = False
        # HRC 操作锁
        self._hrc_op_lock = threading.Lock()
        # HRC 操作进行中标志
        self._hrc_busy = False
        # 当前 CDS/HRC 日志文件名（可自定义，避免多次运行覆盖同一文件）
        self._cds_log_filename = "codesys_log.txt"
        self._hrc_log_filename = "hrclog.txt"

        # EtherCAT 循环周期原始值（μs），None=未读取/无值
        self._ecat_cycle_us: Optional[int] = None
        # 切换 EtherCAT 周期操作锁，防止重复点击
        self._ecat_op_lock = threading.Lock()
        self._ecat_busy = False

        # --- 目标路径变量（UI 已移至备份工具 Tab，此处保留变量与逻辑） ---
        path_names = [p["name"] for p in self.config.get_preset_paths()]
        self.path_var = tk.StringVar(value=path_names[0] if path_names else "")

        self._create_widgets()

    def _log(self, msg: str):
        if self._log_fn:
            self._log_fn(msg)

    # ================================================================
    #  公共 API：供备份工具 Tab 调用
    # ================================================================
    def set_path_validation_cb(self, cb: Callable[[str, str], None]):
        """外部路径验证标签更新回调。cb(text, color)"""
        self.on_path_validation_cb = cb

    def get_path_var(self) -> tk.StringVar:
        """获取共享的 path_var，外部 path_combo 可绑定到此变量"""
        return self.path_var

    def get_preset_path_names(self) -> List[str]:
        return [p["name"] for p in self.config.get_preset_paths()]

    def process_path_input(self, input_text: str):
        """处理用户输入/选择的路径（对应原 _process_path_input）"""
        self._process_path_input(input_text)

    def validate_path_input(self, input_text: str):
        """仅更新验证状态显示，不触发路径切换"""
        self._validate_path_input(input_text)

    def refresh_paths_external(self) -> List[str]:
        """刷新预设路径列表；返回最新的预设路径名称列表"""
        previous = self.path_var.get().strip()
        self.config.load_config()
        names = self.get_preset_path_names()
        if not previous and names:
            self.path_var.set(names[0])
        self._log("已刷新预设路径列表")
        return names

    def change_path_if_connected(self, path_text=None):
        """若SSH已连接，则按当前path_var切换路径并刷新文件列表"""
        if self.ssh_service and self.ssh_service.is_connected:
            self._change_path_and_refresh(path_text)

    def get_actual_path(self):
        """获取当前选择对应的实际远程路径"""
        return self._get_actual_path()

    def click_restart_hrcps(self):
        """备份工具Tab上的『重启HRCPS』按钮调用"""
        self._restart_hrcps_button()

    def click_authorize_directory(self):
        """备份工具Tab上的『目录授权(777)』按钮调用"""
        self._authorize_directory()

    # ================================================================
    #  内部辅助
    # ================================================================
    def _notify_path_validation(self, text: str, color: str):
        if self.on_path_validation_cb:
            self.on_path_validation_cb(text, color)

    # ================================================================
    #  UI 构建
    # ================================================================
    def _create_widgets(self):
        outer = ttk.Frame(self, padding=16)
        outer.pack(fill=tk.BOTH, expand=True)

        # ---- 服务器选择 ----
        conn_frame = ttk.LabelFrame(outer, text="服务器连接配置", padding=12)
        conn_frame.pack(fill=tk.X, pady=(0, 12))

        ttk.Label(conn_frame, text="服务器:").grid(row=0, column=0, sticky=tk.W, pady=4)
        server_frame = ttk.Frame(conn_frame)
        server_frame.grid(row=0, column=1, columnspan=3, sticky=tk.EW, pady=4, padx=(0, 8))

        servers = self.config.get_servers()
        server_names = [s["name"] for s in servers]
        reserved = set()
        for s in servers:
            for key in ("name", "ip", "address"):
                v = s.get(key)
                if v and isinstance(v, str):
                    reserved.add(v)
                    reserved.add(v.strip())
        seen = set()
        dedup_recent = []
        for ip in self.config.get_recent_ips():
            key = ip if isinstance(ip, str) else str(ip)
            k_strip = key.strip()
            if (k_strip in seen) or (k_strip in reserved):
                continue
            seen.add(k_strip)
            dedup_recent.append(key)
        all_server_values = server_names + dedup_recent
        self.server_var = tk.StringVar(value=server_names[0] if server_names else "")
        self.server_combo = ttk.Combobox(server_frame, textvariable=self.server_var,
                                         values=all_server_values, state="normal", width=22)
        self.server_combo.pack(side=tk.LEFT)
        self.server_combo.bind("<<ComboboxSelected>>", self._on_server_selected)
        self.server_combo.bind("<Return>", self._on_server_enter)
        self.server_combo.bind("<FocusOut>", self._on_server_focus_out)
        self.server_combo.bind("<Button-1>", self._on_server_combo_click, add='+')

        self.ip_validation_label = ttk.Label(server_frame, text="", foreground="red")
        self.ip_validation_label.pack(side=tk.LEFT, padx=5)
        ttk.Button(conn_frame, text="清除", command=self._refresh_servers).grid(
            row=0, column=4, sticky=tk.W, padx=(4, 0))

        # 连接/断开按钮（放在服务器下拉框下方）
        self.connect_btn = ttk.Button(conn_frame, text="连接服务器", command=self._connect)
        self.connect_btn.grid(row=1, column=1, sticky=tk.W, padx=(0, 4), pady=(8, 4))
        self.disconnect_btn = ttk.Button(conn_frame, text="断开连接",
                                         command=self._disconnect, state=tk.DISABLED)
        self.disconnect_btn.grid(row=1, column=1, sticky=tk.W, padx=(110, 0), pady=(8, 4))

        conn_frame.columnconfigure(1, weight=1)

        # ---- 机器人信息 ----
        info_frame = ttk.LabelFrame(outer, text="机器人信息", padding=12)
        info_frame.pack(fill=tk.X, pady=(0, 12))

        ttk.Label(info_frame, text="机器模型:", font=("", 10, "bold")).grid(
            row=0, column=0, sticky=tk.W, pady=4)
        self.model_label = ttk.Label(info_frame, text="--", font=("", 11))
        self.model_label.grid(row=0, column=1, sticky=tk.W, padx=(8, 24), pady=4)

        ttk.Label(info_frame, text="编码器类型:", font=("", 10, "bold")).grid(
            row=0, column=2, sticky=tk.W, pady=4)
        self.encoder_type_label = ttk.Label(info_frame, text="--", font=("", 11))
        self.encoder_type_label.grid(row=0, column=3, sticky=tk.W, padx=(8, 24), pady=4)

        ttk.Label(info_frame, text="当前状态:", font=("", 10, "bold")).grid(
            row=0, column=4, sticky=tk.W, pady=4)
        self.fsm_state_label = ttk.Label(info_frame, text="--", font=("", 11))
        self.fsm_state_label.grid(row=0, column=5, sticky=tk.W, padx=(8, 0), pady=4)

        # 刷新按钮已移动至主窗口右上角机械臂状态下方，
        # 通过 main_window 共享 refresh_info_btn 引用管理状态

        # 第二行：软件包版本 + EtherCAT循环周期
        ttk.Label(info_frame, text="软件包版本:", font=("", 10, "bold")).grid(
            row=1, column=0, sticky=tk.W, pady=4)
        # 软件包版本使用只读 Entry，支持选中后 Ctrl+C 复制
        self.package_version_var = tk.StringVar(value="--")
        self.package_version_label = ttk.Entry(info_frame, textvariable=self.package_version_var,
                                               state='readonly', font=("", 11), width=40)
        # columnspan=3 占用空的第3列 + sticky=EW 精确填满单元，不向右溢出覆盖 EtherCAT
        self.package_version_label.grid(row=1, column=1, columnspan=3,
                                        sticky=tk.EW, padx=(8, 0), pady=4)

        ttk.Label(info_frame, text="EtherCAT循环周期:", font=("", 10, "bold")).grid(
            row=1, column=4, sticky=tk.W, pady=4)
        self.ecat_cycle_label = ttk.Label(info_frame, text="--", font=("", 11))
        self.ecat_cycle_label.grid(row=1, column=5,
                                   sticky=tk.W, padx=(8, 0), pady=4)

        # 第三行：当前运行脚本
        ttk.Label(info_frame, text="当前脚本:", font=("", 10, "bold")).grid(
            row=2, column=0, sticky=tk.W, pady=4)
        self.current_script_label = ttk.Label(info_frame, text="--",
                                              foreground="#1f6feb", font=("", 11))
        self.current_script_label.grid(row=2, column=1, columnspan=2,
                                       sticky=tk.W, padx=(8, 0), pady=4)

        # 操作按钮组（当前脚本同行右侧，两行）
        info_btn_frame = ttk.Frame(info_frame)
        info_btn_frame.grid(row=2, column=3, columnspan=3,
                            sticky=tk.E, padx=(8, 0), pady=4)

        # 第一行：允许运行未保存程序 + 切换EtherCAT周期
        row1 = ttk.Frame(info_btn_frame)
        row1.pack(fill=tk.X, pady=(0, 4))
        self.enable_unsaved_btn = ttk.Button(
            row1, text="允许运行未保存程序", width=20,
            command=self._click_enable_running_unsaved, state=tk.DISABLED)
        self.enable_unsaved_btn.pack(side=tk.LEFT, padx=(0, 6))
        # 切换 EtherCAT 循环周期按钮（1000↔4000，切换后自动重启HRCPS）
        self.toggle_ecat_btn = ttk.Button(
            row1, text="切换EtherCAT周期(--)",
            command=self._click_toggle_ecat_cycle, state=tk.DISABLED)
        self.toggle_ecat_btn.pack(side=tk.LEFT)

        # 第二行：日志按钮组（6版本 CDS 组 + 8版本 HRC 组）
        row2 = ttk.Frame(info_btn_frame)
        row2.pack(fill=tk.X)

        # 6版本 CDS 组（启停合一：未运行时显示"6版本CDS日志打印"，运行中显示"停止CDS日志打印"）
        self.cds_log_btn = ttk.Button(
            row2, text="6版本CDS日志打印", width=16,
            command=self._click_cds_log, state=tk.DISABLED)
        self.cds_log_btn.pack(side=tk.LEFT, padx=(0, 4))
        self.export_cds_log_btn = ttk.Button(
            row2, text="导出CDS日志", width=12,
            command=self._click_export_cds_log, state=tk.DISABLED)
        self.export_cds_log_btn.pack(side=tk.LEFT, padx=(0, 10))

        # 8版本 HRC 组（启停合一：未运行时显示"8版本HRC日志打印"，运行中显示"停止HRC日志打印"）
        self.hrc_log_btn = ttk.Button(
            row2, text="8版本HRC日志打印", width=16,
            command=self._click_hrc_log, state=tk.DISABLED)
        self.hrc_log_btn.pack(side=tk.LEFT, padx=(0, 4))
        self.export_hrc_log_btn = ttk.Button(
            row2, text="导出HRC日志", width=12,
            command=self._click_export_hrc_log, state=tk.DISABLED)
        self.export_hrc_log_btn.pack(side=tk.LEFT)

        info_frame.columnconfigure(1, weight=1)
        info_frame.columnconfigure(3, weight=1)
        info_frame.columnconfigure(5, weight=1)

        # 第四行：Linux 开机运行总时间 + 硬盘使用率
        ttk.Label(info_frame, text="Linux开机时间:", font=("", 10, "bold")).grid(
        row=3, column=0, sticky=tk.W, pady=4)
        self.uptime_label = ttk.Label(info_frame, text="--", font=("", 11))
        self.uptime_label.grid(row=3, column=1, columnspan=1,  # 改为1列
                            sticky=tk.W, padx=(8, 0), pady=4)

        ttk.Label(info_frame, text="硬盘使用率:", font=("", 10, "bold")).grid(
            row=3, column=2, sticky=tk.W, pady=4)  # 从2开始
        self.disk_usage_label = ttk.Label(info_frame, text="--", font=("", 11))
        self.disk_usage_label.grid(row=3, column=3, columnspan=1,
                                sticky=tk.W, padx=(2, 0), pady=4)

        # 第五行：SN 码
        ttk.Label(info_frame, text="SN码:", font=("", 10, "bold")).grid(
            row=4, column=0, sticky=tk.W, pady=4)
        # SN 码使用只读 Entry，支持选中后 Ctrl+C 复制
        self.robot_sn_var = tk.StringVar(value="--")
        self.robot_sn_label = ttk.Entry(info_frame, textvariable=self.robot_sn_var,
                                        state='readonly', font=("", 11), width=30)
        self.robot_sn_label.grid(row=4, column=1, columnspan=5,
                                 sticky=tk.W, padx=(8, 0), pady=4)

        # ---- 日志区域 ----
        if self.logger_obj is not None and hasattr(self.logger_obj, 'clear'):
            self.log_area = LogArea(outer, self.logger_obj)
        else:
            from utils import Logger
            local_logger = Logger()
            local_logger.log_callback = None
            self.logger_obj = local_logger
            self.log_area = LogArea(outer, local_logger)

    def append_log(self, message: str):
        """供外部回调追加日志"""
        if hasattr(self, 'log_area') and self.log_area:
            self.log_area.append_log(message)

    # ================================================================
    #  服务器选择
    # ================================================================
    def set_on_server_selected_callback(self, callback):
        self.on_server_selected_callback = callback

    def _notify_server_selected(self):
        if self.on_server_selected_callback:
            self.on_server_selected_callback(self.server_var.get().strip())

    def _on_server_combo_click(self, event):
        self.server_combo.focus_set()
        # 刷新一次下拉列表，确保实时去重
        self._update_server_combo_values()

    def _on_server_selected(self, event):
        server_name = self.server_var.get().strip()
        self._log(f"已选择服务器: {server_name}")
        self._update_ip_validation_label()
        self._notify_server_selected()

    def _on_server_enter(self, event):
        server_input = self.server_var.get().strip()
        if server_input:
            self._process_server_input(server_input)
        return "break"

    def _on_server_focus_out(self, event):
        server_input = self.server_var.get().strip()
        if server_input:
            self._process_server_input(server_input)

    def _process_server_input(self, input_text):
        if not input_text:
            return
        if self.config.is_ip_address(input_text):
            self.ip_validation_label.config(text="✓", foreground="green")
            self._log(f"已输入IP地址: {input_text}")
            self.config.add_recent_ip(input_text)
            self._update_server_combo_values()
        else:
            server_names = [s["name"] for s in self.config.get_servers()]
            if input_text in server_names:
                self.ip_validation_label.config(text="✓", foreground="green")
                self._log(f"已选择服务器: {input_text}")
            else:
                self.ip_validation_label.config(text="?", foreground="orange")
                self._log(f"输入的内容既不是IP地址也不是预设服务器: {input_text}")
        self._notify_server_selected()

    def _update_ip_validation_label(self):
        input_text = self.server_var.get().strip()
        if not input_text:
            self.ip_validation_label.config(text="", foreground="red")
        elif self.config.is_ip_address(input_text):
            self.ip_validation_label.config(text="✓", foreground="green")
        else:
            server_names = [s["name"] for s in self.config.get_servers()]
            if input_text in server_names:
                self.ip_validation_label.config(text="✓", foreground="green")
            else:
                self.ip_validation_label.config(text="?", foreground="orange")

    def _update_server_combo_values(self):
        servers = self.config.get_servers()
        server_names = [s["name"] for s in servers]
        # 收集已保存服务器的 name / ip / address，避免 recent_ips 里出现重复
        reserved = set()
        for s in servers:
            for key in ("name", "ip", "address"):
                v = s.get(key)
                if v and isinstance(v, str):
                    reserved.add(v)
                    reserved.add(v.strip())
        # recent_ips 去重：排除重复（区分大小写） + 排除与已保存服务器冲突的
        seen = set()
        dedup_recent = []
        for ip in self.config.get_recent_ips():
            key = ip if isinstance(ip, str) else str(ip)
            k_strip = key.strip()
            if (k_strip in seen) or (k_strip in reserved):
                continue
            seen.add(k_strip)
            dedup_recent.append(key)
        self.server_combo['values'] = server_names + dedup_recent

    def _refresh_servers(self):
        self.config.load_config()
        self._update_server_combo_values()
        self.server_var.set("")
        self.ip_validation_label.config(text="", foreground="red")
        self._log("已刷新服务器列表")

    # ================================================================
    #  路径选择逻辑（UI 在备份工具 Tab）
    # ================================================================
    def set_on_path_changed_callback(self, callback):
        self.on_path_changed_callback = callback

    def set_refresh_files_callback(self, callback):
        self.refresh_files_callback = callback

    def _process_path_input(self, input_text):
        if not input_text:
            return
        path_names = self.get_preset_path_names()
        if input_text in path_names:
            path_config = next(
                (p for p in self.config.get_preset_paths() if p["name"] == input_text), None)
            if path_config:
                self._notify_path_validation(f"✓ {path_config['path']}", "green")
                self._log(f"选择预设路径: {input_text} -> {path_config['path']}")
                self.change_path_if_connected()
        else:
            if input_text.startswith('/'):
                self._notify_path_validation("✓ 自定义路径", "green")
                self._log(f"输入自定义路径: {input_text}")
                self.change_path_if_connected()
            else:
                self._notify_path_validation("? 可能不是有效路径", "orange")
                self._log(f"输入的可能不是有效路径: {input_text}")

    def _validate_path_input(self, input_text):
        path_names = self.get_preset_path_names()
        if input_text in path_names:
            path_config = next(
                (p for p in self.config.get_preset_paths() if p["name"] == input_text), None)
            if path_config:
                self._notify_path_validation(f"✓ {path_config['path']}", "green")
        elif input_text.startswith('/'):
            self._notify_path_validation("✓ 自定义路径", "green")
        else:
            self._notify_path_validation("? 可能不是有效路径", "orange")

    def _get_actual_path(self):
        path_input = self.path_var.get().strip()
        if not path_input:
            return None
        path_names = self.get_preset_path_names()
        if path_input in path_names:
            path_config = next(
                (p for p in self.config.get_preset_paths() if p["name"] == path_input), None)
            if path_config:
                return path_config["path"]
        return path_input

    def _change_path_and_refresh(self, path_text=None):
        try:
            if path_text is not None:
                self.path_var.set(path_text.strip())
            actual_path = self._get_actual_path()
            if not actual_path:
                self._log("路径为空，无法切换")
                return
            if not actual_path.startswith("/"):
                raise ValueError(f"无效的目标路径: {actual_path}")
            current_path = self.ssh_service.current_path.rstrip("/")
            requested_path = actual_path.rstrip("/")
            if current_path == requested_path or (
                getattr(self, "_last_requested_path", None) == requested_path
                and getattr(self, "_last_resolved_path", None) == current_path
            ):
                return
            self._log(f"正在切换到路径: {actual_path}")
            self.ssh_service.change_directory(actual_path)
            self._last_requested_path = requested_path
            self._last_resolved_path = self.ssh_service.current_path.rstrip("/")
            if self.on_path_changed_callback:
                self.on_path_changed_callback()
            self._notify_path_validation(f"✓ 当前目录: {self.ssh_service.current_path}", "green")
            self._log(f"已切换到路径: {self.ssh_service.current_path}")
        except Exception as e:
            self._log(f"切换路径失败: {str(e)}")
            messagebox.showerror("路径切换失败", f"无法切换到新路径: {str(e)}")

    # ================================================================
    #  连接 / 断开
    # ================================================================
    def get_controller_ip(self):
        """解析连接管理当前输入，供 MQTT 等页面共用同一控制器地址。"""
        server_input = self.server_var.get().strip()
        if not server_input:
            raise ValueError("请在连接管理页面输入服务器名称或IP地址")
        server_config = self.config.get_server_config_by_input(server_input)
        if not server_config or not server_config.get("address"):
            raise ValueError(f"无法解析控制器IP：{server_input}")
        return server_config["address"].strip()

    def _connect(self):
        """统一连接：SSH + Socket 10003"""
        server_input = self.server_var.get().strip()
        if not server_input:
            messagebox.showwarning("提示", "请输入服务器名称或IP地址")
            return

        server_config = self.config.get_server_config_by_input(server_input)
        if not server_config:
            messagebox.showerror("连接失败", f"未找到服务器配置: {server_input}")
            return

        actual_path = self._get_actual_path()
        if not actual_path:
            messagebox.showerror("连接失败", "请输入目标路径")
            return

        path_display = self.path_var.get().strip()
        ip = server_config.get("address", server_input)

        if self.config.is_ip_address(server_input):
            self.config.add_recent_ip(server_input)
            self._update_server_combo_values()

        self._log(f"[Connect] ===== 开始连接 {ip} =====")
        self.connect_btn.config(state=tk.DISABLED)
        try:
            from models import ServerConnection as SC
            server = SC.from_config(server_config)
            self._log(f"[Connect] SSH连接 {ip}...")
            self.ssh_service.connect(server)
            self._log("[Connect] SSH连接成功")

            self._log(f"[Connect] 切换到路径: {actual_path}")
            self.ssh_service.change_directory(actual_path)

            self._log(f"[Connect] Socket连接 {ip}:10003...")
            self.socket_service.connect(ip, 10003, timeout=3)
            self._connected_ip = ip
            self._log("[Connect] Socket连接成功")

            self._log("[Connect] 读取机器人模型...")
            self._read_model()

            self._log("[Connect] 读取软件包版本...")
            self._read_package_version()

            self._log("[Connect] 读取当前运行脚本...")
            self._read_default_script()

            self._log("[Connect] 读取 Linux 开机时间...")
            self._read_uptime()

            self._log("[Connect] 读取硬盘使用率...")
            self._read_disk_usage()

            self._log("[Connect] 读取机器人SN码...")
            self._read_robot_sn()

            self._log("[Connect] 启动状态机实时轮询")
            self._start_fsm_polling()

            # 通知备份工具（file_area on_connected）
            self.on_connect_callback({
                "name": server_config["name"],
                "address": ip,
                "display_path": path_display,
                "actual_path": actual_path,
            })

            # 通知原点页面
            if self.on_origin_connected:
                self.on_origin_connected()

            # 通知阈值修改页面
            if self.on_threshold_connected:
                self.on_threshold_connected()

            # 只更新本页的按钮
            self.connect_btn.config(state=tk.DISABLED)
            self.disconnect_btn.config(state=tk.NORMAL)
            self.enable_unsaved_btn.config(state=tk.NORMAL)
            if self.refresh_info_btn:
                self.refresh_info_btn.config(state=tk.NORMAL)
            # 6.5/8.2 组按钮交由 _read_package_version 内的 _apply_version_button_states 判定

            self._log(f"[Connect] ===== 连接 {ip} 完成 =====")
            messagebox.showinfo("成功", "服务器连接成功")

        except Exception as e:
            self.connect_btn.config(state=tk.NORMAL)
            self.disconnect_btn.config(state=tk.DISABLED)
            self.enable_unsaved_btn.config(state=tk.DISABLED)
            if self.refresh_info_btn:
                self.refresh_info_btn.config(state=tk.DISABLED)
            if not self._cds_busy:
                self.cds_log_btn.config(state=tk.DISABLED)
            self.export_cds_log_btn.config(state=tk.DISABLED)
            if not self._hrc_busy:
                self.hrc_log_btn.config(state=tk.DISABLED)
            self.export_hrc_log_btn.config(state=tk.DISABLED)
            self._log(f"[Connect] 连接失败: {type(e).__name__}: {str(e)}")
            messagebox.showerror("连接失败", str(e))

    def _disconnect(self):
        """统一断开：Socket + SSH"""
        self._log("[Disconnect] ===== 开始断开连接 =====")
        try:
            self._stop_fsm_polling()

            if self.socket_service.is_connected:
                self._log("[Disconnect] 断开Socket...")
                self.socket_service.disconnect()
                self._log("[Disconnect] Socket已断开")

            if self.ssh_service.is_connected:
                self._log("[Disconnect] 断开SSH...")
                self.ssh_service.disconnect()
                self._log("[Disconnect] SSH已断开")

            # 重置显示
            self.model_label.config(text="--")
            self.encoder_type_label.config(text="--")
            self.fsm_state_label.config(text="--")
            self.package_version_var.set("--")
            self.current_script_label.config(text="--")
            self.ecat_cycle_label.config(text="--")
            self.uptime_label.config(text="--")
            self.disk_usage_label.config(text="--")
            self.robot_sn_var.set("--")
            self._fsm_current_state = None

            if self.on_model_update:
                self.on_model_update("未连接服务器")
            if self.on_fsm_update:
                self.on_fsm_update(None)

            # 通知备份工具（含file_area on_disconnected）
            self.on_disconnect_callback()

            if self.on_origin_disconnected:
                self.on_origin_disconnected()

            # 通知阈值修改页面
            if self.on_threshold_disconnected:
                self.on_threshold_disconnected()

            self.connect_btn.config(state=tk.NORMAL)
            self.disconnect_btn.config(state=tk.DISABLED)
            self.enable_unsaved_btn.config(state=tk.DISABLED)
            if self.refresh_info_btn:
                self.refresh_info_btn.config(state=tk.DISABLED)
            if not self._cds_busy:
                self.cds_log_btn.config(state=tk.DISABLED)
            self.export_cds_log_btn.config(state=tk.DISABLED)
            if not self._hrc_busy:
                self.hrc_log_btn.config(state=tk.DISABLED)
            self.export_hrc_log_btn.config(state=tk.DISABLED)
            # 重置 EtherCAT 周期切换按钮
            self._ecat_cycle_us = None
            if not self._ecat_busy:
                self.toggle_ecat_btn.config(state=tk.DISABLED,
                                            text="切换EtherCAT周期(--)")

            self._log("[Disconnect] ===== 断开连接完成 =====")
            messagebox.showinfo("成功", "已断开服务器连接")

        except Exception as e:
            self._log(f"[Disconnect] 断开异常: {type(e).__name__}: {str(e)}")
            messagebox.showerror("错误", f"断开连接失败:\n{str(e)}")

    # ================================================================
    #  模型 & 编码器类型
    # ================================================================
    def _read_model(self):
        try:
            original_path = self.ssh_service.current_path
            self._log(f"[Model] 保存当前路径: {original_path}")

            model_path = "/usr/local/etc/HRCPS/"
            self._log(f"[Model] 尝试从模型目录读取: {model_path}")

            try:
                self.ssh_service.change_directory(model_path)
                self._log(f"[Model] 已切换到模型目录: {model_path}")

                files = self.ssh_service.list_files()
                hrmodel_files = [f for f in files if f.name.endswith('.m') and 'HRModel' in f.name]

                if hrmodel_files:
                    hrmodel_file = hrmodel_files[0]
                    self._log(f"[Model] 找到HRModel文件: {hrmodel_file.name}")

                    content = FileHelper.decode_gbk(
                        self.ssh_service.read_file_content(hrmodel_file.name))
                    model_type = ModelHelper.extract_model_from_hrfile(content)

                    if model_type:
                        self._log(f"[Model] 读取成功，模型类型: {model_type}")
                        self._apply_model_display(model_type)
                    else:
                        self._log("[Model] 未找到typealias信息")

                    self._restore_path(original_path)
                    return
                else:
                    self._log("[Model] 在模型目录未找到HRModel文件")

            except Exception as e:
                self._log(f"[Model] 从模型目录读取失败: {str(e)}")

            self._log("[Model] 尝试在当前目录查找HRModel文件")
            try:
                self.ssh_service.change_directory(original_path)
                files = self.ssh_service.list_files()
                hrmodel_files = [f for f in files if f.name.endswith('.m') and 'HRModel' in f.name]

                if hrmodel_files:
                    hrmodel_file = hrmodel_files[0]
                    self._log(f"[Model] 在当前目录找到HRModel文件: {hrmodel_file.name}")

                    content = FileHelper.decode_gbk(
                        self.ssh_service.read_file_content(hrmodel_file.name))
                    model_type = ModelHelper.extract_model_from_hrfile(content)

                    if model_type:
                        self._log(f"[Model] 读取成功，模型类型: {model_type}")
                        self._apply_model_display(model_type)
                    else:
                        self._log("[Model] 未找到typealias信息")
                else:
                    self._log("[Model] 在所有位置都未找到HRModel文件")

            except Exception as e:
                self._log(f"[Model] 从当前目录读取失败: {str(e)}")

        except Exception as e:
            self._log(f"[Model] 读取HRModel文件出错: {str(e)}")

    def _apply_model_display(self, model_type: str):
        self.model_label.config(text=model_type)
        if self.on_model_update:
            self.on_model_update(model_type)
        self._read_encode_type(model_type)

    def _read_encode_type(self, model_type: str):
        hard_dir = "/usr/local/bin/Robot/HRCPS/hard/"
        original_path = self.ssh_service.current_path
        self._log(f"[EncodeType] 开始读取编码器类型, 模型={model_type}, 目录={hard_dir}")
        try:
            self.ssh_service.change_directory(hard_dir)
            files = self.ssh_service.list_files()

            target_name = f"HR_{model_type}.hard"
            matched = [f for f in files if f.name == target_name]

            if not matched:
                keywords = self.config.get_model_filters(model_type)
                self._log(f"[EncodeType] 精确匹配 {target_name} 未命中, 使用关键词: {keywords}")
                candidates = [f for f in files if f.name.endswith('.hard')]
                for kw in keywords:
                    matched = [f for f in candidates if kw.lower() in f.name.lower()]
                    if matched:
                        break

            if not matched:
                candidates = [f for f in files if f.name.endswith('.hard')]
                matched = [f for f in candidates
                           if ModelHelper.should_show_file(f.name, [], current_model=model_type)]

            if not matched:
                self._log(f"[EncodeType] 未找到模型 {model_type} 对应的hard文件")
                self.encoder_type_label.config(text="--")
                self._restore_path(original_path)
                return

            hard_file = matched[0]
            self._log(f"[EncodeType] 命中hard文件: {hard_file.name}")
            content = FileHelper.decode_gbk(
                self.ssh_service.read_file_content(hard_file.name))
            encode_type = ModelHelper.extract_encode_type_from_hard(content)

            if encode_type:
                self._log(f"[EncodeType] 解析到编码器类型: {encode_type}")
                self.encoder_type_label.config(text=format_encode_type(encode_type))
            else:
                self._log("[EncodeType] hard文件中未找到EncodeType字段")
                self.encoder_type_label.config(text="--")

            self._restore_path(original_path)
        except Exception as e:
            self._log(f"[EncodeType] 读取失败: {type(e).__name__}: {str(e)}")
            self.encoder_type_label.config(text="--")
            self._restore_path(original_path)

    def _restore_path(self, original_path: str):
        if original_path:
            try:
                self.ssh_service.change_directory(original_path)
                self._log(f"[Model] 已恢复原始路径: {original_path}")
            except Exception:
                pass

    # ================================================================
    #  软件包版本
    # ================================================================
    def _read_package_version(self):
        """通过Socket发送 PackageVersion,; 读取机器人软件包版本号"""
        try:
            cmd = "PackageVersion,;"
            self._log(f"[PkgVer] 发送指令: {cmd}")
            resp = self.socket_service.send_and_recv(cmd, timeout_ms=3000)
            self._log(f"[PkgVer] 收到返回: {resp}")

            # 期望格式: PackageVersion,OK,<version>,;  或 PackageVersion,OK,<version>
            parts = (resp or "").strip().rstrip(';').split(',')
            if len(parts) >= 3 and parts[1].strip() == "OK":
                version = parts[2].strip()
                self._log(f"[PkgVer] 软件包版本: {version}")
                self.package_version_var.set(version)
            else:
                self._log(f"[PkgVer] 返回格式异常, 无法解析: {resp}")
                self.package_version_var.set("--")
                version = None
        except Exception as e:
            self._log(f"[PkgVer] 读取失败: {type(e).__name__}: {str(e)}")
            self.package_version_var.set("--")
            version = None

        # 根据版本号启用/禁用 6.5 / 8.2 按钮组
        self._apply_version_button_states(version)

    def _apply_version_button_states(self, version_str):
        """根据软件包版本名启用/禁用日志按钮组（按主版本数字宽松判定）

        判定规则（不锁死 6.5/8.2 字面，按主版本数字分类）：
          - 主版本数字为 6（如 HR6.1、HR6.5、6.5.1、HR 6.5.2）→ 启用 6.5 CDS 组，禁用 8.x HRC 组
          - 主版本数字为 8 或更大（如 HR8.2、8.2.0、HR8.3、HR 38.3）→ 启用 8.x HRC 组，禁用 6.5 CDS 组
          - 完全解析不出数字（None / "--" / 非版本字符串）→ 两组都禁用
        """
        import re
        v = (version_str or "").strip()
        major: Optional[int] = None
        if v and v != "--":
            # 1) 优先：跳过所有前缀（字母/下划线/连字符/空格）后取第一段连续数字
            m = re.match(r"^[A-Za-z_\-\s]*(\d+)", v)
            if m:
                try:
                    major = int(m.group(1))
                except ValueError:
                    major = None
            # 2) 兜底：整个字符串里搜索第一个数字块（兼容 "VER 8.3 / V8.2 / V-6.5" 等）
            if major is None:
                m2 = re.search(r"(\d+)", v)
                if m2:
                    try:
                        major = int(m2.group(1))
                    except ValueError:
                        major = None

        is_6_series = (major is not None and major == 6)
        is_8_series = (major is not None and major >= 8)  # 8 / 9 / 38 / ... 都归 HRC 组

        # 6版本 CDS 组（启停合一按钮 + 导出，同启同停）
        cds_state = (
            tk.NORMAL
            if is_6_series and self.ssh_service and self.ssh_service.is_connected
            else tk.DISABLED
        )
        try:
            # 操作进行中（_cds_busy=True）不覆盖按钮文案和状态，保持"启动中..."/"停止中..."
            if not self._cds_busy:
                self.cds_log_btn.config(state=cds_state)
                if cds_state == tk.DISABLED:
                    # 断连/版本不匹配时重置 toggle：恢复为"6版本CDS日志打印"未运行态
                    self._cds_log_running = False
                    self.cds_log_btn.config(text="6版本CDS日志打印")
            self.export_cds_log_btn.config(state=cds_state)
        except Exception:
            pass

        # 8.x HRC 组（主版本 >= 8 都启用，例如 HR8.2 / HR8.3 / HR 38.3）
        hrc_state = (
            tk.NORMAL
            if is_8_series and self.ssh_service and self.ssh_service.is_connected
            else tk.DISABLED
        )
        try:
            # 操作进行中（_hrc_busy=True）不覆盖按钮文案和状态
            if not self._hrc_busy:
                self.hrc_log_btn.config(state=hrc_state)
                if hrc_state == tk.DISABLED:
                    # 断连/版本不匹配时重置 toggle：恢复为"8版本HRC日志打印"未运行态
                    self._hrc_log_running = False
                    self.hrc_log_btn.config(text="8版本HRC日志打印")
            self.export_hrc_log_btn.config(state=hrc_state)
        except Exception:
            pass

        self._log(
            f"[PkgVer] 版本按钮联动: version='{v or '--'}' major={major} "
            f"-> 6系列={'启用' if is_6_series else '禁用'} / "
            f"8+系列={'启用' if is_8_series else '禁用'}"
        )

        # 8+版本读取 EtherCAT 循环周期；非8版本重置显示与切换按钮
        if is_8_series and self.ssh_service and self.ssh_service.is_connected:
            self._read_ecat_cycle_time()
        else:
            self._ecat_cycle_us = None
            try:
                self.ecat_cycle_label.config(text="--")
                if not self._ecat_busy:
                    self.toggle_ecat_btn.config(state=tk.DISABLED,
                                                text="切换EtherCAT周期(--)")
            except Exception:
                pass

    # ================================================================
    #  EtherCAT 循环周期
    # ================================================================
    def _read_ecat_cycle_time(self):
        """读取 /usr/local/etc/HRCPS/HRCPS.sw 中 HRC.Controller.EcatCycleTimeUS

        8+版本才读取；1000→1ms通讯频率，4000→4ms通讯频率，其它值原样显示数值，
        文件不存在/JSON解析失败/参数缺失均不报错，显示"--"。
        """
        try:
            remote_path = "/usr/local/etc/HRCPS/HRCPS.sw"
            self._log(f"[Ecat] 读取 EtherCAT 循环周期: {remote_path}")
            content = self.ssh_service.read_file_content(remote_path)
            self._ecat_sw_raw = content  # 缓存原始内容，供切换写入复用
            data = json.loads(FileHelper.decode_gbk(content))

            # JSON 路径: HRC.Controller.EcatCycleTimeUS
            hrc = data.get("HRC") if isinstance(data, dict) else None
            controller = hrc.get("Controller") if isinstance(hrc, dict) else None
            cycle_us = controller.get("EcatCycleTimeUS") if isinstance(controller, dict) else None

            if cycle_us is None:
                self._log("[Ecat] HRCPS.sw 中未找到 HRC.Controller.EcatCycleTimeUS 参数")
                self._ecat_cycle_us = None
                self.ecat_cycle_label.config(text="--")
                self._update_ecat_toggle_button()
                return

            try:
                cycle_val = int(cycle_us)
            except (TypeError, ValueError):
                self._log(f"[Ecat] EcatCycleTimeUS 值无法解析为整数: {cycle_us!r}")
                self._ecat_cycle_us = None
                self.ecat_cycle_label.config(text="--")
                self._update_ecat_toggle_button()
                return

            self._ecat_cycle_us = cycle_val
            if cycle_val == 1000:
                display = "1ms通讯频率"
            elif cycle_val == 4000:
                display = "4ms通讯频率"
            else:
                display = f"{cycle_val}μs"

            self._log(f"[Ecat] EtherCAT 循环周期: {cycle_val}μs -> {display}")
            self.ecat_cycle_label.config(text=display)
            self._update_ecat_toggle_button()
        except json.JSONDecodeError as e:
            self._log(f"[Ecat] HRCPS.sw JSON 解析失败: {str(e)}")
            self._ecat_cycle_us = None
            try:
                self.ecat_cycle_label.config(text="--")
                self._update_ecat_toggle_button()
            except Exception:
                pass
        except Exception as e:
            self._log(f"[Ecat] 读取 EtherCAT 循环周期失败: {type(e).__name__}: {str(e)}")
            self._ecat_cycle_us = None
            try:
                self.ecat_cycle_label.config(text="--")
                self._update_ecat_toggle_button()
            except Exception:
                pass

    def _update_ecat_toggle_button(self):
        """根据当前 EtherCAT 周期值更新切换按钮文案与状态"""
        try:
            v = self._ecat_cycle_us
            if v == 1000:
                text = "切换EtherCAT周期(1ms→4ms)"
                enabled = True
            elif v == 4000:
                text = "切换EtherCAT周期(4ms→1ms)"
                enabled = True
            else:
                text = "切换EtherCAT周期(--)"
                enabled = False
            self.toggle_ecat_btn.config(text=text)
            # 操作进行中不覆盖状态
            if not self._ecat_busy:
                self.toggle_ecat_btn.config(
                    state=tk.NORMAL if enabled else tk.DISABLED)
        except Exception:
            pass

    def _click_toggle_ecat_cycle(self):
        """切换按钮：1000↔4000，写回 HRCPS.sw 后重启 HRCPS"""
        if self._ecat_busy:
            return
        if not self.ssh_service or not self.ssh_service.is_connected:
            messagebox.showwarning("切换失败", "未连接到服务器")
            return
        cur = self._ecat_cycle_us
        if cur == 1000:
            new_val = 4000
            cur_text, new_text = "1ms通讯频率", "4ms通讯频率"
        elif cur == 4000:
            new_val = 1000
            cur_text, new_text = "4ms通讯频率", "1ms通讯频率"
        else:
            messagebox.showwarning("切换失败", "当前 EtherCAT 周期值不在 1000/4000 范围内")
            return

        if not messagebox.askyesno(
                "确认切换",
                f"将 EtherCAT 循环周期由 {cur_text} 切换为 {new_text}？\n"
                "修改后将自动重启 HRCPS 服务。"):
            return

        if not self._ecat_op_lock.acquire(blocking=False):
            self._log("[Ecat] 切换操作进行中，忽略重复点击")
            return
        self._ecat_busy = True
        try:
            self.toggle_ecat_btn.config(state=tk.DISABLED,
                                        text=f"切换中({cur_text}→{new_text})...")
            self._do_toggle_ecat_cycle(new_val)
        except Exception as e:
            self._log(f"[Ecat] 切换失败: {type(e).__name__}: {str(e)}")
            messagebox.showerror("切换失败", f"切换 EtherCAT 周期失败:\n{str(e)}")
            self._ecat_busy = False
            try:
                self._ecat_op_lock.release()
            except Exception:
                pass
            self._update_ecat_toggle_button()

    def _do_toggle_ecat_cycle(self, new_val: int):
        """后台执行：修改 JSON 中 EcatCycleTimeUS 并写回，然后重启 HRCPS"""
        remote_path = "/usr/local/etc/HRCPS/HRCPS.sw"
        tmp_path = "/tmp/hrcps_sw_toggle_tmp.json"
        try:
            # 复用最近读取的原始内容，避免再次拉取；无缓存则重新读取
            content = getattr(self, "_ecat_sw_raw", None)
            if not content:
                content = self.ssh_service.read_file_content(remote_path)
            data = json.loads(FileHelper.decode_gbk(content))

            # 写入 HRC.Controller.EcatCycleTimeUS
            if not isinstance(data, dict) or not isinstance(data.get("HRC"), dict):
                raise Exception("HRCPS.sw 结构异常: 缺少 HRC 节点")
            hrc = data["HRC"]
            if not isinstance(hrc.get("Controller"), dict):
                raise Exception("HRCPS.sw 结构异常: 缺少 HRC.Controller 节点")
            old_val = hrc["Controller"].get("EcatCycleTimeUS")
            hrc["Controller"]["EcatCycleTimeUS"] = new_val

            # 保留原始编码（utf-8）与缩进格式：用 ensure_ascii=False 保持可读
            new_content = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
            self._log(f"[Ecat] 写回 {remote_path}: EcatCycleTimeUS {old_val} -> {new_val}")

            # /usr 路径需要 sudo 权限：先写临时文件，再用 sudo cp 覆盖目标
            self.ssh_service.write_file_content(tmp_path, new_content)
            self._log(f"[Ecat] 临时文件已写入: {tmp_path}")
            cp_cmd = f"cp -f {tmp_path} {remote_path}"
            out, err, code = self.ssh_service.execute_command_with_sudo_fallback(cp_cmd)
            if code != 0:
                raise Exception(f"sudo cp 失败(code={code}): {err.strip()}")
            self._log("[Ecat] ✅ HRCPS.sw 写入完成")
            # 清理临时文件
            try:
                self.ssh_service.execute_command(f"rm -f {tmp_path}")
            except Exception:
                pass

            # 切换成功后更新本地缓存与显示
            self._ecat_sw_raw = new_content
            self._ecat_cycle_us = new_val
            display = "1ms通讯频率" if new_val == 1000 else "4ms通讯频率"
            self.ecat_cycle_label.config(text=display)

            # 释放操作锁：restart_hrcps 的 Socket 重连为异步(self.after)，
            # 锁不能跨异步持有；重连完成后 _read_ecat_cycle_time 会重新启用按钮
            self._ecat_busy = False
            try:
                self._ecat_op_lock.release()
            except Exception:
                pass
            # 重启期间显式禁用按钮，避免用户重复点击
            self.toggle_ecat_btn.config(state=tk.DISABLED,
                                        text=f"切换中...等待HRCPS重启")

            # 重启 HRCPS（复用现有重启流程，含 Socket 重连与信息刷新）
            self._log("[Ecat] 触发 HRCPS 重启以应用新周期...")
            messagebox.showinfo("切换成功",
                                f"EtherCAT 周期已切换为 {display}，即将重启 HRCPS 服务。")
            self.restart_hrcps()
        except Exception as e:
            self._log(f"[Ecat] 写入失败: {type(e).__name__}: {str(e)}")
            messagebox.showerror("切换失败", f"修改 HRCPS.sw 失败:\n{str(e)}")
            # 清理可能残留的临时文件
            try:
                self.ssh_service.execute_command(f"rm -f {tmp_path}")
            except Exception:
                pass
            self._ecat_busy = False
            try:
                self._ecat_op_lock.release()
            except Exception:
                pass
            self._update_ecat_toggle_button()

    # ================================================================
    #  当前运行脚本
    # ================================================================
    def _read_default_script(self):
        """通过Socket发送 ReadDefaultScript,0,; 读取当前默认/运行中的脚本名称"""
        try:
            cmd = "ReadDefaultScript,0,;"
            self._log(f"[Script] 发送指令: {cmd}")
            resp = self.socket_service.send_and_recv(cmd, timeout_ms=3000)
            self._log(f"[Script] 收到返回: {resp}")

            # 期望格式: ReadDefaultScript,OK,<script_name>,;
            # 兼容: 无尾部分号 / 仅有OK或有更多参数（都取第3段）
            text = (resp or "").strip().rstrip(';')
            parts = text.split(',')
            script = ""
            if len(parts) >= 3:
                status = parts[1].strip()
                script = parts[2].strip()
                # 一些实现在 status!=OK 时也可能回 script_name，只有 status=ERROR/空时置 --
                if script:
                    self._log(f"[Script] 当前脚本: {script}")
                    self.current_script_label.config(text=script)
                    return
            self._log(f"[Script] 返回格式异常或脚本名为空, 无法解析: {resp}")
            self.current_script_label.config(text="未加载")
        except Exception as e:
            self._log(f"[Script] 读取失败: {type(e).__name__}: {str(e)}")
            self.current_script_label.config(text="--")

    def _read_uptime(self):
        """读取 Linux 开机运行总时间（cat /proc/uptime）并显示

        格式化为 "X天X小时X分钟"；不足1天则只显示时分；异常不报错，显示"--"。
        """
        try:
            out, err, code = self.ssh_service.execute_command("cat /proc/uptime")
            if code != 0:
                self._log(f"[Uptime] cat /proc/uptime 失败(code={code}): {err.strip()}")
                self.uptime_label.config(text="--")
                return
            first = (out or "").strip().split()[0] if out.strip() else ""
            if not first:
                self._log("[Uptime] /proc/uptime 输出为空")
                self.uptime_label.config(text="--")
                return
            seconds = float(first)
            total_mins = int(seconds // 60)
            days, rem_mins = divmod(total_mins, 1440)
            hours, mins = divmod(rem_mins, 60)
            if days > 0:
                text = f"{days}天{hours}小时{mins}分钟"
            elif hours > 0:
                text = f"{hours}小时{mins}分钟"
            else:
                text = f"{mins}分钟"
            self._log(f"[Uptime] 开机运行时间: {text}")
            self.uptime_label.config(text=text)
        except Exception as e:
            self._log(f"[Uptime] 读取开机时间失败: {type(e).__name__}: {str(e)}")
            try:
                self.uptime_label.config(text="--")
            except Exception:
                pass

    def _read_disk_usage(self):
        """读取 /dev/sda2 硬盘使用率（df -h /dev/sda2）并显示

        格式: "已用/总量(使用率%)"，如 "8.1G/14G(62%)"；异常不报错，显示"--"。
        """
        try:
            out, err, code = self.ssh_service.execute_command("df -h /dev/sda2")
            if code != 0:
                self._log(f"[Disk] df -h /dev/sda2 失败(code={code}): {err.strip()}")
                self.disk_usage_label.config(text="--")
                return
            lines = (out or "").strip().splitlines()
            if len(lines) < 2:
                self._log(f"[Disk] df 输出行数不足: {out!r}")
                self.disk_usage_label.config(text="--")
                return
            # 第二行: Filesystem Size Used Avail Use% Mounted
            parts = lines[1].split()
            if len(parts) < 5:
                self._log(f"[Disk] df 输出列数不足: {lines[1]!r}")
                self.disk_usage_label.config(text="--")
                return
            size, used, use_pct = parts[1], parts[2], parts[4]
            display = f"{used}/{size}({use_pct})"
            self._log(f"[Disk] 硬盘使用率: {display}")
            self.disk_usage_label.config(text=display)
        except Exception as e:
            self._log(f"[Disk] 读取硬盘使用率失败: {type(e).__name__}: {str(e)}")
            try:
                self.disk_usage_label.config(text="--")
            except Exception:
                pass

    def _read_robot_sn(self):
        """通过 Socket 读取机器人 SN 码（ReadRobotSN,0,1,;）并显示

        响应格式如 ReadRobotSN,0,1,OK,SN_value; 异常不报错，显示"--"。
        """
        try:
            if not self.socket_service or not self.socket_service.is_connected:
                self._log("[SN] Socket未连接，跳过SN码读取")
                self.robot_sn_var.set("--")
                return
            cmd = "ReadRobotSN,0,1,;"
            resp = self.socket_service.send_and_recv(cmd, timeout_ms=3000, silent=True)
            parts = (resp or "").strip().rstrip(';').split(',')
            # 查找 OK，取其后的值作为 SN
            sn_value = None
            for i, p in enumerate(parts):
                if p.strip() == "OK" and i + 1 < len(parts):
                    sn_value = parts[i + 1].strip()
                    break
            if not sn_value:
                # 未找到 OK，尝试取最后一个非空段
                for p in reversed(parts):
                    if p.strip() and p.strip() not in ("ReadRobotSN", "0", "1"):
                        sn_value = p.strip()
                        break
            if sn_value:
                self._log(f"[SN] 机器人SN码: {sn_value}")
                self.robot_sn_var.set(sn_value)
            else:
                self._log(f"[SN] 未解析到SN码，响应: {resp!r}")
                self.robot_sn_var.set("--")
        except Exception as e:
            self._log(f"[SN] 读取SN码失败: {type(e).__name__}: {str(e)}")
            try:
                self.robot_sn_var.set("--")
            except Exception:
                pass

    # ================================================================
    #  机器人信息刷新
    # ================================================================
    def _refresh_robot_info(self, silent=False):
        """刷新按钮逻辑：重新读取模型、编码器类型、软件包版本、当前脚本、状态机

        Args:
            silent: True 时不弹窗提示成功（HRCPS 重启后自动触发时使用）
        """
        if not self.ssh_service or not self.ssh_service.is_connected:
            messagebox.showwarning("刷新失败", "SSH未连接，请先连接服务器")
            return
        if not self.socket_service or not self.socket_service.is_connected:
            messagebox.showwarning("刷新失败", "Socket未连接，请先连接服务器")
            return

        self._log("[Refresh] ===== 开始刷新机器人信息 =====")
        try:
            if self.refresh_info_btn:
                self.refresh_info_btn.config(state=tk.DISABLED)

            # 1. 模型
            self._log("[Refresh] 重新读取机器模型...")
            self._read_model()

            # 2. 软件包版本（同时联动6/8版本按钮）
            self._log("[Refresh] 重新读取软件包版本...")
            self._read_package_version()

            # 3. 当前脚本
            self._log("[Refresh] 重新读取当前脚本...")
            self._read_default_script()

            # 3.5 Linux 开机运行总时间
            self._log("[Refresh] 读取 Linux 开机时间...")
            self._read_uptime()

            # 3.6 硬盘使用率
            self._log("[Refresh] 读取硬盘使用率...")
            self._read_disk_usage()

            # 3.7 机器人SN码
            self._log("[Refresh] 读取机器人SN码...")
            self._read_robot_sn()

            # 4. 立即读取一次状态机（轮询本身已持续，此处确保数据最新）
            self._log("[Refresh] 读取当前状态机...")
            try:
                state = self._read_fsm_state()
                if state is not None:
                    self._apply_fsm_state(state)
            except Exception as e:
                self._log(f"[Refresh] 状态机读取(忽略): {type(e).__name__}: {str(e)}")

            # 5. 通知原点页面重新加载编码器标准值
            if self.on_origin_standards_reload:
                self._log("[Refresh] 通知原点页面重新加载编码器标准值")
                try:
                    self.on_origin_standards_reload()
                except Exception as e:
                    self._log(f"[Refresh] 原点标准值重载(忽略): {type(e).__name__}: {str(e)}")

            # 6. 通知阈值修改页面重新加载
            if self.on_threshold_reload:
                self._log("[Refresh] 通知阈值修改页面重新加载")
                try:
                    self.on_threshold_reload()
                except Exception as e:
                    self._log(f"[Refresh] 阈值重载(忽略): {type(e).__name__}: {str(e)}")

            self._log("[Refresh] ✅ 机器人信息刷新完成")
            if not silent:
                messagebox.showinfo("成功", "机器人信息已刷新")

        except Exception as e:
            self._log(f"[Refresh] ❌ 刷新失败: {type(e).__name__}: {str(e)}")
            if not silent:
                messagebox.showerror("刷新失败", f"刷新机器人信息出错:\n{type(e).__name__}: {str(e)}")
        finally:
            if self.ssh_service and self.ssh_service.is_connected and self.refresh_info_btn:
                self.refresh_info_btn.config(state=tk.NORMAL)

    # ================================================================
    #  状态机实时轮询
    # ================================================================
    def _start_fsm_polling(self):
        self._stop_fsm_polling()
        self._poll_fsm_once()

    def _stop_fsm_polling(self):
        if self._fsm_polling_id is not None:
            try:
                self.after_cancel(self._fsm_polling_id)
            except Exception:
                pass
            self._fsm_polling_id = None

    def _poll_fsm_once(self):
        if not self.socket_service or not self.socket_service.is_connected:
            self._fsm_polling_id = None
            return
        # 长点动在后台独占 Socket 时，界面线程不能等待锁。
        command_lock = self.socket_service.command_lock
        if not command_lock.acquire(blocking=False):
            self._fsm_polling_id = self.after(self._fsm_polling_ms, self._poll_fsm_once)
            return
        try:
            state = self._read_fsm_state()
            if state is not None:
                self._apply_fsm_state(state)
            self._read_and_apply_act_pos()
        except Exception as e:
            self._log(f"[FSM] 轮询失败，连接已断开: {type(e).__name__}: {str(e)}")
            self._on_fsm_polling_failed()
            return
        finally:
            command_lock.release()
        if self.socket_service and self.socket_service.is_connected:
            self._fsm_polling_id = self.after(
                self._fsm_polling_ms, self._poll_fsm_once)
        else:
            self._fsm_polling_id = None

    def _read_and_apply_act_pos(self):
        cmd = "ReadActPos,0,;"
        resp = self.socket_service.send_and_recv(cmd, timeout_ms=3000, silent=True)
        parts = (resp or "").strip().rstrip(';').split(',')
        if len(parts) < 8 or parts[1] != "OK":
            return
        vals = parts[2:8]
        if self.on_act_pos_update:
            self.on_act_pos_update(vals)

    def _read_fsm_state(self):
        cmd = "ReadCurFSM,0,;"
        resp = self.socket_service.send_and_recv(cmd, timeout_ms=3000, silent=True)
        m = re.search(r'(\d+)', resp or "")
        if m:
            return m.group(1)
        self._log(f"[FSM] 返回无法解析: {resp}")
        return None

    def _on_fsm_polling_failed(self):
        """轮询失败：停止轮询+清理连接+回调主流程（视同断开）"""
        self._stop_fsm_polling()
        try:
            if self.socket_service:
                self.socket_service.is_connected = False
                self.socket_service.disconnect()
        except Exception:
            pass
        self._fsm_current_state = None
        self.fsm_state_label.config(text="--")
        self.package_version_var.set("--")
        self.current_script_label.config(text="--")
        self.ecat_cycle_label.config(text="--")
        self.uptime_label.config(text="--")
        self.disk_usage_label.config(text="--")
        self.robot_sn_var.set("--")
        if self.on_fsm_update:
            self.on_fsm_update(None)
        if self.on_act_pos_update:
            self.on_act_pos_update(["--"] * 6)
        # 按钮状态（操作进行中不覆盖 CDS/HRC 按钮，保持"停止中..."文案）
        self.connect_btn.config(state=tk.NORMAL)
        self.disconnect_btn.config(state=tk.DISABLED)
        self.enable_unsaved_btn.config(state=tk.DISABLED)
        if self.refresh_info_btn:
            self.refresh_info_btn.config(state=tk.DISABLED)
        if not self._cds_busy:
            self.cds_log_btn.config(state=tk.DISABLED)
        self.export_cds_log_btn.config(state=tk.DISABLED)
        if not self._hrc_busy:
            self.hrc_log_btn.config(state=tk.DISABLED)
        self.export_hrc_log_btn.config(state=tk.DISABLED)
        # 重置 EtherCAT 周期切换按钮
        self._ecat_cycle_us = None
        if not self._ecat_busy:
            self.toggle_ecat_btn.config(state=tk.DISABLED,
                                        text="切换EtherCAT周期(--)")
        # 通知备份工具 / 文件区域 (统一视同断开，确保外部按钮禁用、文件区域清空)
        self.on_disconnect_callback()
        # 通知原点页面
        if self.on_origin_disconnected:
            self.on_origin_disconnected()
        # 通知阈值修改页面
        if self.on_threshold_disconnected:
            self.on_threshold_disconnected()
        self._log("[FSM] 连接已断开，请重新连接")
        messagebox.showwarning("连接断开", "连接已断开，请重新连接")

    def _apply_fsm_state(self, state: str):
        if state == self._fsm_current_state:
            return
        self._fsm_current_state = state
        display = format_fsm_state(state)
        self.fsm_state_label.config(text=display)
        if self.on_fsm_update:
            self.on_fsm_update(state)
        self._log(f"[FSM] 状态更新: {display}")

    # ================================================================
    #  重启 HRCPS
    # ================================================================
    def _restart_hrcps_button(self):
        if not self.ssh_service or not self.ssh_service.is_connected:
            messagebox.showwarning("重启失败", "未连接到服务器")
            return
        if not messagebox.askyesno("确认重启", "确定要重启HRCPS服务吗？"):
            return
        self.restart_hrcps()

    def restart_hrcps(self):
        try:
            if self.ssh_service is None:
                self._log("[Restart] 失败: SSH未连接")
                messagebox.showwarning("重启失败", "未连接到服务器")
                return

            self._log("[Restart] 暂停状态机轮询")
            self._stop_fsm_polling()

            self._log("[Restart] 正在重启HRCPS服务...")
            success = self.ssh_service.restart_service()

            if success:
                self._log("[Restart] ✅ HRCPS服务重启成功")
                messagebox.showinfo("重启成功", "HRCPS服务已成功重启")
                self._reconnect_socket_after_restart()
            else:
                self._log("[Restart] ❌ HRCPS服务重启失败")
                messagebox.showerror("重启失败", "重启HRCPS服务失败")
                self._start_fsm_polling()

        except Exception as e:
            self._log(f"[Restart] 异常: {type(e).__name__}: {str(e)}")
            messagebox.showerror("重启失败", f"执行重启命令时出错:\n{str(e)}")
            self._start_fsm_polling()

    def _reconnect_socket_after_restart(self):
        ip = self._connected_ip
        if not ip:
            self._log("[Restart] 无保存的IP, 无法重建Socket")
            return
        try:
            if self.socket_service:
                self.socket_service.is_connected = False
                self.socket_service.disconnect()
        except Exception:
            pass

        self._log(f"[Restart] 开始重建Socket连接 {ip}:10003（最多5次，每次间隔2秒）")
        self._do_reconnect_socket(ip, attempt=1, max_attempts=5, interval_ms=2000)

    def _do_reconnect_socket(self, ip: str, attempt: int, max_attempts: int, interval_ms: int):
        try:
            self._log(f"[Restart] 第{attempt}/{max_attempts}次尝试连接Socket {ip}:10003...")
            self.socket_service.connect(ip, 10003, timeout=3)
            self._log("[Restart] ✅ Socket重建成功")
            self.enable_unsaved_btn.config(state=tk.NORMAL)
            if self.refresh_info_btn:
                self.refresh_info_btn.config(state=tk.NORMAL)
            # 6.5/8.2 按当前版本重新启用
            current_version = ""
            try:
                current_version = (self.package_version_var.get() or "").strip()
            except Exception:
                pass
            self._apply_version_button_states(current_version)
            if self.on_origin_standards_reload:
                self._log("[Restart] 刷新编码器标准值")
                self.on_origin_standards_reload()
            self._start_fsm_polling()
            # HRCPS 重启后自动触发刷新，重新读取模型/版本/脚本/状态机
            self._log("[Restart] 自动触发机器人信息刷新")
            self._refresh_robot_info(silent=True)
        except Exception as e:
            self._log(f"[Restart] 第{attempt}/{max_attempts}次连接失败: {type(e).__name__}: {str(e)}")
            if attempt < max_attempts:
                self._log(f"[Restart] {interval_ms}ms后重试...")
                self.after(interval_ms, lambda: self._do_reconnect_socket(
                    ip, attempt + 1, max_attempts, interval_ms))
            else:
                self._log("[Restart] ❌ Socket重建失败，已达最大重试次数")
                messagebox.showwarning("连接断开", "HRCPS重启后Socket重建失败，请重新连接")
                self.connect_btn.config(state=tk.NORMAL)
                self.disconnect_btn.config(state=tk.DISABLED)
                self.enable_unsaved_btn.config(state=tk.DISABLED)
                if self.refresh_info_btn:
                    self.refresh_info_btn.config(state=tk.DISABLED)
                if not self._cds_busy:
                    self.cds_log_btn.config(state=tk.DISABLED)
                self.export_cds_log_btn.config(state=tk.DISABLED)
                if not self._hrc_busy:
                    self.hrc_log_btn.config(state=tk.DISABLED)
                self.export_hrc_log_btn.config(state=tk.DISABLED)
                # 重置 EtherCAT 周期切换按钮
                if not self._ecat_busy:
                    self.toggle_ecat_btn.config(state=tk.DISABLED,
                                                text="切换EtherCAT周期(--)")
                # 重建失败也视同断开
                self.on_disconnect_callback()
                if self.on_origin_disconnected:
                    self.on_origin_disconnected()
                if self.on_threshold_disconnected:
                    self.on_threshold_disconnected()

    # ================================================================
    #  目录授权
    # ================================================================
    def _authorize_directory(self):
        try:
            if self.ssh_service is None or not self.ssh_service.is_connected:
                messagebox.showwarning("授权失败", "请先连接服务器")
                return

            current_path = self.ssh_service.current_path
            if not current_path:
                messagebox.showwarning("授权失败", "无法获取当前目录")
                return

            if not messagebox.askyesno(
                    "确认授权",
                    f"确定要对目录 '{current_path}' 执行 chmod 777 吗？"):
                return

            self._log(f"正在对目录 '{current_path}' 执行授权...")
            success = self.ssh_service.set_directory_permission(current_path, "777")

            if success:
                self._log(f"✅ 目录授权成功: {current_path}")
                if self.refresh_files_callback:
                    self.refresh_files_callback()
                messagebox.showinfo("授权成功", f"目录 '{current_path}' 已成功授权 (chmod 777)")
            else:
                self._log(f"❌ 目录授权失败: {current_path}")
                messagebox.showerror("授权失败", f"无法对目录 '{current_path}' 执行授权")

        except Exception as e:
            self._log(f"授权过程出错: {str(e)}")
            messagebox.showerror("授权失败", f"授权过程出错:\n{str(e)}")

    # ================================================================
    #  允许运行未保存程序
    # ================================================================
    def _click_enable_running_unsaved(self):
        """点击『允许运行未保存程序』：发送 EnableRunningUnsavedProgram,0,1,;"""
        try:
            if self.socket_service is None or not self.socket_service.is_connected:
                messagebox.showwarning("操作失败", "Socket未连接，请先在连接管理页面连接服务器")
                return

            cmd = "EnableRunningUnsavedProgram,0,1,;"
            self._log(f"[EnableUnsaved] 发送指令: {cmd}")
            self.enable_unsaved_btn.config(state=tk.DISABLED)
            try:
                resp = self.socket_service.send_and_recv(cmd, timeout_ms=3000)
            finally:
                if self.socket_service and self.socket_service.is_connected:
                    self.enable_unsaved_btn.config(state=tk.NORMAL)

            self._log(f"[EnableUnsaved] 收到返回: {resp}")

            # 解析返回（期望: EnableRunningUnsavedProgram,OK,; 或带参数形式）
            text = (resp or "").strip().rstrip(';')
            parts = text.split(',')
            if len(parts) >= 2 and parts[1].strip().upper() == "OK":
                self._log("[EnableUnsaved] ✅ 已允许运行未保存程序")
                messagebox.showinfo("成功", "已开启『允许运行未保存程序』\n(EnableRunningUnsavedProgram=1)")
            else:
                self._log(f"[EnableUnsaved] ❌ 返回异常或非OK: {resp}")
                messagebox.showerror(
                    "失败",
                    f"允许运行未保存程序操作失败:\n返回内容: {resp or '(空)'}")

        except Exception as e:
            self._log(f"[EnableUnsaved] 异常: {type(e).__name__}: {str(e)}")
            if self.socket_service and self.socket_service.is_connected:
                self.enable_unsaved_btn.config(state=tk.NORMAL)
            messagebox.showerror("失败", f"允许运行未保存程序出错:\n{type(e).__name__}: {str(e)}")

    def _ask_log_filename(self, title: str, prompt: str, default_name: str) -> Optional[str]:
        """日志文件名输入弹窗（加宽输入框+放大字体，保证文件名完整显示）

        返回用户输入（已 strip）；用户取消则返回 None。
        """
        dlg = tk.Toplevel(self)
        dlg.title(title)
        dlg.transient(self)
        dlg.grab_set()
        dlg.resizable(True, False)

        main = ttk.Frame(dlg, padding=18)
        main.pack(fill=tk.BOTH, expand=True)

        ttk.Label(main, text=prompt, font=("", 12, "bold")).pack(anchor=tk.W, pady=(0, 10))

        var = tk.StringVar(value=default_name)
        # 输入框宽度按默认名长度自适应，至少 56，确保完整显示
        width = max(56, len(default_name) + 6)
        entry = ttk.Entry(main, textvariable=var, width=width, font=("Consolas", 12))
        entry.pack(fill=tk.X, pady=(0, 14))
        entry.focus_set()
        entry.icursor(tk.END)
        entry.select_range(0, tk.END)

        btn_frame = ttk.Frame(main)
        btn_frame.pack(fill=tk.X)

        result = {"value": None}

        def _ok(event=None):
            result["value"] = var.get().strip()
            dlg.destroy()

        def _cancel(event=None):
            dlg.destroy()

        ttk.Button(btn_frame, text="确定", command=_ok, width=12).pack(side=tk.RIGHT, padx=(8, 0))
        ttk.Button(btn_frame, text="取消", command=_cancel, width=12).pack(side=tk.RIGHT)

        dlg.bind("<Return>", _ok)
        dlg.bind("<Escape>", _cancel)

        # 居中于父窗口
        dlg.update_idletasks()
        w, h = dlg.winfo_width(), dlg.winfo_height()
        px = self.winfo_rootx() + (self.winfo_width() - w) // 2
        py = self.winfo_rooty() + (self.winfo_height() - h) // 2
        dlg.geometry(f"+{px}+{py}")

        self.wait_window(dlg)
        return result["value"]

    # ================================================================
    #  6版本CDS日志打印 启停切换
    # ================================================================
    def _click_cds_log(self):
        """6版本CDS日志打印 启停切换按钮

        未运行时点击 → 启动 codesyscontrol 后台日志打印
        运行中点击   → 停止 codesyscontrol 进程 + 重启 hr_cps 服务 + 重建 Socket

        使用 threading.Lock 绝对防止重复触发（acquire(blocking=False) 失败直接返回）
        状态变量（_cds_log_running）统一在主线程回调内修改，避免后台线程修改后与
        UI 状态不一致导致的二次点击问题。
        """
        if self.ssh_service is None or not self.ssh_service.is_connected:
            messagebox.showwarning("操作失败", "SSH未连接，请先连接服务器")
            return
        if not getattr(self.ssh_service, "_has_sudo", False):
            messagebox.showerror(
                "权限不足",
                "当前SSH会话未获取管理员(sudo)权限。\n"
                "请重新连接并确保使用具备 sudo 权限的账号。")
            return

        # 锁守卫：获取不到锁说明操作正在进行，直接返回（多线程安全）
        import threading
        _tid = threading.current_thread().name
        _locked = self._cds_op_lock.acquire(blocking=False)
        self._log(f"[CDS-DBG] _click_cds_log 被调用, thread={_tid}, acquire={_locked}, "
                   f"running={self._cds_log_running}, busy={self._cds_busy}")
        if not _locked:
            self._log("[CDS] 操作进行中，请等待完成...")
            return
        # 同步设置 busy 标志（供其他回调判断是否跳过按钮修改）
        self._cds_busy = True

        if not self._cds_log_running:
            # ===== 启动 CDS 日志打印 =====
            # 自定义日志文件名（默认带时间戳，避免覆盖）
            default_name = f"codesys_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
            filename = self._ask_log_filename(
                "CDS日志文件名", "请输入CDS日志文件名：", default_name)
            if not filename or not filename.strip():
                self._log("[CDS] 已取消日志打印（未输入文件名）")
                self._cds_busy = False
                try:
                    self._cds_op_lock.release()
                except Exception:
                    pass
                return
            self._cds_log_filename = filename.strip()
            self.cds_log_btn.config(text="启动中...", state=tk.DISABLED)
            self._log(f"[CDS] 正在启动 codesyscontrol 日志打印，日志文件: {self._cds_log_filename}")

            def _start_worker():
                try:
                    self.ssh_service.run_codesys_log(self._cds_log_filename)

                    def _ok():
                        # 状态变量必须在主线程回调里修改，与 UI 状态原子一致
                        self._cds_log_running = True
                        self.cds_log_btn.config(text="停止CDS日志打印", state=tk.NORMAL)
                        self._cds_busy = False
                        try:
                            self._cds_op_lock.release()
                        except Exception:
                            pass
                        self._log(f"[CDS] ✅ 操作完成：codesyscontrol 在后台运行，输出写入 {self._cds_log_filename}")

                    try:
                        self.after(0, _ok)
                    except Exception:
                        _ok()
                except Exception as e:
                    # 捕获异常信息到局部变量，避免 except 块退出后 e 被删除导致闭包 NameError
                    _err_type = type(e).__name__
                    _err_msg = str(e)
                    def _err():
                        # 失败也要同步更新状态，防止 UI/状态 不一致
                        self._cds_log_running = False
                        self.cds_log_btn.config(text="6版本CDS日志打印", state=tk.NORMAL)
                        self._cds_busy = False
                        try:
                            self._cds_op_lock.release()
                        except Exception:
                            pass
                        self._log(f"[CDS] ❌ 操作未完成：{_err_type}: {_err_msg}")
                        messagebox.showerror("失败", f"CDS日志打印启动失败:\n{_err_msg}")

                    try:
                        self.after(0, _err)
                    except Exception:
                        _err()
                # 注意：锁 & busy 释放已挪到主线程 _ok/_err 回调内，与 UI 更新原子执行，
                # 避免 finally 先释放锁导致回调前出现状态不一致窗口。

            threading.Thread(target=_start_worker, daemon=True, name="cds-log-start").start()

        else:
            # ===== 停止 CDS 日志打印 + 重启 hr_cps =====
            self.cds_log_btn.config(text="停止中...", state=tk.DISABLED)
            self._log("[CDS] 正在停止 codesyscontrol 并重启 hr_cps...")
            # hr_cps 重启会中断 Socket，先暂停状态机轮询
            self._stop_fsm_polling()

            def _stop_worker():
                try:
                    # 1. 停止 codesyscontrol 进程
                    self.ssh_service.stop_codesys_log()
                    # 2. 重启 hr_cps 服务
                    sudo_pwd = getattr(self.ssh_service, "_sudo_password", "hans")
                    success = self.ssh_service.restart_service(password=sudo_pwd)
                    if not success:
                        raise RuntimeError("重启 hr_cps 服务失败")

                    def _ok():
                        # 状态变量与 UI 状态在主线程原子更新
                        self._log(f"[CDS-DBG] _ok 回调执行, thread={threading.current_thread().name}, "
                                   f"running={self._cds_log_running}, busy={self._cds_busy}")
                        self._cds_log_running = False
                        self.cds_log_btn.config(text="6版本CDS日志打印", state=tk.NORMAL)
                        self._cds_busy = False
                        try:
                            self._cds_op_lock.release()
                        except Exception:
                            pass
                        self._log("[CDS] ✅ 已停止 codesyscontrol 并重启 hr_cps")
                        self._reconnect_socket_after_restart()

                    try:
                        self.after(0, _ok)
                    except Exception:
                        _ok()
                except Exception as e:
                    # 捕获异常信息到局部变量，避免 except 块退出后 e 被删除导致闭包 NameError
                    _err_type = type(e).__name__
                    _err_msg = str(e)
                    def _err():
                        self._log(f"[CDS-DBG] _err 回调执行, thread={threading.current_thread().name}, "
                                   f"running={self._cds_log_running}, busy={self._cds_busy}, "
                                   f"err={_err_type}: {_err_msg}")
                        # 异常时：保持"停止CDS日志打印"文案（toggle 态不变，用户可再点一次重试），
                        # 但必须释放锁 & busy，否则下次无法点击
                        self.cds_log_btn.config(text="停止CDS日志打印", state=tk.NORMAL)
                        self._cds_busy = False
                        try:
                            self._cds_op_lock.release()
                        except Exception:
                            pass
                        self._log(f"[CDS] ❌ 停止/重启未完成：{_err_type}: {_err_msg}")
                        messagebox.showerror("失败", f"停止CDS日志打印失败:\n{_err_msg}")
                        self._start_fsm_polling()

                    try:
                        self.after(0, _err)
                    except Exception:
                        _err()
                # 锁 & busy 释放已挪到主线程 _ok/_err 回调内原子执行

            threading.Thread(target=_stop_worker, daemon=True, name="cds-log-stop").start()

    # ================================================================
    #  导出 CDS 日志（下载远端 codesys_log.txt 到本地）
    # ================================================================
    CDS_LOG_DIR = "/usr/local/bin/Robot/CodeSys/CSbin/Platforms/Linux/Bin"

    def _click_export_cds_log(self):
        """导出 CDS 日志：列出远端日志文件 → 选择 → 下载"""
        self._export_log_flow(self.CDS_LOG_DIR, self.export_cds_log_btn,
                              "CDSExport", "CDS",
                              "请先执行『6版本CDS日志打印』生成日志。")

    # ----------------------------------------------------------------
    #  通用日志导出流程（CDS/HRC 共用）：列出 → 选择 → 下载
    # ----------------------------------------------------------------
    def _export_log_flow(self, log_dir: str, btn, tag: str, name: str, hint: str):
        """通用日志导出流程入口：后台列出日志文件，完成后弹选择框"""
        if self.ssh_service is None or not self.ssh_service.is_connected:
            messagebox.showwarning("操作失败", "SSH未连接，请先连接服务器")
            return
        btn.config(state=tk.DISABLED)
        self._log(f"[{tag}] 正在获取远端日志文件列表...")

        def _list_worker():
            try:
                files = self.ssh_service.list_log_files(log_dir)
                self.after(0, lambda: self._on_log_list_done(files, log_dir, btn, tag, name, hint))
            except Exception as e:
                def _err():
                    self._log(f"[{tag}] ❌ 获取日志列表失败: {type(e).__name__}: {str(e)}")
                    if self.ssh_service and self.ssh_service.is_connected:
                        btn.config(state=tk.NORMAL)
                    messagebox.showerror("失败", f"获取日志列表失败:\n{str(e)}")
                try:
                    self.after(0, _err)
                except Exception:
                    _err()

        threading.Thread(target=_list_worker, daemon=True, name=f"{tag.lower()}-list").start()

    def _on_log_list_done(self, files, log_dir, btn, tag, name, hint):
        """日志列表获取完成：弹选择框 → 选本地保存路径 → 下载"""
        if not files:
            self._log(f"[{tag}] ❌ 未找到日志文件: {log_dir}")
            if self.ssh_service and self.ssh_service.is_connected:
                btn.config(state=tk.NORMAL)
            messagebox.showwarning("无日志文件",
                                    f"远端目录未找到日志文件:\n{log_dir}\n\n{hint}")
            return

        filename = self._select_log_file_dialog(
            f"选择{name}日志文件", f"请选择要导出的{name}日志文件：", files)
        if not filename:
            self._log(f"[{tag}] 已取消导出（未选择文件）")
            if self.ssh_service and self.ssh_service.is_connected:
                btn.config(state=tk.NORMAL)
            return

        remote_path = f"{log_dir}/{filename}"
        local_path = filedialog.asksaveasfilename(
            title=f"保存 {name} 日志",
            defaultextension=".txt",
            initialfile=filename,
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")])
        if not local_path:
            self._log(f"[{tag}] 已取消导出（未选择保存路径）")
            if self.ssh_service and self.ssh_service.is_connected:
                btn.config(state=tk.NORMAL)
            return

        self._start_log_download(remote_path, local_path, btn, tag, name)

    def _start_log_download(self, remote_path, local_path, btn, tag, name):
        """后台下载已选定的远端日志文件"""
        self._log(f"[{tag}] 开始导出: {remote_path} → {local_path}")

        def _worker():
            try:
                if not self.ssh_service.file_exists(remote_path):
                    def _miss():
                        self._log(f"[{tag}] ❌ 远端文件不存在: {remote_path}")
                        if self.ssh_service and self.ssh_service.is_connected:
                            btn.config(state=tk.NORMAL)
                        messagebox.showwarning("文件不存在",
                                                f"远端未找到日志文件:\n{remote_path}")
                    try:
                        self.after(0, _miss)
                    except Exception:
                        _miss()
                    return

                self.ssh_service.download_file(remote_path, local_path)

                def _ok():
                    self._log(f"[{tag}] ✅ 已导出: {remote_path} → {local_path}")
                    if self.ssh_service and self.ssh_service.is_connected:
                        btn.config(state=tk.NORMAL)
                    messagebox.showinfo("导出成功", f"已导出到:\n{local_path}")
                try:
                    self.after(0, _ok)
                except Exception:
                    _ok()

            except Exception as e:
                def _err():
                    self._log(f"[{tag}] ❌ 导出失败: {type(e).__name__}: {str(e)}")
                    if self.ssh_service and self.ssh_service.is_connected:
                        btn.config(state=tk.NORMAL)
                    messagebox.showerror("导出失败", f"下载{name}日志失败:\n{str(e)}")
                try:
                    self.after(0, _err)
                except Exception:
                    _err()

        threading.Thread(target=_worker, daemon=True, name=f"{tag.lower()}-export").start()

    def _select_log_file_dialog(self, title: str, prompt: str,
                                file_items: list) -> Optional[str]:
        """日志文件选择弹窗（Treeview 多列：序号/文件名/大小/修改时间）

        file_items: [(name, size_bytes, mtime_str), ...]（已按修改时间倒序）
        返回所选文件名或 None
        """
        if not file_items:
            return None
        dlg = tk.Toplevel(self)
        dlg.title(title)
        dlg.transient(self)
        dlg.grab_set()
        dlg.minsize(640, 240)

        main = ttk.Frame(dlg, padding=16)
        main.pack(fill=tk.BOTH, expand=True)

        count_text = f"{prompt}（共 {len(file_items)} 个）"
        ttk.Label(main, text=count_text, font=("", 12, "bold")).pack(anchor=tk.W, pady=(0, 10))

        tree_frame = ttk.Frame(main)
        tree_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 12))

        sb = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL)
        sb.pack(side=tk.RIGHT, fill=tk.Y)

        cols = ("idx", "name", "size", "mtime")
        tree = ttk.Treeview(tree_frame, columns=cols, show="headings",
                            yscrollcommand=sb.set, selectmode="browse",
                            height=min(len(file_items), 18))
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.config(command=tree.yview)

        tree.heading("idx", text="#")
        tree.heading("name", text="文件名")
        tree.heading("size", text="大小")
        tree.heading("mtime", text="修改时间")
        tree.column("idx", width=44, anchor=tk.CENTER, stretch=False)
        tree.column("name", width=320, anchor=tk.W, stretch=True)
        tree.column("size", width=96, anchor=tk.E, stretch=False)
        tree.column("mtime", width=170, anchor=tk.CENTER, stretch=False)

        # 行高/字体/表头样式（失败则用默认）
        try:
            style = ttk.Style()
            style.configure("LogTree.Treeview", rowheight=28, font=("Consolas", 11))
            style.configure("LogTree.Treeview.Heading", font=("", 11, "bold"))
            tree.configure(style="LogTree.Treeview")
        except Exception:
            pass
        tree.tag_configure("even", background="#eef2f7")

        for i, (name, size, mtime) in enumerate(file_items, 1):
            tag = ("even",) if i % 2 == 0 else ()
            tree.insert("", tk.END, iid=str(i - 1),
                        values=(i, name, FileHelper.format_size(size), mtime),
                        tags=tag)

        if file_items:
            tree.focus("0")
            tree.selection_set("0")

        result = {"value": None}

        def _ok(event=None):
            sel = tree.selection()
            if sel:
                try:
                    idx = int(sel[0])
                except ValueError:
                    idx = -1
                if 0 <= idx < len(file_items):
                    result["value"] = file_items[idx][0]
            dlg.destroy()

        def _cancel(event=None):
            dlg.destroy()

        btn_frame = ttk.Frame(main)
        btn_frame.pack(fill=tk.X)
        ttk.Button(btn_frame, text="确定", command=_ok, width=12).pack(side=tk.RIGHT, padx=(8, 0))
        ttk.Button(btn_frame, text="取消", command=_cancel, width=12).pack(side=tk.RIGHT)

        dlg.bind("<Return>", _ok)
        dlg.bind("<Escape>", _cancel)
        tree.bind("<Double-Button-1>", _ok)

        dlg.update_idletasks()
        w = max(dlg.winfo_reqwidth(), 660)
        h = max(dlg.winfo_reqheight(), 280)
        px = self.winfo_rootx() + (self.winfo_width() - w) // 2
        py = self.winfo_rooty() + (self.winfo_height() - h) // 2
        dlg.geometry(f"{w}x{h}+{px}+{py}")

        self.wait_window(dlg)
        return result["value"]

    # ================================================================
    #  8版本HRC日志打印 启停切换
    # ================================================================
    def _click_hrc_log(self):
        """8版本HRC日志打印 启停切换按钮

        未运行时点击 → 启动 HRC 后台日志打印
        运行中点击   → 停止 HRC 进程 + 重启 hr_cps 服务 + 重建 Socket

        使用 threading.Lock 绝对防止重复触发（acquire(blocking=False) 失败直接返回）
        状态变量（_hrc_log_running）统一在主线程回调内修改，与 UI 状态原子一致。
        """
        if self.ssh_service is None or not self.ssh_service.is_connected:
            messagebox.showwarning("操作失败", "SSH未连接，请先连接服务器")
            return
        if not getattr(self.ssh_service, "_has_sudo", False):
            messagebox.showerror(
                "权限不足",
                "当前SSH会话未获取管理员(sudo)权限。\n"
                "请重新连接并确保使用具备 sudo 权限的账号。")
            return

        # 锁守卫：获取不到锁说明操作正在进行，直接返回（多线程安全）
        if not self._hrc_op_lock.acquire(blocking=False):
            self._log("[HRC] 操作进行中，请等待完成...")
            return
        # 同步设置 busy 标志（供其他回调判断是否跳过按钮修改）
        self._hrc_busy = True

        import threading

        if not self._hrc_log_running:
            # ===== 启动 HRC 日志打印 =====
            # 自定义日志文件名（默认带时间戳，避免覆盖）
            default_name = f"hrclog_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
            filename = self._ask_log_filename(
                "HRC日志文件名", "请输入HRC日志文件名：", default_name)
            if not filename or not filename.strip():
                self._log("[HRC] 已取消日志打印（未输入文件名）")
                self._hrc_busy = False
                try:
                    self._hrc_op_lock.release()
                except Exception:
                    pass
                return
            self._hrc_log_filename = filename.strip()
            self.hrc_log_btn.config(text="启动中...", state=tk.DISABLED)
            self._log(f"[HRC] 正在启动 HRC 日志打印，日志文件: {self._hrc_log_filename}")

            def _start_worker():
                try:
                    self.ssh_service.run_hrc_log(self._hrc_log_filename)

                    def _ok():
                        # 状态变量必须在主线程回调里修改，与 UI 状态原子一致
                        self._hrc_log_running = True
                        self.hrc_log_btn.config(text="停止HRC日志打印", state=tk.NORMAL)
                        self._hrc_busy = False
                        try:
                            self._hrc_op_lock.release()
                        except Exception:
                            pass
                        self._log(f"[HRC] ✅ 操作完成：HRC 在后台运行，输出写入 {self._hrc_log_filename}")

                    try:
                        self.after(0, _ok)
                    except Exception:
                        _ok()
                except Exception as e:
                    # 捕获异常信息到局部变量，避免 except 块退出后 e 被删除导致闭包 NameError
                    _err_type = type(e).__name__
                    _err_msg = str(e)
                    def _err():
                        # 失败也要同步更新状态，防止 UI/状态 不一致
                        self._hrc_log_running = False
                        self.hrc_log_btn.config(text="8版本HRC日志打印", state=tk.NORMAL)
                        self._hrc_busy = False
                        try:
                            self._hrc_op_lock.release()
                        except Exception:
                            pass
                        self._log(f"[HRC] ❌ 操作未完成：{_err_type}: {_err_msg}")
                        messagebox.showerror("失败", f"HRC日志打印启动失败:\n{_err_msg}")

                    try:
                        self.after(0, _err)
                    except Exception:
                        _err()
                # 注意：锁 & busy 释放已挪到主线程 _ok/_err 回调内，与 UI 更新原子执行

            threading.Thread(target=_start_worker, daemon=True, name="hrc-log-start").start()

        else:
            # ===== 停止 HRC 日志打印 + 重启 hr_cps =====
            self.hrc_log_btn.config(text="停止中...", state=tk.DISABLED)
            self._log("[HRC] 正在停止 HRC 并重启 hr_cps...")
            # hr_cps 重启会中断 Socket，先暂停状态机轮询
            self._stop_fsm_polling()

            def _stop_worker():
                try:
                    # 1. 停止 HRC 进程
                    self.ssh_service.stop_hrc_log()
                    # 2. 重启 hr_cps 服务
                    sudo_pwd = getattr(self.ssh_service, "_sudo_password", "hans")
                    success = self.ssh_service.restart_service(password=sudo_pwd)
                    if not success:
                        raise RuntimeError("重启 hr_cps 服务失败")

                    def _ok():
                        # 状态变量与 UI 状态在主线程原子更新
                        self._hrc_log_running = False
                        self.hrc_log_btn.config(text="8版本HRC日志打印", state=tk.NORMAL)
                        self._hrc_busy = False
                        try:
                            self._hrc_op_lock.release()
                        except Exception:
                            pass
                        self._log("[HRC] ✅ 已停止 HRC 并重启 hr_cps")
                        self._reconnect_socket_after_restart()

                    try:
                        self.after(0, _ok)
                    except Exception:
                        _ok()
                except Exception as e:
                    # 捕获异常信息到局部变量，避免 except 块退出后 e 被删除导致闭包 NameError
                    _err_type = type(e).__name__
                    _err_msg = str(e)
                    def _err():
                        # 异常时：保持"停止HRC日志打印"文案（toggle 态不变，用户可再点一次重试），
                        # 但必须释放锁 & busy，否则下次无法点击
                        self.hrc_log_btn.config(text="停止HRC日志打印", state=tk.NORMAL)
                        self._hrc_busy = False
                        try:
                            self._hrc_op_lock.release()
                        except Exception:
                            pass
                        self._log(f"[HRC] ❌ 停止/重启未完成：{_err_type}: {_err_msg}")
                        messagebox.showerror("失败", f"停止HRC日志打印失败:\n{_err_msg}")
                        self._start_fsm_polling()

                    try:
                        self.after(0, _err)
                    except Exception:
                        _err()
                # 锁 & busy 释放已挪到主线程 _ok/_err 回调内原子执行

            threading.Thread(target=_stop_worker, daemon=True, name="hrc-log-stop").start()

    # ================================================================
    #  导出 HRC 日志（下载远端 hrclog.txt 到本地）
    # ================================================================
    HRC_LOG_DIR = "/usr/local/bin/Robot/HRCPS"

    def _click_export_hrc_log(self):
        """导出 HRC 日志：列出远端日志文件 → 选择 → 下载"""
        self._export_log_flow(self.HRC_LOG_DIR, self.export_hrc_log_btn,
                              "HRCExport", "HRC",
                              "请先执行『8版本HRC日志打印』生成日志。")
