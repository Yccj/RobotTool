import tkinter as tk
from tkinter import ttk, messagebox
import re
from typing import Callable, Dict, List, Optional
from utils import ModelHelper
from ui.log_area import LogArea


# 编码器类型映射：有定义显示定义名称，无定义显示数字
ENCODE_TYPE_MAP = {
    "0": "单编码",
    "1": "输出侧控制",
    "2": "双编码器",
    "3": "双编输入侧控制",
}


def format_encode_type(encode_type: str) -> str:
    """格式化编码器类型显示：有定义显示名称+数字，无定义显示数字"""
    if not encode_type:
        return "--"
    name = ENCODE_TYPE_MAP.get(encode_type.strip())
    return f"{name}({encode_type})" if name else encode_type


# 状态机状态映射：有定义显示定义名称，无定义显示数字
FSM_STATE_MAP = {
    "1": "初始化",
    "2": "与电箱控制板断开",
    "3": "连接电箱控制板",
    "4": "急停处理",
    "5": "急停",
    "6": "正在切断本体供电",
    "7": "本体供电已切断",
    "8": "正在准备给本体供电",
    "9": "安全光幕ErrorHanding",
    "10": "安全光幕Error",
    "11": "安全光幕处理",
    "12": "安全光幕",
    "13": "正在反初始化控制器",
    "14": "控制器已处于未初始化状态",
    "15": "正在初始化控制器",
    "16": "控制器版本过低错误",
    "17": "EtherCAT错误",
    "18": "控制器初始化后检查状态",
    "19": "复位机器人",
    "20": "机器人超出安全空间",
    "21": "机器人安全碰撞停车",
    "22": "机器人错误",
    "23": "机器人使能中",
    "24": "机器人去使能",
    "25": "机器人运动中",
    "26": "机器人长点动运动中",
    "27": "机器人停止运动中",
    "28": "机器人去使能中",
    "29": "机器人正在开启零力示教",
    "30": "机器人正在关闭零力示教",
    "31": "机器人处于零力示教",
    "32": "机器人暂停",
    "33": "机器人就绪",
    "34": "脚本运行中",
    "35": "脚本暂停处理中",
    "36": "脚本暂停",
    "37": "脚本停止中",
    "38": "脚本已停止",
    "39": "HRApp部件断开",
    "40": "HRApp部件错误",
    "41": "负载辨识",
    "42": "开关抱闸中",
    "43": "温度过低",
    "44": "机器人正在开启力控零力示教",
    "45": "机器人正在关闭力控零力示教",
    "46": "机器人处于力控零力示教",
    "47": "机器人运动回安全空间中",
    "48": "机器人暂停处理中",
    "49": "机器人继续处理中",
    "50": "程序继续处理中",
    "51": "自动力控标定中",
    "52": "安全运动错误",
}

# 设置原点要求的状态：去使能
FSM_REQUIRED_STATE = "24"



def format_fsm_state(state: str) -> str:
    """格式化状态机状态显示：有定义显示定义名称，无定义显示数字"""
    if not state:
        return "--"
    name = FSM_STATE_MAP.get(state.strip())
    return f"{name}({state})" if name else state


class OriginPage(ttk.Frame):
    """机械臂原点设置页面（独立Tab）

    连接管理已移至 ConnectionPage，本页面仅包含关节数据表和原点操作。
    使用由主窗口注入的共享 ssh_service 和 socket_service。
    """

    def __init__(self, parent, config, logger=None,
                 ssh_service=None, socket_service=None):
        super().__init__(parent)
        self.config = config
        self.logger_obj = logger
        self._log_fn = logger.log if hasattr(logger, 'log') else logger

        # 共享服务（由主窗口注入）
        self.ssh_service = ssh_service
        self.socket_service = socket_service

        # 原点参数（从idt读取的标准值）
        self.machine_origin_std: Dict[str, str] = {f"J{i}": "--" for i in range(1, 7)}
        self.joint_origin_std: Dict[str, str] = {f"J{i}": "--" for i in range(1, 7)}

        # 重启HRCPS回调（由主窗口注入，指向 ConnectionPage.restart_hrcps）
        self.on_restart_hrcps: Optional[Callable] = None

        self._create_widgets()

    def _log(self, msg: str):
        if self._log_fn:
            self._log_fn(msg)

    def set_ssh_service(self, ssh_service):
        self.ssh_service = ssh_service

    def set_socket_service(self, socket_service):
        self.socket_service = socket_service

    def set_on_restart_hrcps(self, callback):
        self.on_restart_hrcps = callback

    def _create_widgets(self):
        outer = ttk.Frame(self, padding=24)
        outer.pack(fill=tk.BOTH, expand=True)

        # ===== 关节数据表格（grid 布局，列对齐） =====
        table_frame = ttk.LabelFrame(outer, text="关节原点数据", padding=14)
        table_frame.pack(fill=tk.X, pady=(0, 16))

        ROW_HEADER = 0
        ROW_CHK = 1
        ROW_MOTOR = 2
        ROW_JOINT = 3
        ROW_MOTOR_STD = 4
        ROW_JOINT_STD = 5
        ROW_ACT_POS = 6

        # 列0为行标签，列1-6对应J1-J6
        for col in range(1, 7):
            hdr = ttk.Label(table_frame, text=f"J{col}", font=("", 11, "bold"),
                            width=10, anchor=tk.CENTER)
            hdr.grid(row=ROW_HEADER, column=col, padx=6, pady=(0, 10))

        # 行：选择需要操作的关节
        ttk.Label(table_frame, text="选择关节", font=("", 10)).grid(
            row=ROW_CHK, column=0, sticky=tk.W, pady=6)
        self.joint_chk_vars: List[tk.BooleanVar] = []
        self.joint_chk_btns = []
        for i in range(6):
            var = tk.BooleanVar(value=False)
            chk = ttk.Checkbutton(table_frame, variable=var)
            chk.grid(row=ROW_CHK, column=i + 1, padx=6, pady=6)
            self.joint_chk_vars.append(var)
            self.joint_chk_btns.append(chk)

        # 行：电机侧编码器值（输入）
        ttk.Label(table_frame, text="电机侧编码器值", font=("", 10)).grid(
            row=ROW_MOTOR, column=0, sticky=tk.W, pady=6)
        self.motor_entries: List[tk.Entry] = []
        for i in range(6):
            e = tk.Entry(table_frame, width=12, justify="center",
                         font=("", 11), relief=tk.SOLID, bd=1)
            e.grid(row=ROW_MOTOR, column=i + 1, padx=6, pady=6, ipady=3)
            self.motor_entries.append(e)

        # 行：关节侧编码器值（输入）
        ttk.Label(table_frame, text="关节侧编码器值", font=("", 10)).grid(
            row=ROW_JOINT, column=0, sticky=tk.W, pady=6)
        self.joint_entries: List[tk.Entry] = []
        for i in range(6):
            e = tk.Entry(table_frame, width=12, justify="center",
                         font=("", 11), relief=tk.SOLID, bd=1)
            e.grid(row=ROW_JOINT, column=i + 1, padx=6, pady=6, ipady=3)
            self.joint_entries.append(e)

        # 行：电机侧标准值（只读）
        ttk.Label(table_frame, text="电机侧标准值", font=("", 10)).grid(
            row=ROW_MOTOR_STD, column=0, sticky=tk.W, pady=6)
        self.motor_std_labels: Dict[str, tk.Label] = {}
        for i in range(6):
            lbl = ttk.Label(table_frame, text="--", width=12, anchor=tk.CENTER,
                            relief=tk.SUNKEN, padding=4)
            lbl.grid(row=ROW_MOTOR_STD, column=i + 1, padx=6, pady=6)
            self.motor_std_labels[f"J{i + 1}"] = lbl

        # 行：关节侧标准值（只读）
        ttk.Label(table_frame, text="关节侧标准值", font=("", 10)).grid(
            row=ROW_JOINT_STD, column=0, sticky=tk.W, pady=6)
        self.joint_std_labels: Dict[str, tk.Label] = {}
        for i in range(6):
            lbl = ttk.Label(table_frame, text="--", width=12, anchor=tk.CENTER,
                            relief=tk.SUNKEN, padding=4)
            lbl.grid(row=ROW_JOINT_STD, column=i + 1, padx=6, pady=6)
            self.joint_std_labels[f"J{i + 1}"] = lbl

        # 行：实时关节位置（只读，由 ConnectionPage 轮询刷新）
        ttk.Label(table_frame, text="实时关节位置", font=("", 10, "bold")).grid(
            row=ROW_ACT_POS, column=0, sticky=tk.W, pady=6)
        self.act_pos_labels: List[tk.Label] = []
        for i in range(6):
            lbl = ttk.Label(table_frame, text="--", width=12, anchor=tk.CENTER,
                            relief=tk.SUNKEN, padding=4,
                            background="#F0F8FF")
            lbl.grid(row=ROW_ACT_POS, column=i + 1, padx=6, pady=6)
            self.act_pos_labels.append(lbl)

        # 表格列权重
        for col in range(1, 7):
            table_frame.columnconfigure(col, weight=1)

        # ===== 底部：操作按钮 =====
        action_frame = ttk.Frame(outer)
        action_frame.pack(pady=(0, 16))
        self.disable_robot_btn = ttk.Button(
            action_frame, text="去使能",
            command=self._disable_robot, state=tk.DISABLED)
        self.disable_robot_btn.pack(side=tk.LEFT, padx=10)
        self.export_origin_btn = ttk.Button(
            action_frame, text="导出原点参数",
            command=self._export_origin_params, state=tk.DISABLED)
        self.export_origin_btn.pack(side=tk.LEFT, padx=10)
        self.get_origin_btn = ttk.Button(
            action_frame, text="获取原点信息",
            command=self._get_origin_info, state=tk.DISABLED)
        self.get_origin_btn.pack(side=tk.LEFT, padx=10)
        self.set_origin_btn = ttk.Button(
            action_frame, text="设置原点",
            command=self._set_origin, state=tk.DISABLED)
        self.set_origin_btn.pack(side=tk.LEFT, padx=10)
        self.sync_std_btn = ttk.Button(
            action_frame, text="同步标准值",
            command=self._sync_std_to_encode, state=tk.DISABLED)
        self.sync_std_btn.pack(side=tk.LEFT, padx=10)

        # ===== 操作日志区域 =====
        if self.logger_obj is not None and hasattr(self.logger_obj, 'clear'):
            self.log_area = LogArea(outer, self.logger_obj)
        else:
            from utils import Logger
            local_logger = Logger()
            local_logger.log_callback = None
            self.logger_obj = local_logger
            self.log_area = LogArea(outer, local_logger)

    def append_log(self, message: str):
        """供外部回调追加日志到本页面日志区"""
        if hasattr(self, 'log_area') and self.log_area:
            self.log_area.append_log(message)

    # ================================================================
    #  连接状态回调（由 ConnectionPage 调用）
    # ================================================================
    def on_connected(self):
        """ConnectionPage 连接成功后调用：加载标准值、清除勾选、启用按钮"""
        # 清除关节勾选状态
        for v in self.joint_chk_vars:
            v.set(False)

        # 加载原点标准值
        self._log("[OriginStd] 开始加载原点标准值")
        self._load_origin_standards()

        # 启用操作按钮
        self.disable_robot_btn.config(state=tk.NORMAL)
        self.export_origin_btn.config(state=tk.NORMAL)
        self.get_origin_btn.config(state=tk.NORMAL)
        self.set_origin_btn.config(state=tk.NORMAL)
        self.sync_std_btn.config(state=tk.NORMAL)

    def on_disconnected(self):
        """ConnectionPage 断开后调用：重置显示、禁用按钮"""
        # 重置标准值显示
        for i in range(1, 7):
            key = f"J{i}"
            self.motor_std_labels[key].config(text="--")
            self.joint_std_labels[key].config(text="--")
        self.machine_origin_std = {f"J{i}": "--" for i in range(1, 7)}
        self.joint_origin_std = {f"J{i}": "--" for i in range(1, 7)}

        # 清空编码器输入框
        for i in range(6):
            self.motor_entries[i].delete(0, tk.END)
            self.joint_entries[i].delete(0, tk.END)
            self.act_pos_labels[i].config(text="--")

        # 禁用按钮
        self.disable_robot_btn.config(state=tk.DISABLED)
        self.export_origin_btn.config(state=tk.DISABLED)
        self.get_origin_btn.config(state=tk.DISABLED)
        self.set_origin_btn.config(state=tk.DISABLED)
        self.sync_std_btn.config(state=tk.DISABLED)

    def update_act_pos(self, vals: List[str]):
        """由 ConnectionPage 轮询调用：更新实时关节位置显示"""
        for i in range(6):
            if i < len(vals):
                self.act_pos_labels[i].config(text=vals[i])

    # ================================================================
    #  原点操作逻辑
    # ================================================================
    def _load_origin_standards(self):
        """从 idt 文件读取标准原点值并显示到"标准值"区域"""
        self._log("[OriginStd] 开始从idt读取标准原点值")
        try:
            mo, jo = self.ssh_service.read_machine_origin()
            self.machine_origin_std = mo
            self.joint_origin_std = jo
            self._log("[OriginStd] 读取成功, 更新UI标签")
            for i in range(1, 7):
                key = f"J{i}"
                self.motor_std_labels[key].config(text=mo.get(key, "0"))
                self.joint_std_labels[key].config(text=jo.get(key, "0"))
            self._log("[OriginStd] 标准值已显示到界面")
        except Exception as e:
            self._log(f"[OriginStd] 加载失败: {type(e).__name__}: {str(e)}")

    def _any_joint_selected(self) -> bool:
        return any(v.get() for v in self.joint_chk_vars)

    def _disable_robot(self):
        """通过共享 Socket 服务发送机器人去使能指令。"""
        if not self.socket_service or not self.socket_service.is_connected:
            messagebox.showwarning("去使能", "Socket未连接，请先在连接管理页面连接服务器")
            return
        self.disable_robot_btn.config(state=tk.DISABLED)
        try:
            reply = self.socket_service.send_and_recv("GrpDisable,0,;", timeout_ms=3000)
            if reply.strip() != "GrpDisable,OK,;":
                raise RuntimeError(f"GrpDisable 返回：{reply}")
            self._log("[Origin] 机器人去使能成功")
            messagebox.showinfo("去使能", "机器人去使能成功")
        except Exception as exc:
            self._log(f"[Origin] 机器人去使能失败：{exc}")
            messagebox.showerror("去使能失败", str(exc))
        finally:
            self.disable_robot_btn.config(
                state=tk.NORMAL if self.socket_service.is_connected else tk.DISABLED)

    def _export_origin_params(self):
        """导出原点参数文件 HRIdentify_MachineOrigin.idt 到本地"""
        if not self.ssh_service or not self.ssh_service.is_connected:
            self._log("[Export] 失败: SSH未连接")
            messagebox.showwarning("提示", "SSH未连接，请先在连接管理页面连接服务器")
            return

        remote_path = "/usr/local/etc/HRCPS/HRIdentify_MachineOrigin.idt"
        self._log(f"[Export] ===== 开始导出原点参数 =====")
        self._log(f"[Export] 远程文件: {remote_path}")

        from tkinter import filedialog
        init_name = "HRIdentify_MachineOrigin.idt"
        local_path = filedialog.asksaveasfilename(
            title="保存原点参数文件",
            defaultextension=".idt",
            initialfile=init_name,
            filetypes=[("IDT 文件", "*.idt"), ("所有文件", "*.*")]
        )
        if not local_path:
            self._log("[Export] 用户取消保存")
            return

        self._log(f"[Export] 本地保存路径: {local_path}")
        try:
            self.export_origin_btn.config(state=tk.DISABLED)
            self.ssh_service.download_file(remote_path, local_path)
            self._log(f"[Export] ✅ 原点参数导出成功: {local_path}")
            messagebox.showinfo("成功", f"原点参数已导出至:\n{local_path}")
        except Exception as e:
            self._log(f"[Export] ❌ 导出失败: {type(e).__name__}: {str(e)}")
            messagebox.showerror("导出失败", f"原点参数导出失败:\n{str(e)}")
        finally:
            self.export_origin_btn.config(state=tk.NORMAL)

    def _sync_std_to_encode(self):
        """同步：将电机侧/关节侧标准值填入对应的编码器值输入框"""
        # 检查标准值是否已加载（未加载时为"--"）
        motor_unavailable = all(
            self.machine_origin_std.get(f"J{i}", "--") in ("--", "") for i in range(1, 7))
        joint_unavailable = all(
            self.joint_origin_std.get(f"J{i}", "--") in ("--", "") for i in range(1, 7))
        if motor_unavailable and joint_unavailable:
            self._log("[Sync] 失败: 标准值未加载，请先连接服务器或重新加载")
            messagebox.showwarning("提示", "标准值未加载，无法同步。\n请确保已连接服务器并成功加载原点参数。")
            return

        self._log("[Sync] ===== 开始同步标准值到编码器值 =====")
        try:
            self.sync_std_btn.config(state=tk.DISABLED)

            motor_vals = []
            joint_vals = []
            for i in range(6):
                key = f"J{i + 1}"

                # 电机侧
                mv = self.machine_origin_std.get(key, "--")
                if mv in ("--", ""):
                    mv = "0"
                self.motor_entries[i].delete(0, tk.END)
                self.motor_entries[i].insert(0, mv)
                motor_vals.append(mv)

                # 关节侧
                jv = self.joint_origin_std.get(key, "--")
                if jv in ("--", ""):
                    jv = "0"
                self.joint_entries[i].delete(0, tk.END)
                self.joint_entries[i].insert(0, jv)
                joint_vals.append(jv)

            self._log(f"[Sync] 电机侧编码器值: {motor_vals}")
            self._log(f"[Sync] 关节侧编码器值: {joint_vals}")
            self._log("[Sync] ✅ 标准值已同步到编码器值输入框")
            messagebox.showinfo("成功", "标准值已同步到编码器值输入框")
        except Exception as e:
            self._log(f"[Sync] 异常: {type(e).__name__}: {str(e)}")
            messagebox.showerror("失败", f"同步标准值失败:\n{str(e)}")
        finally:
            self.sync_std_btn.config(state=tk.NORMAL)

    def _get_origin_info(self):
        """获取原点信息：发 ReadMotorAndJointEncode,0,; 填充 12 个编码器输入框"""
        if not self.socket_service or not self.socket_service.is_connected:
            self._log("[GetEnc] 失败: Socket未连接")
            messagebox.showwarning("提示", "Socket未连接，请先在连接管理页面连接服务器")
            return

        # 重置关节勾选状态
        for v in self.joint_chk_vars:
            v.set(False)

        self._log("[GetEnc] ===== 获取当前编码器值 =====")
        try:
            self.get_origin_btn.config(state=tk.DISABLED)
            self.set_origin_btn.config(state=tk.DISABLED)

            cmd = "ReadMotorAndJointEncode,0,;"
            self._log(f"[GetEnc] 发送指令: {cmd}")
            resp = self.socket_service.send_and_recv(cmd, timeout_ms=3000)
            self._log(f"[GetEnc] 收到返回: {resp}")

            # 解析返回
            self._log("[GetEnc] 开始解析返回数据")
            parts = resp.strip().rstrip(';').split(',')
            self._log(f"[GetEnc] 拆分为 {len(parts)} 段: {parts}")
            if len(parts) < 14:
                self._log(f"[GetEnc] 段数不足: 期望>=14, 实际={len(parts)}")
                raise ValueError(f"返回数据格式异常: {resp}")
            if parts[1] != "OK":
                self._log(f"[GetEnc] 状态非OK: parts[1]={parts[1]}")
                raise ValueError(f"返回非OK: {resp}")

            motor = parts[2:8]
            joint = parts[8:14]
            self._log(f"[GetEnc] 电机侧(前6): {motor}")
            self._log(f"[GetEnc] 关节侧(后6): {joint}")

            # 填入输入框
            self._log("[GetEnc] 填入UI输入框")
            for i in range(6):
                self.motor_entries[i].delete(0, tk.END)
                self.motor_entries[i].insert(0, motor[i])
                self.joint_entries[i].delete(0, tk.END)
                self.joint_entries[i].insert(0, joint[i])

            self._log("[GetEnc] ===== 当前编码器值读取完成 =====")

        except Exception as e:
            self._log(f"[GetEnc] 失败: {type(e).__name__}: {str(e)}")
            messagebox.showerror("失败", f"获取原点信息失败:\n{str(e)}")
        finally:
            self.get_origin_btn.config(state=tk.NORMAL)
            self.set_origin_btn.config(state=tk.NORMAL)

    def _collect_values(self, entries: List[tk.Entry], std_values: Dict[str, str]) -> List[str]:
        """按勾选状态收集编码值：勾选用实时输入框值，未勾选用标准值"""
        result = []
        for i in range(6):
            key = f"J{i + 1}"
            if self.joint_chk_vars[i].get():
                v = entries[i].get().strip()
                result.append(v if v else std_values.get(key, "0"))
            else:
                result.append(std_values.get(key, "0"))
        return result

    def _read_fsm_state_once(self):
        """实时读取一次状态机状态码（用于设置原点前的校验）"""
        cmd = "ReadCurFSM,0,;"
        resp = self.socket_service.send_and_recv(cmd, timeout_ms=3000, silent=True)
        m = re.search(r'(\d+)', resp or "")
        if m:
            return m.group(1)
        self._log(f"[FSM] 返回无法解析: {resp}")
        return None

    def _is_fsm_ready_for_set_origin(self) -> bool:
        """检查状态机是否处于设置原点要求的状态（去使能）"""
        return self._read_fsm_state_once() == FSM_REQUIRED_STATE

    def _set_origin(self):
        """设置原点：按勾选状态分别发送两条指令"""
        if not self.socket_service or not self.socket_service.is_connected:
            self._log("[SetOrigin] 失败: Socket未连接")
            messagebox.showwarning("提示", "Socket未连接，请先在连接管理页面连接服务器")
            return
        if not self._any_joint_selected():
            self._log("[SetOrigin] 失败: 未勾选任何关节")
            messagebox.showwarning("提示", "请至少勾选一个关节")
            return

        # 状态机校验
        if not self._is_fsm_ready_for_set_origin():
            latest = self._read_fsm_state_once()
            cur = format_fsm_state(latest) if latest else "--"
            self._log(f"[SetOrigin] 失败: 当前状态非去使能({FSM_REQUIRED_STATE}), 实际={latest}")
            messagebox.showwarning(
                "状态不允许",
                f"设置原点要求机械臂处于「机器人去使能(24)」状态。\n\n"
                f"当前状态: {cur}\n\n"
                f"请先将机器人去使能后再设置原点。"
            )
            return

        chk_states = [f"J{i+1}={'ON' if self.joint_chk_vars[i].get() else 'OFF'}" for i in range(6)]
        self._log(f"[SetOrigin] ===== 设置原点开始 =====")
        self._log(f"[SetOrigin] 勾选状态: {', '.join(chk_states)}")

        motor_vals = self._collect_values(self.motor_entries, self.machine_origin_std)
        joint_vals = self._collect_values(self.joint_entries, self.joint_origin_std)
        self._log(f"[SetOrigin] 收集电机侧值(勾选=实时/未勾选=标准): {motor_vals}")
        self._log(f"[SetOrigin] 收集关节侧值(勾选=实时/未勾选=标准): {joint_vals}")

        if not messagebox.askyesno(
            "确认",
            f"即将设置原点（勾选轴=实时值，未勾选轴=标准值）：\n"
            f"  电机侧: {', '.join(motor_vals)}\n"
            f"  关节侧: {', '.join(joint_vals)}\n\n"
            f"确认发送?"
        ):
            self._log("[SetOrigin] 用户取消, 放弃设置")
            return

        try:
            self.set_origin_btn.config(state=tk.DISABLED)
            self.get_origin_btn.config(state=tk.DISABLED)

            # 指令1: 电机侧
            cmd1 = "SetHomeEncode,0," + ",".join(motor_vals) + ",;"
            self._log(f"[SetOrigin] 指令1(电机侧): {cmd1}")
            resp1 = self.socket_service.send_and_recv(cmd1, timeout_ms=3000)
            self._log(f"[SetOrigin] 指令1返回: {resp1}")
            ok1 = "OK" in resp1
            self._log(f"[SetOrigin] 指令1判定: {'成功' if ok1 else '失败'}")

            # 指令2: 关节侧
            cmd2 = "SetJointHomeEncode,0," + ",".join(joint_vals) + ",;"
            self._log(f"[SetOrigin] 指令2(关节侧): {cmd2}")
            resp2 = self.socket_service.send_and_recv(cmd2, timeout_ms=3000)
            self._log(f"[SetOrigin] 指令2返回: {resp2}")
            ok2 = "OK" in resp2
            self._log(f"[SetOrigin] 指令2判定: {'成功' if ok2 else '失败'}")

            if ok1 and ok2:
                self._log("[SetOrigin] ✅ 两条指令均成功, 原点设置完成")
                # 原点设置需重启HRCPS才生效，通过回调调用 ConnectionPage.restart_hrcps
                if messagebox.askyesno("成功", "原点设置成功！\n\n需重启HRCPS服务后才生效，是否立即重启？"):
                    if self.on_restart_hrcps:
                        self.on_restart_hrcps()
            else:
                self._log(f"[SetOrigin] ❌ 设置失败: 指令1={'OK' if ok1 else 'FAIL'}, 指令2={'OK' if ok2 else 'FAIL'}")
                msg_lines = ["原点设置可能失败:"]
                if not ok1:
                    msg_lines.append(f"  SetHomeEncode 返回: {resp1}")
                if not ok2:
                    msg_lines.append(f"  SetJointHomeEncode 返回: {resp2}")
                messagebox.showerror("失败", "\n".join(msg_lines))

        except Exception as e:
            self._log(f"[SetOrigin] 异常: {type(e).__name__}: {str(e)}")
            messagebox.showerror("失败", f"设置原点失败:\n{str(e)}")
        finally:
            self.set_origin_btn.config(state=tk.NORMAL)
            self.get_origin_btn.config(state=tk.NORMAL)
