import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import os
import tempfile


class FileEditorDialog:
    """文件编辑对话框"""
    def __init__(self, parent, sftp, filename, on_save_callback=None, logger=None):
        self.parent = parent
        self.sftp = sftp
        self.filename = filename
        self.on_save_callback = on_save_callback
        self.logger = logger
        self.temp_file = None
        self.encoding = "gbk"
        
        self._create_dialog()
        self._load_file()
    
    def _create_dialog(self):
        """创建对话框界面"""
        self.dialog = tk.Toplevel(self.parent)
        self.dialog.title(f"编辑文件 - {self.filename}")
        self.dialog.geometry("800x600")
        
        # 设置模态窗口
        self.dialog.transient(self.parent)
        self.dialog.grab_set()
        
        # 创建主框架
        main_frame = ttk.Frame(self.dialog, padding=10)
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # 标题
        self._create_title_frame(main_frame)
        
        # 文本编辑区域
        self._create_text_frame(main_frame)
        
        # 按钮框架
        self._create_button_frame(main_frame)
        
        # 状态栏
        self._create_status_bar(main_frame)
        
        # 居中窗口
        self._center_window()
    
    def _create_title_frame(self, parent):
        """创建标题框架"""
        title_frame = ttk.Frame(parent)
        title_frame.pack(fill=tk.X, pady=(0, 10))
        
        ttk.Label(title_frame, text=f"正在编辑: {self.filename}", 
                 font=("Arial", 12, "bold")).pack(side=tk.LEFT)
        
        # 编码选择
        encoding_frame = ttk.Frame(title_frame)
        encoding_frame.pack(side=tk.RIGHT)
        
        ttk.Label(encoding_frame, text="编码:").pack(side=tk.LEFT)
        self.encoding_var = tk.StringVar(value="gbk")
        encoding_combo = ttk.Combobox(encoding_frame, textvariable=self.encoding_var,
                                     values=["gbk", "gb2312", "utf-8", "utf-16", "ascii"],
                                     state="readonly", width=10)
        encoding_combo.pack(side=tk.LEFT, padx=(5, 0))
        encoding_combo.bind("<<ComboboxSelected>>", self._on_encoding_changed)
    
    def _create_text_frame(self, parent):
        """创建文本编辑框架"""
        text_frame = ttk.Frame(parent)
        text_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        
        # 添加行号
        self.line_numbers = tk.Text(text_frame, width=4, padx=5, pady=5,
                                   takefocus=0, border=0, background='lightgray',
                                   state='disabled')
        self.line_numbers.pack(side=tk.LEFT, fill=tk.Y)
        
        # 主文本编辑器
        self.text_editor = scrolledtext.ScrolledText(text_frame, wrap=tk.WORD,
                                                    undo=True, maxundo=-1)
        self.text_editor.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        # 绑定事件
        self.text_editor.bind("<KeyRelease>", self._update_line_numbers)
        self.text_editor.bind("<MouseWheel>", self._sync_scroll)
        self.text_editor.bind("<Button-4>", self._sync_scroll)
        self.text_editor.bind("<Button-5>", self._sync_scroll)
    
    def _create_button_frame(self, parent):
        """创建按钮框架"""
        button_frame = ttk.Frame(parent)
        button_frame.pack(fill=tk.X)
        
        ttk.Button(button_frame, text="保存", command=self._save_file,
                  width=10).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="另存为", command=self._save_as,
                  width=10).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="取消", command=self.dialog.destroy,
                  width=10).pack(side=tk.RIGHT, padx=5)
    
    def _create_status_bar(self, parent):
        """创建状态栏"""
        self.status_var = tk.StringVar(value="正在加载文件...")
        status_bar = ttk.Label(parent, textvariable=self.status_var,
                              relief=tk.SUNKEN, anchor=tk.W)
        status_bar.pack(side=tk.BOTTOM, fill=tk.X, pady=(5, 0))
    
    def _center_window(self):
        """居中显示窗口"""
        self.dialog.update_idletasks()
        width = self.dialog.winfo_width()
        height = self.dialog.winfo_height()
        x = (self.dialog.winfo_screenwidth() // 2) - (width // 2)
        y = (self.dialog.winfo_screenheight() // 2) - (height // 2)
        self.dialog.geometry(f'{width}x{height}+{x}+{y}')
    
    def _load_file(self):
        """加载文件内容"""
        try:
            # 下载文件到临时位置
            temp_fd, temp_path = tempfile.mkstemp(suffix='.txt')
            os.close(temp_fd)
            self.temp_file = temp_path
            
            # 下载文件
            self.sftp.get(self.filename, temp_path)
            
            # 尝试检测编码
            self.encoding = self._detect_encoding(temp_path)
            self.encoding_var.set(self.encoding)
            
            # 读取文件内容（GBK 剥离 UTF-8 BOM；UTF-16 直接解码）
            with open(temp_path, 'rb') as f:
                raw = f.read()
            if self.encoding == 'utf-16':
                content = raw.decode('utf-16', errors='replace')
            else:
                if raw[:3] == b'\xef\xbb\xbf':
                    raw = raw[3:]
                content = raw.decode('gbk', errors='replace')
            
            # 显示内容
            self.text_editor.delete(1.0, tk.END)
            self.text_editor.insert(1.0, content)
            
            # 更新行号
            self._update_line_numbers()
            
            self.status_var.set(f"文件加载完成，编码: {self.encoding}")
            self._log(f"打开文件编辑器: {self.filename}")
            
        except Exception as e:
            self.status_var.set(f"加载文件失败: {str(e)}")
            messagebox.showerror("加载失败", f"无法加载文件: {str(e)}")
            self._log(f"加载文件失败: {str(e)}")
    
    def _detect_encoding(self, file_path):
        """检测文件编码（统一 GBK/ANSI；仅 UTF-16 单独识别）"""
        try:
            from utils import FileHelper
            return FileHelper.detect_encoding(file_path)
        except:
            return 'gbk'
    
    def _save_file(self):
        """保存文件"""
        try:
            # 获取编辑器内容
            content = self.text_editor.get(1.0, tk.END)

            # 保存到临时文件（按所选编码写入，不产生 BOM）
            encoding = self.encoding_var.get()
            with open(self.temp_file, 'w', encoding=encoding, errors='replace') as f:
                f.write(content)
            
            # 上传到服务器
            self.sftp.put(self.temp_file, self.filename)
            
            self.status_var.set("文件保存成功")
            self._log(f"文件保存成功: {self.filename}")
            
            # 调用保存回调
            if self.on_save_callback:
                self.on_save_callback()
            
            messagebox.showinfo("保存成功", f"文件 {self.filename} 已成功保存")
            
        except Exception as e:
            self.status_var.set(f"保存失败: {str(e)}")
            messagebox.showerror("保存失败", f"无法保存文件: {str(e)}")
            self._log(f"保存文件失败: {str(e)}")
    
    def _save_as(self):
        """另存为"""
        try:
            # 选择保存路径
            save_path = filedialog.asksaveasfilename(
                title="另存为",
                initialfile=self.filename,
                defaultextension=".txt"
            )
            if not save_path:
                return
            
            # 获取编辑器内容
            content = self.text_editor.get(1.0, tk.END)
            
            # 保存到本地（按所选编码写入，不产生 BOM）
            encoding = self.encoding_var.get()
            with open(save_path, 'w', encoding=encoding, errors='replace') as f:
                f.write(content)
            
            self.status_var.set(f"文件已另存为: {save_path}")
            messagebox.showinfo("保存成功", f"文件已保存到: {save_path}")
            self._log(f"文件另存为: {save_path}")
            
        except Exception as e:
            self.status_var.set(f"另存失败: {str(e)}")
            messagebox.showerror("保存失败", f"无法保存文件: {str(e)}")
    
    def _on_encoding_changed(self, event=None):
        """编码改变事件"""
        try:
            encoding = self.encoding_var.get()
            if self.temp_file and os.path.exists(self.temp_file):
                with open(self.temp_file, 'rb') as f:
                    raw = f.read()
                # GBK 系列剥离 UTF-8 BOM
                if encoding in ('gbk', 'gb2312') and raw[:3] == b'\xef\xbb\xbf':
                    raw = raw[3:]
                content = raw.decode(encoding, errors='replace')

                self.text_editor.delete(1.0, tk.END)
                self.text_editor.insert(1.0, content)
                self._update_line_numbers()

                self.status_var.set(f"编码已切换为: {encoding}")
        except Exception as e:
            messagebox.showerror("编码切换失败", f"无法使用编码 {encoding}: {str(e)}")
    
    def _update_line_numbers(self, event=None):
        """更新行号"""
        line_count = int(self.text_editor.index('end-1c').split('.')[0])
        
        self.line_numbers.config(state='normal')
        self.line_numbers.delete(1.0, tk.END)
        
        for i in range(1, line_count + 1):
            self.line_numbers.insert(tk.END, f'{i}\n')
        
        self.line_numbers.config(state='disabled')
        
        # 同步滚动
        self.line_numbers.yview_moveto(self.text_editor.yview()[0])
    
    def _sync_scroll(self, *args):
        """同步滚动"""
        self.line_numbers.yview_moveto(self.text_editor.yview()[0])
    
    def _log(self, message):
        """记录日志"""
        if self.logger:
            if callable(self.logger):
                self.logger(message)
    
    def __del__(self):
        """清理临时文件"""
        if self.temp_file and os.path.exists(self.temp_file):
            try:
                os.unlink(self.temp_file)
            except:
                pass
            