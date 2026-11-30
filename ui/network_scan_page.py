import tkinter as tk
from tkinter import ttk, messagebox
import subprocess, threading, ipaddress, re

class NetworkScanPage(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=10); self.stop=threading.Event(); self.rows=[]
        bar=ttk.Frame(self); bar.pack(fill=tk.X)
        ttk.Label(bar,text='物理网卡').pack(side=tk.LEFT); self.iface=ttk.Combobox(bar,width=45,state='readonly'); self.iface.pack(side=tk.LEFT,padx=6)
        ttk.Button(bar,text='刷新',command=self.load).pack(side=tk.LEFT); ttk.Button(bar,text='开始扫描',command=self.start).pack(side=tk.LEFT,padx=6); self.cancel=ttk.Button(bar,text='取消',command=self.stop_scan,state=tk.DISABLED); self.cancel.pack(side=tk.LEFT)
        self.addr=tk.StringVar(value='IPv4: --    掩码: --'); ttk.Label(self,textvariable=self.addr).pack(anchor='w',pady=6); self.status=tk.StringVar(value='就绪'); ttk.Label(self,textvariable=self.status).pack(anchor='w')
        self.tree=ttk.Treeview(self,columns=('ip','mac','state','src'),show='headings');
        for c,t in [('ip','IP'),('mac','MAC'),('state','状态'),('src','来源')]: self.tree.heading(c,text=t); self.tree.column(c,width=180)
        self.tree.pack(fill=tk.BOTH,expand=True,pady=6); ttk.Label(self,text='优先读取 ARP/邻居表；Ping 可能被防火墙或设备禁用而漏报。仅扫描同子网，不调用机械臂运动指令。',foreground='#555').pack(anchor='w'); self.load()
    def load(self):
        error=''
        try: out=subprocess.check_output(['powershell','-NoProfile','-Command',"Get-NetIPConfiguration | ForEach-Object { if ($_.IPv4Address) { '{0}|{1}|{2}|{3}' -f $_.InterfaceAlias,$_.InterfaceIndex,$_.IPv4Address.IPAddress,$_.IPv4Address.PrefixLength } }"],text=True,timeout=3,stderr=subprocess.STDOUT)
        except Exception as e:
            out=''; error=str(e)
            # ipconfig 是 Windows 自带命令，作为 PowerShell/NetTCPIP 不可用时的兜底。
            try:
                raw=subprocess.check_output(['ipconfig'],text=True,encoding='mbcs',errors='replace',timeout=3)
                name='网卡'; ip=None; mask=None
                for line in raw.splitlines()+['']:
                    s=line.strip()
                    if line and not line[0].isspace() and s.endswith(':') and 'DNS' not in s.upper() and not s.startswith(('IPv4','Subnet','Default')): name=s[:-1].strip()
                    m=re.search(r'(?:IPv4 Address|IPv4 地址).*?:\s*([0-9.]+)',s,re.I)
                    if m: ip=m.group(1)
                    m=re.search(r'(?:Subnet Mask|子网掩码).*?:\s*([0-9.]+)',s,re.I)
                    if m: mask=m.group(1)
                    if ip and mask:
                        try: prefix=ipaddress.IPv4Network('0.0.0.0/'+mask).prefixlen; out += f'{name}|?|{ip}|{prefix}\n'
                        except ValueError: pass
                        ip=mask=None
            except Exception as e2: self.status.set('读取网卡失败：'+error+'；ipconfig：'+str(e2))
        self.rows=[x.split('|') for x in out.splitlines() if len(x.split('|'))==4 and x.split('|')[2] != '0.0.0.0']; self.iface['values']=[f'{x[0]} {x[2]}/{x[3]}' for x in self.rows]
        if self.rows:self.iface.current(0); self.select()
        self.iface.bind('<<ComboboxSelected>>',lambda e:self.select())
    def select(self):
        x=self.rows[self.iface.current()]; self.addr.set(f'IPv4: {x[2]}    mask: {ipaddress.IPv4Network(x[2]+"/"+x[3],strict=False).netmask}')
    def start(self):
        if not self.rows:return messagebox.showwarning('扫描','没有可用 IPv4 网卡')
        self.stop.clear(); self.cancel.config(state=tk.NORMAL); self.tree.delete(*self.tree.get_children()); threading.Thread(target=self.scan,daemon=True).start()
    def stop_scan(self): self.stop.set(); self.status.set('正在取消…')
    def scan(self):
        try:
            x=self.rows[self.iface.current()]; net=ipaddress.ip_network(x[2]+'/'+x[3],strict=False); net=ipaddress.ip_network(str(x[2])+'/24',strict=False) if net.prefixlen<24 else net
            arp=subprocess.check_output(['arp','-a'],text=True,timeout=3,stderr=subprocess.DEVNULL); n=0
            for m in re.finditer(r'\s*(\d+\.\d+\.\d+\.\d+)\s+([0-9a-f-]{17})\s+\w+',arp,re.I):
                if self.stop.is_set(): break
                if ipaddress.ip_address(m.group(1)) in net: n+=1; self.after(0,lambda a=m:self.tree.insert('',tk.END,values=(a.group(1),a.group(2),'已发现','ARP/邻居表')))
            self.after(0,lambda:self.status.set(f'完成：发现 {n} 个地址'))
        except Exception as e:self.after(0,lambda:self.status.set('扫描异常：'+str(e)))
        finally:self.after(0,lambda:self.cancel.config(state=tk.DISABLED))
