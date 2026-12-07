# -*- coding: utf-8 -*-
# VidSeal 核心：整段视频 AES-256-GCM 加密 + 打码封面
# 容器: MAGIC(8) + header_len(4) + header(json) + salt(16) + nonce(12) + ct + tag(16)
# 封面 PNG（已局部打码）放在 header 里，明文可读；视频正文全在密文里。

import base64
import hashlib
import io
import json
import os
import struct
import subprocess
import tempfile

from PIL import Image, ImageFilter
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401  保留给兼容调试

MAGIC = b"VIDSEAL1"
PBKDF2_ROUNDS = 200_000
CHUNK = 4 * 1024 * 1024
TAG_LEN = 16

MODE_MOSAIC = "mosaic"
MODE_BLUR = "blur"
MODE_SOLID = "solid"


# ───────────────────────── ffmpeg ─────────────────────────

def find_ffmpeg():
    # 优先剪映自带（本机唯一稳定存在的一份），版本目录会随升级变化
    for root in (r"D:\JianyingPro", r"C:\JianyingPro", r"E:\JianyingPro"):
        if os.path.isdir(root):
            hits = []
            for name in os.listdir(root):
                p = os.path.join(root, name, "ffmpeg.exe")
                if os.path.isfile(p):
                    hits.append((os.path.getmtime(p), p))
            if hits:
                hits.sort()
                return hits[-1][1]
    # PATH
    for p in os.environ.get("PATH", "").split(os.pathsep):
        c = os.path.join(p, "ffmpeg.exe")
        if os.path.isfile(c):
            return c
    for p in (r"C:\ffmpeg\bin\ffmpeg.exe", r"D:\ffmpeg\bin\ffmpeg.exe"):
        if os.path.isfile(p):
            return p
    raise RuntimeError("找不到 ffmpeg（剪映目录和 PATH 都没有）")


def probe(video):
    # 返回 dict(duration, width, height, fps)
    ff = find_ffmpeg()
    r = subprocess.run([ff, "-hide_banner", "-i", video],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    txt = (r.stderr or "") + (r.stdout or "")
    info = {"duration": 0.0, "width": 0, "height": 0, "fps": 0.0}
    for line in txt.splitlines():
        line = line.strip()
        if line.startswith("Duration:"):
            try:
                hms = line.split("Duration:")[1].split(",")[0].strip()
                h, m, s = hms.split(":")
                info["duration"] = int(h) * 3600 + int(m) * 60 + float(s)
            except Exception:
                pass
        if "Video:" in line and "x" in line:
            try:
                part = line.split("Video:")[1]
                for tok in part.replace(",", " ").split():
                    if tok.count("x") == 1 and tok.split("x")[0].isdigit():
                        w, h = tok.split("x")
                        if w.isdigit() and h.isdigit() and int(w) > 0:
                            info["width"], info["height"] = int(w), int(h)
                            break
                for tok in part.replace(",", " ").split():
                    if tok.endswith("fps"):
                        info["fps"] = float(tok[:-3])
                        break
            except Exception:
                pass
    return info


def grab_frame(video, seconds):
    # 抽一帧，返回 PIL RGB 图
    ff = find_ffmpeg()
    r = subprocess.run(
        [ff, "-hide_banner", "-loglevel", "error", "-ss", ("%.3f" % max(0.0, seconds)),
         "-i", video, "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
        capture_output=True)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("抽帧失败: " + (r.stderr or b"").decode("utf-8", "replace")[:200])
    return Image.open(io.BytesIO(r.stdout)).convert("RGB")


# ───────────────────────── 打码 ─────────────────────────

def rects_from_boxes(boxes, W, H):
    out = []
    for (ax, ay, bx, by) in boxes:
        x1, x2 = sorted((int(ax), int(bx)))
        y1, y2 = sorted((int(ay), int(by)))
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(W, x2), min(H, y2)
        if x2 - x1 >= 2 and y2 - y1 >= 2:
            out.append((x1, y1, x2, y2))
    return out


def mask_region(region, mode, strength):
    w, h = region.size
    if mode == MODE_SOLID:
        return Image.new("RGB", region.size, (18, 18, 22))
    if mode == MODE_BLUR:
        return region.filter(ImageFilter.GaussianBlur(radius=max(2, int(strength))))
    block = max(2, int(strength))
    small = region.resize((max(1, w // block), max(1, h // block)), Image.BOX)
    return small.resize(region.size, Image.NEAREST)


def mask_image(im, rects, mode, strength):
    masked = im.copy()
    for rect in rects:
        region = im.crop(rect)
        masked.paste(mask_region(region, mode, strength), rect[:2])
    return masked


# ───────────────────────── 密钥 ─────────────────────────

def _derive(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt,
                               PBKDF2_ROUNDS, 32)


# ───────────────────────── 封存 ─────────────────────────

def seal_video(src_path, password, cover_image=None, cover_rects=None,
               cover_mode=MODE_MOSAIC, cover_strength=14, out_path=None,
               progress=None):
    # 封面：给哪一帧就锁哪一帧的打码版；不打码时原图直接放
    if cover_image is None:
        info = probe(src_path)
        cover_image = grab_frame(src_path, min(1.0, max(0.0, info["duration"] * 0.3)))
    W, H = cover_image.size
    rects = rects_from_boxes(cover_rects or [], W, H)
    masked = mask_image(cover_image, rects, cover_mode, cover_strength) if rects else cover_image

    buf = io.BytesIO()
    masked.save(buf, "PNG", optimize=True)
    cover_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    size = os.path.getsize(src_path)
    info = probe(src_path)
    header = {
        "v": 1,
        "name": os.path.basename(src_path),
        "size": size,
        "mime": "video/mp4",
        "dur": info["duration"],
        "w": info["width"],
        "h": info["height"],
        "cover": {"w": W, "h": H, "rects": [list(r) for r in rects],
                  "mode": cover_mode, "strength": int(cover_strength),
                  "png": cover_b64},
    }
    hb = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    aad = struct.pack(">I", len(hb)) + hb

    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = _derive(password, salt)
    enc = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    enc.authenticate_additional_data(aad)

    if out_path is None:
        base, _ = os.path.splitext(src_path)
        out_path = base + ".vseal"

    tmp_out = out_path + ".part"
    done = 0
    with open(src_path, "rb") as fi, open(tmp_out, "wb") as fo:
        fo.write(MAGIC)
        fo.write(struct.pack(">I", len(hb)))
        fo.write(hb)
        fo.write(salt)
        fo.write(nonce)
        while True:
            chunk = fi.read(CHUNK)
            if not chunk:
                break
            fo.write(enc.update(chunk))
            done += len(chunk)
            if progress:
                progress(done, size)
        fo.write(enc.finalize())
        fo.write(enc.tag)
    os.replace(tmp_out, out_path)
    return out_path, len(rects)


# ───────────────────────── 读取 / 解锁 ─────────────────────────

def read_header(path):
    # 不解密即可读的元数据（含打码封面）
    with open(path, "rb") as f:
        magic = f.read(8)
        if magic != MAGIC:
            raise ValueError("不是 VidSeal 文件")
        hlen = struct.unpack(">I", f.read(4))[0]
        hb = f.read(hlen)
    h = json.loads(hb.decode("utf-8"))
    cover = h.get("cover") or {}
    if cover.get("png"):
        cover["image"] = Image.open(io.BytesIO(base64.b64decode(cover["png"]))).convert("RGB")
    return h


def unseal_video(path, password, out_dir=None, progress=None, out_path=None):
    with open(path, "rb") as f:
        magic = f.read(8)
        if magic != MAGIC:
            raise ValueError("不是 VidSeal 文件")
        hlen = struct.unpack(">I", f.read(4))[0]
        hb = f.read(hlen)
        salt = f.read(16)
        nonce = f.read(12)
        data_start = f.tell()
        f.seek(-TAG_LEN, os.SEEK_END)
        tag = f.read(TAG_LEN)
        data_end = f.tell() - TAG_LEN
        f.seek(data_start)

        header = json.loads(hb.decode("utf-8"))
        key = _derive(password, salt)
        dec = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
        dec.authenticate_additional_data(struct.pack(">I", hlen) + hb)

        if out_path:
            os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        else:
            if out_dir is None:
                out_dir = tempfile.mkdtemp(prefix="vidseal_")
            os.makedirs(out_dir, exist_ok=True)
            out_path = os.path.join(out_dir, header.get("name") or "video.mp4")

        total = data_end - data_start
        done = 0
        with open(out_path, "wb") as fo:
            remaining = total
            while remaining > 0:
                chunk = f.read(min(CHUNK, remaining))
                if not chunk:
                    break
                fo.write(dec.update(chunk))
                remaining -= len(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
            fo.write(dec.finalize())
    return out_path, header
