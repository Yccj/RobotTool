import tkinter as tk
from tkinter import ttk
import threading

class ServiceStatusPage(ttk.Frame):
    def __init__(self, parent, ssh_service):
        super().__init__(parent, padding=12); self.ssh_service=ssh_service
        bar=ttk.Frame(self); bar.pack(fill=tk.X)
        self.buttons=[]
        for label,cmd in (("CPS", "systemctl status  hr_cps"),("CDS", "systemctl status  hr_cds"),("MySQL", "systemctl status  mysql"),("前端 PM2", "pm2 list")):
            if label == "CPS":
                ttk.Label(bar, text="6版本服务查看", foreground="#1F6FEB",
                          font=("", 10, "bold")).pack(side=tk.LEFT, padx=(12, 4))
            b=ttk.Button(bar,text=label,command=lambda c=cmd:self.run(c)); b.pack(side=tk.LEFT,padx=4); self.buttons.append(b)
        version8_bar = ttk.Frame(self)
        version8_bar.pack(fill=tk.X, pady=(8, 0))
        ttk.Label(version8_bar, text="8版本服务查看", foreground="#1F6FEB",
                  font=("", 10, "bold")).pack(side=tk.LEFT, padx=(12, 4))
        for label, cmd in (
            ("HRC", "systemctl status hrc"),
            ("CPS", "systemctl status hr_cps"),
            ("前端 PM2", "pm2 list"),
            ("脚本服务", "systemctl status hr_script"),
            ("硬盘查看", "df -h"),
        ):
            button = ttk.Button(version8_bar, text=label,
                                command=lambda command=cmd: self.run(command))
            button.pack(side=tk.LEFT, padx=4)
            self.buttons.append(button)
        self.status=tk.StringVar(value="请先连接控制器服务器"); ttk.Label(self,textvariable=self.status).pack(anchor=tk.W,pady=6)
        self.output=tk.Text(self,wrap=tk.NONE,state=tk.DISABLED,font=("Consolas",10),
                            background="#000000", foreground="#f5f5f5",
                            insertbackground="#ffffff", selectbackground="#46515E",
                            selectforeground="#ffffff"); self.output.pack(fill=tk.BOTH,expand=True)
        self.output.tag_configure("title", foreground="#00bcd4", font=("Consolas",10,"bold"))
        self.output.tag_configure("ok", foreground="#20c997")
        self.output.tag_configure("warn", foreground="#ffd43b")
        self.output.tag_configure("error", foreground="#ff6b6b")
        self.output.tag_configure("dim", foreground="#9aa0a6")
    def run(self, cmd):
        if not self.ssh_service or not self.ssh_service.is_connected:
            self.status.set("未连接 SSH 服务器"); return
        self.status.set(f"正在查询: {cmd}"); [b.config(state=tk.DISABLED) for b in self.buttons]
        def work():
            try:
                # 查询前确认权限；非 root 时先通过 sudo 获取管理员执行上下文。
                who, _, who_code = self.ssh_service.execute_command("whoami")
                if who_code != 0 or who.strip().splitlines()[-1:] != ["root"]:
                    root_who, root_err, root_code = self.ssh_service.execute_command_with_sudo_fallback("whoami", sudo_on=True)
                    if root_code != 0 or "root" not in root_who:
                        raise RuntimeError(f"无法切换为管理员：{root_err or root_who}")
                    current_user = root_who.strip().splitlines()[-1] if root_who.strip() else "root"
                else:
                    current_user = who.strip().splitlines()[-1]
                out,err,code=self.ssh_service.execute_command_with_sudo_fallback(cmd)
                text=f"当前用户: {current_user}\n命令: {cmd}\n\n" + (out or err or "(无输出)")
                self.after(0,lambda:self.show(text,code))
            except Exception as e: self.after(0,lambda:self.show(str(e),-1))
        threading.Thread(target=work,daemon=True).start()
    def show(self,text,code):
        self.output.config(state=tk.NORMAL); self.output.delete("1.0",tk.END)
        for line in text.splitlines(True):
            stripped=line.strip(); tag=None
            if stripped.startswith("●") or " service - " in stripped: tag="title"
            elif "Active:" in line and ("active (running)" in line or "SUCCESS" in line): tag="ok"
            elif "Active:" in line and ("failed" in line or "inactive" in line): tag="error"
            elif "Loaded:" in line or "enabled" in line or "disabled" in line: tag="warn"
            elif "error" in line.lower() or "failed" in line.lower() or "command not found" in line.lower(): tag="error"
            elif "sudo] password" in line or line.startswith("root@"): tag="dim"
            if tag in ("title", "dim"):
                self.output.insert(tk.END,line,tag)
            else:
                import re
                pattern = re.compile(r"active \(running\)|SUCCESS|enabled|session opened|Started|Starting|disabled|failed|error|session closed|inactive", re.I)
                pos = 0
                for match in pattern.finditer(line):
                    self.output.insert(tk.END, line[pos:match.start()])
                    word = match.group(0)
                    low = word.lower()
                    word_tag = "error" if low in ("failed", "error", "session closed", "inactive") else ("warn" if low == "disabled" else "ok")
                    self.output.insert(tk.END, word, word_tag)
                    pos = match.end()
                self.output.insert(tk.END, line[pos:])
        self.output.config(state=tk.DISABLED)
        self.status.set(f"查询完成，退出码: {code}"); [b.config(state=tk.NORMAL) for b in self.buttons]
