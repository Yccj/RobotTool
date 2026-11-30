import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext


class LogArea:
    """日志区域"""
    def __init__(self, parent, logger):
        self.parent = parent
        self.logger = logger
        
        self._create_widgets()
    
    def _create_widgets(self):
        """创建界面组件"""
        log_frame = ttk.LabelFrame(self.parent, text="操作日志", padding=10)
        log_frame.pack(fill=tk.BOTH, expand=True)
        
        # 日志文本框
        self.log_text = scrolledtext.ScrolledText(log_frame, wrap=tk.WORD, height=8)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        # 日志按钮
        log_btn_frame = ttk.Frame(log_frame)
        log_btn_frame.pack(side=tk.BOTTOM, fill=tk.X, pady=(5, 0))
        
        clear_log_btn = ttk.Button(log_btn_frame, text="清空日志", command=self.clear_log)
        clear_log_btn.pack(side=tk.LEFT, padx=5)
        
        export_log_btn = ttk.Button(log_btn_frame, text="导出日志", command=self.export_log)
        export_log_btn.pack(side=tk.LEFT, padx=5)
    
    def append_log(self, message):
        """添加日志（线程安全：非主线程调用时经 after 转发到主线程）"""
        def _do():
            try:
                self.log_text.insert(tk.END, message + "\n")
                self.log_text.see(tk.END)
                if threading.current_thread() is threading.main_thread():
                    self.log_text.update_idletasks()
            except Exception:
                pass

        if threading.current_thread() is threading.main_thread():
            _do()
        else:
            try:
                self.log_text.after(0, _do)
            except Exception:
                pass
    
    def clear_log(self):
        """清空日志"""
        self.log_text.delete(1.0, tk.END)
        self.logger.clear()
        self.append_log("[日志已清空]")
    
    def export_log(self):
        """导出日志"""
        try:
            file_path = filedialog.asksaveasfilename(
                title="保存日志",
                defaultextension=".txt",
                filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")]
            )
            if not file_path:
                return
            
            log_content = self.log_text.get(1.0, tk.END)
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(log_content)
            
            messagebox.showinfo("导出成功", f"日志已成功导出到: {file_path}")
            
        except Exception as e:
            messagebox.showerror("导出失败", f"导出日志时出错: {str(e)}")