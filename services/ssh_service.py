import paramiko
import os
import re
import time
import json
from typing import Optional, List, Dict, Any, Callable, Tuple
from models import FileInfo, ServerConnection

# 机械原点参数文件路径
MACHINE_ORIGIN_PATH = "/usr/local/etc/HRCPS/HRIdentify_MachineOrigin.idt"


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
            
            # 方法1：使用sudo执行后续命令（不需要完全切换用户）
            # 检查当前用户
            stdin, stdout, stderr = self.ssh.exec_command("whoami")
            current_user = stdout.read().decode().strip()
            self._log(f"当前用户: {current_user}")
            
            # 如果已经是root，就不需要切换
            if current_user == "root":
                self._log("已经是root用户")
                return True
            
            # 尝试使用sudo获取root权限（不切换用户，但后续命令可以用sudo）
            self._log("尝试获取sudo权限...")
            
            # 测试sudo是否可用
            stdin, stdout, stderr = self.ssh.exec_command(f"echo '{password}' | sudo -S whoami")
            exit_status = stdout.channel.recv_exit_status()
            
            if exit_status == 0:
                sudo_user = stdout.read().decode().strip()
                self._log(f"sudo测试成功: {sudo_user}")
                
                # 保存sudo密码供后续使用（可选）
                # 这里只是确认sudo可用，不需要真的切换用户
                
                # 创建一个包装方法来执行需要sudo的命令
                self._has_sudo = True
                self._sudo_password = password
                
                self._log("已获取sudo权限")
                return True
            else:
                error = stderr.read().decode('utf-8', errors='ignore')
                self._log(f"sudo测试失败: {error}")
                return False
                
        except Exception as e:
            self._log(f"获取管理员权限出错: {str(e)}")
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

    def list_log_files(self, remote_dir: str, pattern: str = "*.txt") -> list:
        """列出远端目录下匹配 pattern 的文件（名称/大小/修改时间），按修改时间倒序

        使用 stat -c '%s|%Y|%n' 稳定输出，不改变 SFTP 工作目录。

        Returns:
            [(name, size_bytes, mtime_str), ...]（最新在前）；无匹配或出错返回空列表
        """
        try:
            if not self.ssh:
                raise Exception("未连接到服务器")
            cmd = f'stat -c \'%s|%Y|%n\' "{remote_dir}"/{pattern} 2>/dev/null'
            out, err, code = self.execute_command_with_sudo_fallback(cmd)
            if not (out or "").strip():
                return []
            items = []
            for ln in out.splitlines():
                ln = ln.strip()
                if not ln or '|' not in ln:
                    continue
                parts = ln.split('|')
                if len(parts) < 3:
                    continue
                try:
                    size = int(parts[0])
                except ValueError:
                    size = 0
                try:
                    epoch = int(parts[1])
                except ValueError:
                    epoch = 0
                name = os.path.basename(parts[2].strip())
                if name:
                    items.append((name, size, epoch))
            # 按修改时间倒序（epoch 大 = 新）
            items.sort(key=lambda x: x[2], reverse=True)
            import time as _t
            return [(n, s,
                     _t.strftime('%Y-%m-%d %H:%M:%S', _t.localtime(e)) if e else '--')
                    for n, s, e in items]
        except Exception as e:
            self._log(f"列出日志文件失败: {str(e)}")
            return []

    def download_file(self, remote_path: str, local_path: str,
                      batch_mode: bool = False) -> bool:
        """下载文件

        Args:
            remote_path: 远端文件路径
            local_path: 本地保存路径
            batch_mode: 批量模式标记（当前 download 无需 chmod，参数保留 API 一致性）
        """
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

    def compress_directory_to_zip(self, remote_dir: str, zip_dir: str = "/tmp",
                                  direct_files_only: bool = False) -> str:
        """在远程端用 zip 压缩目录为 .zip，返回压缩包绝对路径

        Args:
            remote_dir: 要压缩的远程目录绝对路径（以/结尾或不以/结尾均可）
            zip_dir: 压缩包存放目录（默认 /tmp），需有写权限

        Returns:
            生成的 .zip 文件绝对路径（形如 /tmp/log_20260814_145000.zip）
        """
        import datetime

        if not self.ssh:
            raise Exception("未连接到服务器")

        remote_dir = remote_dir.rstrip("/")
        if not remote_dir:
            raise ValueError("压缩目录不能为空")
        dir_name = remote_dir.rsplit("/", 1)[-1] or "remote"
        ts_format = "%Y%m%d_%H%M%S_%f" if direct_files_only else "%Y%m%d_%H%M%S"
        ts = datetime.datetime.now().strftime(ts_format)
        zip_name = f"{dir_name}_{ts}.zip"
        zip_path = f"{zip_dir.rstrip('/')}/{zip_name}"
        parent_dir = remote_dir.rsplit("/", 1)[0] or "/"

        self._log(f"[Compress] 压缩目录: {remote_dir} -> {zip_path}")
        if direct_files_only:
            import shlex
            import stat as stat_module
            # 预设目录可能是符号链接；先解析到真实目录，再检查直属文件。
            resolved_dir = self.sftp.normalize(remote_dir).rstrip("/")
            resolved_parent = resolved_dir.rsplit("/", 1)[0] or "/"
            resolved_name = resolved_dir.rsplit("/", 1)[-1]
            entries = self.sftp.listdir_attr(resolved_dir)
            file_count = 0
            for entry in entries:
                if stat_module.S_ISREG(entry.st_mode):
                    file_count += 1
                elif stat_module.S_ISLNK(entry.st_mode):
                    try:
                        target = self.sftp.stat(f"{resolved_dir}/{entry.filename}")
                        if stat_module.S_ISREG(target.st_mode):
                            file_count += 1
                    except OSError:
                        pass
            if not file_count:
                raise RuntimeError(f"目录中没有可导出的直属文件: {remote_dir} (实际路径: {resolved_dir})")
            self._log(f"[Compress] 实际目录: {resolved_dir}，直属文件: {file_count}")
            # 添加目录条目和直属文件，不递归子目录。
            cmd = (f"cd {shlex.quote(resolved_parent)} && "
                   f"zip -q {shlex.quote(zip_path)} {shlex.quote(resolved_name)} && "
                   f"find {shlex.quote(resolved_name)} -mindepth 1 -maxdepth 1 "
                   f"\\( -type f -o \\( -type l ! -xtype d \\) \\) "
                   f"-exec zip -q {shlex.quote(zip_path)} {{}} +")
        else:
            # 递归压缩时同样解析符号链接，确保包含目标目录内的子目录。
            import shlex
            resolved_dir = self.sftp.normalize(remote_dir).rstrip("/")
            resolved_parent = resolved_dir.rsplit("/", 1)[0] or "/"
            resolved_name = resolved_dir.rsplit("/", 1)[-1]
            self._log(f"[Compress] 实际目录: {resolved_dir}，递归包含子目录")
            cmd = (f"cd {shlex.quote(resolved_parent)} && "
                   f"zip -qr {shlex.quote(zip_path)} {shlex.quote(resolved_name)}")
        stdout, stderr, code = self.execute_command(cmd)
        if code != 0:
            err = (stderr or stdout or "").strip()
            self._log(f"[Compress] zip失败(code={code}): {err}")
            raise RuntimeError(f"压缩目录失败: {err or f'exit code {code}'}")

        # 校验压缩包存在且有大小
        try:
            stat = self.sftp.stat(zip_path)
            self._log(f"[Compress] ✅ 压缩完成: {zip_path} ({stat.st_size} bytes)")
        except Exception as e:
            raise RuntimeError(f"压缩包未生成: {zip_path}: {e}")
        return zip_path

    def unzip_to_directory(self, remote_zip: str, target_dir: str,
                           overwrite: bool = True) -> str:
        """在远程端将 zip 包解压到指定目录（默认覆盖同名文件）

        Args:
            remote_zip: 远程 zip 压缩包绝对路径
            target_dir: 解压目标目录绝对路径（若不存在会自动创建）
            overwrite: True 覆盖同名文件, False 跳过已存在文件

        Returns:
            unzip 命令的标准输出摘要
        """
        if not self.ssh:
            raise Exception("未连接到服务器")
        if not remote_zip:
            raise ValueError("压缩包路径不能为空")
        if not target_dir:
            raise ValueError("解压目标目录不能为空")

        target_dir = target_dir.rstrip("/") or "/"
        overwrite_flag = "-o" if overwrite else "-n"

        self._log(f"[Unzip] 解压: {remote_zip} -> {target_dir} (overwrite={overwrite})")

        # 确保目标目录存在，并先授权可写
        prep_cmd = f"mkdir -p {target_dir} && chmod 777 {target_dir}"
        _, _, prep_code = self.execute_command(prep_cmd)
        if prep_code != 0:
            self._log(f"[Unzip] 目标目录准备失败(code={prep_code})，继续尝试解压")

        cmd = f"unzip {overwrite_flag} -q {remote_zip} -d {target_dir}"
        stdout, stderr, code = self.execute_command(cmd)
        if code != 0:
            err = (stderr or stdout or "").strip()
            self._log(f"[Unzip] unzip失败(code={code}): {err}")
            raise RuntimeError(f"解压压缩包失败: {err or f'exit code {code}'}")

        # 解压后给目标目录递归 777 授权（便于后续上传/编辑）
        try:
            chmod_cmd = f"chmod -R 777 {target_dir}"
            _, _, chmod_code = self.execute_command(chmod_cmd)
            if chmod_code == 0:
                self._log(f"[Unzip] 已对解压内容设置 777 权限")
            else:
                self._log(f"[Unzip] 授权非致命(code={chmod_code})，已忽略")
        except Exception as e:
            self._log(f"[Unzip] 授权出错(忽略): {str(e)}")

        summary = (stdout or "").strip()
        tail = summary[-400:] if len(summary) > 400 else summary
        self._log(f"[Unzip] ✅ 解压完成. 输出摘要: {tail or '<empty>'}")
        return tail or "unzip ok"

    def upload_file(self, local_path: str, remote_path: str = None,
                    batch_mode: bool = False) -> bool:
        """上传文件

        Args:
            local_path: 本地文件路径
            remote_path: 远端目标路径（不传则用 basename）
            batch_mode: 批量模式，跳过逐文件 chmod（由调用方在批量操作前后统一执行一次）
        """
        try:
            if not self.sftp:
                raise Exception("未连接到服务器")

            if remote_path is None:
                remote_path = os.path.basename(local_path)

            # 非批量模式：每次上传前设置目录权限（兼容单文件调用场景）
            if not batch_mode:
                self._ensure_dir_writable()

            # 上传文件
            self.sftp.put(local_path, remote_path)
            self._log(f"已上传文件: {local_path} -> {remote_path}")

            # 非批量模式：上传后再设置一次权限
            if not batch_mode:
                self._ensure_dir_writable_silent()

            return True

        except Exception as e:
            self._log(f"上传文件失败: {str(e)}")
            raise

    def _ensure_dir_writable(self) -> None:
        """为当前目录设置写权限（同步执行，正确等待 channel 关闭）"""
        try:
            current_dir = self.current_path
            self._log(f"正在为目录 {current_dir} 设置写入权限...")
            self._run_sudo_chmod()
            self._log("权限设置完成")
        except Exception as e:
            self._log(f"⚠ 设置目录权限失败(不阻塞): {str(e)}")

    def _ensure_dir_writable_silent(self) -> None:
        """静默设置目录权限（不输出日志，用于上传后收尾）"""
        try:
            self._run_sudo_chmod()
        except Exception:
            pass

    def _run_sudo_chmod(self) -> None:
        """同步执行 sudo chmod 777，正确等待 channel 关闭（修复 channel 泄漏）"""
        if not self.ssh:
            return
        cmd = f"echo '{self._sudo_password}' | sudo -S chmod 777 *"
        stdin, stdout, stderr = self.ssh.exec_command(cmd)
        stdout.channel.recv_exit_status()
        # 及时关闭 channel，避免堆积泄漏
        try:
            stdout.close()
            stderr.close()
            stdin.channel.close()
        except Exception:
            pass
    
    def file_exists(self, remote_path: str) -> bool:
        """检查远程文件是否存在（相对于当前目录或绝对路径）"""
        try:
            if not self.sftp:
                raise Exception("未连接到服务器")
            self.sftp.stat(remote_path)
            return True
        except IOError:
            return False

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

    def execute_command_with_sudo_fallback(self, command: str,
                                            sudo_on: bool = False) -> tuple:
        """执行命令，普通方式；若失败且有 sudo 权限，则改用 sudo 重试

        Args:
            command: 普通 shell 命令（不要自己加 sudo）
            sudo_on: True 强制直接走 sudo；False 先普通再 sudo 回退

        Returns:
            (stdout, stderr, exit_code)
        """
        if not self.ssh:
            raise Exception("未连接到服务器")

        def _run(cmd):
            si, so, se = self.ssh.exec_command(cmd)
            code = so.channel.recv_exit_status()
            return (so.read().decode('utf-8', errors='ignore'),
                    se.read().decode('utf-8', errors='ignore'),
                    code)

        sudo_pwd = getattr(self, "_sudo_password", None)
        has_sudo = bool(getattr(self, "_has_sudo", False) and sudo_pwd)

        if sudo_on and has_sudo:
            wrapped = (
                f"echo '{sudo_pwd}' | sudo -S bash -c {self._sh_quote(command)}"
            )
            out, err, code = _run(wrapped)
            # 若 sudo 被拒绝/密码变了，退化成普通执行
            if code == 0 or ("try again" not in (err or "").lower()
                             and "Sorry" not in (err or "")):
                return out, err, code
            self._log(f"[SudoFallback] sudo 失败(code={code})，退回普通执行")

        # 普通执行
        out, err, code = _run(command)
        if code == 0:
            return out, err, code

        # 普通失败 + 有 sudo → 用 sudo 重试
        if has_sudo and (
            "Operation not permitted" in (err or "")
            or "Permission denied" in (err or "")
            or "cannot create" in (err or "")
            or "cannot remove" in (err or "")
            or "cannot stat" in (err or "")
            or code != 0
        ):
            wrapped = (
                f"echo '{sudo_pwd}' | sudo -S bash -c {self._sh_quote(command)}"
            )
            self._log(f"[SudoFallback] 普通执行失败(code={code})，改用 sudo 重试")
            s_out, s_err, s_code = _run(wrapped)
            # sudo 成功/失败都返回 sudo 的结果（此时普通失败已经无所谓）
            return s_out, s_err, s_code

        return out, err, code

    def _sh_quote(self, s: str) -> str:
        """bash 单引号转义，用于 sudo bash -c 的外层参数"""
        return "'" + s.replace("'", "'\\''") + "'"
    
    def set_directory_permission(self, remote_dir: str, permission: str = "777") -> bool:
        """设置目录权限"""
        try:
            if not self.ssh:
                raise Exception("未连接到服务器")
            
            self._log(f"正在设置目录权限 {permission}: {remote_dir}")
            
            # 使用sudo设置目录权限
            cmd = f"echo '{self._sudo_password}' | sudo -S chmod {permission} {remote_dir}"
            stdin, stdout, stderr = self.ssh.exec_command(cmd)
            exit_status = stdout.channel.recv_exit_status()
            
            if exit_status == 0:
                self._log(f"✅ 目录权限设置成功: {remote_dir}")
                
                # 也给目录下的所有文件设置权限（可选）
                cmd = f"echo '{self._sudo_password}' | sudo -S chmod {permission} {remote_dir}/* 2>/dev/null || true"
                self.ssh.exec_command(cmd)
                
                return True
            else:
                error = stderr.read().decode('utf-8', errors='ignore')
                self._log(f"❌ 目录权限设置失败: {error}")
                return False
                
        except Exception as e:
            self._log(f"设置目录权限出错: {str(e)}")
            return False

    def read_machine_origin(self) -> Tuple[Dict[str, str], Dict[str, str]]:
        """读取机械原点参数文件 HRIdentify_MachineOrigin.idt

        返回: (MachineOrigin, JointMachineOrigin)，各含 J1-J6 的编码值字符串
        """
        self._log(f"[Origin] 开始读取原点文件: {MACHINE_ORIGIN_PATH}")
        try:
            if not self.sftp or not self.is_connected:
                self._log("[Origin] 读取失败: SFTP未连接")
                raise RuntimeError("SSH未连接")

            # 检查文件是否存在
            try:
                stat = self.sftp.stat(MACHINE_ORIGIN_PATH)
                self._log(f"[Origin] 文件存在, 大小={stat.st_size} 字节")
            except FileNotFoundError:
                self._log(f"[Origin] 文件不存在: {MACHINE_ORIGIN_PATH}")
                raise FileNotFoundError(f"原点文件不存在: {MACHINE_ORIGIN_PATH}")
            except Exception as stat_e:
                self._log(f"[Origin] stat检查异常(继续尝试读取): {type(stat_e).__name__}: {stat_e}")

            # 读取文件内容
            self._log("[Origin] 打开文件并读取内容...")
            with self.sftp.open(MACHINE_ORIGIN_PATH, 'r') as f:
                content = f.read()
            self._log(f"[Origin] 原始读取完成, 类型={type(content).__name__}, 长度={len(content) if content else 0}")

            if isinstance(content, bytes):
                content = content.decode('utf-8', errors='replace')
                self._log("[Origin] 内容为bytes, 已转为utf-8字符串")
            else:
                self._log("[Origin] 内容为字符串, 无需解码")

            # JSON 解析
            self._log("[Origin] 开始JSON解析...")
            data = json.loads(content)
            self._log("[Origin] JSON解析成功, 顶层keys=" + ", ".join(list(data.keys())))

            robot0 = data["HRC"]["Robot0"]
            machine_origin = robot0["MachineOrigin"]
            joint_origin = robot0["JointMachineOrigin"]
            self._log(f"[Origin] 已定位 HRC.Robot0.MachineOrigin/JointMachineOrigin")

            # 只取 J1-J6
            mo = {f"J{i}": str(machine_origin.get(f"J{i}", "0")) for i in range(1, 7)}
            jo = {f"J{i}": str(joint_origin.get(f"J{i}", "0")) for i in range(1, 7)}

            self._log(f"[Origin] MachineOrigin(J1-J6): {mo}")
            self._log(f"[Origin] JointMachineOrigin(J1-J6): {jo}")
            self._log("[Origin] 原点参数读取完成")
            return mo, jo

        except KeyError as ke:
            self._log(f"[Origin] JSON结构异常, 缺少字段: {str(ke)}")
            raise
        except json.JSONDecodeError as je:
            self._log(f"[Origin] JSON解析失败: 行{je.lineno} 列{je.colno}: {je.msg}")
            raise
        except Exception as e:
            self._log(f"[Origin] 读取机械原点参数失败: {type(e).__name__}: {str(e)}")
            raise

    # ================================================================
    #  CDS 日志打印（一次性发送指令）
    # ================================================================
    def run_codesys_log(self, log_filename: str = "codesys_log.txt") -> None:
        """一次性发送 CDS 日志打印指令（管理员身份，后台运行）

        一键执行：
          1) sudo systemctl stop hr_cds
          2) cd /usr/local/bin/Robot/CodeSys/CSbin/Platforms/Linux/Bin
          3) nohup ./codesyscontrol | tee -a <log_filename> >/dev/null 2>&1 &

        log_filename 可自定义，避免多次运行覆盖同一日志文件。
        只触发，不跟踪进程，无 stop 能力。
        若启动前步骤（systemctl stop 或 exec_command 调用本身）失败直接抛异常。
        """
        if not self.ssh or not self.is_connected:
            raise RuntimeError("SSH未连接")
        sudo_pwd = getattr(self, "_sudo_password", None)
        has_sudo = bool(getattr(self, "_has_sudo", False) and sudo_pwd)
        if not has_sudo:
            raise RuntimeError("未获取管理员(sudo)权限")

        # 文件名校验（防注入）：仅允许字母、数字、下划线、点、连字符
        log_filename = (log_filename or "").strip() or "codesys_log.txt"
        if not re.match(r'^[A-Za-z0-9_.\-]+$', log_filename):
            raise RuntimeError(f"非法日志文件名: {log_filename}")

        # 步骤1: 停止 hr_cds
        stop_cmd = f"echo '{sudo_pwd}' | sudo -S systemctl stop hr_cds"
        si, so, se = self.ssh.exec_command(stop_cmd)
        code = so.channel.recv_exit_status()
        if code != 0:
            err = (se.read().decode('utf-8', errors='ignore') or '').strip()
            raise RuntimeError(f"停止 hr_cds 失败(code={code}): {err or '未知错误'}")

        # 步骤2&3: 通过 nohup + & 后台启动，避免通道阻塞，立即返回
        bin_dir = "/usr/local/bin/Robot/CodeSys/CSbin/Platforms/Linux/Bin"
        inner = (
            f"cd {bin_dir} && "
            f"nohup bash -c './codesyscontrol | tee -a {log_filename}' "
            f">/dev/null 2>&1 &"
        )
        run_cmd = (
            f"echo '{sudo_pwd}' | sudo -S bash -c {self._sh_quote(inner)}"
        )
        si, so, se = self.ssh.exec_command(run_cmd)
        # 等待后台提交完成（nohup & 会立即返回子 shell，不会挂住）
        code = so.channel.recv_exit_status()
        if code != 0:
            err = (se.read().decode('utf-8', errors='ignore') or '').strip()
            raise RuntimeError(
                f"启动 codesyscontrol 失败(code={code}): {err or '未知错误'}")

    def run_hrc_log(self, log_filename: str = "hrclog.txt") -> None:
        """一次性发送 8.2 HRC 算法日志采集指令（管理员身份，后台运行）

        一键执行：
          1) sudo systemctl stop hrc
          2) cd /usr/local/bin/Robot/HRCPS/
          3) nohup ./HRC | tee -a <log_filename> >/dev/null 2>&1 &

        log_filename 可自定义，避免多次运行覆盖同一日志文件。
        """
        if not self.ssh or not self.is_connected:
            raise RuntimeError("SSH未连接")
        sudo_pwd = getattr(self, "_sudo_password", None)
        has_sudo = bool(getattr(self, "_has_sudo", False) and sudo_pwd)
        if not has_sudo:
            raise RuntimeError("未获取管理员(sudo)权限")

        # 文件名校验（防注入）：仅允许字母、数字、下划线、点、连字符
        log_filename = (log_filename or "").strip() or "hrclog.txt"
        if not re.match(r'^[A-Za-z0-9_.\-]+$', log_filename):
            raise RuntimeError(f"非法日志文件名: {log_filename}")

        # 步骤1: 停止 hrc
        stop_cmd = f"echo '{sudo_pwd}' | sudo -S systemctl stop hrc"
        si, so, se = self.ssh.exec_command(stop_cmd)
        code = so.channel.recv_exit_status()
        if code != 0:
            err = (se.read().decode('utf-8', errors='ignore') or '').strip()
            raise RuntimeError(f"停止 hrc 失败(code={code}): {err or '未知错误'}")

        # 步骤2&3: 切换到 HRCPS 目录，后台运行 ./HRC 并 tee 到指定日志文件
        bin_dir = "/usr/local/bin/Robot/HRCPS"
        inner = (
            f"cd {bin_dir} && "
            f"nohup bash -c './HRC | tee -a {log_filename}' "
            f">/dev/null 2>&1 &"
        )
        run_cmd = (
            f"echo '{sudo_pwd}' | sudo -S bash -c {self._sh_quote(inner)}"
        )
        si, so, se = self.ssh.exec_command(run_cmd)
        code = so.channel.recv_exit_status()
        if code != 0:
            err = (se.read().decode('utf-8', errors='ignore') or '').strip()
            raise RuntimeError(
                f"启动 HRC 失败(code={code}): {err or '未知错误'}")

    def stop_codesys_log(self) -> None:
        """停止远端后台运行的 codesyscontrol 进程（管理员身份）

        通过 pgrep 获取 PID 后用 sudo kill 终止，避免 pkill -f 自杀问题。
        """
        if not self.ssh or not self.is_connected:
            raise RuntimeError("SSH未连接")
        sudo_pwd = getattr(self, "_sudo_password", None)
        has_sudo = bool(getattr(self, "_has_sudo", False) and sudo_pwd)
        if not has_sudo:
            raise RuntimeError("未获取管理员(sudo)权限")

        # 获取 codesyscontrol 进程 PID
        check_cmd = "pgrep -f codesyscontrol"
        si, so, se = self.ssh.exec_command(check_cmd)
        out = (so.read().decode('utf-8', errors='ignore') or '').strip()
        if not out:
            return  # 没有进程在跑，直接返回

        # 用 sudo kill 终止（通过 PID，不会匹配到 kill 命令自身）
        pids = ' '.join(out.split())
        kill_cmd = f"echo '{sudo_pwd}' | sudo -S kill -9 {pids}"
        si, so, se = self.ssh.exec_command(kill_cmd)
        code = so.channel.recv_exit_status()
        if code != 0:
            err = (se.read().decode('utf-8', errors='ignore') or '').strip()
            raise RuntimeError(f"停止 codesyscontrol 失败(code={code}): {err or '未知错误'}")

    def stop_hrc_log(self) -> None:
        """停止远端后台运行的 HRC 进程（管理员身份）

        通过 pkill -x HRC 终止所有相关进程（精确匹配可执行文件名 HRC，不匹配 HRCPS 服务名 hrc）。
        """
        if not self.ssh or not self.is_connected:
            raise RuntimeError("SSH未连接")
        sudo_pwd = getattr(self, "_sudo_password", None)
        has_sudo = bool(getattr(self, "_has_sudo", False) and sudo_pwd)
        if not has_sudo:
            raise RuntimeError("未获取管理员(sudo)权限")

        # 先检查是否还有 HRC 进程在跑（匹配可执行文件名 HRC，不匹配 systemctl 服务名 hrc）
        check_cmd = "pgrep -x HRC"
        si, so, se = self.ssh.exec_command(check_cmd)
        out = (so.read().decode('utf-8', errors='ignore') or '').strip()
        if not out:
            return  # 没有进程在跑，直接返回

        # 用 sudo pkill 终止
        kill_cmd = f"echo '{sudo_pwd}' | sudo -S pkill -x HRC"
        si, so, se = self.ssh.exec_command(kill_cmd)
        code = so.channel.recv_exit_status()
        if code != 0:
            err = (se.read().decode('utf-8', errors='ignore') or '').strip()
            raise RuntimeError(f"停止 HRC 失败(code={code}): {err or '未知错误'}")
