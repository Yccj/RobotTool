import os
import re
import json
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
        """检测文件编码（统一 GBK/ANSI；仅 UTF-16 BOM 单独识别）"""
        try:
            with open(file_path, 'rb') as f:
                raw = f.read(4096)

            # UTF-16 BOM 单独识别
            if raw[:2] in (b'\xff\xfe', b'\xfe\xff'):
                return 'utf-16'

            # 其余统一 GBK/ANSI（UTF-8 BOM 在 decode_gbk 中剥离）
            return 'gbk'
        except:
            return 'gbk'

    @staticmethod
    def decode_gbk(raw: bytes, errors: str = 'ignore') -> str:
        """以 GBK/ANSI 解码字节数据，自动剥离开头的 UTF-8 BOM"""
        if raw[:3] == b'\xef\xbb\xbf':
            raw = raw[3:]
        return raw.decode('gbk', errors=errors)
    
    @staticmethod
    def create_temp_file(suffix='.txt') -> str:
        """创建临时文件"""
        temp_fd, temp_path = tempfile.mkstemp(suffix=suffix)
        os.close(temp_fd)
        return temp_path


class ModelHelper:
    """模型处理辅助类"""

    # hard文件常见命名模式：HR_<模型>.hard / <模型>.hard / HR_<模型>_xxx.hard
    HARD_NAME_PATTERNS = [
        re.compile(r'^HR_([A-Za-z0-9\-]+)(?:[_\.].*)?\.hard$', re.IGNORECASE),
        re.compile(r'^([A-Za-z0-9\-]+)(?:[_\.].*)?\.hard$', re.IGNORECASE),
    ]

    @staticmethod
    def extract_model_from_hrfile(content: str) -> Optional[str]:
        """从HRModel文件内容中提取模型类型"""
        match = re.search(r'"typealias"\s*:\s*"([^"]+)"', content)
        if match:
            return match.group(1)
        return None

    @staticmethod
    def extract_encode_type_from_hard(content: str) -> Optional[str]:
        """从hard文件内容中提取编码器类型(EncodeType)

        hard文件结构: {"HRC": {"Robot0": {"EncodeType": "3", ...}}}
        """
        try:
            data = json.loads(content)
            return str(data["HRC"]["Robot0"].get("EncodeType", ""))
        except Exception:
            # JSON解析失败时退化为正则匹配
            match = re.search(r'"EncodeType"\s*:\s*"([^"]+)"', content)
            if match:
                return match.group(1)
            return None

    @staticmethod
    def extract_model_from_hard_name(filename: str) -> Optional[str]:
        """从hard文件名中尝试提取模型标识

        例如：
          HR_E05-L.hard      -> E05-L
          HR_E05_v2.hard     -> E05
          S20-1300.hard      -> S20-1300
          HR_S30_RevB.hard   -> S30
        """
        if not filename.lower().endswith('.hard'):
            return None
        for pat in ModelHelper.HARD_NAME_PATTERNS:
            m = pat.match(filename)
            if m:
                return m.group(1)
        return None

    @staticmethod
    def _model_keywords_match(model: str, text: str) -> bool:
        """判断模型关键词是否出现在文本中，支持变体匹配

        例如 model=E05-L 命中: E05-L, E05L, E05_L, E05
             model=S20-1300 命中: S20-1300, S201300, S20
        """
        if not model:
            return False
        model_l = model.lower()
        text_l = text.lower()
        # 直接命中
        if model_l in text_l:
            return True
        # 去连字符/下划线后命中（E05-L -> e05l）
        model_compact = re.sub(r'[\-_\s]', '', model_l)
        text_compact = re.sub(r'[\-_\s]', '', text_l)
        if model_compact and model_compact in text_compact:
            return True
        # 仅前缀部分（E05-L -> e05, S20-1300 -> s20）
        prefix = re.split(r'[\-_\s]', model_l, 1)[0]
        if prefix and prefix != model_l and prefix in text_l:
            return True
        return False

    @staticmethod
    def should_show_file(filename: str, filters: List[str],
                         current_model: Optional[str] = None) -> bool:
        """检查文件是否应该显示（针对hard文件做模型智能匹配）

        注意：此方法用于"已启用筛选"的场景。未启用筛选时应直接显示全部。

        优先级：
        1) 配置的 filters 关键词命中 -> 显示
        2) 若当前有模型 current_model，且文件是 .hard：
           - 智能匹配模型名命中 -> 显示
           - 不命中 -> 隐藏（启用筛选模式下强制隐藏不匹配的hard文件）
        3) 其他文件（非.hard或无current_model）：
           - filters为空 -> 显示
           - filters非空但未命中关键词 -> 隐藏
        """
        is_hard = filename.lower().endswith('.hard')
        filename_lower = filename.lower()

        # 1) 先按配置的 filters 做关键词匹配
        if filters:
            for filter_text in filters:
                if filter_text and filter_text.lower() in filename_lower:
                    return True

        # 2) 如果有 current_model，且是 .hard 文件 -> 智能匹配模型名（强制）
        if current_model and is_hard:
            # 直接匹配文件名
            if ModelHelper._model_keywords_match(current_model, filename):
                return True
            # 从hard文件名提取模型标识后再匹配（双向匹配）
            extracted = ModelHelper.extract_model_from_hard_name(filename)
            if extracted:
                if ModelHelper._model_keywords_match(current_model, extracted) or \
                   ModelHelper._model_keywords_match(extracted, current_model):
                    return True
            # 启用筛选模式下，不匹配的hard文件隐藏
            return False

        # 3) 默认：没有filters就显示，有filters说明没命中关键词 -> 隐藏
        return not filters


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