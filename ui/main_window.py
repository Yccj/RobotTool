import tkinter as tk
from tkinter import ttk, messagebox
import os
import json

# 修正导入路径
from config import BackupConfig
from services.ssh_service import SSHService
from utils import Logger
from ui.connection_area import ConnectionArea
from ui.file_area import FileArea
from ui.log_area import LogArea


class BackupTool:
    """备份工具主类"""
    def __init__(self, root):
        self.root = root
        self.root.title("机械臂工具集")
        self.root.geometry("1000x750")
        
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
        
        # 创建SSH服务
        self.ssh_service = SSHService(logger=self.logger.log)
        
        # 当前机器模型
        self.current_model = "未连接服务器"
        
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
        # 获取屏幕宽度和高度
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        
        # 窗口宽度和高度
        window_width = 1000
        window_height = 750
        
        # 计算窗口位置（居中）
        x = (screen_width - window_width) // 2
        y = (screen_height - window_height) // 10
        
        # 设置窗口位置
        self.root.geometry(f"{window_width}x{window_height}+{x}+{y}")
    
    def _create_main_layout(self):
        """创建主布局"""
        main_frame = ttk.Frame(self.root)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # 创建标题和模型显示区域
        self._create_header_area(main_frame)
        
        # 创建选项卡控件
        self.tab_control = ttk.Notebook(main_frame)
        self.tab_control.pack(fill=tk.BOTH, expand=True)
        
        # 创建备份工具选项卡
        self._create_backup_tab()
        
        # 创建配置管理选项卡
        self._create_config_tab()
        
        # 创建状态栏
        self._create_status_bar()
    
    def _create_header_area(self, parent):
        """创建标题和模型显示区域"""
        header_frame = ttk.Frame(parent)
        header_frame.pack(fill=tk.X, padx=10, pady=10)
        
        # 左侧标题
        title_label = ttk.Label(
            header_frame, 
            text="机械臂备份工具", 
            font=("Arial", 20, "bold"),
            anchor=tk.CENTER
        )
        title_label.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, pady=5)
        
        # 模型标签
        model_label = ttk.Label(header_frame, text="机器模型:")
        model_label.pack(side=tk.LEFT, pady=5, padx=(0, 5))
        
        # 右侧模型显示区域
        model_frame = tk.Frame(header_frame, bg="red", relief=tk.RAISED, bd=2)
        model_frame.pack(side=tk.RIGHT, pady=1, padx=(0, 10))
        
        # 模型显示标签
        self.model_display = tk.Label(
            model_frame, 
            text="未连接服务器", 
            bg="white", fg="black", 
            font=("Arial", 12, "bold"),
            relief=tk.SOLID, borderwidth=1,
            padx=15, pady=8
        )
        self.model_display.pack()
    
    def _create_backup_tab(self):
        """创建备份工具选项卡"""
        self.backup_frame = ttk.Frame(self.tab_control)
        self.tab_control.add(self.backup_frame, text="备份工具")
        
        # 创建连接区域
        self.connection_area = ConnectionArea(
            self.backup_frame, 
            self.config, 
            self.logger.log,
            self._on_connect,
            self._on_disconnect
        )
        
        # 立即设置SSH服务
        self.connection_area.set_ssh_service(self.ssh_service)
        
        # 设置路径改变回调
        self.connection_area.set_on_path_changed_callback(self._on_path_changed)
        
        # 创建文件操作区域
        self.file_area = FileArea(
            self.backup_frame,
            self.config,
            self.logger.log,
            self.ssh_service,
            self._get_current_model,
            self._update_model_display
        )
        
        # 创建日志区域
        self.log_area = LogArea(self.backup_frame, self.logger)
    
    def _create_config_tab(self):
        """创建配置管理选项卡"""
        self.config_frame = ttk.Frame(self.tab_control)
        self.tab_control.add(self.config_frame, text="配置管理")
        
        # 创建配置管理界面
        ttk.Label(self.config_frame, text="配置管理", 
                 font=("Arial", 16, "bold")).pack(pady=20)
        
        # 配置文件路径显示
        config_frame = ttk.LabelFrame(self.config_frame, text="配置文件", padding=10)
        config_frame.pack(fill=tk.X, padx=20, pady=10)
        
        config_path = os.path.abspath(self.config.CONFIG_FILE)
        ttk.Label(config_frame, text=f"配置文件路径: {config_path}").pack(anchor=tk.W)
        
        # 服务器配置
        server_frame = ttk.LabelFrame(self.config_frame, text="服务器配置", padding=10)
        server_frame.pack(fill=tk.X, padx=20, pady=10)
        
        # 显示当前服务器配置
        self.config_text = tk.scrolledtext.ScrolledText(server_frame, height=15, wrap=tk.WORD)
        self.config_text.pack(fill=tk.BOTH, expand=True)
        self._refresh_config_display()
        
        # 按钮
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
        status_bar.pack(side=tk.BOTTOM, fill=tk.X)
    
    def _create_menubar(self):
        """创建菜单栏"""
        menubar = tk.Menu(self.root)
        
        # 文件菜单
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="配置管理", command=self._open_config_manager)
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self.root.quit)
        menubar.add_cascade(label="文件", menu=file_menu)
        
        # 工具菜单
        tools_menu = tk.Menu(menubar, tearoff=0)
        tools_menu.add_command(label="设置编辑器路径", command=self._set_editor_path)
        tools_menu.add_command(label="模型筛选配置", command=self._open_filter_config)
        tools_menu.add_separator()
        tools_menu.add_command(label="清空日志", command=self.log_area.clear_log)
        menubar.add_cascade(label="工具", menu=tools_menu)
        
        # 帮助菜单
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
        if hasattr(self, 'log_area') and self.log_area:
            self.log_area.append_log(message)
    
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
    
    def _on_connect(self, connection_info):
        """连接成功回调"""
        self.logger.log(f"已连接到服务器: {connection_info['name']} ({connection_info['address']})")
        self.logger.log(f"当前路径: {connection_info['display_path']} -> {connection_info['actual_path']}")
        self.file_area.on_connected()
    
    def _on_disconnect(self):
        """断开连接回调"""
        self._update_model_display("未连接服务器")
        self.file_area.on_disconnected()
    
    def _on_path_changed(self):
        """路径改变回调"""
        self.logger.log("路径已改变，刷新文件列表...")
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

备份工具：
1. 连接服务器：
   - 从下拉列表选择预设服务器
   - 或直接在下拉框中输入IP地址
   - 支持直接输入IP地址连接
   - IP会自动保存到最近连接列表

2. 使用说明：
   - 可直接在下拉框中输入IP地址
   - 按回车或失去焦点时自动验证IP格式
   - 有效IP显示绿色✓，无效显示橙色?
   - 最近输入的IP会自动添加到下拉列表中

3. 浏览文件：
   - 双击目录进入，双击文件编辑
   - 启用"模型筛选"可根据当前机械臂模型自动筛选hard文件
   - 右键菜单提供编辑、下载、删除等功能

4. 模型筛选功能：
   - 连接服务器后自动读取机械臂模型
   - 启用筛选后，根据模型自动筛选相关文件
   - 预设常见模型(E05-L, E10-L等)的筛选规则
   - 可在"工具-模型筛选配置"中查看配置

5. 文件操作：
   - 导出选中文件：导出选中的文件到本地
   - 导出整个文件夹：递归导出当前目录所有文件
   - 上传文件：上传本地文件到服务器
   - 编辑文件：内置文本编辑器支持修改和保存"""
        
        help_window = tk.Toplevel(self.root)
        help_window.title("使用说明")
        help_window.geometry("600x500")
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
1. 文件备份和管理
2. 支持直接输入IP地址连接服务器
3. 智能模型筛选hard文件
4. 配置管理

2026-03-06"""
        messagebox.showinfo("关于", about_text)