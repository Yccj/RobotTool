import socket
import threading
from typing import Optional, Callable


class SocketService:
    """Socket 通信服务类（端口10003，用于与伺服控制器通信）"""

    def __init__(self, logger: Callable = None):
        self.sock: Optional[socket.socket] = None
        self.logger = logger
        self.is_connected = False
        self.ip = ""
        self.port = 10003
        self.command_lock = threading.RLock()

    def _log(self, message: str) -> None:
        if self.logger:
            self.logger(message)

    def connect(self, ip: str, port: int = 10003, timeout: int = 3) -> bool:
        """连接到伺服控制器"""
        self._log(f"[Socket] 开始连接 {ip}:{port}, 超时={timeout}s")
        try:
            self.disconnect()
            self.ip = ip
            self.port = port
            self._log("[Socket] 创建TCP套接字 AF_INET/SOCK_STREAM")
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.settimeout(timeout)
            self.sock.connect((ip, port))
            self.is_connected = True
            self._log(f"[Socket] 已连接到 {ip}:{port}")
            return True
        except Exception as e:
            self._log(f"[Socket] 连接失败 {ip}:{port} -> {type(e).__name__}: {str(e)}")
            self.is_connected = False
            if self.sock:
                try:
                    self.sock.close()
                except:
                    pass
                self.sock = None
            raise

    def send_and_recv(self, cmd: str, timeout_ms: int = 3000, silent: bool = False) -> str:
        with self.command_lock:
            return self._send_and_recv_unlocked(cmd, timeout_ms, silent)

    def _send_and_recv_unlocked(self, cmd: str, timeout_ms: int = 3000, silent: bool = False) -> str:
        """发送指令并接收返回（阻塞，超时毫秒）

        silent=True 时不打印通信细节日志（用于轮询场景），异常仍记录。
        """
        if not self.sock or not self.is_connected:
            if not silent:
                self._log("[Socket] 发送失败: 未连接")
            raise RuntimeError("Socket未连接")

        if not silent:
            self._log(f"[Socket] >>> 发送指令: {cmd} (超时 {timeout_ms}ms)")
        try:
            self.sock.settimeout(timeout_ms / 1000.0)
            send_bytes = cmd.encode("utf-8")
            self.sock.send(send_bytes)
            if not silent:
                self._log(f"[Socket] 已发送 {len(send_bytes)} 字节")

            ret = ""
            count = 0
            while count < 5:
                count += 1
                try:
                    data = self.sock.recv(4096).decode("utf-8", "ignore")
                    if data:
                        if not silent:
                            self._log(f"[Socket] 第{count}次接收 {len(data)} 字节: {data!r}")
                        ret += data
                        if ret.endswith(';'):
                            if not silent:
                                self._log(f"[Socket] 接收完成(遇到';'结束), 共 {count} 次读取, 总 {len(ret)} 字节")
                            break
                    else:
                        if not silent:
                            self._log(f"[Socket] 第{count}次接收为空(对端可能关闭)")
                except socket.timeout:
                    if not silent:
                        self._log(f"[Socket] 第{count}次接收超时, 继续重试")
                    continue
            else:
                self._log(f"[Socket] 接收超时: 重试 {count} 次仍未获得完整数据(以';'结尾), 当前累积: {ret!r}")
                raise TimeoutError("接收数据超时")

            if not silent:
                self._log(f"[Socket] <<< 最终返回: {ret}")
            return ret
        except Exception as e:
            self._log(f"[Socket] 通信失败: {type(e).__name__}: {str(e)}")
            raise

    def disconnect(self) -> None:
        """断开连接"""
        if self.sock:
            try:
                self.sock.close()
            except:
                pass
            self.sock = None
        self.is_connected = False
