import os
import re
import tempfile
from typing import List, Optional, Callable
from datetime import datetime


class Logger:
    """日志管理器"""
    def __init__(self, log_callback: Optional[Callable] = None):
        self.log_callback = log_callback
        self.logs = []
    
    def log(self, message: str) -> None:
        """记录日志"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_message = f"[{timestamp}] {message}"
        
        self.logs.append(log_message)
        
        if self.log_callback:
            self.log_callback(log_message)
        else:
            print(log_message)
    
    def get_logs(self) -> List[str]:
        """获取所有日志"""
        return self.logs
    
    def clear(self) -> None:
        """清空日志"""
        self.logs.clear()
    
    def export(self, filepath: str) -> bool:
        """导出日志到文件"""
        try:
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write("\n".join(self.logs))
            return True
        except Exception as e:
            print(f"导出日志失败: {e}")
            return False


class FileHelper:
    """文件操作辅助类"""
    
    @staticmethod
    def format_size(size_bytes: int) -> str:
        """格式化文件大小"""
        if size_bytes < 1024:
            return f"{size_bytes} B"
        elif size_bytes < 1024 * 1024:
            return f"{size_bytes / 1024:.1f} KB"
        elif size_bytes < 1024 * 1024 * 1024:
            return f"{size_bytes / (1024 * 1024):.1f} MB"
        else:
            return f"{size_bytes / (1024 * 1024 * 1024):.1f} GB"
    
    @staticmethod
    def format_datetime(dt: datetime) -> str:
        """格式化日期时间"""
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    
    @staticmethod
    def detect_encoding(file_path: str) -> str:
        """检测文件编码"""
        try:
            with open(file_path, 'rb') as f:
                raw = f.read(4096)
            
            encodings = ['utf-8-sig', 'utf-8', 'gbk', 'gb2312', 'utf-16', 'ascii']
            
            for encoding in encodings:
                try:
                    raw.decode(encoding)
                    return encoding
                except UnicodeDecodeError:
                    continue
            
            return 'utf-8'
        except:
            return 'utf-8'
    
    @staticmethod
    def create_temp_file(suffix='.txt') -> str:
        """创建临时文件"""
        temp_fd, temp_path = tempfile.mkstemp(suffix=suffix)
        os.close(temp_fd)
        return temp_path


class ModelHelper:
    """模型处理辅助类"""
    
    @staticmethod
    def extract_model_from_hrfile(content: str) -> Optional[str]:
        """从HRModel文件内容中提取模型类型"""
        match = re.search(r'"typealias"\s*:\s*"([^"]+)"', content)
        if match:
            return match.group(1)
        return None
    
    @staticmethod
    def should_show_file(filename: str, filters: List[str]) -> bool:
        """检查文件是否应该显示"""
        if not filters:
            return True
        
        filename_lower = filename.lower()
        
        for filter_text in filters:
            if filter_text and filter_text.lower() in filename_lower:
                return True
        
        return False


class ThreadHelper:
    """线程处理辅助类"""
    
    @staticmethod
    def run_in_thread(target: Callable, args: tuple = (), kwargs: dict = None,
                      callback: Callable = None, error_callback: Callable = None):
        """在子线程中运行函数"""
        import threading
        
        def wrapper():
            try:
                result = target(*args, **(kwargs or {}))
                if callback:
                    callback(result)
            except Exception as e:
                if error_callback:
                    error_callback(e)
                else:
                    import traceback
                    traceback.print_exc()
        
        thread = threading.Thread(target=wrapper)
        thread.daemon = True
        thread.start()
        return thread