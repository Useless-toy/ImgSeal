# -*- coding: utf-8 -*-
"""
ImgSeal — 图片局部加密 / 密码解锁

用法：
    双击 imgseal_gui.py（或 ImgSeal.exe）

  封存页：
    打开图片 → 拖鼠标框出要隐藏的区域（可多个）→ 输两次密码 → 选打码样式 → 封存
    输出：xxx_sealed.png  +  xxx_sealed.key

  解锁页：
    选封存图 → 输密码 → 解锁
    输出：xxx_unlocked.png

为什么有两个文件：
    PNG 里能藏密文（imgseal 私有块），但微信/QQ/微博会在发送时重新压缩、
    私有块必然被丢掉。.key 文件是给这种场合兜底用的 —— 以「文件」方式
    把两个都发给对方，任何一个在都能解锁。

    · 只发图片、原文件直传（网盘/邮件附件）→ 内嵌块起作用
    · 发社交软件 → 必须连 .key 一起发

安全边界：
    密文和图片放在同一个地方，安全性完全取决于密码强度。
    这是「别人看不到」，不是「别人拿不到」。真正不能外流的东西，别发出去。
"""

import base64
import hashlib
import json
import os
import struct
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageTk
except ImportError:
    sys.exit("缺 Pillow：pip install Pillow")

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    sys.exit("缺 cryptography：pip install cryptography")


# 拖放支持：tkinterdnd2 自带原生 tkdnd。缺了不影响手点选图，只是不能拖。
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    _BaseTk = TkinterDnD.Tk
    DND_OK = True
except Exception:          # 没装、或 tkdnd 在当前平台加载失败
    _BaseTk = tk.Tk
    DND_OK = False


APP_TITLE = "ImgSeal · 图片局部加密"
CHUNK_KEY = "imgseal"
MAGIC = b"IMGSEAL1"
PBKDF2_ROUNDS = 200_000

MODE_MOSAIC = "mosaic"
MODE_BLUR = "blur"
MODE_SOLID = "solid"


# ───────────────────────────── 加密核心 ─────────────────────────────

def _rects_from_boxes(boxes, W, H):
    """把任意顺序的框规整成 (x1,y1,x2,y2)，裁进画面，丢掉无效框。"""
    out = []
    for (ax, ay, bx, by) in boxes:
        x1, x2 = sorted((int(ax), int(bx)))
        y1, y2 = sorted((int(ay), int(by)))
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(W, x2), min(H, y2)
        if x2 - x1 >= 2 and y2 - y1 >= 2:
            out.append((x1, y1, x2, y2))
    return out


def _mask_region(region, mode, strength):
    w, h = region.size
    if mode == MODE_SOLID:
        return Image.new("RGB", region.size, (18, 18, 22))
    if mode == MODE_BLUR:
        r = max(2, int(strength))
        return region.filter(ImageFilter.GaussianBlur(radius=r))
    # mosaic
    block = max(2, int(strength))
    small = region.resize((max(1, w // block), max(1, h // block)), Image.BOX)
    return small.resize(region.size, Image.NEAREST)


def seal_image(src_path, boxes, password, out_path=None,
               mode=MODE_MOSAIC, strength=14):
    im = Image.open(src_path).convert("RGB")
    W, H = im.size
    rects = _rects_from_boxes(boxes, W, H)
    if not rects:
        raise ValueError("没有有效区域：先在图上拖出至少一个框")

    # 拼原始像素
    raw = bytearray()
    for (x1, y1, x2, y2) in rects:
        raw += im.crop((x1, y1, x2, y2)).tobytes()

    header = json.dumps(
        {"w": W, "h": H, "rects": [list(r) for r in rects]},
        separators=(",", ":"),
    ).encode("utf-8")
    aad = struct.pack(">I", len(header)) + header

    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt,
                              PBKDF2_ROUNDS, 32)
    ct = AESGCM(key).encrypt(nonce, bytes(raw), aad)

    payload = MAGIC + struct.pack(">I", len(header)) + header + salt + nonce + ct

    # 表面打码
    masked = im.copy()
    for rect in rects:
        region = im.crop(rect)
        masked.paste(_mask_region(region, mode, strength), rect[:2])

    base, _ = os.path.splitext(src_path)
    if out_path is None:
        out_path = base + "_sealed.png"
    key_path = os.path.splitext(out_path)[0] + ".key"

    from PIL.PngImagePlugin import PngInfo
    info = PngInfo()
    info.add_text(CHUNK_KEY, base64.b64encode(payload).decode("ascii"))
    masked.save(out_path, "PNG", pnginfo=info)

    with open(key_path, "wb") as f:
        f.write(payload)

    return out_path, key_path, len(rects), sum(
        (r[2] - r[0]) * (r[3] - r[1]) for r in rects)


# ── 批量 ────────────────────────────────────────────────────────
def boxes_to_rel(boxes, W, H):
    """绝对像素框 → 0-1 相对框。

    批量套用时只有比例有意义：一批图尺寸往往不同，绝对坐标会错位。
    """
    out = []
    for (ax, ay, bx, by) in boxes:
        x1, x2 = sorted((ax / float(W), bx / float(W)))
        y1, y2 = sorted((ay / float(H), by / float(H)))
        x1, y1 = max(0.0, min(1.0, x1)), max(0.0, min(1.0, y1))
        x2, y2 = max(0.0, min(1.0, x2)), max(0.0, min(1.0, y2))
        if (x2 - x1) > 1e-4 and (y2 - y1) > 1e-4:
            out.append((x1, y1, x2, y2))
    return out


def rel_to_boxes(rel, W, H):
    """0-1 相对框 → 该尺寸下的像素框。"""
    return [(x1 * W, y1 * H, x2 * W, y2 * H)
            for (x1, y1, x2, y2) in rel]


def _unique_subdir(parent, name):
    """在 parent 下建 name 子目录，重名自动加 _1/_2，返回路径。"""
    os.makedirs(parent, exist_ok=True)
    safe = name.strip() or "image"
    cand = os.path.join(parent, safe)
    i = 1
    while os.path.exists(cand):
        cand = os.path.join(parent, f"{safe}_{i}")
        i += 1
    os.makedirs(cand, exist_ok=True)
    return cand


def seal_images_batch(paths, rel_boxes, password, out_dir, mk_sub=True,
                      mode=MODE_MOSAIC, strength=14, on_progress=None):
    """批量封存。同一组相对框按比例套到每张图上。

    返回 (ok, fail)；ok 里每项是 (src, out, key, n_rect, px)。
    单张失败不影响其余，失败项带原因进 fail。
    """
    ok, fail = [], []
    total = len(paths)
    for i, p in enumerate(paths, 1):
        if on_progress:
            on_progress(i, total, os.path.basename(p))
        try:
            with Image.open(p) as probe:
                W, H = probe.size
            boxes = rel_to_boxes(rel_boxes, W, H)
            if not boxes:
                raise ValueError("框在这张图上无效")
            stem = os.path.splitext(os.path.basename(p))[0]
            target = _unique_subdir(out_dir, stem) if mk_sub else out_dir
            if not mk_sub:
                os.makedirs(target, exist_ok=True)
            out, kp, n, px = seal_image(
                p, boxes, password,
                out_path=os.path.join(target, stem + "_sealed.png"),
                mode=mode, strength=strength)
            ok.append((p, out, kp, n, px))
        except Exception as ex:
            fail.append((p, str(ex)))
    return ok, fail


def unseal_images_batch(paths, password, out_dir, mk_sub=True,
                        on_progress=None):
    """批量解锁。每张各自找密文：内嵌块 > 同名 .key。

    返回 (ok, fail)；ok 里每项是 (src, out, 密文来自)。
    """
    ok, fail = [], []
    total = len(paths)
    for i, p in enumerate(paths, 1):
        if on_progress:
            on_progress(i, total, os.path.basename(p))
        try:
            stem = os.path.splitext(os.path.basename(p))[0]
            if stem.endswith("_sealed"):
                stem = stem[:-7]
            target = _unique_subdir(out_dir, stem) if mk_sub else out_dir
            if not mk_sub:
                os.makedirs(target, exist_ok=True)
            out, src = unseal_image(
                p, password,
                out_path=os.path.join(target, stem + "_unlocked.png"))
            ok.append((p, out, src))
        except Exception as ex:
            fail.append((p, str(ex)))
    return ok, fail


def _load_payload(img_path, key_path=None):
    """找密文：显式指定的 .key > PNG 内嵌块 > 同名 .key。

    显式指定排最前，是因为图片经微信/QQ 转发后文件名常被改成
    「xxx_sealed(1).png」，靠同名匹配会落空。
    """
    if key_path and os.path.exists(key_path):
        with open(key_path, "rb") as f:
            return f.read(), "指定的 " + os.path.basename(key_path)

    im = Image.open(img_path)
    blob = im.info.get(CHUNK_KEY)
    if blob:
        try:
            return base64.b64decode(blob), "内嵌块"
        except Exception:
            pass

    alt = os.path.splitext(img_path)[0] + ".key"
    if os.path.exists(alt):
        with open(alt, "rb") as f:
            return f.read(), ".key 文件"
    return None, None


def unseal_image(img_path, password, out_path=None, key_path=None):
    payload, source = _load_payload(img_path, key_path)
    if payload is None:
        raise ValueError("这张图里没有封存数据，也没找到同名 .key 文件")
    if not payload.startswith(MAGIC):
        raise ValueError("封存数据格式不对（不是 ImgSeal 生成的）")

    p = len(MAGIC)
    (hlen,) = struct.unpack(">I", payload[p:p + 4])
    p += 4
    header = payload[p:p + hlen]
    p += hlen
    salt = payload[p:p + 16]; p += 16
    nonce = payload[p:p + 12]; p += 12
    ct = payload[p:]

    AAD = struct.pack(">I", hlen) + header
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt,
                              PBKDF2_ROUNDS, 32)
    try:
        raw = AESGCM(key).decrypt(nonce, ct, AAD)
    except Exception:
        raise ValueError("密码错，或文件被改过（AES-GCM 校验失败）")

    meta = json.loads(header.decode("utf-8"))
    W, H = meta["w"], meta["h"]
    rects = [tuple(r) for r in meta["rects"]]

    canvas = Image.open(img_path).convert("RGB")
    if canvas.size != (W, H):
        canvas = canvas.resize((W, H), Image.LANCZOS)

    off = 0
    for (x1, y1, x2, y2) in rects:
        w, h = x2 - x1, y2 - y1
        n = w * h * 3
        # PIL 的 crop/burst 用同一坐标系，直接取矩形即可
        piece = Image.frombytes("RGB", (w, h), raw[off:off + n])
        canvas.paste(piece, (x1, y1))
        off += n

    if out_path is None:
        base, _ = os.path.splitext(img_path)
        out_path = base.replace("_sealed", "") + "_unlocked.png"
    canvas.save(out_path, "PNG")
    return out_path, source


# ───────────────────────────── 界面 ─────────────────────────────

class _Progress:
    """批量处理时的进度窗。只允许在主线程操作控件。"""

    def __init__(self, parent, title, total):
        self.win = tk.Toplevel(parent)
        self.win.title("处理中")
        self.win.configure(bg="#15161a")
        self.win.resizable(False, False)
        self.win.transient(parent)
        self.win.protocol("WM_DELETE_WINDOW", lambda: None)
        try:
            self.win.geometry(
                "+%d+%d" % (parent.winfo_rootx() + 140,
                            parent.winfo_rooty() + 160))
            self.win.grab_set()
        except Exception:
            pass

        self.lbl = tk.Label(self.win, text=title, bg="#15161a",
                            fg="#c8c8d0", anchor="w", width=44)
        self.lbl.pack(padx=16, pady=(14, 4))

        self.bar = ttk.Progressbar(self.win, length=380,
                                   maximum=max(1, total), mode="determinate")
        self.bar.pack(padx=16, pady=(0, 6))

        self.sub = tk.Label(self.win, text="", bg="#15161a",
                            fg="#6c6c7a", anchor="w", width=44)
        self.sub.pack(padx=16, pady=(0, 14))
        self.win.update_idletasks()

    def step(self, i, total, name):
        try:
            self.bar["maximum"] = max(1, total)
            self.bar["value"] = i
            self.lbl.config(text="正在处理  %d / %d" % (i, total))
            self.sub.config(text=name)
            self.win.update_idletasks()
        except Exception:
            pass

    def close(self):
        try:
            self.win.grab_release()
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass


class App(_BaseTk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1080x760")
        self.minsize(820, 600)
        self.configure(bg="#15161a")

        self.img = None            # 原图 PIL
        self.photo = None          # 缩放后 PhotoImage
        self.scale = 1.0
        self.ox = self.oy = 0
        self.boxes = []            # 原图坐标
        self.drag = None           # (x0,y0)
        self.preview_id = None

        self.src_path = None
        self.out_dir = None        # 导出根目录；None = 跟着源图所在目录
        self.open_path = None
        self.open_key = None
        self.open_img = None

        self._build_ui()

    # ── 布局 ──
    def _build_ui(self):
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=10)
        self.seal_tab = tk.Frame(nb, bg="#15161a")
        self.open_tab = tk.Frame(nb, bg="#15161a")
        nb.add(self.seal_tab, text="  封存  ")
        nb.add(self.open_tab, text="  解锁  ")
        self._build_seal(self.seal_tab)
        self._build_open(self.open_tab)

    def _build_seal(self, root):
        bar = tk.Frame(root, bg="#15161a")
        bar.pack(fill="x", pady=(8, 4))

        tk.Button(bar, text="打开图片", command=self.pick_image,
                  bg="#2b3a55", fg="#e8e8ee", relief="flat",
                  padx=14, pady=6).pack(side="left")
        tk.Button(bar, text="清空框", command=self.clear_boxes,
                  bg="#2a2b31", fg="#c8c8d0", relief="flat",
                  padx=12, pady=6).pack(side="left", padx=8)
        tk.Button(bar, text="批量封存…", command=self.do_batch_seal,
                  bg="#2a2b31", fg="#c8c8d0", relief="flat",
                  padx=12, pady=6).pack(side="right")

        tk.Label(bar, text="打码：", bg="#15161a", fg="#9a9aa8").pack(
            side="left", padx=(16, 2))
        self.mode = ttk.Combobox(bar, width=8, state="readonly",
                                 values=["马赛克", "高斯模糊", "纯色块"])
        self.mode.current(0)
        self.mode.pack(side="left")

        tk.Label(bar, text="  强度", bg="#15161a", fg="#9a9aa8").pack(side="left")
        self.strength = tk.Scale(bar, from_=4, to=40, orient="horizontal",
                                 length=120, bg="#15161a", fg="#9a9aa8",
                                 highlightthickness=0, bd=0)
        self.strength.set(14)
        self.strength.pack(side="left")

        # 导出位置 ────────────────────────────────────────────────
        outbar = tk.Frame(root, bg="#15161a")
        outbar.pack(fill="x", pady=(2, 0))

        tk.Label(outbar, text="输出到", bg="#15161a",
                 fg="#9a9aa8").pack(side="left")
        self.out_label = tk.Label(outbar, text="（跟源图同目录）", bg="#15161a",
                                  fg="#8fb3e8", anchor="w")
        self.out_label.pack(side="left", padx=6)
        tk.Button(outbar, text="更改", command=self.pick_out_dir,
                  bg="#2a2b31", fg="#c8c8d0", relief="flat",
                  padx=10, pady=3).pack(side="left")
        tk.Button(outbar, text="跟源图", command=self.reset_out_dir,
                  bg="#2a2b31", fg="#c8c8d0", relief="flat",
                  padx=10, pady=3).pack(side="left", padx=6)

        self.mk_sub = tk.BooleanVar(value=True)
        tk.Checkbutton(outbar, text="每张图单独建子文件夹",
                       variable=self.mk_sub, bg="#15161a", fg="#c8c8d0",
                       selectcolor="#22232b", activebackground="#15161a",
                       activeforeground="#e8e8ee", relief="flat",
                       bd=0).pack(side="right")

        self.canvas = tk.Canvas(root, bg="#0e0f12", highlightthickness=0,
                                cursor="crosshair")
        self.canvas.pack(fill="both", expand=True, pady=6)
        self.canvas.bind("<Button-1>", self.on_down)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_up)
        self.canvas.bind("<Button-3>", self.on_right)
        self.canvas.bind("<Configure>", lambda e: self.redraw())

        # 拖拽：从资源管理器把图片拖进来直接载入
        if DND_OK:
            self.canvas.drop_target_register(DND_FILES)
            self.canvas.dnd_bind("<<Drop>>", lambda e: self.on_drop(e, "seal"))

        foot = tk.Frame(root, bg="#15161a")
        foot.pack(fill="x", pady=(0, 8))

        tk.Label(foot, text="密码", bg="#15161a", fg="#9a9aa8").pack(side="left")
        self.pw1 = tk.Entry(foot, show="•", width=18, bg="#22232b",
                            fg="#e8e8ee", insertbackground="#e8e8ee",
                            relief="flat", highlightthickness=1,
                            highlightbackground="#3f4150",
                            highlightcolor="#6a8ec8")
        self.pw1.pack(side="left", padx=6, ipady=4)
        tk.Label(foot, text="再输一次", bg="#15161a",
                 fg="#9a9aa8").pack(side="left")
        self.pw2 = tk.Entry(foot, show="•", width=18, bg="#22232b",
                            fg="#e8e8ee", insertbackground="#e8e8ee",
                            relief="flat", highlightthickness=1,
                            highlightbackground="#3f4150",
                            highlightcolor="#6a8ec8")
        self.pw2.pack(side="left", padx=6, ipady=4)

        tk.Button(foot, text="封存并导出", command=self.do_seal,
                  bg="#3a5a8c", fg="#ffffff", relief="flat",
                  padx=18, pady=6).pack(side="right")

        self.hint = tk.Label(root, bg="#15161a", fg="#6c6c7a",
                             anchor="w", justify="left",
                             text="拖鼠标框选要隐藏的位置（可多块）· 右键点框可删 · 其余部分原样保留")
        self.hint.pack(fill="x", pady=(0, 6))

    def _build_open(self, root):
        bar = tk.Frame(root, bg="#15161a")
        bar.pack(fill="x", pady=(8, 4))
        tk.Button(bar, text="选择封存图", command=self.pick_sealed,
                  bg="#2b3a55", fg="#e8e8ee", relief="flat",
                  padx=14, pady=6).pack(side="left")
        tk.Button(bar, text="指定 .key（可选）", command=self.pick_key,
                  bg="#2a2b31", fg="#c8c8d0", relief="flat",
                  padx=12, pady=6).pack(side="left", padx=8)
        self.key_label = tk.Label(bar, text="未指定", bg="#15161a",
                                  fg="#6c6c7a")
        self.key_label.pack(side="left")
        tk.Button(bar, text="批量解锁…", command=self.do_batch_unseal,
                  bg="#2a2b31", fg="#c8c8d0", relief="flat",
                  padx=12, pady=6).pack(side="right")

        foot = tk.Frame(root, bg="#15161a")
        foot.pack(fill="x", pady=6)
        tk.Label(foot, text="密码", bg="#15161a", fg="#9a9aa8").pack(side="left")
        self.pw_open = tk.Entry(foot, show="•", width=24, bg="#22232b",
                                fg="#e8e8ee", insertbackground="#e8e8ee",
                                relief="flat", highlightthickness=1,
                                highlightbackground="#3f4150",
                                highlightcolor="#6a8ec8")
        self.pw_open.pack(side="left", padx=6, ipady=4)
        tk.Button(foot, text="解锁", command=self.do_unseal,
                  bg="#3a5a8c", fg="#ffffff", relief="flat",
                  padx=22, pady=6).pack(side="left", padx=10)

        self.open_canvas = tk.Canvas(root, bg="#0e0f12",
                                     highlightthickness=0)
        self.open_canvas.pack(fill="both", expand=True, pady=6)
        self.open_photo = None
        self.open_img = None
        self.open_path = None
        self.open_key = None
        self.open_canvas.bind("<Configure>", lambda e: self._redraw_open())

        self.open_hint = tk.Label(
            root, bg="#15161a", fg="#6c6c7a", anchor="w", justify="left",
            text="把封存图拖进来（连同 .key 一起拖也行），输密码 → 解锁。\n"
                 "图片被压过、内嵌块丢了也没关系：同目录的 .key 会自动接上。")
        self.open_hint.pack(fill="x", pady=(0, 6))

        if DND_OK:
            for w in (self.open_canvas, self.open_hint):
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", lambda e: self.on_drop(e, "unseal"))

    # ── 坐标换算 ──
    def _fit(self, im, canvas):
        cw = max(canvas.winfo_width(), 2)
        ch = max(canvas.winfo_height(), 2)
        iw, ih = im.size
        s = min(cw / iw, ch / ih, 1.0)
        return s, int((cw - iw * s) / 2), int((ch - ih * s) / 2)

    def to_img(self, cx, cy):
        return ((cx - self.ox) / self.scale, (cy - self.oy) / self.scale)

    # ── 封存页交互 ──
    def pick_image(self):
        p = filedialog.askopenfilename(
            title="选择图片",
            filetypes=[("图片", "*.png *.jpg *.jpeg *.webp *.bmp"),
                       ("所有文件", "*.*")])
        if not p:
            return
        self.load_image(p)

    def load_image(self, p):
        try:
            im = Image.open(p).convert("RGB")
        except Exception as ex:
            messagebox.showerror(APP_TITLE, f"打不开这张图：\n{p}\n\n{ex}")
            return
        self.img = im
        self.src_path = p
        self.boxes = []
        self.redraw()

    # ── 导出位置 ──
    def pick_out_dir(self):
        d = filedialog.askdirectory(title="封存图导出到哪个文件夹？")
        if not d:
            return
        self.out_dir = d
        self.out_label.config(text=d, fg="#8fb3e8")

    def reset_out_dir(self):
        self.out_dir = None
        self.out_label.config(text="（跟源图同目录）", fg="#6c6c7a")

    def _resolve_out_dir(self, src_path):
        """决定这一次往哪写。

        勾了「单独子文件夹」就在根目录下再建一层，用源图名命名，
        重名时自动加 _1 / _2 —— 每张图的 png 和 key 不会被别的图挤掉。
        """
        base = self.out_dir or os.path.dirname(os.path.abspath(src_path))
        if not self.mk_sub.get():
            os.makedirs(base, exist_ok=True)
            return base
        stem = os.path.splitext(os.path.basename(src_path))[0]
        cand = os.path.join(base, stem)
        i = 1
        while os.path.isdir(cand) and os.listdir(cand):
            cand = os.path.join(base, f"{stem}_{i}")
            i += 1
        os.makedirs(cand, exist_ok=True)
        return cand

    def redraw(self):
        c = self.canvas
        c.delete("all")
        if self.img is None:
            c.create_text(max(c.winfo_width(), 2) // 2,
                          max(c.winfo_height(), 2) // 2,
                          text="点左上「打开图片」开始",
                          fill="#3f4150",
                          font=("Microsoft YaHei UI", 15))
            return
        self.scale, self.ox, self.oy = self._fit(self.img, c)
        w = int(self.img.width * self.scale)
        h = int(self.img.height * self.scale)
        self.photo = ImageTk.PhotoImage(
            self.img.resize((w, h), Image.LANCZOS))
        c.create_image(self.ox, self.oy, anchor="nw", image=self.photo)
        for i, (x1, y1, x2, y2) in enumerate(self.boxes):
            c.create_rectangle(
                self.ox + x1 * self.scale, self.oy + y1 * self.scale,
                self.ox + x2 * self.scale, self.oy + y2 * self.scale,
                outline="#ff5566", width=2)
            c.create_text(
                self.ox + x1 * self.scale + 6,
                self.oy + y1 * self.scale + 10,
                text=str(i + 1), fill="#ff8899", anchor="w",
                font=("Segoe UI", 11, "bold"))
        self._status()

    def _status(self):
        if not hasattr(self, "src_path"):
            return
        n = len(self.boxes)
        px = sum((int(b[2]) - int(b[0])) * (int(b[3]) - int(b[1]))
                 for b in self.boxes)
        self.hint.config(
            text=f"{os.path.basename(self.src_path)}  ·  "
                 f"{self.img.width}×{self.img.height}  ·  "
                 f"已框 {n} 处 / {px:,} 像素  ·  "
                 f"拖鼠标加框，右键点框删除")

    def on_down(self, e):
        if self.img is None:
            return
        self.drag = (e.x, e.y)

    def on_drag(self, e):
        if self.drag is None:
            return
        x0, y0 = self.drag
        if self.preview_id:
            self.canvas.delete(self.preview_id)
        self.preview_id = self.canvas.create_rectangle(
            x0, y0, e.x, e.y, outline="#ffd166", width=2, dash=(4, 3))

    def on_up(self, e):
        if self.drag is None:
            return
        x0, y0 = self.drag
        self.drag = None
        if self.preview_id:
            self.canvas.delete(self.preview_id)
            self.preview_id = None
        if abs(e.x - x0) < 4 or abs(e.y - y0) < 4:
            return
        ix0, iy0 = self.to_img(x0, y0)
        ix1, iy1 = self.to_img(e.x, e.y)
        self.boxes.append([ix0, iy0, ix1, iy1])
        self.redraw()

    def on_right(self, e):
        for i, (x1, y1, x2, y2) in enumerate(self.boxes):
            sx1, sy1 = self.ox + x1 * self.scale, self.oy + y1 * self.scale
            sx2, sy2 = self.ox + x2 * self.scale, self.oy + y2 * self.scale
            if sx1 <= e.x <= sx2 and sy1 <= e.y <= sy2:
                self.boxes.pop(i)
                self.redraw()
                return

    def clear_boxes(self):
        self.boxes = []
        self.redraw()

    def do_seal(self):
        if self.img is None:
            messagebox.showwarning(APP_TITLE, "先打开一张图片")
            return
        if not self.boxes:
            messagebox.showwarning(APP_TITLE, "至少框一个区域")
            return
        p1, p2 = self.pw1.get(), self.pw2.get()
        if len(p1) < 6:
            messagebox.showwarning(APP_TITLE, "密码至少 6 位")
            return
        if p1 != p2:
            messagebox.showwarning(APP_TITLE, "两次输入不一致")
            return

        mode_map = {"马赛克": MODE_MOSAIC,
                    "高斯模糊": MODE_BLUR,
                    "纯色块": MODE_SOLID}
        base = os.path.splitext(self.src_path)[0]
        try:
            target_dir = self._resolve_out_dir(self.src_path)
        except Exception as ex:
            messagebox.showerror(APP_TITLE, f"建不了输出文件夹：\n{ex}")
            return
        out_sel = os.path.join(target_dir,
                               os.path.basename(base) + "_sealed.png")
        try:
            out, kp, n, px = seal_image(
                self.src_path, self.boxes, p1,
                out_path=out_sel,
                mode=mode_map[self.mode.get()],
                strength=int(self.strength.get()))
        except Exception as ex:
            messagebox.showerror(APP_TITLE, str(ex))
            return

        self.pw1.delete(0, "end")
        self.pw2.delete(0, "end")
        messagebox.showinfo(
            APP_TITLE,
            f"封存完成，两个文件都在这里：\n\n"
            f"{out}\n"
            f"{kp}\n\n"
            f"封了 {n} 处 / {px:,} 像素\n\n"
            f"发图时：\n"
            f"· 原文件直传（网盘、邮件）→ 只发图\n"
            f"· 微信/QQ → 图和 .key 都要以「文件」方式发")
        _reveal(out)

    def do_batch_seal(self):
        """批量封存：用当前这张图上画好的框，按比例套到选中的每一张。"""
        if self.img is None:
            messagebox.showwarning(
                APP_TITLE, "先打开一张图、框好要遮的位置\n\n"
                           "批量时会按相同比例套到每一张上")
            return
        if not self.boxes:
            messagebox.showwarning(APP_TITLE, "先在图上框出要隐藏的区域")
            return
        p1, p2 = self.pw1.get(), self.pw2.get()
        if len(p1) < 6:
            messagebox.showwarning(APP_TITLE, "密码至少 6 位")
            return
        if p1 != p2:
            messagebox.showwarning(APP_TITLE, "两次输入不一致")
            return

        paths = filedialog.askopenfilenames(
            title="选出要批量封存的图片（可多选）",
            filetypes=[("图片", "*.png *.jpg *.jpeg *.webp *.bmp"),
                       ("所有文件", "*.*")])
        if not paths:
            return
        paths = list(paths)

        W, H = self.img.size
        rel = boxes_to_rel(self.boxes, W, H)
        if not rel:
            messagebox.showwarning(APP_TITLE, "当前框无效，重新框一次")
            return

        target = self.out_dir or os.path.dirname(paths[0])
        try:
            os.makedirs(target, exist_ok=True)
        except Exception as ex:
            messagebox.showerror(APP_TITLE, "输出目录不可用：\n%s" % ex)
            return

        mode_map = {"马赛克": MODE_MOSAIC,
                    "高斯模糊": MODE_BLUR,
                    "纯色块": MODE_SOLID}
        mode = mode_map[self.mode.get()]
        strength = int(self.strength.get())
        mk_sub = bool(self.mk_sub.get())

        state = {"i": 0, "n": len(paths), "name": ""}
        box = {}
        pg = _Progress(self, "准备中…", len(paths))

        def work():
            box["r"] = seal_images_batch(
                paths, rel, p1, target, mk_sub=mk_sub,
                mode=mode, strength=strength,
                on_progress=lambda i, n, nm: state.update(
                    {"i": i, "n": n, "name": nm}))

        th = threading.Thread(target=work, daemon=True)
        th.start()

        def poll():
            pg.step(state["i"], state["n"], state["name"])
            if th.is_alive():
                self.after(150, poll)
                return
            pg.close()
            ok, fail = box.get("r", ([], []))
            self.pw1.delete(0, "end")
            self.pw2.delete(0, "end")
            msg = "批量封存完成\n\n成功 %d 张" % len(ok)
            if fail:
                msg += "，失败 %d 张" % len(fail)
            msg += "\n\n输出到：\n%s" % target
            if mk_sub:
                msg += "\n（每张一个子文件夹）"
            else:
                msg += "\n（全部平铺在这个目录）"
            if fail:
                msg += "\n\n失败原因："
                for p, why in fail[:8]:
                    msg += "\n· %s：%s" % (os.path.basename(p), why)
                if len(fail) > 8:
                    msg += "\n…还有 %d 张" % (len(fail) - 8)
            messagebox.showinfo(APP_TITLE, msg)
            if ok:
                _reveal(ok[0][1])

        self.after(150, poll)

    # ── 解锁页 ──
    def pick_sealed(self):
        p = filedialog.askopenfilename(
            title="选择封存图",
            filetypes=[("图片", "*.png *.jpg *.jpeg *.webp"), ("所有文件", "*.*")])
        if not p:
            return
        self.open_path = p
        self.open_img = Image.open(p).convert("RGB")
        self._redraw_open()

    def _redraw_open(self):
        c = self.open_canvas
        c.delete("all")
        if self.open_img is None:
            return
        cw = max(c.winfo_width(), 2)
        ch = max(c.winfo_height(), 2)
        iw, ih = self.open_img.size
        s = min(cw / iw, ch / ih, 1.0)
        w, h = max(1, int(iw * s)), max(1, int(ih * s))
        self.open_photo = ImageTk.PhotoImage(
            self.open_img.resize((w, h), Image.LANCZOS))
        c.create_image((cw - w) // 2, (ch - h) // 2, anchor="nw",
                       image=self.open_photo)

    def pick_key(self):
        p = filedialog.askopenfilename(
            title="选择 .key 文件",
            filetypes=[("密钥文件", "*.key"), ("所有文件", "*.*")])
        if not p:
            return
        self.open_key = p
        self.key_label.config(text=os.path.basename(p), fg="#8fb3e8")

    def do_unseal(self):
        if self.open_path is None:
            messagebox.showwarning(APP_TITLE, "先选一张封存图")
            return
        pw = self.pw_open.get()
        if not pw:
            messagebox.showwarning(APP_TITLE, "输入密码")
            return
        base = os.path.splitext(self.open_path)[0]
        out_sel = filedialog.asksaveasfilename(
            title="解开后的图存到哪里？",
            initialdir=os.path.dirname(self.open_path),
            initialfile=os.path.basename(base).replace("_sealed", "")
                        + "_unlocked.png",
            defaultextension=".png",
            filetypes=[("PNG 图片", "*.png")])
        if not out_sel:
            return
        try:
            out, src = unseal_image(self.open_path, pw,
                                    out_path=out_sel,
                                    key_path=self.open_key)
        except Exception as ex:
            messagebox.showerror(APP_TITLE, str(ex))
            return
        self.open_img = Image.open(out).convert("RGB")
        self._redraw_open()
        messagebox.showinfo(APP_TITLE,
                            f"解锁成功，文件在这里：\n\n{out}\n\n"
                            f"密文来自{src}")
        _reveal(out)

    def do_batch_unseal(self):
        """批量解锁：每张各自找密文（内嵌块优先，其次同名 .key）。"""
        pw = self.pw_open.get()
        if not pw:
            messagebox.showwarning(APP_TITLE, "先输密码")
            return

        paths = filedialog.askopenfilenames(
            title="选出要批量解锁的封存图（可多选）",
            filetypes=[("图片", "*.png *.jpg *.jpeg *.webp"),
                       ("所有文件", "*.*")])
        if not paths:
            return
        paths = list(paths)

        target = filedialog.askdirectory(
            title="批量解锁的结果放到哪个文件夹？")
        if not target:
            return
        try:
            os.makedirs(target, exist_ok=True)
        except Exception as ex:
            messagebox.showerror(APP_TITLE, "输出目录不可用：\n%s" % ex)
            return

        state = {"i": 0, "n": len(paths), "name": ""}
        box = {}
        pg = _Progress(self, "准备中…", len(paths))

        def work():
            box["r"] = unseal_images_batch(
                paths, pw, target, mk_sub=True,
                on_progress=lambda i, n, nm: state.update(
                    {"i": i, "n": n, "name": nm}))

        th = threading.Thread(target=work, daemon=True)
        th.start()

        def poll():
            pg.step(state["i"], state["n"], state["name"])
            if th.is_alive():
                self.after(150, poll)
                return
            pg.close()
            ok, fail = box.get("r", ([], []))
            msg = "批量解锁完成\n\n成功 %d 张" % len(ok)
            if fail:
                msg += "，失败 %d 张" % len(fail)
            msg += "\n\n输出到：\n%s\n（每张一个子文件夹）" % target
            if fail:
                msg += "\n\n失败原因："
                for p, why in fail[:8]:
                    msg += "\n· %s：%s" % (os.path.basename(p), why)
                if len(fail) > 8:
                    msg += "\n…还有 %d 张" % (len(fail) - 8)
            messagebox.showinfo(APP_TITLE, msg)
            if ok:
                _reveal(ok[0][1])

        self.after(150, poll)

    # ── 拖放 ──
    def _auto_find_key(self, img_path):
        """给一张封存图找配套的 .key。

        三种命名都要认：xxx_sealed.key（本程序的默认）、xxx.key、
        以及同目录下唯一的那一个 .key（用户手动改名后的情况）。
        找不到就返回 None，交给内嵌块 —— 密文在 PNG 里也能解。
        """
        base = os.path.splitext(img_path)[0]
        for cand in (base + ".key", base + "_sealed.key"):
            if os.path.isfile(cand):
                return cand
        try:
            d = os.path.dirname(img_path) or "."
            keys = [os.path.join(d, n) for n in os.listdir(d)
                    if n.lower().endswith(".key")]
            if len(keys) == 1:
                return keys[0]
        except Exception:
            pass
        return None

    def on_drop(self, event, mode="seal"):
        """资源管理器拖进来的文件。

        mode="seal"   只认图片，载入封存页
        mode="unseal" 图片载入解锁页；.key 直接挂上；两样一起拖也行

        event.data 是 Tcl 列表：单个文件是裸路径，带空格/中文的会被 {} 包住，
        多个文件之间用空格分开 —— 必须用 splitlist 拆，不能直接 strip。
        """
        try:
            items = self.tk.splitlist(event.data)
        except Exception:
            items = [event.data]

        exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
        keep = exts | {".key"}
        paths = []
        for p in items:
            p = str(p).strip("{}").strip('"')
            if os.path.isdir(p):               # 拖了整个文件夹 → 收里面的图与 key
                try:
                    for n in sorted(os.listdir(p)):
                        q = os.path.join(p, n)
                        if os.path.isfile(q) and os.path.splitext(n)[1].lower() in keep:
                            paths.append(q)
                except Exception:
                    continue
            elif os.path.isfile(p):
                paths.append(p)

        if not paths:
            messagebox.showwarning(
                APP_TITLE, "拖进来的不是文件\n\n支持 png / jpg / jpeg / webp / bmp，"
                           "解锁页也可以拖 .key")
            return

        if mode == "seal":
            for p in paths:
                if os.path.splitext(p)[1].lower() in exts:
                    self.load_image(p)
                    return
            messagebox.showwarning(
                APP_TITLE, "拖进来的不是图片\n\n支持 png / jpg / jpeg / webp / bmp")
            return

        got_img = got_key = False
        for p in paths:
            ext = os.path.splitext(p)[1].lower()
            if ext == ".key":
                self.open_key = p
                self.key_label.config(text=os.path.basename(p), fg="#8fb3e8")
                got_key = True
            elif ext in exts:
                try:
                    self.open_img = Image.open(p).convert("RGB")
                except Exception as ex:
                    messagebox.showerror(APP_TITLE, f"打不开这张图：\n{ex}")
                    continue
                self.open_path = p
                got_img = True
                auto = self._auto_find_key(p)
                if auto:
                    self.open_key = auto
                    self.key_label.config(
                        text=os.path.basename(auto) + "（自动找到）", fg="#8fb3e8")
                elif self.open_key is None:
                    self.key_label.config(text="未指定", fg="#6c6c7a")

        if got_img:
            self._redraw_open()
        elif not got_key:
            messagebox.showwarning(
                APP_TITLE, "拖进来的不认识\n\n请拖封存图（png/jpg/webp）或 .key 文件")


def _reveal(path):
    """在资源管理器里打开并选中该文件。

    只显示文件名是不够的 —— 用户不知道文件落在哪个盘哪个目录。
    选中比打开目录更直接：窗口一开，那个文件就是高亮的。
    失败不报错：某些环境禁止起子进程，能显示完整路径也够用了。
    """
    try:
        if sys.platform == "win32":
            import subprocess
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        return True
    except Exception:
        return False


def enable_dpi_awareness():
    """让 Tk 拿到真实 DPI。

    Windows 不做这一步时，系统会把整个窗口当位图拉伸 —— 控件边缘发糊，
    而且 geometry 的逻辑像素和实际物理像素对不上，布局会错位。
    """
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)   # SYSTEM_DPI_AWARE
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def main():
    enable_dpi_awareness()
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
