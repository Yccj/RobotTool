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
    permissions: str = ""  # 新增：文件权限字符串，如 "-rw-r--r--"
    permission_octal: str = ""  # 新增：八进制权限，如 "644"
    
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
        
        # 解析权限
        mode = stat.st_mode
        perms = cls._mode_to_str(mode)
        perm_octal = cls._mode_to_octal(mode)
        
        return cls(
            name=name,
            path=name,
            is_dir=is_dir,
            size=size,
            size_str=size_str,
            mtime=mtime,
            mtime_str=mtime_str,
            permissions=perms,
            permission_octal=perm_octal
        )
    
    @staticmethod
    def _mode_to_str(mode):
        """将文件模式转换为权限字符串（如 -rw-r--r--）"""
        perms = ""
        
        # 文件类型
        if mode & 0o40000:  # 目录
            perms += "d"
        elif mode & 0o100000:  # 普通文件
            perms += "-"
        elif mode & 0o120000:  # 符号链接
            perms += "l"
        else:
            perms += "?"
        
        # 所有者权限
        perms += "r" if (mode & 0o400) else "-"
        perms += "w" if (mode & 0o200) else "-"
        perms += "x" if (mode & 0o100) else "-"
        
        # 组权限
        perms += "r" if (mode & 0o40) else "-"
        perms += "w" if (mode & 0o20) else "-"
        perms += "x" if (mode & 0o10) else "-"
        
        # 其他用户权限
        perms += "r" if (mode & 0o4) else "-"
        perms += "w" if (mode & 0o2) else "-"
        perms += "x" if (mode & 0o1) else "-"
        
        return perms
    
    @staticmethod
    def _mode_to_octal(mode):
        """将文件模式转换为八进制权限（如 644）"""
        # 只取后9位权限位
        perm = mode & 0o777
        return f"{perm:03o}"
    
    def is_777(self):
        """检查是否是 777 权限"""
        return self.permission_octal == "777"
    
    def to_display_tuple(self):
        """转换为显示用的元组"""
        item_type = "目录" if self.is_dir else "文件"
        return (self.name, item_type, self.size_str, self.mtime_str, self.permissions, self.permission_octal)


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