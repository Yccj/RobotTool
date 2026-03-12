import paramiko
import os
from typing import Optional, List, Dict, Any, Callable
from models import FileInfo, ServerConnection


class SSHService:
    """SSH连接服务类"""
    
    def __init__(self, logger: Callable = None):
        self.ssh: Optional[paramiko.SSHClient] = None
        self.sftp: Optional[paramiko.SFTPClient] = None
        self.current_path: str = ""
        self.logger = logger
        self.is_connected = False
    
    def _log(self, message: str) -> None:
        """记录日志"""
        if self.logger:
            self.logger(message)
    
    def connect(self, server: ServerConnection, timeout: int = 10) -> bool:
        """连接到服务器"""
        try:
            self._log(f"正在连接到 {server.address}:{server.port}...")
            
            self.ssh = paramiko.SSHClient()
            self.ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            
            self.ssh.connect(
                hostname=server.address,
                port=server.port,
                username=server.username,
                password=server.password,
                timeout=timeout
            )
            
            self.sftp = self.ssh.open_sftp()
            self.is_connected = True
            self.current_path = self.sftp.getcwd()
            
            # 自动切换到管理员账号
            self._switch_to_admin(server.password)
            
            self._log(f"已连接到服务器: {server.name} ({server.address})")
            return True
            
        except Exception as e:
            self._log(f"连接失败: {str(e)}")
            self.is_connected = False
            self.ssh = None
            self.sftp = None
            raise
    
    def _switch_to_admin(self, password: str) -> bool:
        """切换到管理员账号"""
        try:
            self._log("正在切换到管理员账号...")
            stdin, stdout, stderr = self.ssh.exec_command(f"echo '{password}' | sudo -S su -")
            
            exit_status = stdout.channel.recv_exit_status()
            if exit_status == 0:
                self._log("已切换到管理员账号")
                return True
            else:
                error = stderr.read().decode('utf-8', errors='ignore')
                self._log(f"切换到管理员账号失败: {error}")
                return False
        except Exception as e:
            self._log(f"切换到管理员账号出错: {str(e)}")
            return False
    
    def disconnect(self) -> None:
        """断开连接"""
        try:
            if self.sftp:
                self.sftp.close()
                self.sftp = None
            if self.ssh:
                self.ssh.close()
                self.ssh = None
            self.is_connected = False
            self.current_path = ""
            self._log("已断开服务器连接")
        except Exception as e:
            self._log(f"断开连接出错: {str(e)}")
    
    def change_directory(self, path: str) -> bool:
        """切换目录"""
        try:
            if not self.sftp:
                raise Exception("未连接到服务器")
            
            self.sftp.chdir(path)
            self.current_path = self.sftp.getcwd()
            self._log(f"已切换到目录: {self.current_path}")
            return True
        except Exception as e:
            self._log(f"切换目录失败: {str(e)}")
            raise
    
    def list_files(self, path: str = None) -> List[FileInfo]:
        """列出目录中的文件"""
        try:
            if not self.sftp:
                raise Exception("未连接到服务器")
            
            if path:
                self.sftp.chdir(path)
            
            current_path = self.sftp.getcwd()
            items = self.sftp.listdir()
            
            files = []
            for item in items:
                try:
                    item_stat = self.sftp.stat(item)
                    file_info = FileInfo.from_stat(item, item_stat)
                    files.append(file_info)
                except Exception as e:
                    self._log(f"获取文件信息失败: {item}, 错误: {str(e)}")
                    continue
            
            self.current_path = current_path
            return files
            
        except Exception as e:
            self._log(f"列出文件失败: {str(e)}")
            raise
    
    def download_file(self, remote_path: str, local_path: str) -> bool:
        """下载文件"""
        try:
            if not self.sftp:
                raise Exception("未连接到服务器")
            
            # 确保本地目录存在
            local_dir = os.path.dirname(local_path)
            if local_dir and not os.path.exists(local_dir):
                os.makedirs(local_dir, exist_ok=True)
            
            self.sftp.get(remote_path, local_path)
            self._log(f"已下载文件: {remote_path} -> {local_path}")
            return True
        except Exception as e:
            self._log(f"下载文件失败: {str(e)}")
            raise
    
    def download_directory(self, remote_dir: str, local_dir: str) -> bool:
        """递归下载目录"""
        try:
            if not self.sftp:
                raise Exception("未连接到服务器")
            
            self._log(f"开始下载目录: {remote_dir} -> {local_dir}")
            
            # 确保本地目录存在
            if not os.path.exists(local_dir):
                os.makedirs(local_dir, exist_ok=True)
                self._log(f"创建本地目录: {local_dir}")
            
            # 保存当前路径，以便之后恢复
            original_path = self.sftp.getcwd()
            
            try:
                # 切换到远程目录
                self.sftp.chdir(remote_dir)
                current_remote = self.sftp.getcwd()
                self._log(f"当前远程目录: {current_remote}")
                
                # 列出所有项目
                items = self.sftp.listdir()
                
                for item in items:
                    remote_item = item  # 使用相对路径
                    local_item = os.path.join(local_dir, item)
                    
                    try:
                        # 获取项目信息
                        item_stat = self.sftp.stat(remote_item)
                        is_dir = item_stat.st_mode & 0o40000
                        
                        if is_dir:
                            # 如果是目录，递归下载
                            self._log(f"发现子目录: {item}")
                            self.download_directory(remote_item, local_item)
                        else:
                            # 如果是文件，下载文件
                            self._log(f"正在下载文件: {item}")
                            self.sftp.get(remote_item, local_item)
                            self._log(f"已下载: {item}")
                            
                    except Exception as e:
                        self._log(f"处理项目失败 {item}: {str(e)}")
                        continue
                
            finally:
                # 恢复原始路径
                if original_path:
                    try:
                        self.sftp.chdir(original_path)
                    except:
                        pass
            
            self._log(f"目录下载完成: {remote_dir}")
            return True
            
        except Exception as e:
            self._log(f"下载目录失败: {remote_dir}, 错误: {str(e)}")
            raise
    
    def upload_file(self, local_path: str, remote_path: str = None) -> bool:
        """上传文件"""
        try:
            if not self.sftp:
                raise Exception("未连接到服务器")
            
            if remote_path is None:
                remote_path = os.path.basename(local_path)
            
            self.sftp.put(local_path, remote_path)
            self._log(f"已上传文件: {local_path} -> {remote_path}")
            return True
        except Exception as e:
            self._log(f"上传文件失败: {str(e)}")
            raise
    
    def delete_file(self, remote_path: str) -> bool:
        """删除文件"""
        try:
            if not self.sftp:
                raise Exception("未连接到服务器")
            
            self.sftp.remove(remote_path)
            self._log(f"已删除文件: {remote_path}")
            return True
        except Exception as e:
            self._log(f"删除文件失败: {str(e)}")
            raise
    
    def delete_directory(self, remote_dir: str) -> bool:
        """递归删除目录"""
        try:
            if not self.sftp:
                raise Exception("未连接到服务器")
            
            self._log(f"开始删除目录: {remote_dir}")
            
            # 保存当前路径
            original_path = self.sftp.getcwd()
            
            try:
                # 切换到要删除的目录
                self.sftp.chdir(remote_dir)
                
                # 列出所有项目
                items = self.sftp.listdir()
                
                for item in items:
                    remote_path = item
                    item_stat = self.sftp.stat(remote_path)
                    is_dir = item_stat.st_mode & 0o40000
                    
                    if is_dir:
                        # 如果是目录，递归删除
                        self.delete_directory(remote_path)
                    else:
                        # 如果是文件，删除文件
                        self.sftp.remove(remote_path)
                        self._log(f"已删除文件: {remote_path}")
                
                # 返回上级目录
                self.sftp.chdir("..")
                
                # 删除空目录
                self.sftp.rmdir(remote_dir)
                self._log(f"已删除目录: {remote_dir}")
                
            finally:
                # 恢复原始路径
                if original_path:
                    try:
                        self.sftp.chdir(original_path)
                    except:
                        pass
            
            return True
            
        except Exception as e:
            self._log(f"删除目录失败: {str(e)}")
            raise
    
    def restart_service(self, service_name: str = "hr_cps", password: str = "hans") -> bool:
        """重启服务"""
        try:
            if not self.ssh:
                raise Exception("未连接到服务器")
            
            cmd = f"echo '{password}' | sudo -S systemctl restart {service_name}"
            stdin, stdout, stderr = self.ssh.exec_command(cmd)
            
            exit_status = stdout.channel.recv_exit_status()
            if exit_status == 0:
                self._log(f"服务重启成功: {service_name}")
                return True
            else:
                error = stderr.read().decode('utf-8', errors='ignore')
                self._log(f"服务重启失败: {error}")
                return False
        except Exception as e:
            self._log(f"重启服务出错: {str(e)}")
            raise
    
    def read_file_content(self, remote_path: str) -> bytes:
        """读取文件内容"""
        try:
            if not self.sftp:
                raise Exception("未连接到服务器")
            
            with self.sftp.open(remote_path, 'rb') as f:
                return f.read()
        except Exception as e:
            self._log(f"读取文件失败: {str(e)}")
            raise
    
    def write_file_content(self, remote_path: str, content: bytes) -> bool:
        """写入文件内容"""
        try:
            if not self.sftp:
                raise Exception("未连接到服务器")
            
            with self.sftp.open(remote_path, 'wb') as f:
                f.write(content)
            self._log(f"已写入文件: {remote_path}")
            return True
        except Exception as e:
            self._log(f"写入文件失败: {str(e)}")
            raise
    
    def get_file_stat(self, remote_path: str):
        """获取文件状态"""
        if not self.sftp:
            raise Exception("未连接到服务器")
        return self.sftp.stat(remote_path)
    
    def execute_command(self, command: str) -> tuple:
        """执行命令"""
        if not self.ssh:
            raise Exception("未连接到服务器")
        
        stdin, stdout, stderr = self.ssh.exec_command(command)
        exit_status = stdout.channel.recv_exit_status()
        return stdout.read().decode('utf-8', errors='ignore'), stderr.read().decode('utf-8', errors='ignore'), exit_status