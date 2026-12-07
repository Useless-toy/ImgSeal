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
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageTk
except ImportError:
    sys.exit("缺 Pillow：pip install Pillow")

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    sys.exit("缺 cryptography：pip install cryptography")

import theme as th                      # 玻璃拟态主题（可自定义）
from ui_glass import Segmented, GlassButton  # 自绘圆角控件



# 拖放支持：tkinterdnd2 自带原生 tkdnd。缺了不影响手点选图，只是不能拖。
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    _BaseTk = TkinterDnD.Tk
    DND_OK = True
except Exception:          # 没装、或 tkdnd 在当前平台加载失败
    _BaseTk = tk.Tk
    DND_OK = False


APP_TITLE = "ImgSeal · 图片 / 视频加密"
CHUNK_KEY = "imgseal"
MAGIC = b"IMGSEAL1"
PBKDF2_ROUNDS = 200_000

MODE_MOSAIC = "mosaic"
MODE_BLUR = "blur"
MODE_SOLID = "solid"

# 视频页（整段加密 + 打码封面）
from vseal_panel import VideoPanel  # noqa: E402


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


def seal_images_batch(items, password, out_dir, mk_sub=True,
                      mode=MODE_MOSAIC, strength=14, on_progress=None):
    """批量封存。items = [(path, boxes_abs), ...] —— 每张图用自己在图上画的框。

    返回 (ok, fail)；ok 里每项是 (src, out, key, n_rect, px)。
    单张失败不影响其余，失败项带原因进 fail；没画框的图直接跳过并记入 fail。
    """
    ok, fail = [], []
    total = len(items)
    for i, (p, boxes) in enumerate(items, 1):
        if on_progress:
            on_progress(i, total, os.path.basename(p))
        try:
            if not boxes:
                raise ValueError("这张没画框，已跳过")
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


# ───────────────────────────── 密码库 ─────────────────────────────
# 常用的两三个密码存起来，下次下拉直接选，不用重输。
#
# 存的是 Windows DPAPI 密文（CRYPTPROTECT_UI_FORBIDDEN）：
#   · 与「当前用户 + 本机」绑定 —— 拷到别的电脑、换个账户都解不开
#   · 明文永不落盘，内存里用完即弃
#   · 位置：%APPDATA%\ImgSeal\pwdb.json
# 这不是加密保险箱，是「别再重输一遍」的便利措施。

PWDB_VER = 1


def _config_dirs():
    """配置文件候选目录，按优先级排。

    第一位是 exe / 脚本同目录 —— 便携写法，也是安全软件最不敏感的位置
    （用户自己解压出来的文件夹，360/火绒之类通常不拦）。
    """
    cands = []
    try:
        if getattr(sys, "frozen", False):
            base = os.path.dirname(sys.executable)
        else:
            base = os.path.dirname(os.path.abspath(__file__))
        cands.append(os.path.join(base, "ImgSeal_data"))
    except Exception:
        pass
    for env in ("LOCALAPPDATA", "APPDATA"):
        v = os.environ.get(env)
        if v:
            cands.append(os.path.join(v, "ImgSeal"))
    cands.append(os.path.join(os.path.expanduser("~"), "ImgSeal"))
    return cands


def _writable(d):
    """真写一个字节试试。

    不能只看 os.access 或 ACL —— 安全软件的拦截在系统层之上，
    目录权限看起来完全正常，写入照样 Permission denied。
    """
    try:
        os.makedirs(d, exist_ok=True)
        probe = os.path.join(d, ".wprobe")
        with open(probe, "wb") as f:
            f.write(b"x")
        os.remove(probe)
        return True
    except Exception:
        return False


_PWDB_PATH = None


def pwdb_path():
    """挑第一个真的能写的目录。全都不行就把第一个位置返回出去，让上层报错。"""
    global _PWDB_PATH
    if _PWDB_PATH:
        return _PWDB_PATH
    dirs = _config_dirs()
    for d in dirs:
        if _writable(d):
            _PWDB_PATH = os.path.join(d, "pwdb.json")
            return _PWDB_PATH
    _PWDB_PATH = os.path.join(dirs[0], "pwdb.json")
    return _PWDB_PATH


def _dpapi(data, encrypt):
    """调 Windows DPAPI。只在本机当前用户下可逆。"""
    import ctypes
    from ctypes import wintypes

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, max(len(data), 1))
    src = _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    dst = _BLOB()
    crypt32 = ctypes.windll.crypt32
    if encrypt:
        ok = crypt32.CryptProtectData(ctypes.byref(src), None, None,
                                      None, None, 0x1, ctypes.byref(dst))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(src), None, None,
                                        None, None, 0x1, ctypes.byref(dst))
    if not ok:
        raise OSError("DPAPI 调用失败（系统不支持或数据已损坏）")
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(dst.pbData)


def pwdb_load():
    """读密码库，返回 [{'name':..,'password':..}]。坏条目跳过。"""
    p = pwdb_path()
    if not os.path.exists(p):
        return []
    try:
        with open(p, "r", encoding="utf-8") as f:
            db = json.load(f)
    except Exception:
        return []
    out = []
    for it in db.get("items", []):
        try:
            raw = _dpapi(base64.b64decode(it["enc"]), False)
            out.append({"name": it.get("name") or "未命名",
                        "password": raw.decode("utf-8")})
        except Exception:
            continue                      # 换了机器/用户就解不开，静默跳过
    return out


def pwdb_write(items):
    db = {"ver": PWDB_VER,
          "items": [{"name": it["name"],
                     "enc": base64.b64encode(
                         _dpapi(it["password"].encode("utf-8"), True)
                     ).decode("ascii")}
                    for it in items]}
    p = pwdb_path()
    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(db, f, ensure_ascii=False, indent=2)
    except PermissionError as ex:
        raise PermissionError(
            "写不进去：%s\n（多半是安全软件的主动防御拦的，把 ImgSeal.exe 加进信任区）" % p
        ) from ex


def pwdb_save(name, password):
    items = [it for it in pwdb_load() if it["name"] != name]
    items.append({"name": name, "password": password})
    pwdb_write(items)
    return items


def pwdb_delete(name):
    items = [it for it in pwdb_load() if it["name"] != name]
    pwdb_write(items)
    return items


def _load_payload(img_path, key_path=None):
    """找密文：显式指定的 .key > PNG 内嵌块 > 同名 .key。

    显式指定排最前，是因为图片经微信/QQ 转发后文件名常被改成
    「xxx_sealed(1).png」，靠同名匹配会落空。
    """
    if key_path and os.path.exists(key_path):
        with open(key_path, "rb") as f:
            return f.read(), "指定的 " + os.path.basename(key_path)

    im = Image.open(img_path)
    try:
        # Pillow 只把第一个 IDAT 之前的 tEXt 收进 info；写在 IDAT 之后的
        # （例如安卓端早期版本产出的图）要 load() 之后才补上。
        im.load()
    except Exception:
        pass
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

class BatchDrawer(tk.Toplevel):
    """批量封存的逐张框选窗口。

    多选图片后弹出：一张一张翻，每张各画各的框（可多块，右键删）。
    点「全部完成」把 [(path, boxes_abs), ...] 交给调用方；没画框的自动跳过。
    """

    def __init__(self, parent, paths):
        super().__init__(parent)
        self.title("批量封存 · 逐张画框")
        self.geometry("1000x780")
        self.configure(bg="#15161a")
        self.transient(parent)
        self.grab_set()

        self.paths = list(paths)
        self.boxes = [[] for _ in self.paths]      # 每张图各自的绝对像素框
        self.idx = 0
        self.img = None
        self.scale = 1.0
        self.ox = self.oy = 0
        self._drag = None
        self._preview = None
        self.result = None                          # 完成时填 [(p, boxes), ...]

        top = tk.Frame(self, bg="#15161a")
        top.pack(fill="x", padx=12, pady=(10, 4))
        self.lab = tk.Label(top, text="", bg="#15161a", fg="#e8e8ee",
                            anchor="w", font=("Microsoft YaHei UI", 10))
        self.lab.pack(side="left")
        self.tally = tk.Label(top, text="", bg="#15161a", fg="#8fb3e8",
                              anchor="e")
        self.tally.pack(side="right")

        self.canvas = tk.Canvas(self, bg="#0e0f12", highlightthickness=0,
                                cursor="crosshair")
        self.canvas.pack(fill="both", expand=True, padx=12, pady=6)
        self.canvas.bind("<Button-1>", self.on_down)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_up)
        self.canvas.bind("<Button-3>", self.on_right)
        self.canvas.bind("<Configure>", lambda e: self.redraw())

        foot = tk.Frame(self, bg="#15161a")
        foot.pack(fill="x", padx=12, pady=(0, 10))

        tk.Button(foot, text="◀ 上一张", command=self.prev_img,
                  bg="#2a2b31", fg="#c8c8d0", relief="flat",
                  padx=14, pady=6).pack(side="left")
        tk.Button(foot, text="下一张 ▶", command=self.next_img,
                  bg="#2a2b31", fg="#c8c8d0", relief="flat",
                  padx=14, pady=6).pack(side="left", padx=8)
        tk.Button(foot, text="清空这张的框", command=self.clear_this,
                  bg="#2a2b31", fg="#c8c8d0", relief="flat",
                  padx=12, pady=6).pack(side="left")

        tk.Button(foot, text="全部完成", command=self.finish,
                  bg="#3a5a8c", fg="#ffffff", relief="flat",
                  padx=20, pady=6).pack(side="right")
        tk.Button(foot, text="取消", command=self.cancel,
                  bg="#2a2b31", fg="#c8c8d0", relief="flat",
                  padx=14, pady=6).pack(side="right", padx=8)

        tk.Label(self, bg="#15161a", fg="#6c6c7a", anchor="w",
                 text="每张图各画各的框（可多块）· 右键点框删掉 · "
                      "没画框的图会被跳过").pack(fill="x", padx=12, pady=(0, 6))

        self.after(80, self.redraw)
        self.show(0)

    # ── 翻页 ──
    def show(self, i):
        if not (0 <= i < len(self.paths)):
            return
        self.idx = i
        try:
            img = Image.open(self.paths[i])
            img.load()
            self.img = img
        except Exception as ex:
            self.img = None
            messagebox.showerror(
                APP_TITLE, "这张打不开：\n%s\n%s"
                % (os.path.basename(self.paths[i]), ex), parent=self)
        self.redraw()
        self.update_labels()

    def update_labels(self):
        n = len(self.boxes[self.idx])
        done = sum(1 for b in self.boxes if b)
        self.lab.config(text="%d / %d   %s" % (
            self.idx + 1, len(self.paths),
            os.path.basename(self.paths[self.idx])))
        self.tally.config(text="本张 %d 个框 ｜ 已画 %d / %d 张"
                         % (n, done, len(self.paths)))

    def next_img(self):
        if self.idx + 1 < len(self.paths):
            self.show(self.idx + 1)

    def prev_img(self):
        if self.idx > 0:
            self.show(self.idx - 1)

    def clear_this(self):
        self.boxes[self.idx] = []
        self.redraw()
        self.update_labels()

    # ── 缩放与坐标 ──
    def redraw(self):
        c = self.canvas
        c.delete("all")
        if self.img is None:
            c.create_text(20, 20, anchor="nw", fill="#6c6c7a",
                          text="这张图打不开 —— 按「下一张」跳过它")
            return
        cw, ch = c.winfo_width(), c.winfo_height()
        if cw < 20 or ch < 20:
            return
        iw, ih = self.img.size
        self.scale = min(cw / iw, ch / ih)
        w, h = int(iw * self.scale), int(ih * self.scale)
        self.ox = (cw - w) // 2
        self.oy = (ch - h) // 2
        self._preview = ImageTk.PhotoImage(
            self.img.resize((w, h), Image.LANCZOS))
        c.create_image(self.ox, self.oy, anchor="nw", image=self._preview)
        for (x1, y1, x2, y2) in self.boxes[self.idx]:
            c.create_rectangle(
                self.ox + x1 * self.scale, self.oy + y1 * self.scale,
                self.ox + x2 * self.scale, self.oy + y2 * self.scale,
                outline="#ff6b6b", width=2)

    def to_img(self, cx, cy):
        if not self.scale:
            return 0, 0
        x = (cx - self.ox) / self.scale
        y = (cy - self.oy) / self.scale
        if self.img:
            x = max(0, min(self.img.size[0], x))
            y = max(0, min(self.img.size[1], y))
        return int(x), int(y)

    # ── 鼠标 ──
    def on_down(self, e):
        if self.img is None:
            return
        self._drag = self.to_img(e.x, e.y)

    def on_drag(self, e):
        if self.img is None or self._drag is None:
            return
        x0, y0 = self._drag
        x1, y1 = self.to_img(e.x, e.y)
        self.redraw()
        self.canvas.create_rectangle(
            self.ox + min(x0, x1) * self.scale,
            self.oy + min(y0, y1) * self.scale,
            self.ox + max(x0, x1) * self.scale,
            self.oy + max(y0, y1) * self.scale,
            outline="#ffd166", width=2, dash=(4, 3))

    def on_up(self, e):
        if self.img is None or self._drag is None:
            return
        x0, y0 = self._drag
        x1, y1 = self.to_img(e.x, e.y)
        self._drag = None
        box = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        if box[2] - box[0] >= 6 and box[3] - box[1] >= 6:
            self.boxes[self.idx].append(box)
        self.redraw()
        self.update_labels()

    def on_right(self, e):
        if self.img is None:
            return
        for i, (x1, y1, x2, y2) in enumerate(self.boxes[self.idx]):
            sx1 = self.ox + x1 * self.scale
            sy1 = self.oy + y1 * self.scale
            sx2 = self.ox + x2 * self.scale
            sy2 = self.oy + y2 * self.scale
            if sx1 <= e.x <= sx2 and sy1 <= e.y <= sy2:
                del self.boxes[self.idx][i]
                self.redraw()
                self.update_labels()
                return

    # ── 收尾 ──
    def finish(self):
        picked = [(p, b) for p, b in zip(self.paths, self.boxes) if b]
        if not picked:
            messagebox.showwarning(APP_TITLE, "一张都没画框，没法处理", parent=self)
            return
        skipped = len(self.paths) - len(picked)
        if skipped and not messagebox.askyesno(
                APP_TITLE,
                "有 %d 张没画框，会被跳过。\n确定处理剩下 %d 张？"
                % (skipped, len(picked)), parent=self):
            return
        self.result = picked
        self.destroy()

    def cancel(self):
        self.result = None
        self.destroy()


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
        self.theme = th.load()
        self.configure(bg=self.theme["bg_colors"][0])

        # 窗口级背景（渐变 + 光斑 + 颗粒）。Tk 没有控件级透明，玻璃感靠
        # 「预渲染背景图 + 面板混色近似」实现。
        self._bgph = None
        self._bw = self._bh = 0
        self._bg_timer = None
        self.bg_label = tk.Label(self, bd=0, highlightthickness=0)
        self.bg_label.place(x=0, y=0, relwidth=1, relheight=1)
        self.bg_label.lower()
        self.bind("<Configure>", self._on_resize_bg)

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
        self.refresh_pw_sels()     # 载入已保存的密码名（DPAPI 解密失败会被静默跳过）
        self.after(80, self.apply_theme)
        self.after(120, self._paint_bg)

    # ── 布局 ──
    def _build_ui(self):
        # 顶部：图片 / 视频 两个模式按钮
        top = tk.Frame(self, bg="#15161a")
        top.pack(fill="x", padx=14, pady=(10, 0))
        self.var_kind = tk.StringVar(value="image")
        self.btn_img = tk.Radiobutton(
            top, text="  图片加密  ", value="image", variable=self.var_kind,
            indicatoron=False, command=self.switch_kind, bg="#2b3a55", fg="#e8e8ee",
            selectcolor="#2b3a55", activebackground="#2b3a55", activeforeground="#ffffff",
            relief="flat", bd=0, padx=12, pady=5, cursor="hand2")
        self.btn_img.pack(side="left")
        self.btn_vid = tk.Radiobutton(
            top, text="  视频加密  ", value="video", variable=self.var_kind,
            indicatoron=False, command=self.switch_kind, bg="#22232b", fg="#c8c8d0",
            selectcolor="#2b3a55", activebackground="#2b3a55", activeforeground="#ffffff",
            relief="flat", bd=0, padx=12, pady=5, cursor="hand2")
        self.btn_vid.pack(side="left", padx=6)
        self.btn_img.configure(command=self.switch_kind)
        self.btn_vid.configure(command=self.switch_kind)

        self.btn_theme = tk.Button(
            top, text="外观…", command=self.open_theme_dialog, bg="#22232b",
            fg="#c8c8d0", activebackground="#2b3a55", activeforeground="#ffffff",
            relief="flat", bd=0, padx=12, pady=5, cursor="hand2")
        self.btn_theme.pack(side="right")

        self.body = tk.Frame(self, bg="#15161a")
        self.body.pack(fill="both", expand=True)

        self.img_frame = tk.Frame(self.body, bg="#15161a")
        self.img_frame.pack(fill="both", expand=True)
        self.vid_frame = None

        nb = ttk.Notebook(self.img_frame)
        nb.pack(fill="both", expand=True, padx=10, pady=10)
        self.seal_tab = tk.Frame(nb, bg="#15161a")
        self.open_tab = tk.Frame(nb, bg="#15161a")
        nb.add(self.seal_tab, text="  封存  ")
        nb.add(self.open_tab, text="  解锁  ")
        self._build_seal(self.seal_tab)
        self._build_open(self.open_tab)

    def switch_kind(self):
        if self.var_kind.get() == "image":
            if self.vid_frame is not None:
                self.vid_frame.pack_forget()
            self.img_frame.pack(fill="both", expand=True)
        else:
            self.img_frame.pack_forget()
            if self.vid_frame is None:
                self.vid_frame = VideoPanel(self.body, self)
            self.vid_frame.pack(fill="both", expand=True)
            self.refresh_pw_sels()

    # ── 主题 / 外观 ──
    def _on_resize_bg(self, e=None):
        if e is not None and e.widget is not self:
            return
        if self._bg_timer:
            try:
                self.after_cancel(self._bg_timer)
            except Exception:
                pass
        self._bg_timer = self.after(160, self._paint_bg)

    def _paint_bg(self):
        self._bg_timer = None
        w, h = self.winfo_width(), self.winfo_height()
        if w < 50 or h < 50:
            return
        if abs(w - self._bw) < 6 and abs(h - self._bh) < 6:
            return
        self._bw, self._bh = w, h
        try:
            im = th.render_background(w, h, self.theme)
        except Exception:
            return
        self._bgph = ImageTk.PhotoImage(im)
        self.bg_label.configure(image=self._bgph)
        self.bg_label.lower()

    def apply_theme(self):
        t, d = self.theme, th.derive(self.theme)
        MAP = {
            "#15161a": d["panel"], "#0e0f12": th.mix(d["bg"], "#000000", 0.35),
            "#22232b": d["field"], "#2a2b31": d["panel2"],
            "#2b3a55": d["accent"], "#1d1d25": d["panel"], "#1e1e26": d["panel"],
            "#141418": t["bg_colors"][0], "#24242e": d["field"], "#30303c": d["panel2"],
            "#e8e8ee": d["text"], "#e9e9ef": d["text"], "#c8c8d0": d["text"],
            "#9a9aa8": d["muted"], "#8fb3e8": d["muted"], "#85859a": d["muted"],
        }

        def rec(w):
            for o in list(w.winfo_children()):
                for opt in ("bg", "fg", "activebackground", "activeforeground",
                            "selectcolor", "troughcolor", "highlightbackground"):
                    try:
                        v = o.cget(opt)
                    except Exception:
                        continue
                    if isinstance(v, str) and v.lower() in MAP:
                        try:
                            o.configure(**{opt: MAP[v.lower()]})
                        except Exception:
                            pass
                rec(o)

        rec(self)
        try:
            self.btn_img.configure(bg=d["accent"], fg=d["on_accent"],
                                   selectcolor=d["accent"],
                                   activebackground=d["accent"])
        except Exception:
            pass
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("TNotebook", background=d["panel"], borderwidth=0)
        st.configure("TNotebook.Tab", background=d["field"], foreground=t["text"],
                     padding=(18, 6), borderwidth=0)
        st.map("TNotebook.Tab",
               background=[("selected", d["panel2"])],
               foreground=[("selected", t["text"])])
        st.configure("TCombobox", fieldbackground=d["field"], background=d["field"],
                     foreground=t["text"], arrowcolor=t["muted"])

    def open_theme_dialog(self):
        t = th.load()
        t["bg_colors"] = list(t.get("bg_colors") or ["#060a13", "#0b1322", "#16233a"])
        win = tk.Toplevel(self)
        win.title("外观设置 · 玻璃拟态")
        win.configure(bg=t["bg_colors"][1])
        win.transient(self)
        win.grab_set()
        w, h = 470, 640
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x, y = max(0, (sw - w) // 2), max(0, (sh - h) // 2 - 30)
        win.geometry("%dx%d+%d+%d" % (w, h, x, y))
        BG, FG, MUT = t["bg_colors"][1], t["text"], t["muted"]

        def head(y, txt):
            tk.Label(win, text=txt, bg=BG, fg=MUT,
                     font=("Microsoft YaHei UI", 9)).place(x=18, y=y)

        def cb_color(x, y, get, set_, w=46, h=26):
            b = tk.Button(win, bg=get(), relief="flat", bd=0,
                          highlightthickness=1, highlightbackground="#33517a",
                          width=4, command=lambda: choose(x, y))
            b.place(x=x, y=y, width=w, height=h)
            return b

        def choose(x, y):
            pass

        # 背景模式
        head(16, "背景")
        mode_lb = {"渐变": "gradient", "纯色": "solid", "图片": "image"}
        rev = {v: k for k, v in mode_lb.items()}
        var_mode = tk.StringVar(value=rev.get(t.get("bg_mode", "gradient"), "渐变"))
        om = tk.OptionMenu(win, var_mode, *mode_lb.keys())
        om.configure(bg="#22232b", fg=FG, activebackground="#2b3a55",
                     activeforeground="#ffffff", relief="flat", bd=0,
                     highlightthickness=0, width=8, anchor="w",
                     font=("Microsoft YaHei UI", 9))
        om["menu"].configure(bg="#16233a", fg=FG, activebackground="#2b3a55",
                             activeforeground="#ffffff", relief="flat", bd=0)
        om.place(x=90, y=10)

        # 三个背景色 + 主色 + 文字 + 次要
        sw = []
        def make_swatch(key, idx, x, y, label):
            def on_click():
                cur = t["bg_colors"][idx] if idx is not None else t.get(key, "#ffffff")
                c = colorchooser.askcolor(initialcolor=cur, parent=win)[1]
                if not c:
                    return
                if idx is not None:
                    t["bg_colors"][idx] = c
                else:
                    t[key] = c
                b.configure(bg=c)
                if key == "accent" or idx is not None:
                    win.configure(bg=t["bg_colors"][1])
            b = tk.Button(win, bg=(t["bg_colors"][idx] if idx is not None else t.get(key)),
                          relief="flat", bd=0, highlightthickness=1,
                          highlightbackground="#33517a", command=on_click)
            b.place(x=x, y=y, width=52, height=26)
            tk.Label(win, text=label, bg=BG, fg=MUT,
                     font=("Microsoft YaHei UI", 8)).place(x=x, y=y + 28)
            sw.append(b)

        head(48, "配色")
        make_swatch("bg_colors", 0, 18, 70, "深底")
        make_swatch("bg_colors", 1, 78, 70, "夜")
        make_swatch("bg_colors", 2, 138, 70, "钢")
        make_swatch("accent", None, 198, 70, "强调")
        make_swatch("text", None, 258, 70, "文字")
        make_swatch("muted", None, 318, 70, "次要")

        # 背景图
        head(118, "背景图")
        img_lb = tk.Label(win, text=(t.get("bg_image") or "（未选择）"), bg=BG,
                          fg=MUT, anchor="w", font=("Microsoft YaHei UI", 8))
        img_lb.place(x=90, y=118, width=250)

        def pick_img():
            p = filedialog.askopenfilename(
                parent=win, title="选背景图",
                filetypes=[("图片", "*.jpg *.jpeg *.png *.webp *.bmp"), ("全部", "*.*")])
            if p:
                t["bg_image"] = p
                t["bg_mode"] = "image"
                var_mode.set("图片")
                img_lb.configure(text=p)

        tk.Button(win, text="选择…", command=pick_img, bg="#22232b", fg=FG,
                  relief="flat", padx=8, pady=2).place(x=350, y=114)

        # 滑块
        def slider(y, label, key, lo, hi, res, fmt):
            head(y, label)
            v = tk.DoubleVar(value=float(t.get(key, lo)))
            sc = tk.Scale(win, from_=lo, to=hi, resolution=res, orient="horizontal",
                          variable=v, bg=BG, fg=MUT, troughcolor="#16233a",
                          highlightthickness=0, bd=0, showvalue=True,
                          length=270, sliderrelief="flat")
            sc.place(x=100, y=y + 10)
            v.trace_add("write", lambda *a: t.__setitem__(key, round(float(v.get()), 3)))
            return v

        slider(150, "玻璃透明", "glass_alpha", 0.02, 0.16, 0.01, "")
        slider(212, "模糊半径", "blur", 0, 80, 1, "")
        slider(274, "颗粒", "grain", 0.0, 0.08, 0.005, "")

        # 预览
        head(330, "预览")
        prev = tk.Label(win, bg="#060a13", bd=0)
        prev.place(x=18, y=352, width=434, height=170)

        def refresh_prev():
            try:
                im = th.render_background(434, 170, t)
                ph = ImageTk.PhotoImage(im)
                prev.configure(image=ph)
                prev.image = ph
            except Exception:
                pass

        refresh_prev()
        win.after(200, refresh_prev)

        def apply_all():
            t["bg_mode"] = mode_lb.get(var_mode.get(), "gradient")
            try:
                th.save(t)
            except Exception as e:
                messagebox.showerror("保存失败", str(e), parent=win)
                return
            self.theme = t
            self.configure(bg=t["bg_colors"][0])
            self._bw = self._bh = 0
            self._paint_bg()
            self.apply_theme()
            win.destroy()

        tk.Button(win, text="保存并应用", command=apply_all, bg=t["accent"],
                  fg="#0b1322", relief="flat", padx=18, pady=8).place(x=18, y=545)
        tk.Button(win, text="取消", command=win.destroy, bg="#22232b", fg=FG,
                  relief="flat", padx=18, pady=8).place(x=160, y=545)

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

        tk.Label(foot, text="已存", bg="#15161a",
                 fg="#9a9aa8").pack(side="left")
        self.pw_sel = ttk.Combobox(foot, width=10, state="readonly", values=[])
        self.pw_sel.pack(side="left", padx=(4, 4), ipady=1)
        self.pw_sel.bind("<<ComboboxSelected>>", self.on_pw_pick)
        tk.Button(foot, text="存", command=self.on_pw_store,
                  bg="#2a2b31", fg="#c8c8d0", relief="flat",
                  padx=7, pady=2).pack(side="left")
        tk.Button(foot, text="删", command=self.on_pw_delete,
                  bg="#2a2b31", fg="#c8c8d0", relief="flat",
                  padx=7, pady=2).pack(side="left", padx=(2, 12))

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
        tk.Label(foot, text="已存", bg="#15161a", fg="#9a9aa8").pack(side="left")
        self.open_pw_sel = ttk.Combobox(foot, width=12, state="readonly",
                                        values=[])
        self.open_pw_sel.pack(side="left", padx=(4, 10), ipady=1)
        self.open_pw_sel.bind("<<ComboboxSelected>>", self.on_open_pw_pick)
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
    # ── 密码库（下拉选择 / 保存 / 删除）──
    def _pw_sels(self):
        out = []
        for attr in ("pw_sel", "open_pw_sel"):
            w = getattr(self, attr, None)
            if w is not None:
                out.append(w)
        vf = getattr(self, "vid_frame", None)
        if vf is not None:
            out.append(vf.pw_sel)
        return out

    # 视频页借用同一套密码库
    def pwdb_load(self):
        return pwdb_load()

    def pwdb_save(self, name, pw):
        return pwdb_save(name, pw)

    def pwdb_delete(self, name):
        return pwdb_delete(name)

    def refresh_pw_sels(self):
        try:
            names = [it["name"] for it in pwdb_load()]
        except Exception:
            names = []
        for sel in self._pw_sels():
            cur = sel.get()
            sel["values"] = names
            if cur not in names:
                sel.set("")

    def _pw_lookup(self, name):
        if not name:
            return None
        try:
            for it in pwdb_load():
                if it["name"] == name:
                    return it["password"]
        except Exception:
            pass
        return None

    def on_pw_pick(self, event=None):
        sel = event.widget if event is not None else getattr(self, "pw_sel", None)
        pw = self._pw_lookup(sel.get() if sel is not None else "")
        if pw is None:
            return
        self.pw1.delete(0, "end")
        self.pw1.insert(0, pw)
        self.pw2.delete(0, "end")
        self.pw2.insert(0, pw)

    def on_open_pw_pick(self, event=None):
        sel = getattr(self, "open_pw_sel", None)
        pw = self._pw_lookup(sel.get() if sel is not None else "")
        if pw is None:
            return
        self.pw_open.delete(0, "end")
        self.pw_open.insert(0, pw)

    def on_pw_store(self):
        pw = self.pw1.get()
        if len(pw) < 6:
            messagebox.showwarning(
                APP_TITLE, "先在「密码」框里输好一个至少 6 位的密码，再点保存")
            return
        if self.pw2.get() and self.pw2.get() != pw:
            messagebox.showwarning(APP_TITLE, "两次输入不一致，先改成一致再存")
            return
        name = simpledialog.askstring(
            "保存密码", "给这个密码起个名字（比如「日常」「发布用」）：",
            parent=self)
        if not name:
            return
        name = name.strip()[:24]
        if not name:
            return
        try:
            pwdb_save(name, pw)
        except Exception as ex:
            messagebox.showerror(
                APP_TITLE,
                "保存失败：\n%s\n\n尝试的位置：\n%s\n\n"
                "如果装了 360 / 火绒这类安全软件，把 ImgSeal.exe 加进信任区后重试。"
                % (ex, pwdb_path()))
            return
        self.refresh_pw_sels()
        sel = getattr(self, "pw_sel", None)
        if sel is not None:
            sel.set(name)
        messagebox.showinfo(
            APP_TITLE,
            "已保存「%s」。\n\n下次直接从「已存」下拉里选，不用再输。" % name)

    def on_pw_delete(self):
        sel = getattr(self, "pw_sel", None)
        name = sel.get() if sel is not None else ""
        if not name:
            messagebox.showinfo(APP_TITLE, "先在「已存」下拉里选中要删的那条")
            return
        if not messagebox.askyesno(APP_TITLE, "删除已保存的「%s」？" % name):
            return
        try:
            pwdb_delete(name)
        except Exception as ex:
            messagebox.showerror(APP_TITLE, "删除失败：\n%s" % ex)
            return
        self.refresh_pw_sels()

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
        """批量封存：多选图片 → 逐张各画各的框 → 统一密码一次性处理。"""
        p1, p2 = self.pw1.get(), self.pw2.get()
        if len(p1) < 6:
            messagebox.showwarning(APP_TITLE, "先在下面设好密码（至少 6 位）")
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

        drawer = BatchDrawer(self, paths)
        self.wait_window(drawer)
        picked = drawer.result or []
        if not picked:
            return

        target = self.out_dir or os.path.dirname(picked[0][0])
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

        state = {"i": 0, "n": len(picked), "name": ""}
        box = {}
        pg = _Progress(self, "准备中…", len(picked))

        def work():
            box["r"] = seal_images_batch(
                picked, p1, target, mk_sub=mk_sub,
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

    def _on_close():
        vf = getattr(app, "vid_frame", None)
        if vf is not None:
            try:
                vf.cleanup()
            except Exception:
                pass
        app.destroy()

    app.protocol("WM_DELETE_WINDOW", _on_close)
    app.mainloop()


if __name__ == "__main__":
    main()
