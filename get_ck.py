# -*- coding: utf-8 -*-
"""
阿腾趣答 · 扫码获取CK + 多账号自动叠包工具
QQ群: 1060763568
"""
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import requests
import re
import threading
import time
import os
import io
import sys
import random


# ==================== 全局配置 ====================
CONFIG = {
    "appid": "wx420cd2908c90b0b2",
    "secret": "ce9daaadcfa700c35190bbbc53cd89e5",
    "api_host": "newyx149901.atengkeji.cn",
    "appname": "阿腾趣答",
    "version": "1053",
    "UA_wechat": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 8_0 like Mac OS X) "
        "AppleWebKit/600.1.4 (KHTML, like Gecko) Mobile/12A365 "
        "MicroMessenger/5.4.1 NetType/WIFI WebView/doc"
    ),
    "UA_okhttp": "okhttp/4.10.0",
    "placementId": "29953000062",
    "networkFirmId": "28",
    "networkName": "Kuaishou Ads",
}

CK_FILE = "ck.txt"
QQ_GROUP = "1060763568"

# 颜色主题
THEME = {
    "primary": "#07c160",
    "primary_dark": "#059a4c",
    "danger": "#e53935",
    "danger_dark": "#c62828",
    "warning": "#ff9800",
    "bg": "#f5f6fa",
    "card": "#ffffff",
    "text": "#2c3e50",
    "text_secondary": "#7f8c8d",
    "text_hint": "#bdc3c7",
    "border": "#dcdfe6",
    "success_bg": "#f0f9eb",
    "danger_bg": "#fef0f0",
    "info_bg": "#f4f4f5",
    "qq_red": "#FF6B6B",
    "log_bg": "#1a1a2e",
    "log_fg": "#00ff88",
}


def get_base_dir():
    """获取exe或脚本所在目录"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def gen_hex(n):
    return "".join(random.choices("0123456789abcdef", k=n))


def gen_uuid32():
    return "".join(random.choices("0123456789abcdef", k=32))


def get_ck_path():
    return os.path.join(get_base_dir(), CK_FILE)


def parse_ck_line(line):
    """解析一行CK为字典"""
    result = {}
    for part in line.strip().split("&"):
        if "=" in part:
            k, v = part.split("=", 1)
            result[k] = v
    return result


def load_all_ck():
    """从ck.txt加载所有CK，返回列表"""
    path = get_ck_path()
    accounts = []
    if not os.path.exists(path):
        return accounts
    with open(path, "r", encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            info = parse_ck_line(line)
            info["_raw"] = line
            info["_index"] = i
            accounts.append(info)
    return accounts


def save_all_ck(accounts):
    """将账号列表写回ck.txt"""
    path = get_ck_path()
    with open(path, "w", encoding="utf-8") as f:
        for acc in accounts:
            f.write(acc["_raw"] + "\n")


def append_ck(ck_line):
    """追加一行CK"""
    path = get_ck_path()
    with open(path, "a", encoding="utf-8") as f:
        f.write(ck_line + "\n")


# ==================== 叠包Worker（单账号任务线程） ====================
class TaskWorker:
    """单个账号的叠包任务"""

    def __init__(self, account_info, params, log_fn, on_progress, on_done):
        self.account = account_info
        self.token = account_info.get("token", "")  # 阿腾趣答的token，不是微信access_token
        self.nickname = account_info.get("nickname", "未知")
        # 优先使用保存的deviceId/oaid，没有则随机生成
        self.device_id = account_info.get("deviceId", "") or gen_hex(16)
        self.oaid = account_info.get("oaid", "") or gen_hex(16)
        self.params = params  # {loop_times, target, ecpm_min, ecpm_max}
        self.log_fn = log_fn
        self.on_progress = on_progress
        self.on_done = on_done
        self.is_running = False
        self.current_balance = 0
        self.thread = None

    def start(self):
        if self.is_running:
            return
        self.is_running = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.is_running = False

    def _log(self, msg):
        self.log_fn(f"[{self.nickname}] {msg}")

    def _common_headers(self):
        return {
            "host": CONFIG["api_host"],
            "user-agent": CONFIG["UA_okhttp"],
            "version": CONFIG["version"],
            "token": self.token,
        }

    def _query_balance(self):
        url = f"https://{CONFIG['api_host']}/api/Member/Guserinfo"
        r = requests.get(url, headers=self._common_headers(), timeout=15)
        r.encoding = "utf-8"
        data = r.json()
        if data.get("data") and data["data"].get("userinfo"):
            bal = data["data"]["userinfo"].get("forecast_gold", 0)
            self.current_balance = bal
            return bal
        return 0

    def _report_once(self, load_id, ecpm):
        url = f"https://{CONFIG['api_host']}/api/Sigbom/AOter"
        params = {
            "networkPlacementId": CONFIG["placementId"],
            "placementId": CONFIG["placementId"],
            "network_firm_id": CONFIG["networkFirmId"],
            "network_name": CONFIG["networkName"],
            "loadId": load_id,
            "eCPM": str(ecpm),
            "ad_type": "2",
            "type": "4",
            "dividends": "4",
            "appname": CONFIG["appname"],
            "deviceId": self.device_id,
            "oaid": self.oaid,
        }
        r = requests.post(url, data=params, headers=self._common_headers(), timeout=15)
        return r.status_code, r.text[:120]

    def _run(self):
        p = self.params
        loop_times = p["loop_times"]
        target = p["target"]
        ecpm_min = p["ecpm_min"]
        ecpm_max = p["ecpm_max"]

        self._log(f"开始叠包 | 目标:{target} 循环:{loop_times} eCPM:{ecpm_min}~{ecpm_max}")

        if not self.token:
            self._log("阿腾趣答Token为空，无法叠包! 请重新扫码获取")
            self.on_done(self, "error")
            return

        # 查询初始余额
        try:
            bal = self._query_balance()
            self._log(f"当前余额: {bal}")
            if bal >= target:
                self._log("余额已达标，跳过")
                self.on_done(self, "reached")
                return
        except Exception as e:
            self._log(f"查询初始余额失败: {e}")

        time.sleep(1)

        for i in range(1, loop_times + 1):
            if not self.is_running:
                self._log("已停止")
                self.on_done(self, "stopped")
                return

            self.on_progress(self, i, loop_times)
            self._log(f"第 {i}/{loop_times} 次上报")

            try:
                load_id = gen_uuid32()
                ecpm = round(ecpm_min + random.random() * (ecpm_max - ecpm_min), 4)
                status, body = self._report_once(load_id, ecpm)
                self._log(f"上报: {status} | {body[:60]}")

                time.sleep(2)

                try:
                    nb = self._query_balance()
                    self._log(f"余额: {nb}")
                    self.on_progress(self, i, loop_times)
                    if nb >= target:
                        self._log(f"余额达标 {target}!")
                        self.on_done(self, "reached")
                        return
                except Exception as e:
                    self._log(f"查询余额异常: {e}")

            except Exception as e:
                self._log(f"上报异常: {e}")
                wait = 5 + random.random() * 5
                time.sleep(wait)

            if i < loop_times and self.is_running:
                wait = 28 + random.random() * 7
                self._log(f"等待 {wait:.0f}s...")
                # 分段sleep，方便快速响应stop
                for _ in range(int(wait)):
                    if not self.is_running:
                        break
                    time.sleep(1)

        self._log(f"任务完成 | 最终余额: {self.current_balance}")
        self.on_done(self, "finished")


# ==================== 主应用 ====================
class App:
    def __init__(self, root):
        self.root = root
        self.root.title("阿腾趣答 · 扫码获取CK + 多账号叠包")
        self.root.geometry("580x750")
        self.root.minsize(560, 700)
        self.root.configure(bg=THEME["bg"])

        # 状态
        self.uuid = ""
        self.is_polling = False
        self.qr_photo = None
        self.accounts = []       # 从ck.txt加载的账号列表
        self.workers = []        # 运行中的TaskWorker
        self.task_running = False
        self._stop_requested = False

        self._setup_style()
        self._build_ui()
        self._load_accounts()

    def _setup_style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TNotebook", background=THEME["bg"])
        style.configure("TNotebook.Tab", font=("微软雅黑", 10, "bold"), padding=[12, 4])
        style.map("TNotebook.Tab",
                   background=[("selected", THEME["primary"]), ("!selected", "#e0e0e0")],
                   foreground=[("selected", "white"), ("!selected", THEME["text"])])
        style.configure("TLabelframe", background=THEME["card"], font=("微软雅黑", 10, "bold"))
        style.configure("TLabelframe.Label", background=THEME["card"], foreground=THEME["text"])
        style.configure("TFrame", background=THEME["card"])
        style.configure("Green.Horizontal.TProgressbar", troughcolor="#e0e0e0",
                         background=THEME["primary"], thickness=18)
        style.configure("Treeview", font=("微软雅黑", 9), rowheight=26)
        style.configure("Treeview.Heading", font=("微软雅黑", 9, "bold"))

    def _build_ui(self):
        # ===== 顶部横幅 =====
        header = tk.Frame(self.root, bg=THEME["qq_red"], height=44)
        header.pack(fill=tk.X)
        header.pack_propagate(False)
        tk.Label(header, text=f"QQ群：{QQ_GROUP}  |  阿腾趣答 · CK工具",
                 font=("微软雅黑", 13, "bold"), fg="white", bg=THEME["qq_red"]).pack(expand=True)

        # ===== Notebook =====
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=8, pady=(4, 8))

        self.tab_ck = ttk.Frame(self.notebook)
        self.tab_task = ttk.Frame(self.notebook)
        self.tab_log = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_ck, text="  扫码获取CK  ")
        self.notebook.add(self.tab_task, text="  多账号叠包  ")
        self.notebook.add(self.tab_log, text="  运行日志  ")

        self._build_ck_tab()
        self._build_task_tab()
        self._build_log_tab()

        # ===== 底部状态栏 =====
        footer = tk.Frame(self.root, bg="#e8e8e8", height=26)
        footer.pack(fill=tk.X, side=tk.BOTTOM)
        footer.pack_propagate(False)
        self.footer_var = tk.StringVar(value="就绪")
        tk.Label(footer, textvariable=self.footer_var, font=("微软雅黑", 8),
                 fg=THEME["text_secondary"], bg="#e8e8e8").pack(side=tk.LEFT, padx=10)
        tk.Label(footer, text=f"QQ群: {QQ_GROUP}", font=("微软雅黑", 8),
                 fg=THEME["text_hint"], bg="#e8e8e8").pack(side=tk.RIGHT, padx=10)

    # ===================== Tab1: 扫码获取CK =====================
    def _build_ck_tab(self):
        frame = self.tab_ck
        frame.configure(style="TFrame")

        # 二维码区域
        qr_frame = ttk.LabelFrame(frame, text=" 微信扫码登录 ")
        qr_frame.pack(fill=tk.X, padx=12, pady=(10, 6))

        qr_inner = tk.Frame(qr_frame, bg=THEME["card"])
        qr_inner.pack(fill=tk.X, padx=10, pady=8)

        self.qr_label = tk.Label(qr_inner, text="点击下方按钮\n获取二维码",
                                 width=24, height=10, bg="#f0f0f0", relief=tk.GROOVE,
                                 font=("微软雅黑", 11), fg=THEME["text_hint"])
        self.qr_label.pack(pady=6)

        self.status_var = tk.StringVar(value="等待操作...")
        tk.Label(qr_inner, textvariable=self.status_var, font=("微软雅黑", 10),
                 fg=THEME["text_secondary"], bg=THEME["card"]).pack(pady=(0, 4))

        self.btn_qr = tk.Button(qr_inner, text="  获取二维码  ", font=("微软雅黑", 12, "bold"),
                                bg=THEME["primary"], fg="white", activebackground=THEME["primary_dark"],
                                relief=tk.FLAT, cursor="hand2", bd=0,
                                command=self.on_get_qr)
        self.btn_qr.pack(pady=(0, 8), ipadx=20, ipady=4)

        # 账号信息
        info_frame = ttk.LabelFrame(frame, text=" 最近获取的账号 ")
        info_frame.pack(fill=tk.X, padx=12, pady=6)

        info_inner = tk.Frame(info_frame, bg=THEME["card"])
        info_inner.pack(fill=tk.X, padx=10, pady=6)

        for _, (label_text, attr_name) in enumerate([
            ("昵称", "lbl_nick"),
            ("OpenID", "lbl_openid"),
        ]):
            row = tk.Frame(info_inner, bg=THEME["card"])
            row.pack(fill=tk.X, pady=1)
            tk.Label(row, text=f"{label_text}：", font=("微软雅黑", 9),
                     fg=THEME["text_secondary"], bg=THEME["card"], width=8, anchor="e").pack(side=tk.LEFT)
            lbl = tk.Label(row, text="-", font=("微软雅黑", 9, "bold"),
                           fg=THEME["text"], bg=THEME["card"], anchor="w")
            lbl.pack(side=tk.LEFT, padx=4)
            setattr(self, attr_name, lbl)

        # CK计数
        count_row = tk.Frame(info_inner, bg=THEME["success_bg"], relief=tk.GROOVE, bd=1)
        count_row.pack(fill=tk.X, pady=(6, 2), ipady=4)
        tk.Label(count_row, text="已保存CK数量：", font=("微软雅黑", 10),
                 fg=THEME["text"], bg=THEME["success_bg"]).pack(side=tk.LEFT, padx=8)
        self.lbl_ck_count = tk.Label(count_row, text="0", font=("微软雅黑", 14, "bold"),
                                     fg=THEME["primary"], bg=THEME["success_bg"])
        self.lbl_ck_count.pack(side=tk.LEFT)

        tk.Label(frame, text="CK保存至同目录 ck.txt | 一行一个 | 支持多次获取",
                 font=("微软雅黑", 9), fg=THEME["text_hint"],
                 bg=THEME["card"]).pack(pady=(8, 4))


    # ===================== Tab2: 多账号叠包 =====================
    def _build_task_tab(self):
        frame = self.tab_task

        # 账号列表
        acc_frame = ttk.LabelFrame(frame, text=" 账号列表（自动从ck.txt加载）")
        acc_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=(10, 4))

        # Treeview
        cols = ("序号", "昵称", "OpenID", "状态", "余额")
        self.tree = ttk.Treeview(acc_frame, columns=cols, show="headings", height=6,
                                  selectmode="extended")
        self.tree.heading("序号", text="#")
        self.tree.heading("昵称", text="昵称")
        self.tree.heading("OpenID", text="OpenID")
        self.tree.heading("状态", text="状态")
        self.tree.heading("余额", text="余额")

        self.tree.column("序号", width=36, anchor="center", stretch=False)
        self.tree.column("昵称", width=100, anchor="w")
        self.tree.column("OpenID", width=200, anchor="w")
        self.tree.column("状态", width=80, anchor="center")
        self.tree.column("余额", width=60, anchor="center")

        scrollbar = ttk.Scrollbar(acc_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0), pady=6)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y, padx=(0, 8), pady=6)

        # 账号操作按钮
        acc_btn_frame = tk.Frame(frame, bg=THEME["card"])
        acc_btn_frame.pack(fill=tk.X, padx=12, pady=2)

        self.btn_refresh = tk.Button(acc_btn_frame, text="刷新列表", font=("微软雅黑", 9),
                                     bg="#409eff", fg="white", relief=tk.FLAT, cursor="hand2",
                                     command=self._load_accounts)
        self.btn_refresh.pack(side=tk.LEFT, padx=4, ipadx=8, ipady=2)

        self.btn_del_selected = tk.Button(acc_btn_frame, text="删除选中", font=("微软雅黑", 9),
                                          bg=THEME["danger"], fg="white", relief=tk.FLAT,
                                          cursor="hand2", command=self._delete_selected)
        self.btn_del_selected.pack(side=tk.LEFT, padx=4, ipadx=8, ipady=2)

        self.btn_select_all = tk.Button(acc_btn_frame, text="全选", font=("微软雅黑", 9),
                                        bg="#909399", fg="white", relief=tk.FLAT,
                                        cursor="hand2", command=self._select_all)
        self.btn_select_all.pack(side=tk.LEFT, padx=4, ipadx=8, ipady=2)

        # 参数配置
        param_frame = ttk.LabelFrame(frame, text=" 叠包参数 ")
        param_frame.pack(fill=tk.X, padx=12, pady=4)

        grid = tk.Frame(param_frame, bg=THEME["card"])
        grid.pack(padx=10, pady=8)

        params_def = [
            ("循环次数:", "entry_loops", "20", 0, 0),
            ("目标余额:", "entry_target", "6000", 0, 2),
            ("eCPM最小:", "entry_ecpm_min", "0.05", 1, 0),
            ("eCPM最大:", "entry_ecpm_max", "0.25", 1, 2),
        ]
        for label_text, attr, default, row, col in params_def:
            tk.Label(grid, text=label_text, font=("微软雅黑", 9),
                     bg=THEME["card"], fg=THEME["text"]).grid(row=row, column=col, sticky="e", padx=4, pady=3)
            entry = tk.Entry(grid, width=12, font=("微软雅黑", 9), relief=tk.SOLID, bd=1)
            entry.insert(0, default)
            entry.grid(row=row, column=col + 1, padx=4, pady=3)
            setattr(self, attr, entry)

        # 进度区域
        progress_frame = ttk.LabelFrame(frame, text=" 运行状态 ")
        progress_frame.pack(fill=tk.X, padx=12, pady=4)

        pg_inner = tk.Frame(progress_frame, bg=THEME["card"])
        pg_inner.pack(fill=tk.X, padx=10, pady=6)

        self.lbl_task_status = tk.Label(pg_inner, text="就绪", font=("微软雅黑", 10),
                                        fg=THEME["text"], bg=THEME["card"])
        self.lbl_task_status.pack(anchor="w")

        self.progress_bar = ttk.Progressbar(pg_inner, mode="determinate", length=480,
                                             style="Green.Horizontal.TProgressbar")
        self.progress_bar.pack(fill=tk.X, pady=(4, 2))

        self.lbl_progress_detail = tk.Label(pg_inner, text="", font=("微软雅黑", 9),
                                             fg=THEME["text_secondary"], bg=THEME["card"])
        self.lbl_progress_detail.pack(anchor="w")

        # 操作按钮
        btn_frame = tk.Frame(frame, bg=THEME["card"])
        btn_frame.pack(fill=tk.X, padx=12, pady=(4, 8))

        self.btn_start = tk.Button(btn_frame, text="  全部开始叠包  ", font=("微软雅黑", 12, "bold"),
                                   bg=THEME["primary"], fg="white",
                                   activebackground=THEME["primary_dark"],
                                   relief=tk.FLAT, cursor="hand2", bd=0,
                                   command=self.on_start_task)
        self.btn_start.pack(side=tk.LEFT, padx=4, ipadx=16, ipady=4)

        self.btn_start_selected = tk.Button(btn_frame, text="  选中开始  ", font=("微软雅黑", 11, "bold"),
                                            bg="#409eff", fg="white",
                                            activebackground="#337ecc",
                                            relief=tk.FLAT, cursor="hand2", bd=0,
                                            command=self.on_start_selected)
        self.btn_start_selected.pack(side=tk.LEFT, padx=4, ipadx=10, ipady=4)

        self.btn_stop = tk.Button(btn_frame, text="  停止全部  ", font=("微软雅黑", 11, "bold"),
                                  bg=THEME["danger"], fg="white",
                                  activebackground=THEME["danger_dark"],
                                  relief=tk.FLAT, cursor="hand2", bd=0,
                                  command=self.on_stop_task, state=tk.DISABLED)
        self.btn_stop.pack(side=tk.LEFT, padx=4, ipadx=10, ipady=4)

    # ===================== Tab3: 日志 =====================
    def _build_log_tab(self):
        frame = self.tab_log

        toolbar = tk.Frame(frame, bg=THEME["card"])
        toolbar.pack(fill=tk.X, padx=6, pady=(6, 2))

        tk.Button(toolbar, text="清空日志", font=("微软雅黑", 9),
                  bg="#909399", fg="white", relief=tk.FLAT, cursor="hand2",
                  command=self._clear_log).pack(side=tk.RIGHT, padx=4, ipadx=6, ipady=1)

        self.log_text = scrolledtext.ScrolledText(frame, font=("Consolas", 9),
                                                   bg=THEME["log_bg"], fg=THEME["log_fg"],
                                                   insertbackground=THEME["log_fg"],
                                                   state=tk.DISABLED, wrap=tk.WORD,
                                                   relief=tk.FLAT, bd=0)
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=6, pady=(2, 6))

        # 日志tag颜色
        self.log_text.tag_configure("error", foreground="#ff6b6b")
        self.log_text.tag_configure("success", foreground="#00ff88")
        self.log_text.tag_configure("warn", foreground="#ffd93d")
        self.log_text.tag_configure("info", foreground="#a0a0a0")


    # ===================== 日志 =====================
    def log(self, msg, level="info"):
        t = time.strftime("%H:%M:%S")
        line = f"[{t}] {msg}\n"
        tag = level if level in ("error", "success", "warn") else "info"

        def _do():
            self.log_text.config(state=tk.NORMAL)
            self.log_text.insert(tk.END, line, tag)
            self.log_text.see(tk.END)
            self.log_text.config(state=tk.DISABLED)
        self.root.after(0, _do)

    def _clear_log(self):
        self.log_text.config(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.config(state=tk.DISABLED)

    # ===================== 账号管理 =====================
    def _load_accounts(self):
        """从ck.txt加载账号到列表"""
        self.accounts = load_all_ck()
        # 清空treeview
        for item in self.tree.get_children():
            self.tree.delete(item)
        # 填充
        for acc in self.accounts:
            nick = acc.get("nickname", "未知")
            oid = acc.get("openid", "-")
            idx = acc.get("_index", 0)
            self.tree.insert("", tk.END, values=(idx, nick, oid, "就绪", "-"))

        count = len(self.accounts)
        self.lbl_ck_count.config(text=str(count))
        self.footer_var.set(f"已加载 {count} 个账号")
        if count > 0:
            self.log(f"从 ck.txt 加载了 {count} 个账号", "success")
        else:
            self.log("ck.txt 为空或不存在，请先扫码获取CK", "warn")

    def _delete_selected(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showinfo("提示", "请先选中要删除的账号")
            return
        if not messagebox.askyesno("确认", f"确定删除选中的 {len(selected)} 个账号？"):
            return

        # 获取要删除的序号
        del_indices = set()
        for item in selected:
            vals = self.tree.item(item, "values")
            del_indices.add(int(vals[0]))

        # 过滤
        self.accounts = [a for a in self.accounts if a.get("_index") not in del_indices]
        # 重新编号
        for i, acc in enumerate(self.accounts, 1):
            acc["_index"] = i
        save_all_ck(self.accounts)
        self._load_accounts()
        self.log(f"已删除 {len(del_indices)} 个账号", "warn")

    def _select_all(self):
        for item in self.tree.get_children():
            self.tree.selection_add(item)

    def _update_tree_row(self, index, status=None, balance=None):
        """更新treeview中某行的状态和余额"""
        for item in self.tree.get_children():
            vals = list(self.tree.item(item, "values"))
            if int(vals[0]) == index:
                if status is not None:
                    vals[3] = status
                if balance is not None:
                    vals[4] = str(balance)
                self.tree.item(item, values=vals)
                break


    # ===================== 扫码逻辑 =====================
    def on_get_qr(self):
        if self.is_polling:
            self.log("正在等待扫码中，请勿重复点击", "warn")
            return
        self.uuid = ""
        self.btn_qr.config(state=tk.DISABLED)
        threading.Thread(target=self._fetch_qr, daemon=True).start()

    def _fetch_qr(self):
        try:
            self.log("正在获取微信登录二维码...")
            self.root.after(0, lambda: self.status_var.set("正在获取二维码..."))

            url = (
                f"https://open.weixin.qq.com/connect/app/qrconnect?"
                f"appid={CONFIG['appid']}&bundleid=(null)&scope=snsapi_userinfo"
                f"&state=w&from=message&isappinstalled=0"
            )
            resp = requests.get(url, headers={"User-Agent": CONFIG["UA_wechat"]}, timeout=15)
            html = resp.text

            m = re.search(r'uuid:\s*"([^"]+)"', html)
            if not m:
                raise ValueError("无法提取 UUID")
            self.uuid = m.group(1)
            self.log(f"UUID: {self.uuid}")

            qm = re.search(r'auth_qrcode"\s*src="([^"]+)"', html)
            if not qm:
                raise ValueError("无法提取二维码 URL")

            qr_url = qm.group(1)
            if qr_url.startswith("/"):
                qr_url = "https://open.weixin.qq.com" + qr_url

            img_data = requests.get(qr_url, timeout=15).content

            try:
                from PIL import Image, ImageTk
                img = Image.open(io.BytesIO(img_data))
                resampler = getattr(Image, "Resampling", Image).LANCZOS
                img = img.resize((200, 200), resampler)
                photo = ImageTk.PhotoImage(img)
            except ImportError:
                self.log("未安装Pillow，尝试原生显示", "warn")
                photo = tk.PhotoImage(data=img_data)

            def _show():
                self.qr_photo = photo
                self.qr_label.config(image=photo, text="", width=200, height=200)
                self.status_var.set("请使用微信扫码登录")
            self.root.after(0, _show)
            self.log("二维码加载成功，请扫码", "success")

            self._poll_scan()

        except Exception as e:
            self.log(f"获取二维码失败: {e}", "error")
            self.root.after(0, lambda: self.status_var.set("获取失败，请重试"))
            self.root.after(0, lambda: self.btn_qr.config(state=tk.NORMAL))

    def _poll_scan(self):
        self.is_polling = True
        self.log("开始轮询扫码状态...")
        try:
            for i in range(1, 61):
                if not self.is_polling:
                    break
                self.root.after(0, lambda n=i: self.status_var.set(f"等待扫码... ({n}/60)"))

                try:
                    check_url = (
                        f"https://long.open.weixin.qq.com/connect/l/qrconnect?"
                        f"uuid={self.uuid}&f=url&_={int(time.time() * 1000)}"
                    )
                    r = requests.get(check_url, headers={"User-Agent": CONFIG["UA_wechat"]}, timeout=6)
                    body = r.text

                    if "oauth" in body:
                        parts = body.split(";")
                        if len(parts) > 1:
                            redir = parts[1].replace("window.wx_redirecturl=", "").replace("'", "").strip()
                            cm = re.search(r"code=([^&]+)", redir)
                            if cm:
                                code = cm.group(1)
                                self.log(f"扫码成功! code: {code}", "success")
                                self._on_scan_ok(code)
                                return
                except Exception as e:
                    self.log(f"轮询异常: {e}", "error")

                time.sleep(2)

            self.log("扫码超时，请重新获取二维码", "warn")
            self.root.after(0, lambda: self.status_var.set("扫码超时，请重新获取"))
        finally:
            self.is_polling = False
            self.root.after(0, lambda: self.btn_qr.config(state=tk.NORMAL))

    def _on_scan_ok(self, code):
        try:
            # 1. 用code换取微信 access_token
            self.log("正在换取微信 access_token...")
            token_url = (
                f"https://api.weixin.qq.com/sns/oauth2/access_token?"
                f"appid={CONFIG['appid']}&secret={CONFIG['secret']}"
                f"&code={code}&grant_type=authorization_code"
            )
            r = requests.get(token_url, headers={"User-Agent": CONFIG["UA_okhttp"]}, timeout=10)
            r.encoding = "utf-8"
            data = r.json()

            if "access_token" not in data:
                raise ValueError(data.get("errmsg", "获取 access_token 失败"))

            wx_access_token = data["access_token"]
            openid = data["openid"]
            refresh_token = data.get("refresh_token", "")
            self.log("微信 access_token 获取成功", "success")

            # 2. 获取微信用户信息
            self.log("正在获取微信用户信息...")
            info_url = f"https://api.weixin.qq.com/sns/userinfo?access_token={wx_access_token}&openid={openid}"
            r2 = requests.get(info_url, headers={"User-Agent": CONFIG["UA_okhttp"]}, timeout=10)
            r2.encoding = "utf-8"
            user = r2.json()

            nickname = user.get("nickname", "未知")
            unionid = user.get("unionid", openid)
            avatar = user.get("headimgurl", "")
            self.log(f"微信用户: {nickname}", "success")

            # 3. 调用阿腾趣答 Wxlogin 接口，获取阿腾趣答自己的 token
            self.log("正在登录阿腾趣答...")
            device_id = gen_hex(16)
            oaid_val = gen_hex(16)

            wxlogin_url = f"https://{CONFIG['api_host']}/api/Member/Wxlogin"
            wxlogin_headers = {
                "host": CONFIG["api_host"],
                "user-agent": CONFIG["UA_okhttp"],
                "version": CONFIG["version"],
            }
            wxlogin_data = {
                "openid": openid,
                "appname": CONFIG["appname"],
                "nickname": nickname,
                "avatar": avatar,
                "unionid": unionid,
                "deviceId": device_id,
                "oaid": oaid_val,
            }
            r3 = requests.post(wxlogin_url, data=wxlogin_data, headers=wxlogin_headers, timeout=15)
            r3.encoding = "utf-8"
            login_data = r3.json()

            ateng_token = ""
            if login_data.get("code") == 1:
                ui = login_data.get("data", {}).get("userinfo", {})
                if ui:
                    ateng_token = ui.get("token", "")
                    balance = ui.get("forecast_gold", 0)
                    self.log(f"阿腾趣答登录成功! 余额: {balance}", "success")
                else:
                    self.log("登录返回无userinfo，尝试用data.token", "warn")
                    ateng_token = login_data.get("data", {}).get("token", "")
            else:
                msg = login_data.get("msg", "未知错误")
                # 如果是重复注册，尝试直接查询
                if "Duplicate" in msg or "1062" in msg:
                    self.log("账号已存在，尝试直接查询token...", "warn")
                    # 尝试CheckUser接口
                    try:
                        check_r = requests.post(
                            f"https://{CONFIG['api_host']}/api/Member/CheckUser",
                            data={"openid": openid},
                            headers=wxlogin_headers, timeout=10
                        )
                        check_data = check_r.json()
                        if check_data.get("code") == 1 and check_data.get("data", {}).get("token"):
                            ateng_token = check_data["data"]["token"]
                            self.log("通过CheckUser获取token成功", "success")
                    except Exception as ce:
                        self.log(f"CheckUser失败: {ce}", "error")

                if not ateng_token:
                    self.log(f"阿腾趣答登录失败: {msg}", "error")
                    self.log("将保存微信信息，但叠包可能无法使用", "warn")

            # 4. 组装CK并保存（包含阿腾趣答token）
            ck_line = (f"token={ateng_token}&access_token={wx_access_token}"
                       f"&openid={openid}&refresh_token={refresh_token}"
                       f"&unionid={unionid}&nickname={nickname}"
                       f"&deviceId={device_id}&oaid={oaid_val}")
            append_ck(ck_line)

            # 刷新账号列表
            self._load_accounts()
            count = len(self.accounts)

            def _update_ui():
                self.lbl_nick.config(text=nickname)
                self.lbl_openid.config(text=openid)
                self.lbl_ck_count.config(text=str(count))
                token_hint = "已获取" if ateng_token else "未获取(叠包不可用)"
                self.status_var.set(f"用户: {nickname} | 阿腾Token: {token_hint}")
            self.root.after(0, _update_ui)

            self.log(f"CK已保存! 当前共 {count} 条", "success")
            if ateng_token:
                self.root.after(100, lambda: messagebox.showinfo(
                    "成功", f"用户 {nickname} 登录成功!\n阿腾趣答Token已获取\n共 {count} 条记录\n可继续获取下一个"))
            else:
                self.root.after(100, lambda: messagebox.showwarning(
                    "部分成功", f"用户 {nickname} 微信信息已保存\n但阿腾趣答Token获取失败\n叠包功能可能不可用"))

        except Exception as e:
            self.log(f"登录流程失败: {e}", "error")
            self.root.after(0, lambda: self.status_var.set("登录失败，请重新获取二维码"))


    # ===================== 叠包任务 =====================
    def _get_task_params(self):
        """读取并校验参数"""
        try:
            return {
                "loop_times": int(self.entry_loops.get().strip() or "20"),
                "target": int(self.entry_target.get().strip() or "6000"),
                "ecpm_min": float(self.entry_ecpm_min.get().strip() or "0.05"),
                "ecpm_max": float(self.entry_ecpm_max.get().strip() or "0.25"),
            }
        except ValueError:
            messagebox.showerror("参数错误", "请检查叠包参数格式")
            return None

    def _set_task_ui(self, running):
        """统一设置任务运行时的UI状态"""
        def _do():
            if running:
                self.btn_start.config(state=tk.DISABLED, text="  运行中...  ")
                self.btn_start_selected.config(state=tk.DISABLED)
                self.btn_stop.config(state=tk.NORMAL)
                self.btn_refresh.config(state=tk.DISABLED)
                self.btn_del_selected.config(state=tk.DISABLED)
            else:
                self.btn_start.config(state=tk.NORMAL, text="  全部开始叠包  ")
                self.btn_start_selected.config(state=tk.NORMAL)
                self.btn_stop.config(state=tk.DISABLED)
                self.btn_refresh.config(state=tk.NORMAL)
                self.btn_del_selected.config(state=tk.NORMAL)
                self.progress_bar["value"] = 0
        self.root.after(0, _do)

    def on_start_task(self):
        """全部账号开始叠包"""
        if self.task_running:
            self.log("任务已在运行中", "warn")
            return
        if not self.accounts:
            messagebox.showwarning("提示", "没有账号，请先扫码获取CK")
            return
        params = self._get_task_params()
        if not params:
            return
        self._start_workers(self.accounts, params)

    def on_start_selected(self):
        """选中账号开始叠包"""
        if self.task_running:
            self.log("任务已在运行中", "warn")
            return
        selected = self.tree.selection()
        if not selected:
            messagebox.showinfo("提示", "请先选中要运行的账号")
            return
        params = self._get_task_params()
        if not params:
            return

        # 找到选中的账号
        sel_indices = set()
        for item in selected:
            vals = self.tree.item(item, "values")
            sel_indices.add(int(vals[0]))
        sel_accounts = [a for a in self.accounts if a.get("_index") in sel_indices]
        self._start_workers(sel_accounts, params)

    def _start_workers(self, accounts, params):
        """启动多账号并发叠包"""
        self.task_running = True
        self._stop_requested = False
        self.workers = []
        self._finished_count = 0
        self._total_accounts = len(accounts)
        self._set_task_ui(True)

        total = self._total_accounts
        self.log(f"===== 开始多账号并发叠包 | 共 {total} 个账号同时运行 =====", "success")
        self.root.after(0, lambda: self.lbl_task_status.config(
            text=f"并发运行 {total} 个账号..."))

        # 为每个账号创建worker并发启动
        for acc in accounts:
            acc_index = acc.get("_index", 0)
            nick = acc.get("nickname", "未知")

            self.root.after(0, lambda ai=acc_index: self._update_tree_row(ai, status="运行中"))

            # 每个worker独立的回调，用默认参数捕获变量
            def make_progress_cb(a_index):
                def on_progress(worker, current, total_loops):
                    pct = int(current * 100 / total_loops)
                    if worker.current_balance > 0:
                        self.root.after(0, lambda b=worker.current_balance, ai=a_index:
                                        self._update_tree_row(ai, balance=b))
                    # 进度条显示所有worker的平均进度
                    self._update_global_progress()
                return on_progress

            def make_done_cb(a_index, a_nick):
                def on_done(worker, status):
                    status_text = {"reached": "已达标", "stopped": "已停止",
                                   "finished": "已完成", "error": "Token无效"}.get(status, "已完成")
                    self.root.after(0, lambda ai=a_index, s=status_text, b=worker.current_balance:
                                    self._update_tree_row(ai, status=s, balance=b))
                    self.log(f"[{a_nick}] 任务结束: {status_text} | 余额: {worker.current_balance}")
                    self._on_worker_done()
                return on_done

            worker = TaskWorker(acc, params, self.log,
                                make_progress_cb(acc_index),
                                make_done_cb(acc_index, nick))
            self.workers.append(worker)
            worker.start()

            self.log(f"已启动: {nick}", "success")

    def _update_global_progress(self):
        """更新全局进度条（所有worker平均进度）"""
        if not self.workers:
            return
        # 简单用已完成数/总数来算整体进度
        done = self._finished_count
        total = self._total_accounts
        pct = int(done * 100 / total) if total > 0 else 0
        running = total - done
        self.root.after(0, lambda p=pct, r=running, d=done, t=total: [
            self.progress_bar.configure(value=p),
            self.lbl_progress_detail.config(text=f"完成 {d}/{t} | 运行中 {r} 个")
        ])

    def _on_worker_done(self):
        """单个worker完成时的回调"""
        self._finished_count += 1
        self._update_global_progress()

        if self._finished_count >= self._total_accounts:
            # 全部完成
            self.log("===== 全部账号处理完毕 =====", "success")
            self.task_running = False
            self._stop_requested = False
            self.workers = []
            self._set_task_ui(False)
            self.root.after(0, lambda: [
                self.lbl_task_status.config(text="全部完成"),
                self.footer_var.set("任务已完成")
            ])

    def on_stop_task(self):
        """停止所有任务"""
        if not self.task_running:
            return
        self._stop_requested = True
        for w in self.workers:
            w.stop()
        self.log("已请求停止所有任务...", "warn")
        self.root.after(0, lambda: self.lbl_task_status.config(text="正在停止..."))


# ==================== 启动 ====================
def main():
    root = tk.Tk()
    try:
        root.iconbitmap(default="")
    except Exception:
        pass
    app = App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
