# -*- coding: utf-8 -*-
# 玻璃拟态控件：圆角绘制、分段切换、按钮

import tkinter as tk

FONT = ("Microsoft YaHei UI", 10)
FONT_S = ("Microsoft YaHei UI", 9)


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
        self.bind("<Button-1>", self._click)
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
        accent_fill = c.get("accent_low", c["accent"])
        for i, (key, label) in enumerate(self.options):
            x = 4 + i * seg
            active = key == self.value
            if active:
                round_rect(self, x + 1, 5, x + seg - 1, h - 5, (h - 10) / 2,
                           fill=accent_fill, outline="")
            self.create_text(
                x + seg / 2, h / 2, text=label,
                fill=c["on_accent"] if active else c["muted"],
                font=("Microsoft YaHei UI", 10, "bold" if active else "normal"))

    def _click(self, e):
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
        self.bind("<Button-1>", self._click)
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
