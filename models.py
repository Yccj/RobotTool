from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class FileInfo:
    """文件信息数据类"""
    name: str
    path: str
    is_dir: bool
    size: int
    size_str: str
    mtime: datetime
    mtime_str: str
    
    @classmethod
    def from_stat(cls, name: str, stat, is_dir: bool = None):
        """从stat对象创建FileInfo"""
        if is_dir is None:
            is_dir = stat.st_mode & 0o40000
        
        # 格式化大小
        size = stat.st_size
        if size < 1024:
            size_str = f"{size} B"
        elif size < 1024 * 1024:
            size_str = f"{size / 1024:.1f} KB"
        else:
            size_str = f"{size / (1024 * 1024):.1f} MB"
        
        # 格式化修改时间
        mtime = datetime.fromtimestamp(stat.st_mtime)
        mtime_str = mtime.strftime("%Y-%m-%d %H:%M:%S")
        
        return cls(
            name=name,
            path=name,
            is_dir=is_dir,
            size=size,
            size_str=size_str,
            mtime=mtime,
            mtime_str=mtime_str
        )
    
    def to_display_tuple(self):
        """转换为显示用的元组"""
        item_type = "目录" if self.is_dir else "文件"
        return (self.name, item_type, self.size_str, self.mtime_str)


@dataclass
class ServerConnection:
    """服务器连接信息"""
    name: str
    address: str
    username: str
    port: int
    password: str
    is_connected: bool = False
    current_path: str = ""
    
    @classmethod
    def from_config(cls, config: dict):
        """从配置创建"""
        return cls(
            name=config.get("name", ""),
            address=config.get("address", ""),
            username=config.get("username", "hans"),
            port=config.get("port", 22),
            password=config.get("password", "hans")
        )
    
    def to_config(self) -> dict:
        """转换为配置字典"""
        return {
            "name": self.name,
            "address": self.address,
            "username": self.username,
            "port": self.port,
            "password": self.password
        }


class LogEntry:
    """日志条目"""
    def __init__(self, message: str):
        self.timestamp = datetime.now()
        self.message = message
        self.formatted = f"[{self.timestamp.strftime('%H:%M:%S')}] {message}"
    
    def __str__(self):
        return self.formatted