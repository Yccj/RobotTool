import tkinter as tk
from tkinter import ttk, messagebox
from models import ServerConnection
from ui.file_area import FileArea 
from config import BackupConfig


class ConnectionArea:
    """连接配置区域"""
    def __init__(self, parent, config, logger, on_connect_callback, on_disconnect_callback):
        self.parent = parent
        self.config = config
        self.logger = logger
        self.on_connect_callback = on_connect_callback
        self.on_disconnect_callback = on_disconnect_callback
        
        self.ssh_service = None  # 将在外部设置
        self.on_path_changed_callback = None  # 将在外部设置（可选）
        self.refresh_files_callback = None  # 将在外部设置（可选）
        self.on_server_selected_callback = None  # 服务器选择变化回调（可选）
        self._create_widgets()
    
    def set_ssh_service(self, ssh_service):
        """设置SSH服务"""
        self.ssh_service = ssh_service
        self.logger("SSH服务已设置")
    
    def set_on_path_changed_callback(self, callback):
        """设置路径改变回调函数"""
        self.on_path_changed_callback = callback

    def set_refresh_files_callback(self, callback):
        """设置刷新文件列表回调函数（用于授权等操作后刷新文件列表）"""
        self.refresh_files_callback = callback

    def set_on_server_selected_callback(self, callback):
        """设置服务器选择变化回调函数（用于同步到其他页面）"""
        self.on_server_selected_callback = callback

    def _notify_server_selected(self):
        """通知外部当前服务器选择已变化"""
        if self.on_server_selected_callback:
            self.on_server_selected_callback(self.server_var.get().strip())
    
    def _create_widgets(self):
        """创建界面组件"""
        connection_frame = ttk.LabelFrame(self.parent, text="连接配置", padding=10)
        connection_frame.pack(fill=tk.X, padx=10, pady=(0, 10))
        
        # 服务器选择
        ttk.Label(connection_frame, text="服务器:").grid(row=0, column=0, sticky=tk.W, pady=5)
        
        # 服务器选择框架
        server_frame = ttk.Frame(connection_frame)
        server_frame.grid(row=0, column=1, columnspan=3, sticky=tk.W, pady=5, padx=(0, 10))
        
        # 服务器选择下拉框 - 可编辑
        server_names = [server["name"] for server in self.config.get_servers()]
        self.server_var = tk.StringVar(value=server_names[0] if server_names else "")
        
        self.server_combo = ttk.Combobox(server_frame, textvariable=self.server_var, 
                                       values=server_names, state="normal", width=20)
        self.server_combo.pack(side=tk.LEFT)
        
        # 绑定事件
        self.server_combo.bind("<<ComboboxSelected>>", self._on_server_selected)
        self.server_combo.bind("<Return>", self._on_server_enter)
        self.server_combo.bind("<FocusOut>", self._on_server_focus_out)
        # 修复：首次点击下拉箭头不展开的问题（tkinter Combobox 焦点问题）
        self.server_combo.bind("<Button-1>", self._on_server_combo_click, add='+')
        
        # IP验证标签
        self.ip_validation_label = ttk.Label(server_frame, text="", foreground="red")
        self.ip_validation_label.pack(side=tk.LEFT, padx=5)
        
        # 刷新服务器按钮
        refresh_server_btn = ttk.Button(connection_frame, text="清除", command=self._refresh_servers)
        refresh_server_btn.grid(row=0, column=3, sticky=tk.W, padx=(5, 0))
        
        # 目标路径选择 - 修改为可编辑
        ttk.Label(connection_frame, text="目标路径:").grid(row=1, column=0, sticky=tk.W, pady=5)
        
        # 获取预设路径名称列表
        path_names = [path["name"] for path in self.config.get_preset_paths()]
        
        # 创建路径变量
        self.path_var = tk.StringVar(value=path_names[0] if path_names else "")
        
        # 创建可编辑的下拉框
        self.path_combo = ttk.Combobox(connection_frame, textvariable=self.path_var, 
                                     values=path_names, state="normal", width=40)
        self.path_combo.grid(row=1, column=1, columnspan=2, sticky=tk.W, pady=5, padx=(0, 10))
        
        # 绑定路径相关事件
        self.path_combo.bind("<<ComboboxSelected>>", self._on_path_selected)
        self.path_combo.bind("<Return>", self._on_path_enter)
        self.path_combo.bind("<FocusOut>", self._on_path_focus_out)
        
        # 路径验证标签
        self.path_validation_label = ttk.Label(connection_frame, text="", foreground="red")
        self.path_validation_label.grid(row=2, column=0, columnspan=2, sticky=tk.W, pady=5)
        
        # 刷新路径按钮
        refresh_path_btn = ttk.Button(connection_frame, text="刷新预设", command=self._refresh_paths)
        refresh_path_btn.grid(row=1, column=3, sticky=tk.W, pady=5, padx=(5, 0))
        
        # 密码状态
        # self.password_status_var = tk.StringVar(value="使用配置文件密码")
        # password_label = ttk.Label(connection_frame, textvariable=self.password_status_var, foreground="green")
        # password_label.grid(row=2, column=0, columnspan=2, sticky=tk.W, pady=5)
        
        # 连接按钮组
        btn_frame = ttk.Frame(connection_frame)
        btn_frame.grid(row=3, column=0, columnspan=6, sticky=tk.E, pady=10)
        
        self.connect_btn = ttk.Button(btn_frame, text="连接服务器", command=self._connect)
        self.connect_btn.pack(side=tk.LEFT, padx=5)
        
        self.disconnect_btn = ttk.Button(btn_frame, text="断开连接", 
                                       command=self._disconnect, state=tk.DISABLED)
        self.disconnect_btn.pack(side=tk.LEFT, padx=5)
        
        # 重启HRCPS按钮
        self.restart_hrcps_btn = ttk.Button(btn_frame, text="重启HRCPS", 
                                        command=self._restart_hrcps, state=tk.DISABLED)
        self.restart_hrcps_btn.pack(side=tk.LEFT, padx=5)

        # 新增：授权按钮
        self.auth_btn = ttk.Button(btn_frame, text="目录授权(777)",
                                   command=self._authorize_directory, state=tk.DISABLED)
        self.auth_btn.pack(side=tk.LEFT, padx=5)

        # 更新服务器下拉框值
        self._update_server_combo_values()
    
    def _update_server_combo_values(self):
        """更新服务器下拉框的值列表"""
        server_names = [server["name"] for server in self.config.get_servers()]
        recent_ips = self.config.get_recent_ips()
        all_values = server_names + recent_ips
        self.server_combo['values'] = all_values
    
    def _on_server_combo_click(self, event):
        """点击下拉框时确保控件获得焦点，避免首次点击不展开列表"""
        self.server_combo.focus_set()

    def _on_server_selected(self, event):
        """服务器下拉框选择事件"""
        server_name = self.server_combo.get().strip()
        self.logger(f"已选择服务器: {server_name}")
        self._update_ip_validation_label()
        self._notify_server_selected()
    
    def _on_server_enter(self, event):
        """服务器输入框回车事件"""
        server_input = self.server_var.get().strip()
        if server_input:
            self._process_server_input(server_input)
        return "break"
    
    def _on_server_focus_out(self, event):
        """服务器输入框失去焦点事件"""
        server_input = self.server_var.get().strip()
        if server_input:
            self._process_server_input(server_input)
    
    def _process_server_input(self, input_text):
        """处理服务器输入"""
        if not input_text:
            return

        if self.config.is_ip_address(input_text):
            self.ip_validation_label.config(text="✓", foreground="green")
            self.logger(f"已输入IP地址: {input_text}")
            self.config.add_recent_ip(input_text)
            self._update_server_combo_values()
        else:
            server_names = [server["name"] for server in self.config.get_servers()]
            if input_text in server_names:
                self.ip_validation_label.config(text="✓", foreground="green")
                self.logger(f"已选择服务器: {input_text}")
            else:
                self.ip_validation_label.config(text="?", foreground="orange")
                self.logger(f"输入的内容既不是IP地址也不是预设服务器: {input_text}")
        self._notify_server_selected()
    
    def _update_ip_validation_label(self):
        """更新IP验证标签"""
        input_text = self.server_var.get().strip()
        if not input_text:
            self.ip_validation_label.config(text="", foreground="red")
        elif self.config.is_ip_address(input_text):
            self.ip_validation_label.config(text="✓", foreground="green")
        else:
            server_names = [server["name"] for server in self.config.get_servers()]
            if input_text in server_names:
                self.ip_validation_label.config(text="✓", foreground="green")
            else:
                self.ip_validation_label.config(text="?", foreground="orange")
    
    def _refresh_servers(self):
        """刷新服务器列表"""
        self.config.load_config()
        self._update_server_combo_values()
        self.server_var.set("")
        self.ip_validation_label.config(text="", foreground="red")
        self.logger("已刷新服务器列表")
    
    def _refresh_paths(self):
        """刷新路径列表"""
        path_names = [path["name"] for path in self.config.get_preset_paths()]
        self.path_combo['values'] = path_names
        if path_names:
            self.path_var.set(path_names[0])
        self.logger("已刷新预设路径列表")
    
    def _on_path_selected(self, event):
        """路径下拉框选择事件"""
        path_name = self.path_var.get()
        self.logger(f"已选择预设路径: {path_name}")
        self._validate_path_input(path_name)
        
        # 如果已连接，自动切换路径并刷新文件列表
        if self.ssh_service and self.ssh_service.is_connected:
            self._change_path_and_refresh()
    
    def _on_path_enter(self, event):
        """路径输入框回车事件"""
        path_input = self.path_var.get().strip()
        if path_input:
            self._process_path_input(path_input)
        return "break"
    
    def _on_path_focus_out(self, event):
        """路径输入框失去焦点事件"""
        path_input = self.path_var.get().strip()
        if path_input:
            self._process_path_input(path_input)
    
    def _process_path_input(self, input_text):
        """处理路径输入"""
        if not input_text:
            return
        
        # 检查是否是预设路径名称
        path_names = [path["name"] for path in self.config.get_preset_paths()]
        
        if input_text in path_names:
            # 是预设路径名称，获取对应的实际路径
            path_config = next((p for p in self.config.get_preset_paths() if p["name"] == input_text), None)
            if path_config:
                self.path_validation_label.config(text=f"✓ {path_config['path']}", foreground="green")
                self.logger(f"选择预设路径: {input_text} -> {path_config['path']}")
                
                # 如果已连接，自动切换路径并刷新文件列表
                if self.ssh_service and self.ssh_service.is_connected:
                    self._change_path_and_refresh()
        else:
            # 可能是直接输入的路径
            if input_text.startswith('/'):
                # 看起来像是一个有效的绝对路径
                self.path_validation_label.config(text="✓ 自定义路径", foreground="green")
                self.logger(f"输入自定义路径: {input_text}")
                
                # 如果已连接，自动切换路径并刷新文件列表
                if self.ssh_service and self.ssh_service.is_connected:
                    self._change_path_and_refresh()
            else:
                # 可能不是有效路径
                self.path_validation_label.config(text="? 可能不是有效路径", foreground="orange")
                self.logger(f"输入的可能不是有效路径: {input_text}")
    
    def _validate_path_input(self, input_text):
        """验证路径输入"""
        path_names = [path["name"] for path in self.config.get_preset_paths()]
        
        if input_text in path_names:
            path_config = next((p for p in self.config.get_preset_paths() if p["name"] == input_text), None)
            if path_config:
                self.path_validation_label.config(text=f"✓ {path_config['path']}", foreground="green")
        elif input_text.startswith('/'):
            self.path_validation_label.config(text="✓ 自定义路径", foreground="green")
        else:
            self.path_validation_label.config(text="? 可能不是有效路径", foreground="orange")
    
    def _get_actual_path(self):
        """获取实际路径（如果是预设名称则转换为实际路径，否则原样返回）"""
        path_input = self.path_var.get().strip()
        if not path_input:
            return None
        
        # 检查是否是预设路径名称
        path_names = [path["name"] for path in self.config.get_preset_paths()]
        
        if path_input in path_names:
            path_config = next((p for p in self.config.get_preset_paths() if p["name"] == path_input), None)
            if path_config:
                return path_config["path"]
        
        # 如果不是预设名称，直接返回输入值（可能是自定义路径）
        return path_input
    
    def _change_path_and_refresh(self):
        """切换路径并刷新文件列表"""
        try:
            actual_path = self._get_actual_path()
            if not actual_path:
                self.logger("路径为空，无法切换")
                return
            
            self.logger(f"正在切换到路径: {actual_path}")
            self.ssh_service.change_directory(actual_path)
            
            # 调用路径改变回调（用于刷新文件列表）
            if hasattr(self, 'on_path_changed_callback') and self.on_path_changed_callback:
                self.on_path_changed_callback()
            
            self.logger(f"已切换到路径: {actual_path}")
            
        except Exception as e:
            self.logger(f"切换路径失败: {str(e)}")
            messagebox.showerror("路径切换失败", f"无法切换到新路径: {str(e)}")
    
    def _connect(self):
        """连接服务器"""
        try:
            # 检查SSH服务是否已设置
            if self.ssh_service is None:
                messagebox.showerror("连接失败", "SSH服务未初始化")
                self.logger("连接失败: SSH服务未初始化")
                return
            
            server_input = self.server_var.get().strip()
            if not server_input:
                messagebox.showerror("连接失败", "请输入服务器名称或IP地址")
                return
            
            server_config = self.config.get_server_config_by_input(server_input)
            if not server_config:
                messagebox.showerror("连接失败", f"未找到服务器配置: {server_input}")
                return
            
            # 获取实际路径
            actual_path = self._get_actual_path()
            if not actual_path:
                messagebox.showerror("连接失败", "请输入目标路径")
                return
            
            # 获取路径显示名称（用于日志）
            path_display = self.path_var.get().strip()
            
            if self.config.is_ip_address(server_input):
                self.config.add_recent_ip(server_input)
                self._update_server_combo_values()
            
            # 创建服务器连接对象
            server = ServerConnection.from_config(server_config)
            
            # 连接服务器
            self.logger(f"正在连接到 {server.address}...")
            self.ssh_service.connect(server)
            
            # 切换到指定路径
            self.logger(f"正在切换到路径: {actual_path}")
            self.ssh_service.change_directory(actual_path)
            
            # 更新UI状态
            self.connect_btn.config(state=tk.DISABLED)
            self.disconnect_btn.config(state=tk.NORMAL)
            self.restart_hrcps_btn.config(state=tk.NORMAL)
            self.auth_btn.config(state=tk.NORMAL)
            
            # 回调（传递显示名称和实际路径）
            self.on_connect_callback({
                "name": server_config["name"],
                "address": server_config["address"],
                "display_path": path_display,
                "actual_path": actual_path
            })
            
        except Exception as e:
            error_msg = f"无法连接到服务器: {str(e)}"
            messagebox.showerror("连接失败", error_msg)
            self.logger(f"连接失败: {str(e)}")
    
    def _disconnect(self):
        """断开连接"""
        try:
            if self.ssh_service:
                self.ssh_service.disconnect()
            
            self.connect_btn.config(state=tk.NORMAL)
            self.disconnect_btn.config(state=tk.DISABLED)
            self.restart_hrcps_btn.config(state=tk.DISABLED)
            self.auth_btn.config(state=tk.DISABLED)
            
            self.on_disconnect_callback()
            self.logger("已断开服务器连接")
            
        except Exception as e:
            self.logger(f"断开连接出错: {str(e)}")
    
    def _restart_hrcps(self):
        """重启HRCPS服务"""
        try:
            if self.ssh_service is None:
                messagebox.showwarning("重启失败", "未连接到服务器")
                return
            
            confirm = messagebox.askyesno("确认重启", "确定要重启HRCPS服务吗？")
            if not confirm:
                return
            
            self.logger("正在重启HRCPS服务...")
            success = self.ssh_service.restart_service()
            
            if success:
                messagebox.showinfo("重启成功", "HRCPS服务已成功重启")
                self.logger("HRCPS服务重启成功")
            else:
                messagebox.showerror("重启失败", "重启HRCPS服务失败")
                self.logger("HRCPS服务重启失败")
                
        except Exception as e:
            error_msg = f"执行重启命令时出错: {str(e)}"
            messagebox.showerror("重启失败", error_msg)
            self.logger(error_msg)

    def _authorize_directory(self):
        """授权当前目录 (sudo chmod 777)"""
        try:
            if self.ssh_service is None or not self.ssh_service.is_connected:
                messagebox.showwarning("授权失败", "请先连接服务器")
                return
            
            current_path = self.ssh_service.current_path
            if not current_path:
                messagebox.showwarning("授权失败", "无法获取当前目录")
                return
            
            # 确认授权
            confirm = messagebox.askyesno(
                "确认授权", 
                f"确定要对目录 '{current_path}' 执行 chmod 777 吗？"
            )
            if not confirm:
                return
            
            self.logger(f"正在对目录 '{current_path}' 执行授权...")
            
            # 执行 chmod 777 命令
            success = self.ssh_service.set_directory_permission(current_path, "777")
            
            if success:
                self.logger(f"✅ 目录授权成功: {current_path}")
                # 刷新文件列表（通过回调，避免直接依赖 FileArea）
                if hasattr(self, 'refresh_files_callback') and self.refresh_files_callback:
                    self.refresh_files_callback()
                messagebox.showinfo("授权成功", f"目录 '{current_path}' 已成功授权 (chmod 777)")
            else:
                self.logger(f"❌ 目录授权失败: {current_path}")
                messagebox.showerror("授权失败", f"无法对目录 '{current_path}' 执行授权，请检查权限")
                
        except Exception as e:
            error_msg = f"授权过程出错: {str(e)}"
            messagebox.showerror("授权失败", error_msg)
            self.logger(error_msg)