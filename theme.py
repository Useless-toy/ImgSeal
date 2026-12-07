# -*- coding: utf-8 -*-
# 玻璃拟态主题：背景渲染、颜色推导、主题存取
# 设计 tokens 取自 StyleKit · Glassmorphism（Night / Moonlight / Champagne）

import json
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

APP_DIR_NAME = "ImgSeal"

DEFAULT = {
    "name": "Nocturne",
    "bg_mode": "gradient",          # gradient | solid | image
    "bg_colors": ["#060a13", "#0b1322", "#16233a"],
    "bg_image": "",
    "accent": "#e4b863",            # 香槟金
    "text": "#ffffff",
    "muted": "#7c9cc4",
    "glass_alpha": 0.08,            # 0.05 - 0.15
    "blur": 40,
    "grain": 0.025,
}


# ───────────── 存取 ─────────────

def config_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, APP_DIR_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def theme_path():
    return os.path.join(config_dir(), "theme.json")


def load():
    t = dict(DEFAULT)
    try:
        with open(theme_path(), "r", encoding="utf-8") as f:
            t.update(json.load(f))
    except Exception:
        pass
    return t


def save(t):
    try:
        with open(theme_path(), "w", encoding="utf-8") as f:
            json.dump(t, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


# ───────────── 颜色 ─────────────

def _rgb(s):
    s = s.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(v))) for v in rgb)


def mix(bottom, top, alpha):
    # 把 top 以 alpha 叠到 bottom 上
    b, t = _rgb(bottom), _rgb(top)
    return _hex([b[i] * (1 - alpha) + t[i] * alpha for i in range(3)])


def panel_color(theme, bg_sample=None):
    # 面板实色：默认以夜底为准，把白按 glass_alpha 叠上去
    base = bg_sample or theme["bg_colors"][-1]
    return mix(base, "#ffffff", float(theme.get("glass_alpha", 0.08)))


def derive(theme):
    # 供控件用的一组颜色
    p = panel_color(theme)
    p2 = mix(theme["bg_colors"][1], "#ffffff", float(theme.get("glass_alpha", 0.08)) * 1.8)
    return {
        "bg": theme["bg_colors"][1],
        "panel": p,
        "panel2": p2,
        "field": mix(theme["bg_colors"][0], "#ffffff", 0.06),
        "line": mix(theme["bg_colors"][1], "#ffffff", 0.15),
        "text": theme["text"],
        "muted": theme["muted"],
        "accent": theme["accent"],
        "on_accent": "#0b1322",
    }


# ───────────── 背景渲染 ─────────────

def _vertical_gradient(w, h, colors):
    stops = [_rgb(c) for c in colors]
    img = Image.new("RGB", (w, h))
    px = img.load()
    seg = max(1, len(stops) - 1)
    for y in range(h):
        t = y / max(1, h - 1) * seg
        i = min(seg - 1, int(t))
        f = t - i
        c = [stops[i][k] * (1 - f) + stops[i + 1][k] * f for k in range(3)]
        for x in range(w):
            px[x, y] = tuple(int(v) for v in c)
    return img


def _light_well(size, color, alpha, diameter):
    # 生成一个大半径柔光斑（中心亮、边缘透明）
    d = max(8, int(diameter))
    grad = Image.radial_gradient("L").resize((d, d), Image.BILINEAR)
    mask = Image.eval(grad, lambda v: 255 - v)          # 中心白
    mask = mask.point(lambda v: int(v * alpha))
    layer = Image.new("RGBA", (d, d), _rgb(color) + (0,))
    layer.putalpha(mask)
    return layer


def render_background(w, h, theme):
    w, h = max(320, int(w)), max(240, int(h))
    mode = theme.get("bg_mode", "gradient")
    img_path = theme.get("bg_image") or ""

    if mode == "image" and img_path and os.path.isfile(img_path):
        src = Image.open(img_path).convert("RGB")
        s = max(w / src.width, h / src.height)
        src = src.resize((int(src.width * s + 0.5), int(src.height * s + 0.5)), Image.LANCZOS)
        left = (src.width - w) // 2
        top = (src.height - h) // 2
        base = src.crop((left, top, left + w, top + h)).convert("RGBA")
        base = base.filter(ImageFilter.GaussianBlur(max(0, int(theme.get("blur", 40)) / 3)))
        veil = Image.new("RGBA", (w, h), (6, 10, 19, 96))
        base = Image.alpha_composite(base, veil)
    elif mode == "solid":
        base = Image.new("RGBA", (w, h), _rgb(theme["bg_colors"][0]) + (255,))
    else:
        base = _vertical_gradient(w, h, theme["bg_colors"]).convert("RGBA")

    # 光斑：#moonlight 右上、#moon-steel 左下、#champagne 中部微光
    if mode != "image":
        wells = [
            (theme.get("muted", "#7c9cc4"), 0.22, int(min(w, h) * 0.95), 0.85, 0.12),
            ("#33517a", 0.35, int(min(w, h) * 0.85), 0.06, 0.86),
            (theme.get("accent", "#e4b863"), 0.10, int(min(w, h) * 0.60), 0.30, 0.40),
        ]
        for color, a, d, rx, ry in wells:
            well = _light_well((w, h), color, a, d)
            base.alpha_composite(well, (int(rx * w) - d // 2, int(ry * h) - d // 2))
        base = base.filter(ImageFilter.GaussianBlur(max(4, int(theme.get("blur", 40)) / 4)))

    # 颗粒
    grain = float(theme.get("grain", 0.025))
    if grain > 0:
        noise = np.random.normal(128, 40, (h, w)).clip(0, 255).astype(np.uint8)
        n_img = Image.fromarray(noise, "L").convert("RGB")
        base = Image.blend(base.convert("RGB"), n_img, grain).convert("RGBA")

    return base


def save_background_preview(path, w, h, theme):
    img = render_background(w, h, theme)
    img.convert("RGB").save(path, "PNG")
    return path
