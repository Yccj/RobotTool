import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext, filedialog
import os
import json

# 修正导入路径
from config import BackupConfig
from services.ssh_service import SSHService
from services.socket_service import SocketService
from utils import Logger
from ui.connection_page import ConnectionPage
from ui.file_area import FileArea
from ui.origin_page import OriginPage
from ui.threshold_page import ThresholdPage
from ui.model_page import ModelPage
from ui.controller_log_page import ControllerLogPage
from ui.offline_controller_log_page import OfflineControllerLogPage
from ui.network_scan_page import NetworkScanPage
from ui.service_status_page import ServiceStatusPage


class BackupTool:
    """备份工具主类"""
    def __init__(self, root):
        self.root = root
        self.root.title("机械臂工具集")
        self.root.geometry("1200x750")
        
        # 设置窗口居中
        self.center_window()
        
        # 先创建状态栏变量（在创建日志管理器之前）
        self.status_var = tk.StringVar(value="初始化中...")
        
        # 创建配置对象
        self.config = BackupConfig()
        self.config.load_config()
        
        # 创建日志管理器（但先不设置回调）
        self.logger = Logger()
        # 手动设置日志回调
        self.logger.log_callback = self._on_log
        
        # 创建SSH服务（备份工具和原点设置共用）
        self.ssh_service = SSHService(logger=self.logger.log)

        # 创建Socket服务（原点设置使用，连接管理页面统一连接）
        self.socket_service = SocketService(logger=self.logger.log)
        
        # 当前机器模型
        self.current_model = "未连接服务器"
        
        # 先创建状态栏，确保主内容区不会将其挤出窗口
        self._create_status_bar()

        # 创建主框架
        self._create_main_layout()
        
        # 创建菜单栏
        self._create_menubar()
        
        # 设置窗口图标
        self._set_window_icon()
        
        # 记录启动日志
        self.logger.log("机械臂工具集已启动")
        self.logger.log("SSH服务已创建")
    
    def center_window(self):
        """设置窗口居中显示"""
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        
        window_width = 1200
        window_height = 750
        
        x = (screen_width - window_width) // 2
        # 在垂直居中的基础上略微上移，避免窗口整体偏下。
        y = max(0, (screen_height - window_height) // 2 - 40)
        
        self.root.geometry(f"{window_width}x{window_height}+{x}+{y}")
    
    def _create_main_layout(self):
        """创建主布局"""
        main_frame = ttk.Frame(self.root)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=0)
        
        # 创建标题和模型显示区域
        self._create_header_area(main_frame)
        
        # 创建选项卡控件
        self.tab_control = ttk.Notebook(main_frame)
        self.tab_control.pack(fill=tk.BOTH, expand=True, pady=0)
        
        # 创建连接管理选项卡（第一个）
        self._create_connection_tab()

        # 创建备份工具选项卡
        self._create_backup_tab()

        # 创建原点设置选项卡
        self._create_origin_tab()

        # 创建阈值修改选项卡
        self._create_threshold_tab()

        self.model_page = ModelPage(
            self.tab_control, self.ssh_service, self.logger,
            self.connection_page.click_restart_hrcps,
            self.socket_service, self.config)
        self.tab_control.add(self.model_page, text="模型切换")

        self.controller_log_page = ControllerLogPage(
            self.tab_control, self.connection_page.get_controller_ip)
        self.offline_controller_log_page = OfflineControllerLogPage(self.tab_control)
        self.tab_control.add(self.offline_controller_log_page, text="离线控制器日志")
        self.tab_control.add(self.controller_log_page, text="在线控制器日志")

        # 创建配置管理选项卡
        self.network_scan_page = NetworkScanPage(self.tab_control)
        self.tab_control.add(self.network_scan_page, text="网口扫描")
        self.service_status_page = ServiceStatusPage(self.tab_control, self.ssh_service)
        self.tab_control.add(self.service_status_page, text="服务查看")
        self._create_config_tab()
        
    def _create_header_area(self, parent):
        """创建标题和模型显示区域"""
        header_frame = ttk.Frame(parent)
        header_frame.pack(fill=tk.X, padx=10, pady=(0, 1))
        
        # 模型标签
        # 右侧状态显示区域
        fsm_frame = tk.Frame(header_frame, bg="red", relief=tk.RAISED, bd=2)
        fsm_frame.pack(side=tk.RIGHT, pady=1, padx=(0, 4))
        self.fsm_display = tk.Label(
            fsm_frame,
            text="状态: --",
            bg="white", fg="gray",
            font=("Arial", 11, "bold"),
            relief=tk.SOLID, borderwidth=1,
            padx=12, pady=3
        )
        self.fsm_display.pack(side=tk.LEFT)

        # 刷新按钮（位于机械臂状态下方）
        self.refresh_info_btn = ttk.Button(
            fsm_frame, text="刷新", width=6,
            command=lambda: None,  # command 在 _create_connection_tab 中绑定
            state=tk.DISABLED)
        self.refresh_info_btn.pack(side=tk.RIGHT, padx=(2, 0), fill=tk.Y)

        # 右侧模型显示区域
        model_frame = tk.Frame(header_frame, bg="red", relief=tk.RAISED, bd=2)
        model_frame.pack(side=tk.RIGHT, pady=1, padx=(0, 10))

        self.model_display = tk.Label(
            model_frame,
            text="未连接服务器",
            bg="white", fg="black",
            font=("Arial", 12, "bold"),
            relief=tk.SOLID, borderwidth=1,
            padx=15, pady=3
        )
        self.model_display.pack()

        # 模型标签
        model_label = ttk.Label(header_frame, text="机械臂模型:")
        model_label.pack(side=tk.RIGHT, pady=5, padx=(0, 5))

    def _create_connection_tab(self):
        """创建连接管理选项卡（统一连接页面）"""
        self.connection_frame = ttk.Frame(self.tab_control)
        self.tab_control.add(self.connection_frame, text="连接管理")

        self.connection_page = ConnectionPage(
            self.connection_frame,
            self.config,
            self.logger,
            self.ssh_service,
            self.socket_service,
            on_connect_callback=self._on_connect,
            on_disconnect_callback=self._on_disconnect,
            on_model_update=self._update_model_display,
            on_fsm_update=self._update_fsm_display,
            on_act_pos_update=self._on_act_pos_update,
        )
        self.connection_page.pack(fill=tk.BOTH, expand=True)

        # 绑定刷新按钮（已移动到右上角机械臂状态下方）
        self.refresh_info_btn.config(command=self.connection_page._refresh_robot_info)
        # 共享按钮引用，connection_page 可直接管理其状态
        self.connection_page.refresh_info_btn = self.refresh_info_btn

        # 设置备份工具回调
        self.connection_page.set_on_path_changed_callback(self._on_path_changed)
        self.connection_page.set_refresh_files_callback(self._refresh_files)

    def _create_backup_tab(self):
        """创建备份工具选项卡：目标路径、操作按钮和文件区域"""
        self.backup_frame = ttk.Frame(self.tab_control)
        self.tab_control.add(self.backup_frame, text="备份工具")

        outer = ttk.Frame(self.backup_frame, padding=12)
        outer.pack(fill=tk.BOTH, expand=True)

        # ---------- 目标路径 & 操作按钮 ----------
        path_frame = ttk.LabelFrame(outer, text="目标路径与操作", padding=10)
        path_frame.pack(fill=tk.X, pady=(0, 10))

        # 第一行：目标路径选择
        ttk.Label(path_frame, text="目标路径:").grid(row=0, column=0, sticky=tk.W, pady=4)
        path_combo_frame = ttk.Frame(path_frame)
        path_combo_frame.grid(row=0, column=1, columnspan=3, sticky=tk.EW, pady=4, padx=(0, 8))

        path_var = self.connection_page.get_path_var()
        preset_names = self.connection_page.get_preset_path_names()
        self.backup_path_combo = ttk.Combobox(
            path_combo_frame, textvariable=path_var,
            values=preset_names, state="normal", width=48)
        self.backup_path_combo.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # 绑定事件 -> 转发给 connection_page
        last_processed_text = [None]

        def _on_path_selected(_evt):
            text = self.backup_path_combo.get().strip()
            last_processed_text[0] = text
            self.logger.log(f"已选择预设路径: {text}")
            self.connection_page.validate_path_input(text)
            self.connection_page.change_path_if_connected(text)

        def _on_path_enter(_evt):
            text = path_var.get().strip()
            if text:
                last_processed_text[0] = text
                self.connection_page.process_path_input(text)
            return "break"

        def _on_path_focus_out(_evt):
            text = path_var.get().strip()
            if text and text != last_processed_text[0]:
                last_processed_text[0] = text
                self.connection_page.process_path_input(text)

        self.backup_path_combo.bind("<<ComboboxSelected>>", _on_path_selected)
        self.backup_path_combo.bind("<Return>", _on_path_enter)
        self.backup_path_combo.bind("<FocusOut>", _on_path_focus_out)

        ttk.Button(path_frame, text="刷新预设",
                   command=self._backup_refresh_paths).grid(
            row=0, column=4, sticky=tk.W, padx=(4, 0))

        # 路径验证标签（由 connection_page 通过回调更新）
        self.backup_path_validation_label = ttk.Label(path_frame, text="", foreground="red")
        self.backup_path_validation_label.grid(row=1, column=0, columnspan=4, sticky=tk.W, pady=2)

        # 注册验证回调到 connection_page
        def _update_path_validation(text: str, color: str):
            self.backup_path_validation_label.config(text=text, foreground=color)

        self.connection_page.set_path_validation_cb(_update_path_validation)

        # 第二行：操作按钮（重启HRCPS + 目录授权）
        action_btn_frame = ttk.Frame(path_frame)
        action_btn_frame.grid(row=2, column=0, columnspan=5, sticky=tk.W, pady=(6, 0))

        self.backup_restart_btn = ttk.Button(
            action_btn_frame, text="重启HRCPS", state=tk.DISABLED,
            command=self.connection_page.click_restart_hrcps)
        self.backup_restart_btn.pack(side=tk.LEFT, padx=4)

        self.backup_auth_btn = ttk.Button(
            action_btn_frame, text="目录授权(777)", state=tk.DISABLED,
            command=self.connection_page.click_authorize_directory)
        self.backup_auth_btn.pack(side=tk.LEFT, padx=4)

        self.backup_export_params_btn = ttk.Button(
            action_btn_frame, text="导出备份参数", state=tk.DISABLED,
            command=self._export_backup_params)
        self.backup_export_params_btn.pack(side=tk.LEFT, padx=4)

        self.backup_export_log_btn = ttk.Button(
            action_btn_frame, text="导出日志", state=tk.DISABLED,
            command=self._export_log_files)
        self.backup_export_log_btn.pack(side=tk.LEFT, padx=4)

        path_frame.columnconfigure(1, weight=1)

        # ---------- 文件操作区域 ----------
        self.file_area = FileArea(
            outer,
            self.config,
            self.logger.log,
            self.ssh_service,
            self._get_current_model,
            self._update_model_display
        )

    def _backup_refresh_paths(self):
        """备份工具Tab：刷新预设路径下拉列表"""
        new_names = self.connection_page.refresh_paths_external()
        self.backup_path_combo['values'] = new_names

    # ----------------------------------------------------------------
    #  导出备份参数 / 导出日志
    # ----------------------------------------------------------------
    def _export_backup_params(self):
        """导出备份参数：分别压缩导出 HRCPS文件/hard文件/程序文件 三个目录"""
        if not self.ssh_service or not self.ssh_service.is_connected:
            messagebox.showwarning("提示", "请先连接服务器")
            return

        save_dir = filedialog.askdirectory(title="选择备份参数保存目录")
        if not save_dir:
            self.logger.log("[ExportParams] 用户取消选择保存目录")
            return

        targets = [
            ("HRCPS文件", "/usr/local/etc/HRCPS/", True),
            ("hard文件", "/usr/local/bin/Robot/HRCPS/hard/", True),
            ("程序文件", "/home/ftp/RobotApp/", False),
        ]

        self.logger.log(f"[ExportParams] ===== 开始导出备份参数 =====")
        self.logger.log(f"[ExportParams] 保存目录: {save_dir}")
        self._set_backup_export_buttons_state(tk.DISABLED)

        success_list = []
        fail_list = []
        original_path = self.ssh_service.current_path

        try:
            for name, remote_dir, direct_files_only in targets:
                self.logger.log(f"[ExportParams] 正在处理: {name} ({remote_dir})")
                try:
                    zip_remote = self.ssh_service.compress_directory_to_zip(
                        remote_dir, direct_files_only=direct_files_only)
                    zip_name = os.path.basename(zip_remote)
                    local_zip = os.path.join(save_dir, zip_name)
                    self.logger.log(f"[ExportParams] 下载: {zip_name}")
                    self.ssh_service.download_file(zip_remote, local_zip)
                    # 清理远端临时压缩包
                    try:
                        self.ssh_service.delete_file(zip_remote)
                    except Exception:
                        pass
                    success_list.append(f"{name}: {zip_name}")
                    self.logger.log(f"[ExportParams] ✅ {name} 导出成功: {local_zip}")
                except Exception as e:
                    fail_list.append(f"{name}: {type(e).__name__}: {str(e)}")
                    self.logger.log(f"[ExportParams] ❌ {name} 导出失败: {str(e)}")
        finally:
            # 恢复原始路径
            if original_path:
                try:
                    self.ssh_service.change_directory(original_path)
                except Exception:
                    pass
            self._set_backup_export_buttons_state(tk.NORMAL)

        # 汇总提示
        msg_lines = [f"导出完成（成功 {len(success_list)}/{len(targets)}）"]
        if success_list:
            msg_lines.append("")
            msg_lines.append("✅ 成功:")
            for s in success_list:
                msg_lines.append(f"  {s}")
        if fail_list:
            msg_lines.append("")
            msg_lines.append("❌ 失败:")
            for f in fail_list:
                msg_lines.append(f"  {f}")
        msg_lines.append("")
        msg_lines.append(f"保存目录: {save_dir}")
        if fail_list:
            messagebox.showwarning("导出完成", "\n".join(msg_lines))
        else:
            messagebox.showinfo("导出成功", "\n".join(msg_lines))
        self.logger.log(f"[ExportParams] ===== 导出备份参数完成 =====")

    def _export_log_files(self):
        """导出日志：将整个 /home/ftp/log/ 目录压缩为 zip 后下载"""
        if not self.ssh_service or not self.ssh_service.is_connected:
            messagebox.showwarning("提示", "请先连接服务器")
            return

        log_dir = "/home/ftp/log/"
        self.logger.log(f"[ExportLog] ===== 开始导出日志 =====")
        self.logger.log(f"[ExportLog] 远程日志目录: {log_dir}")
        self._set_backup_export_buttons_state(tk.DISABLED)
        original_path = self.ssh_service.current_path

        try:
            save_path = filedialog.asksaveasfilename(
                title="保存日志压缩包",
                defaultextension=".zip",
                initialfile="log.zip",
                filetypes=[("ZIP 文件", "*.zip"), ("所有文件", "*.*")]
            )
            if not save_path:
                self.logger.log("[ExportLog] 用户取消保存")
                return

            # 远端压缩
            self.logger.log(f"[ExportLog] 正在压缩远程日志目录: {log_dir}")
            zip_remote = self.ssh_service.compress_directory_to_zip(log_dir)
            self.logger.log(f"[ExportLog] 远端压缩包: {zip_remote}")

            # 下载
            self.logger.log(f"[ExportLog] 正在下载: {os.path.basename(zip_remote)} -> {save_path}")
            self.ssh_service.download_file(zip_remote, save_path)

            # 清理远端临时压缩包
            try:
                self.ssh_service.delete_file(zip_remote)
                self.logger.log(f"[ExportLog] 已清理远端临时压缩包")
            except Exception:
                pass

            self.logger.log(f"[ExportLog] ✅ 日志导出成功: {save_path}")
            messagebox.showinfo("导出成功", f"日志已导出至:\n{save_path}")

        except Exception as e:
            self.logger.log(f"[ExportLog] ❌ 导出失败: {type(e).__name__}: {str(e)}")
            messagebox.showerror("导出失败", f"日志导出失败:\n{str(e)}")
        finally:
            if original_path:
                try:
                    self.ssh_service.change_directory(original_path)
                except Exception:
                    pass
            self._set_backup_export_buttons_state(tk.NORMAL)
        self.logger.log(f"[ExportLog] ===== 导出日志完成 =====")

    def _set_backup_export_buttons_state(self, state):
        """统一设置导出相关按钮状态（避免重复操作时按钮可用）"""
        for attr in ("backup_export_params_btn", "backup_export_log_btn"):
            btn = getattr(self, attr, None)
            if btn:
                btn.config(state=state)

    def _create_origin_tab(self):
        """创建原点设置选项卡（关节数据 + 原点操作，不含连接区域）"""
        self.origin_frame = ttk.Frame(self.tab_control)
        self.tab_control.add(self.origin_frame, text="原点设置")
        self.origin_page = OriginPage(
            self.origin_frame, self.config, self.logger,
            ssh_service=self.ssh_service,
            socket_service=self.socket_service,
        )
        # 注入重启HRCPS回调（指向 ConnectionPage.restart_hrcps）
        self.origin_page.set_on_restart_hrcps(self.connection_page.restart_hrcps)
        self.origin_page.pack(fill=tk.BOTH, expand=True)

        # 连接 ConnectionPage 与 OriginPage 的联动回调
        self.connection_page.on_origin_connected = self.origin_page.on_connected
        self.connection_page.on_origin_disconnected = self.origin_page.on_disconnected
        self.connection_page.on_origin_standards_reload = self.origin_page._load_origin_standards

    def _create_threshold_tab(self):
        """创建阈值修改选项卡"""
        self.threshold_frame = ttk.Frame(self.tab_control)
        self.tab_control.add(self.threshold_frame, text="阈值修改")
        self.threshold_page = ThresholdPage(
            self.threshold_frame, self.config, self.logger,
            ssh_service=self.ssh_service,
            get_model_callback=self._get_current_model,
            socket_service=self.socket_service,
        )
        # 注入重启 HRCPS 回调
        self.threshold_page.set_on_restart_hrcps(self.connection_page.restart_hrcps)
        self.threshold_page.pack(fill=tk.BOTH, expand=True)

        # 连接 ConnectionPage 与 ThresholdPage 的联动回调
        self.connection_page.on_threshold_connected = self.threshold_page.on_connected
        self.connection_page.on_threshold_disconnected = self.threshold_page.on_disconnected
        self.connection_page.on_threshold_reload = self.threshold_page.on_refresh

    def _create_config_tab(self):
        """创建配置管理选项卡"""
        self.config_frame = ttk.Frame(self.tab_control)
        self.tab_control.add(self.config_frame, text="配置管理")
        
        ttk.Label(self.config_frame, text="配置管理", 
                 font=("Arial", 16, "bold")).pack(pady=20)
        
        config_frame = ttk.LabelFrame(self.config_frame, text="配置文件", padding=10)
        config_frame.pack(fill=tk.X, padx=20, pady=10)
        
        config_path = os.path.abspath(self.config.CONFIG_FILE)
        ttk.Label(config_frame, text=f"配置文件路径: {config_path}").pack(anchor=tk.W)
        
        server_frame = ttk.LabelFrame(self.config_frame, text="服务器配置", padding=10)
        server_frame.pack(fill=tk.X, padx=20, pady=10)
        
        self.config_text = tk.scrolledtext.ScrolledText(server_frame, height=15, wrap=tk.WORD)
        self.config_text.pack(fill=tk.BOTH, expand=True)
        self._refresh_config_display()
        
        btn_frame = ttk.Frame(self.config_frame)
        btn_frame.pack(pady=20)
        
        ttk.Button(btn_frame, text="刷新配置", 
                  command=self._refresh_config_display).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="导出配置", 
                  command=self._export_config).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="导入配置", 
                  command=self._import_config).pack(side=tk.LEFT, padx=5)
    
    def _create_status_bar(self):
        """创建状态栏"""
        self.status_var.set("就绪")
        status_bar = ttk.Label(self.root, textvariable=self.status_var, 
                              relief=tk.SUNKEN, anchor=tk.W)
        status_bar.pack(side=tk.BOTTOM, fill=tk.X, padx=5, pady=(2, 0), ipady=3)
    
    def _create_menubar(self):
        """创建菜单栏"""
        menubar = tk.Menu(self.root)
        
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="配置管理", command=self._open_config_manager)
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self.root.quit)
        menubar.add_cascade(label="文件", menu=file_menu)
        
        tools_menu = tk.Menu(menubar, tearoff=0)
        tools_menu.add_command(label="设置编辑器路径", command=self._set_editor_path)
        tools_menu.add_command(label="模型筛选配置", command=self._open_filter_config)
        tools_menu.add_separator()
        menubar.add_cascade(label="工具", menu=tools_menu)
        
        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="使用说明", command=self._show_help)
        help_menu.add_command(label="关于", command=self._show_about)
        menubar.add_cascade(label="帮助", menu=help_menu)
        
        self.root.config(menu=menubar)
    
    def _set_window_icon(self):
        """设置窗口图标"""
        try:
            if os.path.exists("icon.ico"):
                self.root.iconbitmap("icon.ico")
        except:
            pass
    
    def _on_log(self, message):
        """日志回调"""
        self.status_var.set(message)
        if hasattr(self, 'origin_page') and self.origin_page:
            self.origin_page.append_log(message)
        if hasattr(self, 'connection_page') and self.connection_page:
            self.connection_page.append_log(message)
        if hasattr(self, 'threshold_page') and self.threshold_page:
            self.threshold_page.append_log(message)
    
    def _get_current_model(self):
        """获取当前模型"""
        return self.current_model
    
    def _update_model_display(self, model):
        """更新模型显示"""
        self.current_model = model
        if model == "未连接服务器":
            self.model_display.config(text=model)
        else:
            self.model_display.config(text=model, fg="blue", font=("Arial", 12, "bold"))

    def _update_fsm_display(self, state):
        """更新右上角状态机显示"""
        from ui.origin_page import format_fsm_state, FSM_REQUIRED_STATE
        if hasattr(self, 'model_page') and self.model_page:
            self.model_page.update_fsm_state(state)
        if not state:
            self.fsm_display.config(text="状态: --", fg="gray")
            return
        display = format_fsm_state(state)
        if state == FSM_REQUIRED_STATE:
            self.fsm_display.config(text=f"状态: {display}", fg="green")
        else:
            self.fsm_display.config(text=f"状态: {display}", fg="red")

    def _on_act_pos_update(self, vals):
        """将现有的实时关节位置转发到原点和模型切换页面。"""
        if hasattr(self, 'origin_page') and self.origin_page:
            self.origin_page.update_act_pos(vals)
        if hasattr(self, 'model_page') and self.model_page:
            self.model_page.update_act_pos(vals)

    def _on_connect(self, connection_info):
        """连接成功回调"""
        self.logger.log(f"已连接到服务器: {connection_info['name']} ({connection_info['address']})")
        self.logger.log(f"当前路径: {connection_info['display_path']} -> {connection_info['actual_path']}")
        self.file_area.on_connected()
        self.model_page.on_connected()
        self.controller_log_page.on_connected(connection_info['address'])
        # 启用备份工具的操作按钮
        for attr in ("backup_restart_btn", "backup_auth_btn",
                     "backup_export_params_btn", "backup_export_log_btn"):
            btn = getattr(self, attr, None)
            if btn:
                btn.config(state=tk.NORMAL)
        # 同步路径验证显示（若已有path选择则刷新一下验证状态）
        if hasattr(self, 'connection_page') and self.connection_page:
            path_text = self.connection_page.get_path_var().get().strip()
            if path_text:
                self.connection_page.validate_path_input(path_text)

    def _on_disconnect(self):
        """断开连接回调"""
        self._update_model_display("未连接服务器")
        self._update_fsm_display(None)
        self.file_area.on_disconnected()
        self.model_page.on_disconnected()
        self.controller_log_page.on_disconnected()
        # 禁用备份工具的操作按钮
        for attr in ("backup_restart_btn", "backup_auth_btn",
                     "backup_export_params_btn", "backup_export_log_btn"):
            btn = getattr(self, attr, None)
            if btn:
                btn.config(state=tk.DISABLED)
        if hasattr(self, 'backup_path_validation_label'):
            self.backup_path_validation_label.config(text="", foreground="red")
    
    def _on_path_changed(self):
        """路径改变回调"""
        self.logger.log("路径已改变，刷新文件列表...")
        if hasattr(self, 'file_area') and self.file_area:
            self.file_area.refresh_files()
    
    def _refresh_files(self):
        """刷新文件列表（供授权等操作后调用）"""
        if hasattr(self, 'file_area') and self.file_area:
            self.file_area.refresh_files()
    
    def _refresh_config_display(self):
        """刷新配置显示"""
        self.config.load_config()
        config_json = json.dumps(self.config.config, indent=4, ensure_ascii=False)
        self.config_text.delete(1.0, tk.END)
        self.config_text.insert(1.0, config_json)
    
    def _export_config(self):
        """导出配置"""
        try:
            from tkinter import filedialog
            file_path = filedialog.asksaveasfilename(
                title="导出配置",
                defaultextension=".json",
                filetypes=[("JSON文件", "*.json"), ("所有文件", "*.*")]
            )
            if file_path:
                with open(file_path, 'w', encoding='utf-8') as f:
                    json.dump(self.config.config, f, indent=4, ensure_ascii=False)
                messagebox.showinfo("导出成功", f"配置已导出到: {file_path}")
        except Exception as e:
            messagebox.showerror("导出失败", f"导出配置失败: {str(e)}")
    
    def _import_config(self):
        """导入配置"""
        try:
            from tkinter import filedialog
            if messagebox.askyesno("确认导入", "导入配置会覆盖当前配置，确定要继续吗？"):
                file_path = filedialog.askopenfilename(
                    title="导入配置",
                    filetypes=[("JSON文件", "*.json"), ("所有文件", "*.*")]
                )
                if file_path:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        imported_config = json.load(f)
                    self.config.config.update(imported_config)
                    self.config.save_config()
                    self._refresh_config_display()
                    messagebox.showinfo("导入成功", "配置已成功导入")
        except Exception as e:
            messagebox.showerror("导入失败", f"导入配置失败: {str(e)}")
    
    def _open_config_manager(self):
        """打开配置管理器"""
        messagebox.showinfo("配置管理", "配置管理功能正在完善中")
    
    def _set_editor_path(self):
        """设置编辑器路径"""
        from tkinter import filedialog
        editor_path = filedialog.askopenfilename(
            title="选择文本编辑器",
            filetypes=[("可执行文件", "*.exe"), ("所有文件", "*.*")]
        )
        if editor_path:
            self.config.set_editor_path(editor_path)
            messagebox.showinfo("设置成功", f"编辑器路径已设置为: {editor_path}")
    
    def _open_filter_config(self):
        """打开筛选配置对话框"""
        from widgets.filter_config import FilterConfigDialog
        FilterConfigDialog(self.root, self.config)
    
    def _show_help(self):
        """显示使用说明"""
        help_text = """机械臂工具集 - 使用说明

连接管理（首个Tab）：
1. 选择服务器：从下拉列表选择预设服务器或直接输入IP
2. 点击"连接服务器"：同时建立SSH和Socket(10003)连接
3. 连接成功后自动读取机器人模型、编码器类型并启动状态机轮询
4. 断开连接：同时断开SSH和Socket

备份工具：
1. 目标路径：选择预设路径或输入自定义路径（/开头），可"刷新预设"
2. 连接服务器后：自动切换到所选路径并加载文件列表
3. 重启HRCPS：重启服务并自动重建Socket连接
4. 目录授权(777)：对当前路径执行chmod 777
5. 启用"模型筛选"可根据当前机械臂模型自动筛选hard文件
6. 双击目录进入，双击文件编辑；支持导出选中/整个文件夹、上传文件

原点设置：
1. 在连接管理页面连接服务器后，此页面自动加载原点标准值
2. 勾选需要设置的关节
3. 点击"获取原点信息"读取当前编码器值
4. 点击"设置原点"发送指令（需机器人处于去使能状态）
5. 设置成功后可选择立即重启HRCPS使配置生效"""
        
        help_window = tk.Toplevel(self.root)
        help_window.title("使用说明")
        help_window.geometry("600x550")
        help_window.transient(self.root)
        
        text = tk.scrolledtext.ScrolledText(help_window, wrap=tk.WORD, padx=10, pady=10)
        text.pack(fill=tk.BOTH, expand=True)
        text.insert(1.0, help_text)
        text.config(state=tk.DISABLED)
    
    def _show_about(self):
        """显示关于信息"""
        about_text = """机械臂工具集
版本 1.0

功能特点：
1. 统一连接管理（SSH + Socket）
2. 文件备份和管理
3. 原点设置与校准
4. 智能模型筛选hard文件
5. 配置管理

2026-03-06"""
        messagebox.showinfo("关于", about_text)
