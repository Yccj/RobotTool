import tkinter as tk
from tkinter import ttk, scrolledtext
import json


class FilterConfigDialog:
    """筛选配置对话框"""
    def __init__(self, parent, config, on_save=None):
        self.parent = parent
        self.config = config
        self.on_save = on_save
        
        self._create_dialog()
    
    def _create_dialog(self):
        """创建对话框"""
        self.dialog = tk.Toplevel(self.parent)
        self.dialog.title("模型筛选配置")
        self.dialog.geometry("500x400")
        self.dialog.transient(self.parent)
        self.dialog.grab_set()
        
        # 创建主框架
        main_frame = ttk.Frame(self.dialog, padding=20)
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # 标题
        ttk.Label(main_frame, text="模型筛选配置", 
                 font=("Arial", 14, "bold")).pack(pady=(0, 20))
        
        # 说明文字
        info_text = """模型筛选功能可以根据当前连接的机械臂模型自动筛选相应的hard文件。

例如：
- 模型 E05-L: 筛选包含 "E05-L" 或 "E05" 的文件
- 模型 E10-S: 筛选包含 "E10-S" 或 "E10" 的文件

可以在下方编辑各模型的筛选关键词。"""
        
        ttk.Label(main_frame, text=info_text, wraplength=450, justify=tk.LEFT).pack(pady=(0, 20))
        
        # 模型筛选配置显示
        config_frame = ttk.LabelFrame(main_frame, text="当前筛选配置", padding=10)
        config_frame.pack(fill=tk.BOTH, expand=True)
        
        # 获取当前配置
        model_filters = self.config.get_model_filters_config()
        
        # 创建文本框显示配置
        self.config_text = scrolledtext.ScrolledText(config_frame, height=10, wrap=tk.WORD)
        self.config_text.pack(fill=tk.BOTH, expand=True)
        
        # 格式化显示配置
        config_str = json.dumps(model_filters, indent=4, ensure_ascii=False)
        self.config_text.insert(1.0, config_str)
        
        # 按钮框架
        button_frame = ttk.Frame(main_frame)
        button_frame.pack(fill=tk.X, pady=10)
        
        ttk.Button(button_frame, text="确定", command=self.dialog.destroy, width=10).pack()