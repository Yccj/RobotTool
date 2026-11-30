import tkinter as tk
from tkinter import ttk, messagebox
from typing import Callable, Optional, Dict, Tuple, List
from services.ssh_service import SSHService
from services.socket_service import SocketService


class OriginDialog:
    """机械臂找原点设置对话框"""

    def __init__(self, parent, ssh_service: SSHService, server_ip: str,
                 logger: Callable = None, on_close_callback: Callable = None):
        self.parent = parent
        self.ssh_service = ssh_service
        self.server_ip = server_ip
        self.logger = logger
        self.on_close_callback = on_close_callback

        # 原点参数（从idt文件读取）
        self.machine_origin: Dict[str, str] = {}
        self.joint_origin: Dict[str, str] = {}

        # 当前编码器值（从Socket读取）
        self.motor_encodes: List[str] = ["0"] * 6  # 电机侧 M1-M6
        self.joint_encodes: List[str] = ["0"] * 6  # 关节侧 J1-J6

        # Socket服务
        self.socket_service = SocketService(logger=logger)

        self._create_dialog()

    def _create_dialog(self):
        """创建对话框"""
        self.dialog = tk.Toplevel(self.parent)
        self.dialog.title("机械臂找原点设置")
        self.dialog.geometry("680x620")
        self.dialog.transient(self.parent)
        self.dialog.grab_set()

        main_frame = ttk.Frame(self.dialog, padding=10)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # ---- 原点参数区域 ----
        origin_frame = ttk.LabelFrame(main_frame, text="当前原点参数 (HRIdentify_MachineOrigin.idt)", padding=10)
        origin_frame.pack(fill=tk.X, pady=(0, 10))

        # 表头
        header = ttk.Frame(origin_frame)
        header.pack(fill=tk.X)
        ttk.Label(header, text="轴", width=8, anchor=tk.CENTER).pack(side=tk.LEFT)
        ttk.Label(header, text="电机侧 (MachineOrigin)", width=25, anchor=tk.CENTER).pack(side=tk.LEFT, padx=5)
        ttk.Label(header, text="关节侧 (JointMachineOrigin)", width=25, anchor=tk.CENTER).pack(side=tk.LEFT, padx=5)

        # 原点参数显示标签
        self.origin_labels: Dict[str, Tuple[ttk.Label, ttk.Label]] = {}
        for i in range(1, 7):
            row = ttk.Frame(origin_frame)
            row.pack(fill=tk.X, pady=2)
            ttk.Label(row, text=f"J{i}", width=8, anchor=tk.CENTER).pack(side=tk.LEFT)
            mo_label = ttk.Label(row, text="未读取", width=25, anchor=tk.CENTER, relief=tk.SUNKEN)
            mo_label.pack(side=tk.LEFT, padx=5)
            jo_label = ttk.Label(row, text="未读取", width=25, anchor=tk.CENTER, relief=tk.SUNKEN)
            jo_label.pack(side=tk.LEFT, padx=5)
            self.origin_labels[f"J{i}"] = (mo_label, jo_label)

        # ---- 当前编码器区域 ----
        encoder_frame = ttk.LabelFrame(main_frame, text="当前编码器值 (ReadMotorAndJointEncode)", padding=10)
        encoder_frame.pack(fill=tk.X, pady=(0, 10))

        # 表头
        enc_header = ttk.Frame(encoder_frame)
        enc_header.pack(fill=tk.X)
        ttk.Label(enc_header, text="轴", width=8, anchor=tk.CENTER).pack(side=tk.LEFT)
        ttk.Label(enc_header, text="电机编码器 (前6)", width=25, anchor=tk.CENTER).pack(side=tk.LEFT, padx=5)
        ttk.Label(enc_header, text="关节编码器 (后6)", width=25, anchor=tk.CENTER).pack(side=tk.LEFT, padx=5)

        # 编码器显示标签
        self.encoder_labels: Dict[str, Tuple[ttk.Label, ttk.Label]] = {}
        for i in range(1, 7):
            row = ttk.Frame(encoder_frame)
            row.pack(fill=tk.X, pady=2)
            ttk.Label(row, text=f"J{i}", width=8, anchor=tk.CENTER).pack(side=tk.LEFT)
            me_label = ttk.Label(row, text="--", width=25, anchor=tk.CENTER, relief=tk.SUNKEN)
            me_label.pack(side=tk.LEFT, padx=5)
            je_label = ttk.Label(row, text="--", width=25, anchor=tk.CENTER, relief=tk.SUNKEN)
            je_label.pack(side=tk.LEFT, padx=5)
            self.encoder_labels[f"J{i}"] = (me_label, je_label)

        # 读取编码器按钮
        self.read_encode_btn = ttk.Button(encoder_frame, text="读取当前编码器", command=self._read_encodes)
        self.read_encode_btn.pack(pady=10)

        # ---- 状态栏 ----
        self.status_var = tk.StringVar(value="正在初始化...")
        status_label = ttk.Label(main_frame, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W)
        status_label.pack(fill=tk.X, pady=(0, 10))

        # ---- 操作按钮 ----
        btn_frame = ttk.Frame(main_frame)
        btn_frame.pack(fill=tk.X)

        self.set_origin_btn = ttk.Button(btn_frame, text="设置原点", command=self._set_origin, state=tk.DISABLED)
        self.set_origin_btn.pack(side=tk.LEFT, padx=5)

        ttk.Button(btn_frame, text="关闭", command=self._on_close).pack(side=tk.RIGHT, padx=5)

        # 关闭窗口事件
        self.dialog.protocol("WM_DELETE_WINDOW", self._on_close)

        # 初始化：读取原点参数 + 连接Socket
        self.after_id = None
        self.dialog.after(100, self._init)

    def _init(self):
        """初始化：读取原点参数 + 连接Socket"""
        # 1. 读取原点参数
        try:
            self.status_var.set("正在读取原点参数...")
            self.dialog.update_idletasks()

            mo, jo = self.ssh_service.read_machine_origin()
            self.machine_origin = mo
            self.joint_origin = jo

            for i in range(1, 7):
                key = f"J{i}"
                if key in self.origin_labels:
                    mo_label, jo_label = self.origin_labels[key]
                    mo_label.config(text=mo.get(key, "0"))
                    jo_label.config(text=jo.get(key, "0"))

            self.status_var.set("原点参数读取成功")
            self._log("原点参数读取成功")

        except Exception as e:
            self.status_var.set(f"读取原点参数失败: {str(e)}")
            messagebox.showerror("错误", f"读取原点参数失败:\n{str(e)}")

        # 2. 连接Socket
        try:
            self.status_var.set(f"正在连接Socket {self.server_ip}:10003...")
            self.dialog.update_idletasks()

            self.socket_service.connect(self.server_ip, 10003, timeout=3)
            self.status_var.set("Socket连接成功，可读取当前编码器")
            self._log(f"Socket连接成功: {self.server_ip}:10003")

        except Exception as e:
            self.status_var.set(f"Socket连接失败: {str(e)}")
            messagebox.showerror("错误", f"Socket连接失败:\n{str(e)}")

    def _read_encodes(self):
        """读取当前编码器值"""
        if not self.socket_service.is_connected:
            messagebox.showwarning("警告", "Socket未连接，无法读取")
            return

        try:
            self.read_encode_btn.config(state=tk.DISABLED)
            self.status_var.set("正在读取当前编码器...")
            self.dialog.update_idletasks()

            cmd = "ReadMotorAndJointEncode,0,;"
            self._log(f"发送: {cmd}")
            resp = self.socket_service.send_and_recv(cmd, timeout_ms=3000)
            self._log(f"返回: {resp}")

            # 解析: ReadMotorAndJointEncode,OK,M1,M2,M3,M4,M5,M6,J1,J2,J3,J4,J5,J6,;
            parts = resp.strip().rstrip(';').split(',')
            if len(parts) < 14:
                raise ValueError(f"返回数据格式异常: {resp}")

            if parts[1] != "OK":
                raise ValueError(f"返回非OK: {resp}")

            # 前6个: 电机编码器 (索引2-7)
            self.motor_encodes = parts[2:8]
            # 后6个: 关节编码器 (索引8-13)
            self.joint_encodes = parts[8:14]

            # 更新显示
            for i in range(1, 7):
                key = f"J{i}"
                if key in self.encoder_labels:
                    me_label, je_label = self.encoder_labels[key]
                    me_label.config(text=self.motor_encodes[i - 1])
                    je_label.config(text=self.joint_encodes[i - 1])

            self.set_origin_btn.config(state=tk.NORMAL)
            self.status_var.set("编码器读取成功，可设置原点")

        except Exception as e:
            self.status_var.set(f"读取编码器失败: {str(e)}")
            messagebox.showerror("错误", f"读取编码器失败:\n{str(e)}")
        finally:
            self.read_encode_btn.config(state=tk.NORMAL)

    def _set_origin(self):
        """设置原点"""
        if not self.socket_service.is_connected:
            messagebox.showwarning("警告", "Socket未连接，无法设置")
            return

        # 确认
        if not messagebox.askyesno("确认", "确定要将当前编码器值设置为新原点吗？"):
            return

        try:
            self.set_origin_btn.config(state=tk.DISABLED)
            self.status_var.set("正在设置原点...")
            self.dialog.update_idletasks()

            # 构造指令: SetHomeEncode,0,M1,M2,M3,M4,M5,M6,;
            motor_cmd = "SetHomeEncode,0," + ",".join(self.motor_encodes) + ",;"
            # 构造指令: SetJointHomeEncode,0,J1,J2,J3,J4,J5,J6,;
            joint_cmd = "SetJointHomeEncode,0," + ",".join(self.joint_encodes) + ",;"

            # 发送电机侧原点
            self._log(f"发送: {motor_cmd}")
            resp1 = self.socket_service.send_and_recv(motor_cmd, timeout_ms=3000)
            self._log(f"返回: {resp1}")
            ok1 = "OK" in resp1

            # 发送关节侧原点
            self._log(f"发送: {joint_cmd}")
            resp2 = self.socket_service.send_and_recv(joint_cmd, timeout_ms=3000)
            self._log(f"返回: {resp2}")
            ok2 = "OK" in resp2

            if ok1 and ok2:
                self.status_var.set("✅ 原点设置成功")
                messagebox.showinfo("成功", "原点设置成功！\n\n"
                                    f"电机侧: {', '.join(self.motor_encodes)}\n"
                                    f"关节侧: {', '.join(self.joint_encodes)}")
            else:
                msg = "原点设置可能失败：\n"
                if not ok1:
                    msg += f"  电机侧返回: {resp1}\n"
                if not ok2:
                    msg += f"  关节侧返回: {resp2}\n"
                self.status_var.set("❌ 原点设置失败")
                messagebox.showerror("失败", msg)

        except Exception as e:
            self.status_var.set(f"设置原点失败: {str(e)}")
            messagebox.showerror("错误", f"设置原点失败:\n{str(e)}")
        finally:
            self.set_origin_btn.config(state=tk.NORMAL)

    def _log(self, message: str):
        if self.logger:
            self.logger(message)

    def _on_close(self):
        """关闭对话框"""
        self.socket_service.disconnect()
        if self.on_close_callback:
            self.on_close_callback()
        self.dialog.destroy()
