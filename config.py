import json
import os
import socket
from typing import Dict, List, Optional, Any


class BackupConfig:
    """配置管理类"""
    CONFIG_FILE = "backup_config.json"
    
    def __init__(self):
        # 使用提供的默认配置
        self.config = {
            "protocol": "SFTP",
            "preset_paths": [
                {
                    "name": "HRCPS文件", 
                    "path": "/usr/local/etc/HRCPS/"
                },
                {
                    "name": "hard文件",
                    "path": "/usr/local/bin/Robot/HRCPS/hard/"
                },
                {
                    "name": "程序文件",
                    "path": "/home/ftp/RobotApp/"
                },
                {
                    "name": "日志文件",
                    "path": "/home/ftp/log/"
                },
                {
                    "name": "CDS日志目录",
                    "path": "/usr/local/bin/Robot/CodeSys/CSbin/Platforms/Linux/Bin/"
                },
                {
                    "name": "HRC日志目录",
                    "path": "/usr/local/bin/Robot/HRCPS/"
                }
            ],
            "servers": [
                {
                    "name": "192.168.0.133",
                    "address": "192.168.0.133",
                    "username": "hans",
                    "port": 22,
                    "password": "hans"
                },
                {
                    "name": "192.168.0.134",
                    "address": "192.168.0.134",
                    "username": "hans",
                    "port": 22,
                    "password": "hans"
                },
                {
                    "name": "192.168.0.136",
                    "address": "192.168.0.136",
                    "username": "hans",
                    "port": 22,
                    "password": "hans"
                },
                {
                    "name": "192.168.0.137",
                    "address": "192.168.0.137",
                    "username": "hans",
                    "port": 22,
                    "password": "hans"
                }  
            ],
            "editor_path": "notepad.exe",
            "model_filters": {
                "E03": ["E03"],
                "E05": ["E05"],
                "E05-L": ["E05-L", "E05"],
                "E10": ["E10"],
                "S20-1300": ["S20"],
                "S20-1700": ["S20"],
                "S30-1300": ["S30"],
                "S30-1800": ["S30"],
                "default": []
            },
            "recent_ips": [],
            "packing_poses": {
                "E03": [90, 0, 145, 0, 0, 0], "E05": [90, 0, 145, 0, 0, 0],
                "E05-L": [90, 0, 145, 0, 35, 0], "E10": [90, 0, 145, 0, 35, 0],
                "E10-L": [90, 0, 145, 0, 35, 0], "E15": [90, 0, 145, 0, 35, 0],
                "E18": [90, 0, 145, 0, 35, 0], "E20": [90, 0, 145, 0, 35, 0],
                "S05": [180, -90, -155, -115, 180, -90],
                "S05-L": [180, -90, -165, -105, 180, -90],
                "S10-1300": [180, -90, -165, -105, 180, -90],
                "S20-1100": [180, -90, -155, -115, 180, -90],
                "S20-1300": [180, -90, -155, -115, 180, -90],
                "S20-1700": [180, -90, -165, -105, 180, -90],
                "S25": [180, 0, -160, -110, 0, -90],
                "S30-1300": [180, 0, -155, -115, -180, 180],
                "S30-1800": [180, 0, -165, -105, 0, -90],
                "E12": [0, 0, 155, 0, 25, 0],
                "S35-1650": [180, 0, -165, -105, 0],
                "S35-1800": [180, 0, -165, -105, 0],
                "S50": [180, 0, -162, 72, 0, 90],
                "S50-5轴": [180, 0, -162, 72, 0]
            }
        }
    
    def save_config(self) -> None:
        """保存配置到文件"""
        try:
            with open(self.CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, indent=4, ensure_ascii=False)
        except Exception as e:
            print(f"保存配置文件时出错: {e}")
    
    def load_config(self) -> None:
        """从文件加载配置"""
        if os.path.exists(self.CONFIG_FILE):
            try:
                with open(self.CONFIG_FILE, 'r', encoding='utf-8') as f:
                    loaded_config = json.load(f)
                    # 合并配置，保留新增的字段
                    for key in loaded_config:
                        if key in self.config:
                            if isinstance(self.config[key], dict) and isinstance(loaded_config[key], dict):
                                self.config[key].update(loaded_config[key])
                            else:
                                self.config[key] = loaded_config[key]
                    # 补齐缺失的预设路径（按 name 去重合并默认值，避免旧配置缺少新条目）
                    default_paths = {
                        p["name"]: p["path"]
                        for p in self._default_preset_paths()
                    }
                    merged_names = set()
                    merged_paths = []
                    for p in self.config.get("preset_paths", []):
                        name = p.get("name", "")
                        if name and name not in merged_names:
                            merged_names.add(name)
                            merged_paths.append(p)
                    for name, path in default_paths.items():
                        if name not in merged_names:
                            merged_paths.append({"name": name, "path": path})
                    self.config["preset_paths"] = merged_paths
            except Exception as e:
                print(f"加载配置文件时出错: {e}")
    
    def get_editor_path(self) -> str:
        """获取编辑器路径"""
        return self.config.get("editor_path", "notepad.exe")
    
    def set_editor_path(self, path: str) -> None:
        """设置编辑器路径"""
        self.config["editor_path"] = path
        self.save_config()
    
    def get_model_filters(self, model: str) -> List[str]:
        """获取指定模型的筛选关键词"""
        filters = self.config.get("model_filters", {})
        if model in filters:
            return filters[model]
        elif "default" in filters:
            return filters["default"]
        return []
    
    def get_recent_ips(self) -> List[str]:
        """获取最近连接的IP列表"""
        return self.config.get("recent_ips", [])
    
    def add_recent_ip(self, ip: str) -> None:
        """添加最近连接的IP"""
        if "recent_ips" not in self.config:
            self.config["recent_ips"] = []
        
        # 如果IP已存在，先移除
        if ip in self.config["recent_ips"]:
            self.config["recent_ips"].remove(ip)
        
        # 添加到列表开头
        self.config["recent_ips"].insert(0, ip)
        
        # 限制列表长度
        if len(self.config["recent_ips"]) > 10:
            self.config["recent_ips"] = self.config["recent_ips"][:10]
        
        self.save_config()
    
    def is_ip_address(self, text: str) -> bool:
        """检查字符串是否为有效的IP地址"""
        try:
            socket.inet_aton(text)
            return True
        except socket.error:
            return False
    
    def get_server_config_by_input(self, input_text: str) -> Optional[Dict[str, Any]]:
        """根据输入内容获取服务器配置"""
        # 如果输入的是IP地址
        if self.is_ip_address(input_text):
            ip = input_text
            # 查找是否有对应的配置
            for server in self.config["servers"]:
                if server["address"] == ip:
                    return server
            
            # 如果没有找到，创建临时配置
            return {
                "name": f"IP: {ip}",
                "address": ip,
                "username": "hans",
                "port": 22,
                "password": "hans"
            }
        else:
            # 如果输入的是服务器名称
            for server in self.config["servers"]:
                if server["name"] == input_text:
                    return server
        
        return None
    
    def get_servers(self) -> List[Dict[str, Any]]:
        """获取所有服务器配置"""
        return self.config.get("servers", [])

    def _default_preset_paths(self) -> List[Dict[str, str]]:
        """返回内置默认预设路径（用于旧配置补齐）"""
        return [
            {"name": "HRCPS文件",  "path": "/usr/local/etc/HRCPS/"},
            {"name": "hard文件",   "path": "/usr/local/bin/Robot/HRCPS/hard/"},
            {"name": "程序文件",   "path": "/home/ftp/RobotApp/"},
            {"name": "日志文件",   "path": "/home/ftp/log/"},
            {"name": "CDS日志目录", "path": "/usr/local/bin/Robot/CodeSys/CSbin/Platforms/Linux/Bin/"},
            {"name": "HRC日志目录", "path": "/usr/local/bin/Robot/HRCPS/"},
        ]

    def get_preset_paths(self) -> List[Dict[str, str]]:
        """获取预设路径"""
        return self.config.get("preset_paths", [])
    
    def get_model_filters_config(self) -> Dict[str, List[str]]:
        """获取模型筛选配置"""
        return self.config.get("model_filters", {})
