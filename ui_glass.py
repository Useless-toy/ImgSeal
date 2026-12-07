# -*- coding: utf-8 -*-
# 玻璃拟态控件：圆角绘制、分段切换、按钮

import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw, ImageFilter, ImageTk

import theme as th

FONT = ("Microsoft YaHei UI", 10)
FONT_S = ("Microsoft YaHei UI", 9)


def paint_surface(canvas, app):
    """Sample the actual window wallpaper to render this frosted surface."""
    w, h = canvas.winfo_width(), canvas.winfo_height()
    if w < 3 or h < 3:
        return
    t = app.theme
    colors = th.derive(t)
    backdrop = getattr(app, "_background", None)
    window = canvas.winfo_toplevel()
    x = canvas.winfo_rootx() - window.winfo_rootx()
    y = canvas.winfo_rooty() - window.winfo_rooty()
    key = (w, h, x, y, window.winfo_width(), window.winfo_height(), id(backdrop), repr(t))
    if getattr(canvas, "_surface_key", None) != key:
        if window is not app:
            backdrop = th.render_background(window.winfo_width(), window.winfo_height(), t)
        if backdrop is None:
            base = Image.new("RGBA", (w, h), colors["bg"])
        else:
            base = backdrop.crop((x, y, x + w, y + h)).convert("RGBA")
        glass = base.filter(ImageFilter.GaussianBlur(float(t.get("blur", 24))))
        tint = Image.new("RGBA", (w, h), t.get("glass_tint", "#ffffff"))
        tint.putalpha(int(255 * float(t.get("glass_alpha", .10))))
        glass = Image.alpha_composite(glass, tint)
        mask = Image.new("L", (w, h))
        ImageDraw.Draw(mask).rounded_rectangle((1, 1, w - 2, h - 2),
                                               radius=t.get("radius", 18), fill=255)
        base.paste(glass, (0, 0), mask)
        draw = ImageDraw.Draw(base)
        draw.rounded_rectangle((1, 1, w - 2, h - 2), radius=t.get("radius", 18),
                               outline=colors["line"], width=1)
        canvas._surface_photo = ImageTk.PhotoImage(base)
        canvas._surface_key = key
    canvas.create_image(0, 0, anchor="nw", image=canvas._surface_photo, tags="glass_surface")
    canvas.tag_lower("glass_surface")


def empty_preview(canvas, app, title, detail):
    c = th.derive(app.theme)
    scale = float(app.theme.get("font_scale", 1))
    x, y = canvas.winfo_width() / 2, canvas.winfo_height() / 2
    round_rect(canvas, x - 24, y - 68, x + 24, y - 20, 14,
               outline=c["line_hi"], fill=c["panel2"], width=1)
    canvas.create_line(x - 12, y - 35, x - 4, y - 44, x + 3, y - 37,
                       x + 11, y - 48, fill=c["accent"], width=2)
    canvas.create_text(x, y + 2, text=title, fill=c["text"],
                       font=("Microsoft YaHei UI", round(16 * scale), "bold"))
    canvas.create_text(x, y + 38, text=detail, fill=c["muted"],
                       font=("Microsoft YaHei UI", round(10 * scale)), justify="center",
                       width=max(100, canvas.winfo_width() - 48))


class ScrollPanel(tk.Frame):
    """Keep settings reachable at small window heights and larger text sizes."""
    def __init__(self, master, app, colors):
        super().__init__(master, bg=colors["panel"])
        self.canvas = tk.Canvas(self, height=100, bg=colors["panel"], highlightthickness=0)
        self.canvas._theme_role = "card_scroll"
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.content = tk.Frame(self.canvas, bg=colors["panel"], padx=16, pady=16)
        self.window = self.canvas.create_window(0, 0, anchor="nw", window=self.content)
        self.content.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.window, width=e.width))
        app.bind("<MouseWheel>", self._wheel, add="+")

    def _wheel(self, event):
        widget = event.widget
        while widget is not None:
            if widget is self:
                self.canvas.yview_scroll(-int(event.delta / 120), "units")
                return "break"
            widget = getattr(widget, "master", None)


def round_rect(canvas, x1, y1, x2, y2, r, **kw):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, **kw)


class Segmented(tk.Canvas):
    # 胶囊式二段/多段切换
    def __init__(self, master, options, command, colors, height=40, bg=None):
        super().__init__(master, height=height, highlightthickness=0, bd=0,
                         bg=bg or colors["bg"])
        self.options = list(options)          # [(key, label)]
        self.command = command
        self.colors = colors
        self.value = self.options[0][0]
        self.configure(takefocus=1)
        self.bind("<Button-1>", self._click)
        self.bind("<Left>", lambda e: self._step(-1))
        self.bind("<Right>", lambda e: self._step(1))
        self.bind("<FocusIn>", lambda e: self.draw())
        self.bind("<FocusOut>", lambda e: self.draw())
        self.bind("<Configure>", lambda e: self.draw())

    def set_value(self, v):
        self.value = v
        self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 40:
            return
        c = self.colors
        round_rect(self, 1, 1, w - 2, h - 2, (h - 2) / 2,
                   fill=c["panel"], outline=c["line"], width=1)
        n = len(self.options)
        seg = (w - 8) / n
        accent_fill = c["accent"]
        for i, (key, label) in enumerate(self.options):
            x = 4 + i * seg
            active = key == self.value
            if active:
                round_rect(self, x + 1, 5, x + seg - 1, h - 5, (h - 10) / 2,
                           fill=accent_fill, outline="")
            self.create_text(
                x + seg / 2, h / 2, text=label,
                fill=c["on_accent"] if active else c["muted"],
                font=("Microsoft YaHei UI", round(10 * getattr(self, "font_scale", 1)),
                      "bold" if active else "normal"))

    def _click(self, e):
        self.focus_set()
        w = self.winfo_width()
        n = len(self.options)
        seg = (w - 8) / n
        i = int((e.x - 4) // seg) if seg > 0 else 0
        i = max(0, min(n - 1, i))
        key = self.options[i][0]
        if key != self.value:
            self.value = key
            self.draw()
            self.command(key)

    def _step(self, offset):
        keys = [key for key, _ in self.options]
        self.value = keys[(keys.index(self.value) + offset) % len(keys)]
        self.draw()
        self.command(self.value)
        return "break"


class GlassButton(tk.Canvas):
    # 圆角按钮，三态：normal / primary / ghost
    def __init__(self, master, text, command, colors, width=110, height=36,
                 kind="normal", bg=None, font=None):
        super().__init__(master, width=width, height=height, highlightthickness=0,
                         bd=0, bg=bg or colors["panel"], cursor="hand2")
        self.text = text
        self.command = command
        self.colors = colors
        self.kind = kind
        self.font = font or ("Microsoft YaHei UI", 10)
        self.enabled = True
        self.hover = False
        self.configure(takefocus=1)
        self.bind("<Button-1>", self._click)
        self.bind("<Return>", self._click)
        self.bind("<space>", self._click)
        self.bind("<FocusIn>", lambda e: self.draw())
        self.bind("<FocusOut>", lambda e: self.draw())
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<Configure>", lambda e: self.draw())

    def set_enabled(self, on):
        self.enabled = bool(on)
        self.configure(cursor="hand2" if on else "arrow")
        self.draw()

    def set_text(self, t):
        self.text = t
        self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 10:
            return
        c = self.colors
        if self.kind == "primary":
            fill = c["accent"] if self.enabled else c["panel2"]
            fg = c["on_accent"] if self.enabled else c["muted"]
            outline = ""
        else:
            fill = c["panel2"] if self.enabled else c["panel"]
            fg = c["text"] if self.enabled else c["muted"]
            outline = c["line"]
        if self.enabled and self.hover:
            fill = c["accent"] if self.kind == "primary" else c["panel_hi"]
            if self.kind != "primary":
                outline = c.get("line_hi", c["line"])
        round_rect(self, 1, 1, w - 2, h - 2, (h - 2) / 2,
                   fill=fill, outline=outline, width=1)
        self.create_text(w / 2, h / 2, text=self.text, fill=fg, font=self.font)
        if self.focus_get() is self:
            round_rect(self, 4, 4, w - 5, h - 5, (h - 10) / 2,
                       outline=c["text"], width=1)

    def _click(self, e):
        if self.enabled and self.command:
            self.command()

    def _enter(self, e):
        self.hover = True
        if self.enabled:
            self.draw()

    def _leave(self, e):
        self.hover = False
        if self.enabled:
            self.draw()
