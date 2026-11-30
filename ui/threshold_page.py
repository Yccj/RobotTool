import tkinter as tk
from tkinter import ttk, messagebox
import json
import threading
import time
from typing import Callable, Optional

from ui.log_area import LogArea
from utils import FileHelper

# 安全等级列表
SAFE_LEVELS = ["L0", "L1", "L2", "L3", "L4", "L5"]


class ThresholdPage(ttk.Frame):
    """碰撞阈值修改页面（独立 Tab）

    从远端 hard 文件读取 SafeLevel 配置，支持 L0-L5 等级切换，
    显示并修改 CollidThreshold_Axis1-6 和 CollidThreshold1_Axis1-6，
    保存后写回 hard 文件。
    """

    def __init__(self, parent, config, logger=None,
                 ssh_service=None, get_model_callback=None, socket_service=None):
        super().__init__(parent)
        self.config = config
        self.logger_obj = logger
        self._log_fn = logger.log if hasattr(logger, 'log') else logger
        self.ssh_service = ssh_service
        self.get_model_callback = get_model_callback
        self.socket_service = socket_service

        # 重启 HRCPS 回调（由主窗口注入，指向 ConnectionPage.restart_hrcps）
        self.on_restart_hrcps: Optional[Callable] = None

        # 当前加载的 hard 文件 JSON 数据与路径
        self._hard_data = None
        self._hard_file_path = None

        self._create_widgets()

    def _log(self, msg: str):
        if self._log_fn:
            self._log_fn(msg)

    def set_on_restart_hrcps(self, callback):
        self.on_restart_hrcps = callback

    def append_log(self, message: str):
        """供外部回调追加日志到本页面日志区"""
        if hasattr(self, 'log_area') and self.log_area:
            self.log_area.append_log(message)

    # ================================================================
    #  UI 构建
    # ================================================================
    def _create_widgets(self):
        outer = ttk.Frame(self, padding=16)
        outer.pack(fill=tk.BOTH, expand=True)

        # ===== 顶部控制栏 =====
        ctrl_frame = ttk.LabelFrame(outer, text="碰撞阈值配置", padding=10)
        ctrl_frame.pack(fill=tk.X, pady=(0, 12))
        # 空的 grid 列默认宽度为 0，给右侧控件之间的列保留实际空间。
        for col in range(7, 12):
            ctrl_frame.grid_columnconfigure(col, minsize=24)

        # 第一行：等级选择 + 模型 + 按钮
        ttk.Label(ctrl_frame, text="安全等级:").grid(row=0, column=0, padx=4, pady=6)
        self.level_var = tk.StringVar(value="L5")
        self.level_combo = ttk.Combobox(ctrl_frame, textvariable=self.level_var,
                                        values=SAFE_LEVELS, state="readonly", width=8)
        self.level_combo.grid(row=0, column=1, padx=4, pady=6)
        self.level_combo.bind("<<ComboboxSelected>>", lambda e: self._on_level_changed())

        ttk.Label(ctrl_frame, text="当前模型:").grid(row=0, column=2, padx=(20, 4), pady=6)
        self.model_label = ttk.Label(ctrl_frame, text="--", font=("", 11, "bold"))
        self.model_label.grid(row=0, column=3, padx=4, pady=6)

        self.load_btn = ttk.Button(ctrl_frame, text="加载阈值", state=tk.DISABLED,
                                   command=self._click_load)
        self.load_btn.grid(row=0, column=4, padx=(20, 4), pady=6)

        self.save_btn = ttk.Button(ctrl_frame, text="保存阈值", state=tk.DISABLED,
                                   command=self._click_save)
        self.save_btn.grid(row=0, column=5, padx=4, pady=6)

        self.restart_btn = ttk.Button(ctrl_frame, text="重启HRCPS", state=tk.DISABLED,
                                      command=self._click_restart)
        self.restart_btn.grid(row=0, column=6, padx=4, pady=6)
        self.current_collide_var = tk.StringVar(value="当前安全碰撞等级: --")
        self.current_collide_label = ttk.Label(ctrl_frame, textvariable=self.current_collide_var,
                                               foreground="#1F6FEB", font=("", 11, "bold"))
        self.current_collide_label.grid(row=0, column=12, padx=(28, 4), pady=6, sticky=tk.W)
        ttk.Label(ctrl_frame, text="设置安全等级:", font=("", 11, "bold")).grid(row=1, column=12, padx=(28, 4), pady=(2, 6), sticky=tk.W)
        self.set_collide_level_var = tk.StringVar(value="L5")
        self.set_collide_level_combo = ttk.Combobox(
            ctrl_frame, textvariable=self.set_collide_level_var,
            values=SAFE_LEVELS, state="readonly", width=6)
        self.set_collide_level_combo.grid(row=1, column=13, padx=4, pady=(2, 6), sticky=tk.W)
        self.set_collide_level_btn = ttk.Button(ctrl_frame, text="设置", state=tk.DISABLED,
                                                command=self._set_collide_level)
        self.set_collide_level_btn.grid(row=1, column=14, padx=4, pady=(2, 6), sticky=tk.W)

        # 第二行：hard 文件路径显示
        ttk.Label(ctrl_frame, text="hard 文件:").grid(row=1, column=0, padx=4, pady=(2, 6), sticky=tk.W)
        self.path_label = ttk.Label(ctrl_frame, text="--", foreground="gray")
        self.path_label.grid(row=1, column=1, columnspan=6, padx=4, pady=(2, 6), sticky=tk.W)

        # ===== 阈值表格 =====
        table_frame = ttk.LabelFrame(outer, text="碰撞阈值参数", padding=14)
        table_frame.pack(fill=tk.X, pady=(0, 12))

        ROW_HEADER = 0
        ROW_THRESHOLD = 1
        ROW_THRESHOLD1 = 2

        # 列头
        ttk.Label(table_frame, text="", width=16).grid(row=ROW_HEADER, column=0)
        for col in range(1, 7):
            ttk.Label(table_frame, text=f"J{col}", font=("", 11, "bold"),
                      width=10, anchor=tk.CENTER).grid(
                row=ROW_HEADER, column=col, padx=6, pady=(0, 8))

        # CollidThreshold 行
        ttk.Label(table_frame, text="碰撞阈值\n(CollidThreshold)", font=("", 10)).grid(
            row=ROW_THRESHOLD, column=0, sticky=tk.W, pady=6)
        self.threshold_entries = []
        for i in range(6):
            e = tk.Entry(table_frame, width=10, justify="center",
                         font=("", 11), relief=tk.SOLID, bd=1)
            e.grid(row=ROW_THRESHOLD, column=i + 1, padx=6, pady=6, ipady=3)
            self.threshold_entries.append(e)

        # CollidThreshold1 行
        ttk.Label(table_frame, text="碰撞阈值1\n(CollidThreshold1)", font=("", 10)).grid(
            row=ROW_THRESHOLD1, column=0, sticky=tk.W, pady=6)
        self.threshold1_entries = []
        for i in range(6):
            e = tk.Entry(table_frame, width=10, justify="center",
                         font=("", 11), relief=tk.SOLID, bd=1)
            e.grid(row=ROW_THRESHOLD1, column=i + 1, padx=6, pady=6, ipady=3)
            self.threshold1_entries.append(e)

        # 参考值注释
        ref_frame = ttk.LabelFrame(table_frame, text="参考值", padding=6)
        ref_frame.grid(row=3, column=0, columnspan=7, sticky=tk.EW, pady=(10, 0))
        ttk.Label(ref_frame,
                  text="S20 碰撞阈值参考值  J1-J6: 200, 367, 100, 160, 100, 100",
                  font=("", 9), foreground="#1F6FEB").pack(anchor=tk.W)
        ttk.Label(ref_frame,
                  text="S20 碰撞阈值1参考值 J1-J6: 200, 260, 160, 140, 80, 60",
                  font=("", 9), foreground="#1F6FEB").pack(anchor=tk.W)
        ttk.Label(ref_frame,
                  text="S30 碰撞阈值参考值  J1-J6: 390, 634, 390, 180, 150, 150",
                  font=("", 9), foreground="#1F6FEB").pack(anchor=tk.W)
        ttk.Label(ref_frame,
                  text="S30 碰撞阈值1参考值 J1-J6: 390, 420, 332, 170, 140, 130",
                  font=("", 9), foreground="#1F6FEB").pack(anchor=tk.W)

        # 模型快捷调整按钮（仅匹配模型时启用）
        btn_row = ttk.Frame(table_frame)
        btn_row.grid(row=4, column=0, columnspan=7, sticky=tk.E, pady=(8, 0))
        self.s30_btn = ttk.Button(btn_row, text="S30-1300", state=tk.DISABLED,
                                 command=self._click_s30)
        self.s30_btn.pack(side=tk.RIGHT, padx=4)
        self.s20_btn = ttk.Button(btn_row, text="S20-1300", state=tk.DISABLED,
                                  command=self._click_s20)
        self.s20_btn.pack(side=tk.RIGHT, padx=4)

        # ===== 日志区 =====
        self.log_area = LogArea(outer, self.logger_obj)

    # ================================================================
    #  连接状态回调
    # ================================================================
    def on_connected(self):
        """ConnectionPage 连接成功后调用"""
        self.load_btn.config(state=tk.NORMAL)
        self.restart_btn.config(state=tk.NORMAL)
        self.set_collide_level_btn.config(state=tk.NORMAL)
        self._read_current_collide_level()
        self._update_model_display()
        # 自动加载阈值数据
        self._click_load()

    def on_refresh(self):
        """刷新按钮触发：同步更新模型标签和按钮状态后重新加载阈值"""
        self._update_model_display()
        self._click_load()

    def _update_model_display(self):
        """从回调获取最新模型，更新模型标签和 S20/S30 按钮启用状态"""
        model = "--"
        if self.get_model_callback:
            model = self.get_model_callback() or "--"
        self.model_label.config(text=model)

        model_str = str(model)
        self.s20_btn.config(state=tk.NORMAL if "S20" in model_str else tk.DISABLED)
        self.s30_btn.config(state=tk.NORMAL if "S30" in model_str else tk.DISABLED)

    def on_disconnected(self):
        """ConnectionPage 断开后调用"""
        self.model_label.config(text="--")
        self.path_label.config(text="--")
        self.load_btn.config(state=tk.DISABLED)
        self.save_btn.config(state=tk.DISABLED)
        self.restart_btn.config(state=tk.DISABLED)
        self.set_collide_level_btn.config(state=tk.DISABLED)
        self.current_collide_var.set("当前安全碰撞等级: --")
        self.s20_btn.config(state=tk.DISABLED)
        self.s30_btn.config(state=tk.DISABLED)
        self._hard_data = None
        self._hard_file_path = None
        for e in self.threshold_entries + self.threshold1_entries:
            e.delete(0, tk.END)

    # ================================================================
    #  等级切换
    # ================================================================
    def _on_level_changed(self):
        """切换安全等级时，从已加载的 JSON 中重新填充 UI"""
        if self._hard_data:
            self._populate_ui()

    # ================================================================
    #  加载阈值
    # ================================================================
    def _click_load(self):
        if not self.ssh_service or not self.ssh_service.is_connected:
            messagebox.showwarning("提示", "请先连接服务器")
            return

        model = None
        if self.get_model_callback:
            model = self.get_model_callback()
        if not model or model == "未连接服务器":
            messagebox.showwarning("提示", "未获取到当前模型，请先在连接管理页面读取模型")
            return

        self.load_btn.config(state=tk.DISABLED)
        self.save_btn.config(state=tk.DISABLED)
        threading.Thread(target=self._do_load, args=(model,), daemon=True).start()

    def _do_load(self, model: str):
        try:
            # 检测系统路径（新系统 vs 旧系统）
            hard_dir = self._detect_hard_dir()
            if not hard_dir:
                self._ui_log("[Threshold] ❌ 未找到 hard 文件目录")
                self._after(lambda: messagebox.showerror("错误", "未找到 hard 文件目录"))
                return

            # 查找匹配的 hard 文件
            hard_file = self._find_hard_file(hard_dir, model)
            if not hard_file:
                msg = f"未找到模型 {model} 对应的 hard 文件"
                self._ui_log(f"[Threshold] ❌ {msg}")
                self._after(lambda: messagebox.showerror("错误", msg))
                return

            self._hard_file_path = f"{hard_dir}/{hard_file}"
            self._ui_log(f"[Threshold] 读取 hard 文件: {self._hard_file_path}")
            self._after(lambda: self.path_label.config(text=self._hard_file_path))

            # 读取并解析 JSON（GBK/ANSI，自动剥离 UTF-8 BOM）
            content = FileHelper.decode_gbk(
                self.ssh_service.read_file_content(self._hard_file_path))
            self._hard_data = json.loads(content)

            self._ui_log("[Threshold] ✅ hard 文件解析成功")
            self._after(self._populate_ui)
            self._after(lambda: self.save_btn.config(state=tk.NORMAL))

        except json.JSONDecodeError as e:
            err = f"hard 文件 JSON 解析失败: {str(e)}"
            self._ui_log(f"[Threshold] ❌ {err}")
            self._after(lambda: messagebox.showerror("解析失败", err))
        except Exception as e:
            err = f"{type(e).__name__}: {str(e)}"
            self._ui_log(f"[Threshold] ❌ 加载失败: {err}")
            self._after(lambda: messagebox.showerror("加载失败", err))
        finally:
            self._after(lambda: self.load_btn.config(state=tk.NORMAL))

    def _detect_hard_dir(self) -> str:
        """检测系统路径：新系统优先，旧系统回退"""
        candidates = [
            "/usr/local/RobotOS/home/RobotOS/HRCPS/hard",
            "/usr/local/bin/Robot/HRCPS/hard",
        ]
        for d in candidates:
            try:
                out, _, _ = self.ssh_service.execute_command(f"[ -d '{d}' ] && echo OK")
                if "OK" in out:
                    return d
            except Exception:
                pass
        # 默认返回旧系统路径
        return "/usr/local/bin/Robot/HRCPS/hard"

    def _find_hard_file(self, hard_dir: str, model: str) -> Optional[str]:
        """在 hard 目录中查找与模型匹配的 .hard 文件"""
        original_path = self.ssh_service.current_path
        try:
            self.ssh_service.change_directory(hard_dir)
            files = self.ssh_service.list_files()
            hard_files = [f for f in files if f.name.endswith('.hard')]

            if not hard_files:
                self._ui_log("[Threshold] hard 目录下无 .hard 文件")
                return None

            # 1. 精确匹配 HR_{model}.hard
            target = f"HR_{model}.hard"
            matched = [f for f in hard_files if f.name == target]
            if matched:
                self._ui_log(f"[Threshold] 精确匹配: {matched[0].name}")
                return matched[0].name

            # 2. 模型关键词匹配
            for f in hard_files:
                if model in f.name:
                    self._ui_log(f"[Threshold] 关键词匹配: {f.name}")
                    return f.name

            # 3. 只有一个 hard 文件时直接使用
            if len(hard_files) == 1:
                self._ui_log(f"[Threshold] 唯一 hard 文件: {hard_files[0].name}")
                return hard_files[0].name

            self._ui_log(f"[Threshold] 未找到匹配的 hard 文件 (共 {len(hard_files)} 个)")
            return None

        except Exception as e:
            self._ui_log(f"[Threshold] 查找 hard 文件失败: {str(e)}")
            return None
        finally:
            try:
                if original_path:
                    self.ssh_service.change_directory(original_path)
            except Exception:
                pass

    def _populate_ui(self):
        """将 JSON 数据填充到 UI 输入框"""
        if not self._hard_data:
            return
        try:
            level = self.level_var.get()
            safe_level = self._hard_data["HRC"]["Robot0"]["SafeLevel"][level]

            for i in range(6):
                # CollidThreshold_Axis{1-6}
                key = f"CollidThreshold_Axis{i + 1}"
                val = str(safe_level.get(key, ""))
                self.threshold_entries[i].delete(0, tk.END)
                self.threshold_entries[i].insert(0, val)

                # CollidThreshold1_Axis{1-6}
                key1 = f"CollidThreshold1_Axis{i + 1}"
                val1 = str(safe_level.get(key1, ""))
                self.threshold1_entries[i].delete(0, tk.END)
                self.threshold1_entries[i].insert(0, val1)

            self._ui_log(f"[Threshold] 已加载等级 {level} 的碰撞阈值 (J1-J6)")

        except KeyError as e:
            err = f"hard 文件中未找到 SafeLevel.{self.level_var.get()} 配置: {str(e)}"
            self._ui_log(f"[Threshold] ❌ {err}")
            messagebox.showerror("数据错误", err)
        except Exception as e:
            err = f"{type(e).__name__}: {str(e)}"
            self._ui_log(f"[Threshold] ❌ 填充 UI 失败: {err}")
            messagebox.showerror("错误", err)

    # ================================================================
    #  保存阈值
    # ================================================================
    def _click_save(self):
        if not self._hard_data or not self._hard_file_path:
            messagebox.showwarning("提示", "请先加载阈值数据")
            return

        self.save_btn.config(state=tk.DISABLED)
        threading.Thread(target=self._do_save, daemon=True).start()

    def _do_save(self):
        try:
            level = self.level_var.get()

            # 校验输入值
            for i in range(6):
                for entries, label in [(self.threshold_entries, "CollidThreshold"),
                                       (self.threshold1_entries, "CollidThreshold1")]:
                    val = entries[i].get().strip()
                    if not val:
                        raise ValueError(f"{label}_Axis{i + 1} 不能为空")
                    try:
                        float(val)
                    except ValueError:
                        raise ValueError(f"{label}_Axis{i + 1} 必须为数字, 当前值: {val}")

            # 更新 JSON 数据
            safe_level = self._hard_data["HRC"]["Robot0"]["SafeLevel"][level]
            for i in range(6):
                safe_level[f"CollidThreshold_Axis{i + 1}"] = self.threshold_entries[i].get().strip()
                safe_level[f"CollidThreshold1_Axis{i + 1}"] = self.threshold1_entries[i].get().strip()

            # 序列化 JSON（保持 tab 缩进，与原文件格式一致）
            content = json.dumps(self._hard_data, indent='\t', ensure_ascii=False)

            self._ui_log(f"[Threshold] 正在保存到: {self._hard_file_path}")

            # 尝试 SFTP 直接写入
            saved = False
            try:
                self.ssh_service.write_file_content(
                    self._hard_file_path, content.encode('utf-8'))
                self._ui_log("[Threshold] ✅ SFTP 写入成功")
                saved = True
            except Exception as sftp_err:
                self._ui_log(f"[Threshold] SFTP 写入失败: {str(sftp_err)}，尝试 sudo 方式...")
                saved = self._save_via_sudo(content)

            if saved:
                self._ui_log("[Threshold] ✅ 碰撞阈值保存成功")
                self._after(lambda: messagebox.showinfo(
                    "成功",
                    f"碰撞阈值已保存到 {level}\n\n"
                    f"文件: {self._hard_file_path}\n\n"
                    f"需重启 HRCPS 使配置生效"))
            else:
                self._after(lambda: messagebox.showerror(
                    "保存失败", "SFTP 和 sudo 方式均写入失败，请检查权限"))

        except ValueError as e:
            self._ui_log(f"[Threshold] ❌ 输入校验失败: {str(e)}")
            self._after(lambda: messagebox.showerror("输入错误", str(e)))
        except Exception as e:
            err = f"{type(e).__name__}: {str(e)}"
            self._ui_log(f"[Threshold] ❌ 保存失败: {err}")
            self._after(lambda: messagebox.showerror("保存失败", err))
        finally:
            self._after(lambda: self.save_btn.config(state=tk.NORMAL))

    def _save_via_sudo(self, content: str) -> bool:
        """通过 sudo 方式写入文件（写入 /tmp 后 sudo cp 到目标路径）"""
        tmp_path = f"/tmp/threshold_tmp_{int(time.time())}.hard"
        try:
            # 写入临时文件（/tmp 通常有写权限）
            self.ssh_service.write_file_content(tmp_path, content.encode('utf-8'))
            self._ui_log(f"[Threshold] 临时文件已写入: {tmp_path}")

            # sudo cp 到目标路径并设置权限
            cmd = (f"cp '{tmp_path}' '{self._hard_file_path}' && "
                   f"chmod 777 '{self._hard_file_path}'")
            out, err, code = self.ssh_service.execute_command_with_sudo_fallback(
                cmd, sudo_on=True)
            if code != 0:
                self._ui_log(f"[Threshold] sudo cp 失败(code={code}): {err}")
                return False
            self._ui_log("[Threshold] ✅ sudo 方式写入成功")
            return True
        except Exception as e:
            self._ui_log(f"[Threshold] sudo 方式失败: {str(e)}")
            return False
        finally:
            try:
                self.ssh_service.execute_command(f"rm -f '{tmp_path}'")
            except Exception:
                pass

    # ================================================================
    #  重启 HRCPS
    # ================================================================
    def _click_restart(self):
        if self.on_restart_hrcps:
            self.on_restart_hrcps()

    # ================================================================
    #  模型快捷调整按钮
    # ================================================================
    def _set_collide_level(self):
        if not self.socket_service:
            return
        text = self.set_collide_level_var.get().strip()
        try:
            level = int(text[1:]) if text.upper().startswith("L") else int(text)
            if not 0 <= level <= 5: raise ValueError
        except ValueError:
            messagebox.showwarning("提示", "请选择有效的安全等级 L0-L5")
            return
        self.set_collide_level_btn.config(state=tk.DISABLED)
        def work():
            try:
                resp = self.socket_service.send_and_recv(f"SetCollideLevel,0,{level},;", timeout_ms=3000)
                parts = (resp or "").strip().rstrip(";").split(",")
                if len(parts) < 2 or parts[0].strip() != "SetCollideLevel" or parts[1].strip() != "OK":
                    self._after(lambda: messagebox.showerror("设置失败", f"控制器返回: {resp}"))
                self._read_current_collide_level()
            except Exception as exc:
                self._after(lambda: messagebox.showerror("设置失败", str(exc)))
            finally:
                self._after(lambda: self.set_collide_level_btn.config(state=tk.NORMAL))
        threading.Thread(target=work, daemon=True).start()

    def _read_current_collide_level(self):
        if not self.socket_service:
            return
        def work():
            try:
                resp = self.socket_service.send_and_recv("GetCollideLevel,0,;", timeout_ms=3000)
                parts = (resp or "").strip().rstrip(";").split(",")
                if len(parts) >= 3 and parts[0].strip() == "GetCollideLevel" and parts[1].strip() == "OK":
                    value = parts[2].strip()
                    self._after(lambda: self.current_collide_var.set(f"当前安全碰撞等级: {value}"))
                else:
                    self._after(lambda: self.current_collide_var.set("当前安全碰撞等级: 读取失败"))
            except Exception:
                self._after(lambda: self.current_collide_var.set("当前安全碰撞等级: 读取失败"))
        threading.Thread(target=work, daemon=True).start()

    def _click_s20(self):
        """S20-1300: CollidThreshold 和 CollidThreshold1 参数
        J2 轴 +100，其余 J1/J3/J4/J5/J6 轴 *2"""
        for entries, label in [(self.threshold_entries, "CollidThreshold"),
                               (self.threshold1_entries, "CollidThreshold1")]:
            for i in range(6):
                try:
                    val = float(entries[i].get().strip())
                except ValueError:
                    continue
                if i == 1:  # J2
                    val += 100
                else:       # J1, J3-J6
                    val *= 2
                entries[i].delete(0, tk.END)
                entries[i].insert(0, str(int(val)) if val == int(val) else str(val))
        self._log("[Threshold] S20-1300 已应用: J2+100, 其余轴*2")

    def _click_s30(self):
        """S30-1300: CollidThreshold 和 CollidThreshold1 参数
        J1-J6 全部轴 +100"""
        for entries, label in [(self.threshold_entries, "CollidThreshold"),
                               (self.threshold1_entries, "CollidThreshold1")]:
            for i in range(6):
                try:
                    val = float(entries[i].get().strip())
                except ValueError:
                    continue
                val += 100
                entries[i].delete(0, tk.END)
                entries[i].insert(0, str(int(val)) if val == int(val) else str(val))
        self._log("[Threshold] S30-1300 已应用: J1-J6 全部+100")

    # ================================================================
    #  工具方法
    # ================================================================
    def _after(self, callback):
        """线程安全的 UI 更新：转发到主线程执行"""
        try:
            self.after(0, callback)
        except Exception:
            pass

    def _ui_log(self, msg: str):
        """线程安全的日志输出"""
        self._after(lambda: self._log(msg))
