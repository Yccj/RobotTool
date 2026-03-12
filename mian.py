#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
机械臂工具集 - 主程序入口
"""

import tkinter as tk
import sys
import traceback

from ui.main_window import BackupTool


def main():
    """主函数"""
    try:
        root = tk.Tk()
        app = BackupTool(root)
        root.mainloop()
    except Exception as e:
        print(f"程序启动失败: {e}")
        traceback.print_exc()
        input("按Enter键退出...")


if __name__ == "__main__":
    main()
    