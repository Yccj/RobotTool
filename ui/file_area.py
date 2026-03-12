import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import os
import re
from models import FileInfo
from utils import ModelHelper, ThreadHelper
from widgets.file_editor import FileEditorDialog


class FileArea:
    """文件操作区域"""
    def __init__(self, parent, config, logger, ssh_service, get_model_callback, update_model_callback):
        self.parent = parent
        self.config = config
        self.logger = logger
        self.ssh_service = ssh_service
        self.get_model_callback = get_model_callback
        self.update_model_callback = update_model_callback
        
        self.filter_enabled = False
        self.current_filters = []
        self.all_files = []  # 存储所有FileInfo对象
        
        self._create_widgets()
    
    def refresh_files(self):
        """刷新文件列表（对外公开的方法）"""
        if self.ssh_service and self.ssh_service.is_connected:
            self._refresh_files()
    
    def _create_widgets(self):
        """创建界面组件"""
        file_ops_frame = ttk.LabelFrame(self.parent, text="文件操作", padding=10)
        file_ops_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        
        # 文件筛选区域
        self._create_filter_area(file_ops_frame)
        
        # 文件列表信息
        self.file_info_var = tk.StringVar(value="未加载文件信息")
        ttk.Label(file_ops_frame, textvariable=self.file_info_var).pack(anchor=tk.W, pady=(0, 5))
        
        # 文件操作按钮
        self._create_button_area(file_ops_frame)
        
        # 文件列表
        self._create_file_tree(file_ops_frame)
    
    def _create_filter_area(self, parent):
        """创建筛选区域"""
        filter_frame = ttk.Frame(parent)
        filter_frame.pack(fill=tk.X, pady=(0, 5))
        
        # 筛选开关
        self.filter_enabled_var = tk.BooleanVar(value=False)
        filter_check = ttk.Checkbutton(filter_frame, text="启用模型筛选", 
                                      variable=self.filter_enabled_var,
                                      command=self._toggle_filter)
        filter_check.pack(side=tk.LEFT, padx=5)
        
        # 筛选状态显示
        self.filter_status_var = tk.StringVar(value="筛选已禁用")
        filter_status = ttk.Label(filter_frame, textvariable=self.filter_status_var,
                                 foreground="gray")
        filter_status.pack(side=tk.LEFT, padx=5)
        
        # 筛选配置按钮
        filter_config_btn = ttk.Button(filter_frame, text="筛选配置", 
                                      command=self._open_filter_config, width=10)
        filter_config_btn.pack(side=tk.RIGHT, padx=5)
    
    def _create_button_area(self, parent):
        """创建按钮区域"""
        btn_frame = ttk.Frame(parent)
        btn_frame.pack(fill=tk.X, pady=(0, 5))
        
        self.export_selected_btn = ttk.Button(btn_frame, text="导出选中文件", 
                                            command=self._export_selected, state=tk.DISABLED)
        self.export_selected_btn.pack(side=tk.LEFT, padx=5)
        
        self.export_folder_btn = ttk.Button(btn_frame, text="导出整个文件夹", 
                                          command=self._export_folder, state=tk.DISABLED)
        self.export_folder_btn.pack(side=tk.LEFT, padx=5)
        
        self.upload_btn = ttk.Button(btn_frame, text="上传文件到服务器", 
                                   command=self._upload_files, state=tk.DISABLED)
        self.upload_btn.pack(side=tk.LEFT, padx=5)
    
    def _create_file_tree(self, parent):
        """创建文件树"""
        columns = ("文件名", "类型", "大小", "修改时间")
        self.file_tree = ttk.Treeview(parent, columns=columns, show="headings", height=10)
        
        # 设置列标题和宽度
        self.file_tree.heading("文件名", text="文件名")
        self.file_tree.heading("类型", text="类型")
        self.file_tree.heading("大小", text="大小")
        self.file_tree.heading("修改时间", text="修改时间")
        
        self.file_tree.column("文件名", width=200, anchor=tk.W)
        self.file_tree.column("类型", width=80, anchor=tk.CENTER)
        self.file_tree.column("大小", width=80, anchor=tk.CENTER)
        self.file_tree.column("修改时间", width=150, anchor=tk.CENTER)
        
        # 添加滚动条
        scrollbar = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=self.file_tree.yview)
        self.file_tree.configure(yscrollcommand=scrollbar.set)
        self.file_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        # 绑定事件
        self.file_tree.bind("<Double-1>", self._on_double_click)
        self.file_tree.bind("<Button-3>", self._show_context_menu)
    
    def on_connected(self):
        """连接成功后的操作"""
        self.export_selected_btn.config(state=tk.NORMAL)
        self.export_folder_btn.config(state=tk.NORMAL)
        self.upload_btn.config(state=tk.NORMAL)
        
        # 读取机器模型
        self._read_model()
        
        # 刷新文件列表
        self._refresh_files()
    
    def on_disconnected(self):
        """断开连接后的操作"""
        self.export_selected_btn.config(state=tk.DISABLED)
        self.export_folder_btn.config(state=tk.DISABLED)
        self.upload_btn.config(state=tk.DISABLED)
        
        # 清空文件列表
        self.file_tree.delete(*self.file_tree.get_children())
        self.file_info_var.set("未加载文件信息")
        self.all_files = []
        
        # 重置筛选状态
        self.filter_enabled_var.set(False)
        self.filter_enabled = False
        self.current_filters = []
        self.filter_status_var.set("筛选已禁用")
    
    def _read_model(self):
        """读取HRModel文件获取机器模型"""
        try:
            # 保存当前路径
            original_path = self.ssh_service.current_path
            self.logger(f"保存当前路径: {original_path}")
            
            # 先尝试在HRCPS目录读取模型文件
            model_path = "/usr/local/etc/HRCPS/"
            self.logger(f"正在尝试从模型目录读取: {model_path}")
            
            try:
                # 尝试切换到模型目录
                self.ssh_service.change_directory(model_path)
                self.logger(f"已切换到模型目录: {model_path}")
                
                # 查找HRModel文件
                files = self.ssh_service.list_files()
                hrmodel_files = [f for f in files if f.name.endswith('.m') and 'HRModel' in f.name]
                
                if hrmodel_files:
                    # 在模型目录找到文件
                    hrmodel_file = hrmodel_files[0]
                    self.logger(f"在模型目录找到HRModel文件: {hrmodel_file.name}")
                    
                    content = self.ssh_service.read_file_content(hrmodel_file.name).decode('utf-8', errors='ignore')
                    model_type = ModelHelper.extract_model_from_hrfile(content)
                    
                    if model_type:
                        self.update_model_callback(model_type)
                        self.logger(f"从模型目录读取成功，模型类型: {model_type}")
                        
                        # 如果筛选已启用，自动更新筛选关键词
                        if self.filter_enabled:
                            self.current_filters = self.config.get_model_filters(model_type)
                            self.filter_status_var.set(f"筛选启用 - 模型: {model_type}")
                            self.logger(f"自动加载模型筛选关键词: {', '.join(self.current_filters)}")
                            self._apply_filter()
                        
                        # 恢复原始路径
                        self.ssh_service.change_directory(original_path)
                        self.logger(f"已恢复原始路径: {original_path}")
                        return
                    else:
                        self.logger("在模型目录找到文件但未找到typealias信息")
                else:
                    self.logger("在模型目录未找到HRModel文件")
                    
            except Exception as e:
                self.logger(f"从模型目录读取失败: {str(e)}")
            
            # 如果模型目录读取失败，尝试在当前目录查找
            self.logger("尝试在当前目录查找HRModel文件")
            try:
                # 确保回到原始路径
                self.ssh_service.change_directory(original_path)
                
                files = self.ssh_service.list_files()
                hrmodel_files = [f for f in files if f.name.endswith('.m') and 'HRModel' in f.name]
                
                if hrmodel_files:
                    hrmodel_file = hrmodel_files[0]
                    self.logger(f"在当前目录找到HRModel文件: {hrmodel_file.name}")
                    
                    content = self.ssh_service.read_file_content(hrmodel_file.name).decode('utf-8', errors='ignore')
                    model_type = ModelHelper.extract_model_from_hrfile(content)
                    
                    if model_type:
                        self.update_model_callback(model_type)
                        self.logger(f"从当前目录读取成功，模型类型: {model_type}")
                        
                        # 如果筛选已启用，自动更新筛选关键词
                        if self.filter_enabled:
                            self.current_filters = self.config.get_model_filters(model_type)
                            self.filter_status_var.set(f"筛选启用 - 模型: {model_type}")
                            self.logger(f"自动加载模型筛选关键词: {', '.join(self.current_filters)}")
                            self._apply_filter()
                    else:
                        self.update_model_callback("未知模型")
                        self.logger("在当前目录找到文件但未找到typealias信息")
                else:
                    self.update_model_callback("未找到HRModel文件")
                    self.logger("在所有位置都未找到HRModel文件")
                    
            except Exception as e:
                self.update_model_callback("读取失败")
                self.logger(f"从当前目录读取失败: {str(e)}")
                
        except Exception as e:
            self.update_model_callback("读取失败")
            self.logger(f"读取HRModel文件出错: {str(e)}")
        
    def _refresh_files(self):
        """刷新远程文件列表"""
        try:
            files = self.ssh_service.list_files()
            self.all_files = files
            self._apply_filter()
            
            current_path = self.ssh_service.current_path
            total_files = sum(1 for f in files if not f.is_dir)
            total_dirs = sum(1 for f in files if f.is_dir)
            
            self.logger(f"已加载路径: {current_path} ({total_files} 文件, {total_dirs} 目录)")
            
        except Exception as e:
            messagebox.showerror("刷新文件失败", f"无法刷新远程文件: {str(e)}")
            self.logger(f"刷新文件失败: {str(e)}")
    
    def _toggle_filter(self):
        """切换文件筛选"""
        self.filter_enabled = self.filter_enabled_var.get()
        
        if self.filter_enabled:
            model = self.get_model_callback()
            if model and model != "未连接服务器" and model != "未找到HRModel文件":
                self.current_filters = self.config.get_model_filters(model)
                self.filter_status_var.set(f"筛选启用 - 模型: {model}")
                self.logger(f"启用模型筛选，模型: {model}, 关键词: {', '.join(self.current_filters)}")
            else:
                self.current_filters = []
                self.filter_status_var.set("筛选启用 - 无可用模型")
                self.logger("启用模型筛选 - 无可用模型")
        else:
            self.current_filters = []
            self.filter_status_var.set("筛选已禁用")
            self.logger("禁用模型筛选")
        
        self._apply_filter()
    
    def _apply_filter(self):
        """应用文件筛选"""
        if not self.all_files:
            return
        
        # 清空当前文件列表
        self.file_tree.delete(*self.file_tree.get_children())
        
        # 应用筛选
        filtered_count = 0
        total_files = 0
        total_dirs = 0
        
        for file_info in self.all_files:
            # 检查是否通过筛选
            if not self.filter_enabled or not self.current_filters or \
               ModelHelper.should_show_file(file_info.name, self.current_filters):
                self.file_tree.insert("", tk.END, values=file_info.to_display_tuple())
                filtered_count += 1
                
                if file_info.is_dir:
                    total_dirs += 1
                else:
                    total_files += 1
        
        # 更新文件信息
        filter_text = f" (筛选: {filtered_count}/{len(self.all_files)})" if self.filter_enabled else ""
        self.file_info_var.set(f"文件数量: {total_files} 文件, {total_dirs} 目录{filter_text}")
        
        if self.filter_enabled and self.current_filters:
            self.logger(f"文件筛选完成: 显示 {filtered_count}/{len(self.all_files)} 个项目")
    
    def _open_filter_config(self):
        """打开筛选配置对话框"""
        from widgets.filter_config import FilterConfigDialog
        FilterConfigDialog(self.parent, self.config)
    
    def _on_double_click(self, event):
        """双击文件事件处理"""
        selection = self.file_tree.selection()
        if not selection:
            return
            
        item = selection[0]
        values = self.file_tree.item(item, 'values')
        filename = values[0]
        
        if values[1] == "目录":
            # 如果是目录，进入目录
            try:
                self.ssh_service.change_directory(filename)
                self._refresh_files()
                self.logger(f"已进入目录: {filename}")
            except Exception as e:
                messagebox.showerror("进入目录失败", f"无法进入目录: {str(e)}")
                self.logger(f"进入目录失败: {str(e)}")
        else:
            # 如果是文件，打开编辑器
            self._open_file_editor(filename)
    
    def _show_context_menu(self, event):
        """显示文件右键菜单"""
        item = self.file_tree.identify_row(event.y)
        if item:
            self.file_tree.selection_set(item)
            
            menu = tk.Menu(self.parent, tearoff=0)
            values = self.file_tree.item(item, 'values')
            
            if values[1] != "目录":
                menu.add_command(label="编辑文件", 
                               command=lambda: self._open_file_editor(values[0]))
                menu.add_separator()
            
            menu.add_command(label="下载", 
                           command=lambda: self._download_file(values[0], values[1]))
            menu.add_command(label="删除", 
                           command=lambda: self._delete_file(values[0], values[1]))
            
            menu.tk_popup(event.x_root, event.y_root)
    
    def _open_file_editor(self, filename):
        """打开文件编辑器"""
        try:
            # 检查文件大小
            file_stat = self.ssh_service.get_file_stat(filename)
            if file_stat.st_size > 1024 * 1024 * 5:  # 5MB限制
                response = messagebox.askyesno("文件较大", 
                    f"文件较大 ({file_stat.st_size/1024/1024:.1f} MB)，是否继续编辑？")
                if not response:
                    return
            
            # 打开编辑对话框
            FileEditorDialog(
                self.parent, 
                self.ssh_service.sftp, 
                filename, 
                on_save_callback=self._on_file_saved,
                logger=self.logger
            )
            
        except Exception as e:
            messagebox.showerror("打开失败", f"无法打开文件编辑器: {str(e)}")
            self.logger(f"打开文件编辑器失败: {str(e)}")
    
    def _on_file_saved(self):
        """文件保存后的回调"""
        self.logger("文件已保存，刷新文件列表...")
        self._refresh_files()
    
    def _download_file(self, filename, file_type):
        """下载选中的文件"""
        try:
            if file_type == "目录":
                messagebox.showinfo("提示", "目录下载请使用'导出选中文件'功能")
                return
            
            save_path = filedialog.asksaveasfilename(
                title="保存文件",
                initialfile=filename,
                defaultextension=".*"
            )
            if not save_path:
                return
            
            self.ssh_service.download_file(filename, save_path)
            messagebox.showinfo("下载成功", f"文件已成功下载到:\n{save_path}")
            
        except Exception as e:
            messagebox.showerror("下载失败", f"下载文件时出错: {str(e)}")
            self.logger(f"下载文件失败: {str(e)}")
    
    def _delete_file(self, filename, file_type):
        """删除选中的文件"""
        try:
            if file_type == "目录":
                confirm = messagebox.askyesno("确认删除", 
                    f"确定要删除目录 '{filename}' 吗？（包括目录下的所有内容）")
                if confirm:
                    self.ssh_service.delete_directory(filename)
                    self.logger(f"已删除目录: {filename}")
            else:
                confirm = messagebox.askyesno("确认删除", f"确定要删除文件 '{filename}' 吗？")
                if confirm:
                    self.ssh_service.delete_file(filename)
                    self.logger(f"已删除文件: {filename}")
            
            self._refresh_files()
            
        except Exception as e:
            messagebox.showerror("删除失败", f"删除文件时出错: {str(e)}")
            self.logger(f"删除文件失败: {str(e)}")
    
    def _export_selected(self):
        """导出选中的文件"""
        try:
            selected_items = self.file_tree.selection()
            if not selected_items:
                messagebox.showwarning("导出失败", "请先选择要导出的文件")
                return
            
            save_dir = filedialog.askdirectory(title="选择保存目录")
            if not save_dir:
                return
            
            success_count = 0
            fail_count = 0
            
            for item in selected_items:
                values = self.file_tree.item(item, 'values')
                filename = values[0]
                file_type = values[1]
                
                try:
                    if file_type == "目录":
                        # 创建本地目录
                        local_dir = os.path.join(save_dir, filename)
                        os.makedirs(local_dir, exist_ok=True)
                        self.logger(f"正在导出目录: {filename}")
                        self.ssh_service.download_directory(filename, local_dir)
                    else:
                        # 导出单个文件
                        local_path = os.path.join(save_dir, filename)
                        self.logger(f"正在导出文件: {filename}")
                        self.ssh_service.download_file(filename, local_path)
                    
                    success_count += 1
                    
                except Exception as e:
                    fail_count += 1
                    self.logger(f"导出失败 {filename}: {str(e)}")
            
            if fail_count == 0:
                messagebox.showinfo("导出成功", f"所有 {success_count} 个项目已成功导出到本地")
            else:
                messagebox.showwarning("导出完成", f"成功: {success_count}, 失败: {fail_count}\n请查看日志了解详情")
            
        except Exception as e:
            messagebox.showerror("导出失败", f"导出文件时出错: {str(e)}")
            self.logger(f"导出文件失败: {str(e)}")
    
    def _export_folder(self):
        """导出整个文件夹"""
        try:
            if not self.ssh_service or not self.ssh_service.is_connected:
                messagebox.showwarning("导出失败", "请先连接服务器")
                return
            
            current_path = self.ssh_service.current_path
            # 获取当前文件夹名
            if current_path == "/":
                folder_name = "root"
            else:
                folder_name = os.path.basename(current_path.rstrip('/'))
                if not folder_name:  # 如果路径以/结尾
                    folder_name = os.path.basename(current_path[:-1])
            
            # 选择保存目录
            save_dir = filedialog.askdirectory(title="选择保存目录")
            if not save_dir:
                return
            
            # 创建本地保存目录
            local_folder = os.path.join(save_dir, folder_name)
            try:
                os.makedirs(local_folder, exist_ok=True)
                self.logger(f"创建本地目录: {local_folder}")
            except Exception as e:
                self.logger(f"创建本地目录失败: {str(e)}")
                messagebox.showerror("创建目录失败", f"无法创建本地目录: {str(e)}")
                return
            
            self.logger(f"开始导出整个文件夹 '{folder_name}' 到: {local_folder}")
            
            # 导出整个文件夹
            try:
                self.ssh_service.download_directory(".", local_folder)
                messagebox.showinfo("导出成功", f"整个文件夹已成功导出到:\n{local_folder}")
                self.logger(f"整个文件夹已导出到: {local_folder}")
            except Exception as e:
                error_msg = f"导出文件夹时出错: {str(e)}"
                self.logger(error_msg)
                messagebox.showerror("导出失败", error_msg)
            
        except Exception as e:
            error_msg = f"导出文件夹时出错: {str(e)}"
            messagebox.showerror("导出失败", error_msg)
            self.logger(error_msg)
    
    def _upload_files(self):
        """上传文件到服务器"""
        try:
            file_paths = filedialog.askopenfilenames(title="选择要上传的文件")
            if not file_paths:
                return
            
            success_count = 0
            fail_count = 0
            
            for local_path in file_paths:
                try:
                    filename = os.path.basename(local_path)
                    self.logger(f"正在上传文件: {filename}")
                    self.ssh_service.upload_file(local_path)
                    success_count += 1
                except Exception as e:
                    fail_count += 1
                    self.logger(f"上传失败 {os.path.basename(local_path)}: {str(e)}")
            
            self._refresh_files()
            
            if fail_count == 0:
                messagebox.showinfo("上传成功", f"所有 {success_count} 个文件已成功上传到服务器")
            else:
                messagebox.showwarning("上传完成", f"成功: {success_count}, 失败: {fail_count}\n请查看日志了解详情")
            
        except Exception as e:
            messagebox.showerror("上传失败", f"上传文件时出错: {str(e)}")
            self.logger(f"上传文件失败: {str(e)}")