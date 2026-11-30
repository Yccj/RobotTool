import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import os
import re
import time
import posixpath
import shlex
import uuid
import stat
import shutil
import zipfile
from models import FileInfo
from utils import ModelHelper, ThreadHelper, FileHelper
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

        # hard目录提示
        self.hard_hint_var = tk.StringVar(value="")
        self.hard_hint_label = ttk.Label(filter_frame, textvariable=self.hard_hint_var,
                                         foreground="#1F6FEB")
        self.hard_hint_label.pack(side=tk.LEFT, padx=10)
        
        # 筛选配置按钮
        filter_config_btn = ttk.Button(filter_frame, text="筛选配置", 
                                      command=self._open_filter_config, width=10)
        filter_config_btn.pack(side=tk.RIGHT, padx=5)
    
    def _create_button_area(self, parent):
        """创建按钮区域"""
        btn_frame = ttk.Frame(parent)
        btn_frame.pack(fill=tk.X, pady=(0, 5))

        # 压缩导出选项（导出目录时打包为 zip）
        self.compress_export_var = tk.BooleanVar(value=False)
        compress_chk = ttk.Checkbutton(
            btn_frame, text="压缩导出(zip)",
            variable=self.compress_export_var)
        compress_chk.pack(side=tk.LEFT, padx=(0, 12))

        self.export_selected_btn = ttk.Button(btn_frame, text="导出选中文件", 
                                            command=self._export_selected, state=tk.DISABLED)
        self.export_selected_btn.pack(side=tk.LEFT, padx=5)
        
        self.export_folder_btn = ttk.Button(btn_frame, text="导出整个文件夹", 
                                          command=self._export_folder, state=tk.DISABLED)
        self.export_folder_btn.pack(side=tk.LEFT, padx=5)
        
        self.upload_btn = ttk.Button(btn_frame, text="上传文件到服务器", 
                                   command=self._upload_files, state=tk.DISABLED)
        self.upload_btn.pack(side=tk.LEFT, padx=5)

        self.upload_zip_btn = ttk.Button(btn_frame, text="上传压缩包并解压",
                                         command=self._upload_zip_and_extract, state=tk.DISABLED)
        self.upload_zip_btn.pack(side=tk.LEFT, padx=5)

        self.skip_backup_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(btn_frame, text="跳过备份(不压缩)",
                        variable=self.skip_backup_var
                        ).pack(side=tk.LEFT, padx=(16, 0))
    
    def on_connected(self):
        """连接成功后的操作"""
        self.export_selected_btn.config(state=tk.NORMAL)
        self.export_folder_btn.config(state=tk.NORMAL)
        self.upload_btn.config(state=tk.NORMAL)
        self.upload_zip_btn.config(state=tk.NORMAL)
        
        # 读取机器模型
        self._read_model()
        
        # 刷新文件列表
        self._refresh_files()
    
    def on_disconnected(self):
        """断开连接后的操作"""
        self.export_selected_btn.config(state=tk.DISABLED)
        self.export_folder_btn.config(state=tk.DISABLED)
        self.upload_btn.config(state=tk.DISABLED)
        self.upload_zip_btn.config(state=tk.DISABLED)
        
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
                    
                    content = FileHelper.decode_gbk(self.ssh_service.read_file_content(hrmodel_file.name))
                    model_type = ModelHelper.extract_model_from_hrfile(content)
                    
                    if model_type:
                        self.update_model_callback(model_type)
                        self.logger(f"从模型目录读取成功，模型类型: {model_type}")
                        
                        # 如果筛选已启用，自动更新筛选关键词
                        if self.filter_enabled:
                            self._apply_filters_for_model(model_type)
                        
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
                    
                    content = FileHelper.decode_gbk(self.ssh_service.read_file_content(hrmodel_file.name))
                    model_type = ModelHelper.extract_model_from_hrfile(content)
                    
                    if model_type:
                        self.update_model_callback(model_type)
                        self.logger(f"从当前目录读取成功，模型类型: {model_type}")
                        
                        # 如果筛选已启用，自动更新筛选关键词
                        if self.filter_enabled:
                            self._apply_filters_for_model(model_type)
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

            # 更新hard目录提示
            if self._is_hard_dir():
                hard_total = sum(1 for f in files if f.name.lower().endswith('.hard'))
                if hard_total > 0:
                    try:
                        m = self.get_model_callback()
                        if m and m not in ("未连接服务器", "未找到HRModel文件", "未知模型", "读取失败"):
                            self.hard_hint_var.set(f"当前为hard目录（{hard_total}个配置），建议勾选启用模型筛选自动匹配 {m}")
                        else:
                            self.hard_hint_var.set(f"当前为hard目录（{hard_total}个配置），建议勾选启用模型筛选自动按匹配")
                    except Exception:
                        self.hard_hint_var.set(f"当前为hard目录（{hard_total}个配置），建议勾选启用模型筛选")
                else:
                    self.hard_hint_var.set("当前为hard目录")
            else:
                self.hard_hint_var.set("")

            self._apply_filter()
            
            current_path = self.ssh_service.current_path
            total_files = sum(1 for f in files if not f.is_dir)
            total_dirs = sum(1 for f in files if f.is_dir)
            
            self.logger(f"已加载路径: {current_path} ({total_files} 文件, {total_dirs} 目录)")
            
        except Exception as e:
            self.all_files = []
            self._apply_filter()
            self.logger(f"刷新文件失败: {str(e)}")
    
    def _toggle_filter(self):
        """切换文件筛选"""
        self.filter_enabled = self.filter_enabled_var.get()
        
        if self.filter_enabled:
            model = self.get_model_callback()
            if model and model != "未连接服务器" and model != "未找到HRModel文件":
                self.current_filters = self.config.get_model_filters(model)
                extra = ""
                if self._is_hard_dir():
                    extra = "，.hard文件将按模型名智能匹配"
                if self.current_filters:
                    self.filter_status_var.set(f"筛选启用 - 模型: {model} ({', '.join(self.current_filters)})")
                    self.logger(f"启用模型筛选，模型: {model}, 关键词: {', '.join(self.current_filters)}{extra}")
                else:
                    self.filter_status_var.set(f"筛选启用 - 模型: {model} (hard智能匹配)")
                    self.logger(f"启用模型筛选，模型: {model}，无预设关键词{extra}")
            else:
                self.current_filters = []
                if self._is_hard_dir():
                    self.filter_status_var.set("筛选启用 - 模型未知，hard智能匹配暂不可用")
                else:
                    self.filter_status_var.set("筛选启用 - 无可用模型")
                self.logger("启用模型筛选 - 无可用模型")
        else:
            self.current_filters = []
            self.filter_status_var.set("筛选已禁用")
            self.logger("禁用模型筛选")
        
        self._apply_filter()

    def _apply_filters_for_model(self, model_type: str) -> None:
        """连接后或读取到模型后，如果筛选已启用则自动应用"""
        self.current_filters = self.config.get_model_filters(model_type)
        extra = ""
        if self._is_hard_dir():
            extra = "（hard文件自动按模型名智能匹配）"
        if self.current_filters:
            self.filter_status_var.set(f"筛选启用 - 模型: {model_type} ({', '.join(self.current_filters)})")
            self.logger(f"自动加载模型筛选关键词: {', '.join(self.current_filters)}{extra}")
        else:
            self.filter_status_var.set(f"筛选启用 - 模型: {model_type} (hard智能匹配)")
            self.logger(f"自动加载模型: {model_type}，无预设关键词{extra}")
        self._apply_filter()

    def _is_hard_dir(self) -> bool:
        """判断当前路径是否是 hard 配置目录"""
        try:
            path = (self.ssh_service.current_path or "").rstrip("/")
            return path.endswith("/hard") or "/hard/" in path + "/"
        except Exception:
            return False

    def _is_program_dir(self) -> bool:
        """程序文件目录不应用模型文件名筛选。"""
        try:
            path = (self.ssh_service.current_path or "").rstrip("/")
            return path == "/home/ftp/RobotApp" or path.startswith("/home/ftp/RobotApp/")
        except Exception:
            return False

    def _apply_filter(self):
        """应用文件筛选"""
        current_path = self.ssh_service.current_path
        checked_names = set()
        if getattr(self, "_check_path", None) == current_path:
            checked_names = {
                self.file_tree.item(item, "values")[0]
                for item in self.file_tree.get_children()
                if self.file_tree.item(item, "text") == "☑"
            }
        self._check_path = current_path
        # 清空当前文件列表
        self.file_tree.delete(*self.file_tree.get_children())

        # 空目录时直接显示无文件，并清空 hard 提示
        if not self.all_files:
            self.file_info_var.set("文件数量: 0 文件, 0 目录")
            self._update_check_all_heading()
            return
        
        # 应用筛选
        filtered_count = 0
        total_files = 0
        total_dirs = 0
        files_777 = 0  # 统计 777 权限的文件
        hard_count = 0  # hard文件数
        hard_shown = 0  # 显示的hard文件数
        apply_model_filter = self.filter_enabled and not self._is_program_dir()

        # 若启用筛选，尝试获取当前模型（用于.hard文件智能匹配）
        current_model = None
        if apply_model_filter:
            try:
                m = self.get_model_callback()
                if m and m not in ("未连接服务器", "未找到HRModel文件", "未知模型", "读取失败"):
                    current_model = m
            except Exception:
                current_model = None
        
        for file_info in self.all_files:
            is_hard_file = file_info.name.lower().endswith('.hard')
            if is_hard_file:
                hard_count += 1

            # 检查是否通过筛选：hard文件额外利用 current_model 智能匹配
            passed = False
            if not apply_model_filter:
                passed = True
            else:
                passed = ModelHelper.should_show_file(
                    file_info.name, self.current_filters, current_model=current_model
                )

            if passed:
                # 获取显示值
                values = file_info.to_display_tuple()
                
                # 如果是 777 权限，可以特殊标记（比如改变背景色）
                tags = ()
                if file_info.permission_octal == "777":
                    tags = ('perm_777',)
                    files_777 += 1
                
                self.file_tree.insert("", tk.END, text="☑" if file_info.name in checked_names else "☐",
                                      values=values, tags=tags)
                filtered_count += 1

                if is_hard_file:
                    hard_shown += 1
                
                if file_info.is_dir:
                    total_dirs += 1
                else:
                    total_files += 1
        
        # 设置标签样式 - 777 权限用绿色背景标记
        self.file_tree.tag_configure('perm_777', background='#e8f5e8')  # 浅绿色背景
        
        # 更新文件信息
        filter_text = f" (筛选: {filtered_count}/{len(self.all_files)})" if apply_model_filter else ""
        perm_text = f"  [777权限: {files_777}]" if files_777 > 0 else ""
        hard_text = f"  [hard: {hard_shown}/{hard_count}]" if hard_count > 0 and apply_model_filter else ""
        self.file_info_var.set(f"文件数量: {total_files} 文件, {total_dirs} 目录{filter_text}{perm_text}{hard_text}")
        self._update_check_all_heading()
        
        if apply_model_filter and self.current_filters:
            model_note = f", 模型={current_model}" if current_model else ""
            self.logger(f"文件筛选完成: 显示 {filtered_count}/{len(self.all_files)} 个项目{model_note}")
    
    def _open_filter_config(self):
        """打开筛选配置对话框，保存后自动刷新筛选"""
        from widgets.filter_config import FilterConfigDialog

        def on_saved(new_config):
            # 保存后：若筛选已启用，使用当前模型重新应用关键词
            if self.filter_enabled:
                try:
                    m = self.get_model_callback()
                    if m and m not in ("未连接服务器", "未找到HRModel文件", "未知模型", "读取失败"):
                        self._apply_filters_for_model(m)
                        return
                except Exception:
                    pass
                self._apply_filter()

        FilterConfigDialog(self.parent, self.config, on_save=on_saved)
    
    def _on_double_click(self, event):
        """双击文件事件处理"""
        if self.file_tree.identify_region(event.x, event.y) == "tree":
            return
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
            
            # 清空并重新创建菜单
            self.context_menu.delete(0, tk.END)
            
            values = self.file_tree.item(item, 'values')

            
            # 基本操作
            if values[1] != "目录":
                self.context_menu.add_command(label="📝 编辑文件", command=self._menu_edit)
            
            self.context_menu.add_command(label="⬇️ 下载   ", command=self._menu_download)
            self.context_menu.add_command(label="🗑️ 删除   ", command=self._menu_delete)
            self.context_menu.add_separator()
            
            # 权限操作
            #self.context_menu.add_command(label="👁️ 查看权限", command=self._show_permissions)
            #self.context_menu.add_command(label="🔧 修改权限", command=self._change_permissions)
            
            # 如果是 777 权限，显示提示
            if values[5] == "777":  # 八进制列
                self.context_menu.add_separator()
                self.context_menu.add_command(label="✅ 已授权 (777)", state=tk.DISABLED)
            
            self.context_menu.tk_popup(event.x_root, event.y_root)
    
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
    
    def _compress_and_download_directory(self, remote_dir_abs: str, save_dir: str) -> str:
        """将远端目录压缩为 zip 后下载，返回最终本地文件路径"""
        # 1. 远端压缩
        zip_remote = self.ssh_service.compress_directory_to_zip(remote_dir_abs)
        zip_name = os.path.basename(zip_remote)
        local_zip = os.path.join(save_dir, zip_name)
        # 2. 下载
        self.logger(f"正在下载压缩包: {zip_name}")
        try:
            self.ssh_service.download_file(zip_remote, local_zip)
        finally:
            # 3. 清理远端临时压缩包（尽力而为）
            try:
                self.ssh_service.delete_file(zip_remote)
            except Exception:
                pass
        return local_zip

    def _export_selected(self):
        """导出选中的文件（可勾选压缩导出为zip）"""
        try:
            selected_items = [item for item in self.file_tree.get_children()
                              if self.file_tree.item(item, "text") == "☑"]
            if not selected_items:
                messagebox.showwarning("导出失败", "请先勾选要导出的文件")
                return

            use_compress = self.compress_export_var.get()

            save_dir = filedialog.askdirectory(title="选择保存目录")
            if not save_dir:
                return

            success_count = 0
            fail_count = 0
            current_abs = self.ssh_service.current_path.rstrip("/")

            for item in selected_items:
                values = self.file_tree.item(item, 'values')
                filename = values[0]
                file_type = values[1]

                try:
                    if file_type == "目录":
                        if use_compress:
                            # 目录：压缩后下载单个tar.gz
                            remote_abs = filename if filename.startswith("/") \
                                else (current_abs + "/" + filename if current_abs else "/" + filename)
                            self.logger(f"正在压缩并导出目录: {filename}")
                            local_path = self._compress_and_download_directory(remote_abs, save_dir)
                            self.logger(f"✅ 目录已压缩导出: {local_path}")
                        else:
                            local_dir = os.path.join(save_dir, filename)
                            os.makedirs(local_dir, exist_ok=True)
                            self.logger(f"正在导出目录: {filename}")
                            self.ssh_service.download_directory(filename, local_dir)
                    else:
                        local_path = os.path.join(save_dir, filename)
                        self.logger(f"正在导出文件: {filename}")
                        self.ssh_service.download_file(filename, local_path)

                    success_count += 1

                except Exception as e:
                    fail_count += 1
                    self.logger(f"导出失败 {filename}: {type(e).__name__}: {str(e)}")

            if fail_count == 0:
                messagebox.showinfo("导出成功", f"所有 {success_count} 个项目已成功导出到本地")
            else:
                messagebox.showwarning("导出完成", f"成功: {success_count}, 失败: {fail_count}\n请查看日志了解详情")

        except Exception as e:
            messagebox.showerror("导出失败", f"导出文件时出错: {str(e)}")
            self.logger(f"导出文件失败: {type(e).__name__}: {str(e)}")

    def _export_folder(self):
        """普通导出仅取直属文件；压缩导出递归包含子目录。"""
        try:
            if not self.ssh_service or not self.ssh_service.is_connected:
                messagebox.showwarning("导出失败", "请先连接服务器")
                return

            use_compress = self.compress_export_var.get()
            current_path = self.ssh_service.current_path
            sftp = self.ssh_service.sftp
            if not sftp:
                raise RuntimeError("SFTP 未连接")
            entries = sftp.listdir_attr(current_path)
            files = [item for item in entries if stat.S_ISREG(item.st_mode)]
            if not use_compress and not files:
                messagebox.showinfo("导出完成", "当前目录下没有可导出的文件")
                return

            # 获取当前文件夹名
            if current_path == "/":
                folder_name = "root"
            else:
                folder_name = os.path.basename(current_path.rstrip('/'))
                if not folder_name:
                    folder_name = os.path.basename(current_path[:-1])

            save_dir = filedialog.askdirectory(title="选择保存目录")
            if not save_dir:
                return

            if use_compress:
                # 压缩导出
                try:
                    self.logger(f"开始压缩导出当前目录及子目录: {current_path}")
                    local_zip = os.path.join(save_dir, folder_name + ".zip")
                    temp_zip = local_zip + ".partial"
                    file_count = 0

                    def add_directory(archive, remote_dir, relative_dir=""):
                        nonlocal file_count
                        for item in sftp.listdir_attr(remote_dir):
                            remote_item = posixpath.join(remote_dir, item.filename)
                            archive_name = posixpath.join(relative_dir, item.filename)
                            if stat.S_ISDIR(item.st_mode):
                                archive.writestr(archive_name + "/", "")
                                add_directory(archive, remote_item, archive_name)
                            elif stat.S_ISREG(item.st_mode):
                                with sftp.open(remote_item, "rb") as source:
                                    with archive.open(archive_name, "w") as target:
                                        shutil.copyfileobj(source, target)
                                file_count += 1

                    try:
                        with zipfile.ZipFile(temp_zip, "w", zipfile.ZIP_DEFLATED) as archive:
                            add_directory(archive, current_path)
                        os.replace(temp_zip, local_zip)
                    finally:
                        if os.path.exists(temp_zip):
                            os.remove(temp_zip)
                    self.logger(f"已压缩导出 {file_count} 个文件（含子目录）: {local_zip}")
                    messagebox.showinfo("导出成功", f"已导出 {file_count} 个文件（含子目录）到:\n{local_zip}")
                except Exception as e:
                    error_msg = f"压缩导出文件夹失败: {type(e).__name__}: {str(e)}"
                    self.logger(error_msg)
                    messagebox.showerror("导出失败", error_msg)
            else:
                # 普通导出（逐文件）
                # 不复用旧目录，避免先前导出的子文件夹残留在本次结果中。
                local_folder = os.path.join(save_dir, folder_name)
                suffix = 1
                while os.path.exists(local_folder):
                    local_folder = os.path.join(save_dir, f"{folder_name}_{suffix}")
                    suffix += 1
                try:
                    os.makedirs(local_folder, exist_ok=True)
                    self.logger(f"创建本地目录: {local_folder}")
                except Exception as e:
                    self.logger(f"创建本地目录失败: {str(e)}")
                    messagebox.showerror("创建目录失败", f"无法创建本地目录: {str(e)}")
                    return

                self.logger(f"开始导出当前目录直属文件 '{folder_name}' 到: {local_folder}")
                try:
                    for item in files:
                        remote_file = posixpath.join(current_path, item.filename)
                        self.ssh_service.download_file(remote_file,
                            os.path.join(local_folder, item.filename))
                    messagebox.showinfo("导出成功", f"已导出 {len(files)} 个文件到:\n{local_folder}")
                    self.logger(f"已导出 {len(files)} 个直属文件到: {local_folder}")
                except Exception as e:
                    error_msg = f"导出文件夹时出错: {type(e).__name__}: {str(e)}"
                    self.logger(error_msg)
                    messagebox.showerror("导出失败", error_msg)

        except Exception as e:
            error_msg = f"导出文件夹时出错: {type(e).__name__}: {str(e)}"
            messagebox.showerror("导出失败", error_msg)
            self.logger(error_msg)
    
    def _backup_directory_to_local(self, remote_dir, local_dir):
        """将远端整个参数目录打包下载，并清理临时包。"""
        if not remote_dir or not remote_dir.startswith("/"):
            raise ValueError("备份目录必须是远端绝对路径")
        remote_dir = posixpath.normpath(remote_dir)
        if remote_dir == "/":
            raise ValueError("不能备份服务器根目录")
        parent, dirname = posixpath.split(remote_dir)
        os.makedirs(local_dir, exist_ok=True)
        local_tar = os.path.join(local_dir, f"{dirname}.tar.gz")
        remote_tar = f"/tmp/robo_backup_{uuid.uuid4().hex}.tar.gz"
        quote = shlex.quote
        try:
            self.logger(f"[Backup] 正在备份当前目录直属文件: {remote_dir} -> {local_tar}")
            # 只收集目标目录直属的普通文件，归档内仍保留目录名称。
            command = (
                f"cd {quote(parent)} && "
                f"find {quote(dirname)} -maxdepth 1 -type f -print0 | "
                f"tar --null -T - -czf {quote(remote_tar)} && "
                f"chmod 644 {quote(remote_tar)}"
            )
            out, err, code = self.ssh_service.execute_command_with_sudo_fallback(command)
            if code != 0:
                raise RuntimeError(f"目录打包失败: {err or out or code}")
            self.ssh_service.download_file(remote_tar, local_tar, batch_mode=True)
            self.logger(f"[Backup] 已备份当前目录直属文件: {remote_dir}")
            return local_tar
        finally:
            try:
                self.ssh_service.execute_command_with_sudo_fallback(
                    f"rm -f {quote(remote_tar)}")
            except Exception as e:
                self.logger(f"[Backup] 临时备份包清理失败: {str(e)}")

    def _upload_files(self):
        """按备份选项备份远端直属文件，再上传所选文件。"""
        file_paths = filedialog.askopenfilenames(title="选择要上传的文件")
        if not file_paths:
            return
        skip_backup = self.skip_backup_var.get()

        # 备份目录：上传文件所在目录下生成"备份_YYYYMMDD_HHMMSS"子文件夹
        upload_src_dir = os.path.dirname(file_paths[0])
        backup_dir = os.path.join(upload_src_dir, f"备份_{time.strftime('%Y%m%d_%H%M%S')}")

        # 禁用按钮，避免重复操作
        for btn in (self.upload_zip_btn, self.upload_btn,
                    self.export_selected_btn, self.export_folder_btn):
            btn.config(state=tk.DISABLED)

        def _work():
            success_count = 0
            fail_count = 0
            backup_count = 0
            try:
                if skip_backup:
                    self.logger("[Upload] 已勾选『跳过备份(不压缩)』，不生成备份")
                else:
                    try:
                        self._backup_directory_to_local(
                            self.ssh_service.current_path, backup_dir)
                        backup_count = 1
                    except Exception as e:
                        self.logger(f"[Backup] ⚠ 目录备份失败(不阻塞): {e}")

                self.logger("正在为目录设置写入权限...")
                try:
                    self.ssh_service._ensure_dir_writable()
                except Exception:
                    pass
                time.sleep(0.2)

                for local_path in file_paths:
                    try:
                        filename = os.path.basename(local_path)
                        self.logger(f"正在上传文件: {filename}")
                        self.ssh_service.upload_file(local_path, batch_mode=True)
                        success_count += 1
                    except Exception as e:
                        fail_count += 1
                        self.logger(f"上传失败 {os.path.basename(local_path)}: {str(e)}")
                    # 让低配机器 CPU/IO 喘息
                    time.sleep(0.3)

                # ---- 步骤3：上传后统一收尾 chmod ----
                self.logger("正在收尾目录权限...")
                try:
                    self.ssh_service._ensure_dir_writable_silent()
                except Exception:
                    pass
            except Exception as e:
                self.logger(f"上传文件失败: {str(e)}")
                fail_count = -1  # 标记整体异常
            finally:
                # UI 操作回到主线程
                def _finish():
                    self._refresh_files()
                    connected = self.ssh_service and self.ssh_service.is_connected
                    for btn in (self.upload_zip_btn, self.upload_btn,
                                self.export_selected_btn, self.export_folder_btn):
                        btn.config(state=tk.NORMAL if connected else tk.DISABLED)
                    if fail_count < 0:
                        messagebox.showerror("上传失败", "上传文件时出错，请查看日志了解详情")
                    elif fail_count == 0:
                        msg = f"所有 {success_count} 个文件已成功上传到服务器"
                        if backup_count > 0:
                            msg += f"\n已备份旧参数目录直属文件到:\n{backup_dir}"
                        messagebox.showinfo("上传成功", msg)
                    else:
                        messagebox.showwarning("上传完成", f"成功: {success_count}, 失败: {fail_count}\n请查看日志了解详情")
                self.parent.after(0, _finish)

        ThreadHelper.run_in_thread(_work)

    def _upload_zip_and_extract(self):
        """上传压缩包并解压：将备份配置文件替换至远端对应目录

        主要用途：将备份的机器人配置文件上传至远端服务器。

        处理流程：
        - 压缩包名可能为中文，上传至 /tmp 时重命名为 ASCII 名（zip 内容保持不变）
        - 解压后遍历所有文件（支持文件夹与文件混合、嵌套目录）
        - 已知配置文件替换到 /usr/local/etc/HRCPS/：
            HRCPS.sw、HRIdentify_dynamics.idt、HRIdentify_MachineOrigin.idt、HRModel.m
        - .hard 文件按模型名匹配，替换到 /usr/local/bin/Robot/HRCPS/hard/
        - 系统路径自动检测（新系统 /usr/local/RobotOS/home/RobotOS/ vs 旧系统 /usr/local/bin/Robot/）
        - 替换前可选备份目标目录（勾选『跳过备份(不压缩)』则跳过）
        - 清理临时文件
        """
        try:
            if not self.ssh_service or not self.ssh_service.is_connected:
                messagebox.showwarning("上传失败", "请先连接服务器")
                return

            zip_paths = filedialog.askopenfilenames(
                title="选择要上传并解压的压缩包（支持多选）",
                filetypes=[("ZIP 压缩包", "*.zip"), ("所有文件", "*.*")]
            )
            if not zip_paths:
                self.logger("[UploadZip] 用户取消选择文件")
                return

            # 过滤掉非 zip
            valid_zips = [p for p in zip_paths if p.lower().endswith(".zip")]
            if not valid_zips:
                messagebox.showwarning("提示", "请选择 .zip 格式的压缩包")
                return

            self.logger(f"[UploadZip] ===== 开始上传压缩包并解压 =====")

            # 禁用相关按钮，避免重复操作
            for btn in (self.upload_zip_btn, self.upload_btn,
                        self.export_selected_btn, self.export_folder_btn):
                btn.config(state=tk.DISABLED)

            # 获取当前模型名（用于 .hard 文件匹配）
            try:
                current_model = self.get_model_callback()
            except Exception:
                current_model = None
            if current_model in ("未连接服务器", "未找到HRModel文件", "未知模型", "读取失败", None):
                current_model = None
            self.logger(f"[UploadZip] 当前模型: {current_model or '(未获取)'}")

            # 已知配置文件名（精确 basename 匹配，替换到 HRCPS 配置目录）
            KNOWN_CONFIG_FILES = (
                "HRCPS.sw",
                "HRIdentify_dynamics.idt",
                "HRIdentify_MachineOrigin.idt",
                "HRModel.m",
            )

            success_count = 0
            fail_count = 0
            backup_list = []
            file_dispatch = []  # [(zip_name, file_name, target_dir), ...]
            # 记录本次实际写入的目标目录（上传完成后导航到最后一个目录）
            upload_dest_dirs = []

            # 已备份过的远端目录集合（同一目录只备份一次）
            backed_up_dirs = set()
            # 临时解压目录列表（用于最后清理）
            temp_extract_dirs = []
            temp_zip_paths = []

            # 本地备份目录：第一个上传 zip 所在目录 + 备份_YYYYMMDD_HHMMSS
            upload_src_dir = os.path.dirname(valid_zips[0])
            backup_dir = os.path.join(
                upload_src_dir, f"备份_{time.strftime('%Y%m%d_%H%M%S')}")
            skip_backup = self.skip_backup_var.get()

            ThreadHelper.run_in_thread(
                target=self._do_upload_zip_work,
                args=(valid_zips, current_model, backup_dir, KNOWN_CONFIG_FILES, skip_backup),
                callback=lambda r: self.parent.after(0, lambda: self._upload_zip_finish(r, backup_dir)),
                error_callback=lambda e: self.parent.after(0, lambda: self._upload_zip_finish_error(e, backup_dir))
            )

        except Exception as e:
            # 恢复按钮（兜底）
            for btn in (getattr(self, "upload_zip_btn", None),
                        getattr(self, "upload_btn", None),
                        getattr(self, "export_selected_btn", None),
                        getattr(self, "export_folder_btn", None)):
                try:
                    if btn and self.ssh_service and self.ssh_service.is_connected:
                        btn.config(state=tk.NORMAL)
                except Exception:
                    pass
            messagebox.showerror("上传失败", f"上传压缩包并解压出错: {str(e)}")
            self.logger(f"上传压缩包并解压失败: {str(e)}")

    def _do_upload_zip_work(self, valid_zips, current_model, backup_dir, KNOWN_CONFIG_FILES,
                            skip_backup):
        """子线程：上传压缩包并解压的所有 SSH/SFTP 操作，不直接操作 UI"""
        success_count = 0
        fail_count = 0
        backup_list = []
        file_dispatch = []
        upload_dest_dirs = []
        backed_up_dirs = set()
        temp_extract_dirs = []
        temp_zip_paths = []

        try:
            for idx, local_zip in enumerate(valid_zips, 1):
                zip_name = os.path.basename(local_zip)
                self.logger(f"[UploadZip] [{idx}/{len(valid_zips)}] 处理: {zip_name}")

                # ---- 步骤1：上传 zip 到远端 /tmp（重命名为ASCII名避免中文乱码，zip内容保持不变） ----
                ts_ms = int(time.time() * 1000)
                remote_tmp = f"/tmp/robo_upload_{ts_ms}_{idx}.zip"
                self.logger(f"[UploadZip] 上传压缩包 -> 远端: {remote_tmp}（已重命名，内容不变）")
                self.ssh_service.upload_file(local_zip, remote_tmp)
                temp_zip_paths.append(remote_tmp)
                self.logger(f"[UploadZip] 上传完成")

                # ---- 步骤2：解压到临时目录 ----
                extract_dir = f"/tmp/robo_extract_{ts_ms}_{idx}"
                self.logger(f"[UploadZip] 解压 {zip_name} -> 临时目录: {extract_dir}")
                self.ssh_service.unzip_to_directory(remote_tmp, extract_dir, overwrite=True)
                temp_extract_dirs.append(extract_dir)

                # ---- 步骤3：检测系统路径 + 检测 hard/HRCPS 文件夹 + 列出 .hard 文件 basename ----
                # 说明：不在 Python 侧接触中文路径，所有文件操作在 shell 侧用 find + 原始 basename 完成
                detect_script = (
                    f"cd '{extract_dir}' || exit 1; "
                    f"if [ -d '/usr/local/RobotOS/home/RobotOS/HRCPS' ]; then "
                    f"  echo 'PATH|/usr/local/RobotOS/home/RobotOS/HRCPS/hard|/usr/local/RobotOS/home/RobotOS/etc/HRCPS'; "
                    f"elif [ -d '/usr/local/bin/Robot/HRCPS' ]; then "
                    f"  echo 'PATH|/usr/local/bin/Robot/HRCPS/hard|/usr/local/etc/HRCPS'; "
                    f"else echo 'PATH|/usr/local/bin/Robot/HRCPS/hard|/usr/local/etc/HRCPS'; fi; "
                    f"find . -type d -name 'hard' -print -quit | grep -q . && echo 'FOLDER|hard'; "
                    f"find . -type d -name 'HRCPS' -print -quit | grep -q . && echo 'FOLDER|HRCPS'; "
                    f"find . -type f -name '*.hard' -exec basename {{}} \\; | sort -u | while read -r _b; do "
                    f"  echo \"HARD|$_b\"; "
                    f"done"
                )
                det_out, det_err, det_code = self.ssh_service.execute_command(detect_script)
                if det_code != 0:
                    raise RuntimeError(f"检测系统路径失败: {(det_err or det_out or '').strip()}")

                # 解析 PATH / FOLDER / HARD 行
                HARD_DEST_DIR = "/usr/local/bin/Robot/HRCPS/hard"
                HRCPS_DEST_DIR = "/usr/local/etc/HRCPS"
                hard_basenames = []
                has_hard_folder = False
                has_hrcps_folder = False
                for line in (det_out or "").split('\n'):
                    line = line.strip()
                    if line.startswith("PATH|"):
                        parts = line.split("|")
                        if len(parts) >= 3:
                            HARD_DEST_DIR = parts[1]
                            HRCPS_DEST_DIR = parts[2]
                    elif line.startswith("FOLDER|hard"):
                        has_hard_folder = True
                    elif line.startswith("FOLDER|HRCPS"):
                        has_hrcps_folder = True
                    elif line.startswith("HARD|"):
                        hard_basenames.append(line[5:])
                self.logger(f"[UploadZip] 系统路径: HARD={HARD_DEST_DIR}, HRCPS={HRCPS_DEST_DIR}")
                self.logger(f"[UploadZip] 压缩包内文件夹: hard={'是' if has_hard_folder else '否'}, HRCPS={'是' if has_hrcps_folder else '否'}")
                self.logger(f"[UploadZip] 压缩包内 .hard 文件: {hard_basenames or '无'}")

                # ---- 步骤4：根据模型名选择目标 .hard 文件（有 hard 文件夹时跳过，文件夹优先） ----
                chosen_hard = None
                if hard_basenames and not has_hard_folder:
                    chosen_hard = self._select_hard_for_model(hard_basenames, current_model)
                    if chosen_hard:
                        self.logger(f"[UploadZip] 按模型 '{current_model}' 匹配到 .hard 文件: {chosen_hard}")
                    else:
                        self.logger(f"[UploadZip] 未找到与模型 '{current_model}' 匹配的 .hard 文件，跳过 hard 替换")

                if skip_backup:
                    self.logger("[UploadZip] 用户已勾选『跳过备份(不压缩)』，不生成备份")

                _system_dirs = ("/usr", "/opt", "/etc", "/var", "/root",
                                "/bin", "/sbin", "/lib", "/lib64")
                def _is_system_path(p: str) -> bool:
                    norm = (p or "").rstrip("/")
                    return norm.startswith(_system_dirs) or norm == "" or norm == "/"

                def _run(cmd, sudo_on=False):
                    return self.ssh_service.execute_command_with_sudo_fallback(
                        cmd, sudo_on=sudo_on)

                def _do_local_dir_backup(remote_dir, sub_dir_name):
                    if skip_backup or not remote_dir:
                        return
                    norm = posixpath.normpath(remote_dir)
                    if norm in backed_up_dirs:
                        return
                    try:
                        local_tar = self._backup_directory_to_local(
                            norm, os.path.join(backup_dir, sub_dir_name))
                        backup_list.append(local_tar)
                        backed_up_dirs.add(norm)
                    except Exception as e:
                        self.logger(f"[Backup] ⚠ 目录备份失败(不阻塞): {norm}: {e}")

                if has_hard_folder or chosen_hard:
                    _do_local_dir_backup(HARD_DEST_DIR, "hard")
                _do_local_dir_backup(HRCPS_DEST_DIR, "HRCPS")

                # ---- 步骤6：shell 侧替换（文件夹优先整目录替换，无文件夹时退回逐文件替换） ----
                # 有 hard 文件夹 → 整目录替换 HARD_DEST_DIR；有 HRCPS 文件夹 → 整目录替换 HRCPS_DEST_DIR
                # 无文件夹时 → find 按 basename 精确定位，cp -a 覆盖写入不删除
                _known_list = " ".join(KNOWN_CONFIG_FILES)
                # hard 文件夹整目录替换段
                _hard_folder_seg = (
                    f"_src=$(find . -type d -name 'hard' -print -quit); "
                    f"if [ -n \"$_src\" ]; then "
                    f"  rm -rf '{HARD_DEST_DIR}' && mkdir -p '{HARD_DEST_DIR}' && "
                    f"  cp -a \"$_src\"/. '{HARD_DEST_DIR}/' && chmod -R 777 '{HARD_DEST_DIR}'; "
                    f"  echo \"DONE|folder|hard|{HARD_DEST_DIR}\"; "
                    f"fi; "
                ) if has_hard_folder else ""
                # HRCPS 文件夹整目录替换段
                _hrcps_folder_seg = (
                    f"_src=$(find . -type d -name 'HRCPS' -print -quit); "
                    f"if [ -n \"$_src\" ]; then "
                    f"  rm -rf '{HRCPS_DEST_DIR}' && mkdir -p '{HRCPS_DEST_DIR}' && "
                    f"  cp -a \"$_src\"/. '{HRCPS_DEST_DIR}/' && chmod -R 777 '{HRCPS_DEST_DIR}'; "
                    f"  echo \"DONE|folder|HRCPS|{HRCPS_DEST_DIR}\"; "
                    f"fi; "
                ) if has_hrcps_folder else ""
                # 单个 .hard 文件替换段（仅无 hard 文件夹时执行）
                _hard_file_seg = ""
                if chosen_hard and not has_hard_folder:
                    _hard_file_seg = (
                        f"_f=$(find . -type f -name '{chosen_hard}' -print -quit); "
                        f"if [ -n \"$_f\" ]; then "
                        f"  mkdir -p '{HARD_DEST_DIR}' && "
                        f"  cp -a \"$_f\" '{HARD_DEST_DIR}/' && chmod 777 '{HARD_DEST_DIR}/{chosen_hard}' 2>/dev/null; "
                        f"  echo \"DONE|hard|{chosen_hard}|{HARD_DEST_DIR}\"; "
                        f"fi; "
                    )
                # 已知配置文件替换段（仅无 HRCPS 文件夹时执行）
                _config_seg = "" if has_hrcps_folder else (
                    f"for _name in {_known_list}; do "
                    f"  _f=$(find . -type f -name \"$_name\" -print -quit); "
                    f"  if [ -n \"$_f\" ]; then "
                    f"    mkdir -p '{HRCPS_DEST_DIR}' && "
                    f"    cp -a \"$_f\" '{HRCPS_DEST_DIR}/' && chmod 777 '{HRCPS_DEST_DIR}/'\"$_name\" 2>/dev/null; "
                    f"    echo \"DONE|config|$_name|{HRCPS_DEST_DIR}\"; "
                    f"  fi; "
                    f"done; "
                )
                batch_script = (
                    f"cd '{extract_dir}' || exit 1; "
                    f"{_hard_folder_seg}"
                    f"{_hrcps_folder_seg}"
                    f"{_hard_file_seg}"
                    f"{_config_seg}"
                )
                sudo_on = (_is_system_path(HARD_DEST_DIR) or _is_system_path(HRCPS_DEST_DIR))
                cp_out, cp_err, cp_code = _run(batch_script, sudo_on=sudo_on)
                if cp_code != 0:
                    raise RuntimeError(f"批量替换失败: {(cp_err or cp_out or '').strip()[-400:]}")

                # 解析 DONE 行，记录成功条目
                done_count = 0
                for line in (cp_out or "").split('\n'):
                    line = line.strip()
                    if line.startswith("DONE|"):
                        parts = line.split("|")
                        if len(parts) >= 4:
                            cat, fname, dest = parts[1], parts[2], parts[3]
                            done_count += 1
                            upload_dest_dirs.append(dest.rstrip("/"))
                            if cat == "folder":
                                self.logger(f"[UploadZip] ✅ 已整目录替换: {fname}/ -> {dest}")
                            elif cat == "hard":
                                self.logger(f"[UploadZip] ✅ 已替换 hard: {fname} -> {dest}")
                            else:
                                self.logger(f"[UploadZip] ✅ 已替换配置: {fname} -> {dest}")
                            file_dispatch.append((zip_name, fname, dest))

                if done_count == 0:
                    self.logger(f"[UploadZip] ⚠ 压缩包内未找到可替换的配置文件或 hard 文件")
                else:
                    self.logger(f"[UploadZip] ✅ {zip_name} 处理成功 ({done_count} 个条目)")
                    success_count += 1

        except Exception as e:
            fail_count += 1
            self.logger(f"[UploadZip] ❌ 处理失败: {type(e).__name__}: {str(e)}")
        finally:
            # 清理临时解压目录
            for d in temp_extract_dirs:
                try:
                    clean_cmd = f"rm -rf {d}"
                    self.ssh_service.execute_command(clean_cmd)
                    self.logger(f"[UploadZip] 已清理临时目录: {d}")
                except Exception:
                    pass
            # 清理临时 zip
            for z in temp_zip_paths:
                try:
                    self.ssh_service.delete_file(z)
                except Exception:
                    pass

            # 上传完成后，导航到最后一个写入的目录（刷新在主线程回调中执行）

            if self.ssh_service.is_connected and upload_dest_dirs:
                _last_dest = upload_dest_dirs[-1]
                try:
                    self.ssh_service.change_directory(_last_dest)
                    self.logger(f"[UploadZip] 已切换到写入路径: {_last_dest}")
                except Exception as _e:
                    self.logger(f"[UploadZip] 切换路径失败 {_last_dest}: {_e}")

        return {
            'success': success_count,
            'fail': fail_count,
            'backup_list': backup_list,
            'file_dispatch': file_dispatch,
            'upload_dest_dirs': upload_dest_dirs,
            'total': len(valid_zips),
        }

    def _upload_zip_finish(self, result, backup_dir):
        """主线程：子线程完成后的 UI 清理"""
        connected = self.ssh_service and self.ssh_service.is_connected
        # 恢复按钮
        for btn in (self.upload_zip_btn, self.upload_btn,
                    self.export_selected_btn, self.export_folder_btn):
            btn.config(state=tk.NORMAL if connected else tk.DISABLED)
        # 刷新文件列表
        if connected:
            self._refresh_files()
        # 汇总
        success = result.get('success', 0)
        fail = result.get('fail', 0)
        total = result.get('total', 0)
        file_dispatch = result.get('file_dispatch', [])
        backup_list = result.get('backup_list', [])
        msg = f"处理完成（成功 {success}/{total}，失败 {fail}）\n"
        if file_dispatch:
            msg += "文件分配:\n"
            for zn, fn, td in file_dispatch:
                msg += f"  {fn} -> {td}\n"
        if backup_list:
            msg += f"本地备份目录: {backup_dir}\n"
        if fail:
            messagebox.showwarning("上传完成", msg + "\n请查看日志了解详情")
        else:
            messagebox.showinfo("上传成功", msg)
        self.logger("[UploadZip] ===== 上传压缩包并解压完成 =====")

    def _upload_zip_finish_error(self, error, backup_dir):
        """主线程：子线程异常时的 UI 处理"""
        connected = self.ssh_service and self.ssh_service.is_connected
        for btn in (getattr(self, "upload_zip_btn", None),
                    getattr(self, "upload_btn", None),
                    getattr(self, "export_selected_btn", None),
                    getattr(self, "export_folder_btn", None)):
            try:
                if btn and connected:
                    btn.config(state=tk.NORMAL)
            except Exception:
                pass
        messagebox.showerror("上传失败", f"上传压缩包并解压出错: {str(error)}")
        self.logger(f"上传压缩包并解压失败: {str(error)}")


    def _backup_remote_target_directory(self, target_dir: str, zip_basename: str,
                                        force_sudo_on: bool = False):
        """备份目标目录：打包为 备份_时间戳_<name>.zip 放到 /tmp；空目录则不备份

        返回远端备份 zip 路径；若目录为空或备份失败返回 None
        """
        try:
            # 判断目录是否有文件（不递归）
            items = self.ssh_service.list_files(target_dir)
            if not items:
                self.logger(f"[Backup] 目标目录为空: {target_dir}, 跳过备份")
                return None

            import datetime
            ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            stem = os.path.splitext(zip_basename)[0] or "backup"
            # 统一放 /tmp，避免写入系统目录（如 /usr/local）时 Permission denied
            backup_zip_dir = "/tmp"
            backup_name = f"备份_{ts}_{stem}.zip"
            backup_path = f"{backup_zip_dir.rstrip('/')}/{backup_name}"

            # parent_dir 是 target_dir 的父目录；从父目录里把 target_dir 的 basename 打包
            target_dir_norm = target_dir.rstrip("/")
            base = target_dir_norm.rsplit("/", 1)[-1] or ""
            p_dir = target_dir_norm.rsplit("/", 1)[0] or "/"

            if base:
                # -1 最快压缩（备份为目的不追求高压缩率，优先速度）
                cmd = f"cd {p_dir} && zip -r -1 {backup_path} {base}"
            else:
                # 根目录特殊（尽量避免）
                cmd = (
                    f"zip -r -1 {backup_path} / "
                    f"-x '/proc/*' -x '/sys/*' -x '/dev/*' -x '/tmp/*' -x '/run/*'"
                )
            self.logger(
                f"[Backup] 开始压缩备份 (仅该目录,不包含父目录) "
                f"{target_dir} -> {backup_path} [zip -1 快速压缩]")
            stdout, stderr, code = self.ssh_service.execute_command_with_sudo_fallback(
                cmd, sudo_on=force_sudo_on)
            if code != 0:
                err = (stderr or stdout or "").strip()[-300:]
                self.logger(f"[Backup] 备份失败(code={code}): {err}，继续上传解压")
                return None
            try:
                st = self.ssh_service.sftp.stat(backup_path)
                self.logger(
                    f"[Backup] ✅ 备份完成 (目录={target_dir}) -> "
                    f"{backup_path} ({st.st_size} bytes)")
            except Exception as e:
                self.logger(f"[Backup] 备份包校验失败(忽略): {str(e)}")
                return None
            return backup_path
        except Exception as e:
            self.logger(f"[Backup] 备份过程异常(忽略, 继续上传): {type(e).__name__}: {str(e)}")
            return None

    def _select_hard_for_model(self, hard_basenames, current_model):
        """从 .hard 文件 basename 列表中，根据模型名选择匹配的文件

        匹配优先级：
        1. 压缩包内只有一个 .hard 文件 → 直接使用
        2. 精确匹配 HR_{model}.hard
        3. 模型关键词匹配（config.get_model_filters）
        4. ModelHelper.should_show_file 智能匹配
        5. 以上均未命中 → 返回 None（跳过 hard 替换）

        basenames 为 ASCII 文件名，不涉及中文路径，可安全在 Python 侧处理。
        """
        if not hard_basenames:
            return None

        # 1. 仅一个 .hard 文件，直接使用
        if len(hard_basenames) == 1:
            return hard_basenames[0]

        if not current_model:
            # 多个但无模型信息，无法选择
            return None

        # 2. 精确匹配 HR_{model}.hard
        exact = f"HR_{current_model}.hard"
        for b in hard_basenames:
            if b == exact:
                return b

        # 3. 关键词匹配
        try:
            keywords = self.config.get_model_filters(current_model)
            for kw in keywords:
                for b in hard_basenames:
                    if kw and kw.lower() in b.lower():
                        return b
        except Exception:
            pass

        # 4. ModelHelper 智能匹配
        try:
            for b in hard_basenames:
                if ModelHelper.should_show_file(b, [], current_model=current_model):
                    return b
        except Exception:
            pass

        # 5. 无法匹配
        return None

    def _create_file_tree(self, parent):
        """创建文件树"""
        # 增加权限列和八进制权限列
        columns = ("文件名", "类型", "大小", "修改时间", "权限", "八进制")
        self.file_tree = ttk.Treeview(parent, columns=columns, show="tree headings", height=10)
        self.file_tree.heading("#0", text="☐ 全选", command=self._toggle_check_all)
        self.file_tree.column("#0", width=75, minwidth=65, stretch=False, anchor=tk.CENTER)
        
        # 设置列标题
        self.file_tree.heading("文件名", text="文件名")
        self.file_tree.heading("类型", text="类型")
        self.file_tree.heading("大小", text="大小")
        self.file_tree.heading("修改时间", text="修改时间")
        self.file_tree.heading("权限", text="权限")
        self.file_tree.heading("八进制", text="八进制")
        
        # 设置列宽度
        self.file_tree.column("文件名", width=200, anchor=tk.W)
        self.file_tree.column("类型", width=80, anchor=tk.CENTER)
        self.file_tree.column("大小", width=80, anchor=tk.CENTER)
        self.file_tree.column("修改时间", width=150, anchor=tk.CENTER)
        self.file_tree.column("权限", width=100, anchor=tk.CENTER)  # 如 "-rw-r--r--"
        self.file_tree.column("八进制", width=60, anchor=tk.CENTER)  # 如 "644"
        
        # 添加滚动条
        scrollbar = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=self.file_tree.yview)
        self.file_tree.configure(yscrollcommand=scrollbar.set)
        self.file_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        # 绑定事件
        self.file_tree.bind("<Double-1>", self._on_double_click)
        self.file_tree.bind("<Button-1>", self._on_check_click)
        self.file_tree.bind("<Button-3>", self._show_context_menu)
        
        # 添加右键菜单
        self._create_context_menu()

    def _update_check_all_heading(self):
        items = self.file_tree.get_children()
        all_checked = bool(items) and all(self.file_tree.item(item, "text") == "☑" for item in items)
        self.file_tree.heading("#0", text="☑ 全选" if all_checked else "☐ 全选")

    def _toggle_check_all(self):
        items = self.file_tree.get_children()
        check = not items or not all(self.file_tree.item(item, "text") == "☑" for item in items)
        for item in items:
            self.file_tree.item(item, text="☑" if check else "☐")
        self._update_check_all_heading()

    def _on_check_click(self, event):
        if self.file_tree.identify_region(event.x, event.y) != "tree":
            return
        item = self.file_tree.identify_row(event.y)
        if item:
            checked = self.file_tree.item(item, "text") == "☑"
            self.file_tree.item(item, text="☐" if checked else "☑")
            self._update_check_all_heading()
            return "break"

    def _create_context_menu(self):
        """创建右键菜单"""
        self.context_menu = tk.Menu(self.file_tree, tearoff=0)
        self.context_menu.add_command(label="编辑文件", command=self._menu_edit)
        self.context_menu.add_command(label="下载", command=self._menu_download)
        self.context_menu.add_command(label="删除", command=self._menu_delete)
        #self.context_menu.add_separator()
        #self.context_menu.add_command(label="查看权限", command=self._show_permissions)
        #self.context_menu.add_command(label="修改权限", command=self._change_permissions)

    def _show_permissions(self, event=None):
        """显示选中文件的详细权限信息"""
        selection = self.file_tree.selection()
        if not selection:
            messagebox.showinfo("提示", "请先选择一个文件")
            return
        
        item = selection[0]
        values = self.file_tree.item(item, 'values')
        filename = values[0]
        
        # 查找对应的 FileInfo 对象
        file_info = next((f for f in self.all_files if f.name == filename), None)
        if not file_info:
            return
        
        # 显示权限信息
        perm_info = f"""文件: {filename}
    类型: {'目录' if file_info.is_dir else '文件'}

    权限字符串: {file_info.permissions}
    八进制权限: {file_info.permission_octal}

    权限说明:
    - 所有者: {file_info.permissions[1:4]}
    - 所属组: {file_info.permissions[4:7]}  
    - 其他用户: {file_info.permissions[7:10]}

    是否777权限: {'✅ 是' if file_info.is_777() else '❌ 否'}"""
        
        messagebox.showinfo("文件权限", perm_info)

    def _change_permissions(self, event=None):
        """修改文件权限"""
        selection = self.file_tree.selection()
        if not selection:
            messagebox.showinfo("提示", "请先选择一个文件")
            return
        
        item = selection[0]
        values = self.file_tree.item(item, 'values')
        filename = values[0]
        
        # 创建权限修改对话框
        dialog = tk.Toplevel(self.parent)
        dialog.title(f"修改权限 - {filename}")
        dialog.geometry("300x250")
        dialog.transient(self.parent)
        dialog.grab_set()
        
        # 获取当前权限
        file_info = next((f for f in self.all_files if f.name == filename), None)
        current_perm = file_info.permission_octal if file_info else "644"
        
        ttk.Label(dialog, text=f"文件: {filename}", font=("Arial", 10, "bold")).pack(pady=10)
        
        # 权限输入框
        frame = ttk.Frame(dialog)
        frame.pack(pady=10)
        
        ttk.Label(frame, text="新权限 (三位八进制, 如 777):").pack()
        perm_var = tk.StringVar(value=current_perm)
        perm_entry = ttk.Entry(frame, textvariable=perm_var, width=10, justify='center')
        perm_entry.pack(pady=5)
        perm_entry.select_range(0, tk.END)
        
        # 预设按钮
        btn_frame = ttk.Frame(dialog)
        btn_frame.pack(pady=5)
        
        def set_perm(perm):
            perm_var.set(perm)
        
        ttk.Button(btn_frame, text="777", width=5, command=lambda: set_perm("777")).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="755", width=5, command=lambda: set_perm("755")).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="644", width=5, command=lambda: set_perm("644")).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="600", width=5, command=lambda: set_perm("600")).pack(side=tk.LEFT, padx=2)
        
        # 权限说明
        desc_frame = ttk.LabelFrame(dialog, text="权限说明", padding=5)
        desc_frame.pack(fill=tk.X, padx=10, pady=5)
        
        desc_text = """ 777: 所有人可读写执行
                        755: 所有者全权限，其他只读执行
                        644: 所有者读写，其他只读
                        600: 仅所有者读写"""
        ttk.Label(desc_frame, text=desc_text, justify=tk.LEFT).pack()
        
        # 确认按钮
        def do_change():
            new_perm = perm_var.get().strip()
            if not new_perm.isdigit() or len(new_perm) != 3:
                messagebox.showerror("错误", "请输入三位数字权限码")
                return
            
            try:
                self.logger(f"正在修改 {filename} 权限为 {new_perm}...")
                
                # 使用 chmod 修改权限
                mode = int(new_perm, 8)
                self.ssh_service.sftp.chmod(filename, mode)
                
                self.logger(f"✅ 权限修改成功: {filename} -> {new_perm}")
                messagebox.showinfo("成功", f"文件 {filename} 权限已修改为 {new_perm}")
                dialog.destroy()
                
                # 刷新文件列表
                self._refresh_files()
                
            except Exception as e:
                self.logger(f"❌ 权限修改失败: {str(e)}")
                messagebox.showerror("失败", f"权限修改失败: {str(e)}")

        ttk.Button(dialog, text="确认修改", command=do_change).pack(pady=10)

    def _menu_edit(self):
        """右键菜单：编辑文件"""
        selection = self.file_tree.selection()
        if selection:
            values = self.file_tree.item(selection[0], 'values')
            self._open_file_editor(values[0])

    def _menu_download(self):
        """右键菜单：下载文件"""
        selection = self.file_tree.selection()
        if selection:
            values = self.file_tree.item(selection[0], 'values')
            self._download_file(values[0], values[1])

    def _menu_delete(self):
        """右键菜单：删除文件"""
        selection = self.file_tree.selection()
        if selection:
            values = self.file_tree.item(selection[0], 'values')
            self._delete_file(values[0], values[1])
