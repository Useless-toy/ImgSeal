# -*- coding: utf-8 -*-
# ImgSeal 的视频页：整段视频加密 + 打码封面（内嵌在 ImgSeal 主窗口里）
import os
import shutil
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
import ui_dialogs as filedialog
import ui_dialogs as messagebox

from PIL import Image, ImageTk

import vseal_core as vs
import theme as th
from ui_glass import paint_surface, empty_preview, ScrollPanel

BG = "#15161a"
CARD = "#1b1c22"
CARD2 = "#22232b"
FG = "#e8e8ee"
MUT = "#9a9aa8"
ACC = "#2b3a55"
WARN = "#e8b04b"

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv", ".flv", ".ts"}


class VideoPanel(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        self.video_path = None
        self.seal_path = None
        self.header = None
        self.cover = None
        self.cover_tk = None
        self.boxes = []
        self.scale = 1.0
        self.ox = self.oy = 0
        self._drag = None
        self._frame_job = None
        self.temp_dirs = []
        self.busy = False
        self._build()

    # ── 布局 ──
    def _build(self):
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", pady=(8, 4))
        self.bt_pick = tk.Button(bar, text="选视频", command=self.pick_video,
                                 bg=ACC, fg=FG, relief="flat", padx=14, pady=6)
        self.bt_pick.pack(side="left")
        self.bt_open = tk.Button(bar, text="打开 .vseal", command=self.pick_seal,
                                 bg="#2a2b31", fg="#c8c8d0", relief="flat",
                                 padx=12, pady=6)
        self.bt_open.pack(side="left", padx=8)
        self.lb_hint = tk.Label(bar, text="拖视频或 .vseal 进左侧画面", bg=BG, fg=MUT)
        self.lb_hint.pack(side="left", padx=12)

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True)

        left = tk.Frame(body, bg=CARD)
        left.pack(side="left", fill="both", expand=True)
        self.canvas = tk.Canvas(left, bg="#0e0f12", highlightthickness=0,
                                cursor="crosshair")
        self.canvas.pack(fill="both", expand=True, padx=2, pady=2)
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag_motion)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Button-3>", lambda e: self.undo_box())
        self.canvas.bind("<Configure>", lambda e: self.redraw())

        shell = tk.Frame(body, bg=BG, width=320)
        shell._theme_role = "card"
        shell.pack(side="right", fill="y", padx=(18, 0))
        shell.pack_propagate(False)
        settings = ScrollPanel(shell, self.app, th.derive(self.app.theme))
        settings.pack(fill="both", expand=True)
        right = settings.content
        pad = {"padx": 10, "pady": 4}

        tk.Label(right, text="封面帧", bg=BG, fg=FG, font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w", **pad)
        row = tk.Frame(right, bg=BG)
        row.pack(fill="x", padx=10)
        self.lb_time = tk.Label(row, text="0.0 s", bg=BG, fg=MUT, width=7)
        self.lb_time.pack(side="right")
        self.scale_t = tk.Scale(right, from_=0, to=100, orient="horizontal",
                                resolution=0.1, bg=BG, fg=FG, troughcolor="#2a2b31",
                                highlightthickness=0, bd=0, showvalue=False,
                                activebackground=ACC)
        self.scale_t.pack(fill="x", padx=10)
        self.scale_t.bind("<ButtonRelease-1>", lambda e: self.request_frame())
        self.scale_t.bind("<B1-Motion>", lambda e: self.request_frame(delay=260))

        tk.Label(right, text="打码样式", bg=BG, fg=FG).pack(anchor="w", **pad)
        row2 = tk.Frame(right, bg=BG)
        row2.pack(fill="x", padx=10)
        self.var_mode = tk.StringVar(value=vs.MODE_MOSAIC)
        for text, val in (("马赛克", vs.MODE_MOSAIC), ("模糊", vs.MODE_BLUR),
                          ("纯色", vs.MODE_SOLID)):
            tk.Radiobutton(row2, text=text, value=val, variable=self.var_mode,
                           bg=BG, fg=FG, selectcolor=CARD2, activebackground=BG,
                           activeforeground=FG, highlightthickness=0,
                           command=self.redraw).pack(side="left", padx=(0, 8))

        row3 = tk.Frame(right, bg=BG)
        row3.pack(fill="x", padx=10, pady=(2, 0))
        tk.Label(row3, text="强度", bg=BG, fg=MUT).pack(side="left")
        self.var_strength = tk.IntVar(value=16)
        tk.Scale(row3, from_=2, to=60, orient="horizontal", variable=self.var_strength,
                 bg=BG, fg=FG, troughcolor="#2a2b31", highlightthickness=0, bd=0,
                 showvalue=True, activebackground=ACC,
                 command=lambda v: self.redraw()).pack(fill="x", side="left", expand=True)

        tk.Button(right, text="清空框", command=self.clear_boxes, bg="#2a2b31",
                  fg="#c8c8d0", relief="flat", padx=10, pady=3).pack(anchor="w", padx=10)

        tk.Label(right, text="已存密码", bg=BG, fg=FG).pack(anchor="w", **pad)

        prow = tk.Frame(right, bg=BG)
        prow.pack(fill="x", padx=10)
        self.pw_sel = ttk.Combobox(prow, width=7, state="readonly", values=[])
        self.pw_sel.pack(side="left", padx=(4, 4), ipady=1, fill="x", expand=True)
        self.pw_sel.bind("<<ComboboxSelected>>", self.on_pw_pick)
        tk.Button(prow, text="保存", command=self.on_pw_store, bg="#2a2b31", fg="#c8c8d0",
                  relief="flat", padx=7, pady=2).pack(side="left")
        tk.Button(prow, text="删除", command=self.on_pw_delete, bg="#2a2b31", fg="#c8c8d0",
                  relief="flat", padx=7, pady=2).pack(side="left", padx=(2, 0))

        tk.Label(right, text="密码", bg=BG, fg=MUT).pack(anchor="w", padx=10, pady=(7, 0))
        self.pw1 = tk.Entry(right, show="•", bg=CARD2, fg=FG, insertbackground=FG,
                            relief="flat", font=("Consolas", 11))
        self.pw1.pack(fill="x", padx=10, pady=(4, 0), ipady=4)
        tk.Label(right, text="确认密码（封存时填写）", bg=BG, fg=MUT).pack(anchor="w", padx=10, pady=(7, 0))
        self.pw2 = tk.Entry(right, show="•", bg=CARD2, fg=FG, insertbackground=FG,
                            relief="flat", font=("Consolas", 11))
        self.pw2.pack(fill="x", padx=10, pady=(4, 0), ipady=4)

        tk.Button(right, text="封存视频", command=self.do_seal, bg=ACC, fg=FG,
                  relief="flat", padx=10, pady=7).pack(fill="x", padx=10, pady=(8, 4))
        self.bt_play = tk.Button(right, text="解锁并播放", command=self.do_unseal,
                                 bg=ACC, fg=FG, relief="flat", padx=10, pady=7,
                                 state="disabled")
        self.bt_play.pack(fill="x", padx=10)
        self.bt_save = tk.Button(right, text="解密后另存到…", command=self.do_unseal_save,
                                 bg=CARD2, fg=FG, relief="flat", padx=10, pady=6,
                                 state="disabled")
        self.bt_save.pack(fill="x", padx=10, pady=(4, 0))

        self.pb = ttk.Progressbar(right, mode="determinate")
        self.pb.pack(fill="x", padx=10, pady=(6, 2))
        self.lb_log = tk.Label(right, text="", bg=BG, fg=MUT, wraplength=300,
                               justify="left")
        self.lb_log.pack(anchor="w", padx=10, pady=(0, 8))
        self.lb_log.bind("<Configure>", lambda e: self.lb_log.configure(wraplength=max(80, e.width - 8)))

    # ── 文件 ──
    def pick_video(self):
        p = filedialog.askopenfilename(
            title="选视频",
            filetypes=[("视频", "*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.wmv *.flv *.ts"),
                       ("全部", "*.*")])
        if p:
            self.load_video(p)

    def pick_seal(self):
        p = filedialog.askopenfilename(title="打开 .vseal",
                                       filetypes=[("VidSeal", "*.vseal"), ("全部", "*.*")])
        if p:
            self.load_seal(p)

    def load_from_drop(self, path):
        ext = os.path.splitext(path)[1].lower()
        if ext == ".vseal":
            self.load_seal(path)
        elif ext in VIDEO_EXT:
            self.load_video(path)

    def load_video(self, path):
        if self.busy:
            return
        self.video_path = path
        self.seal_path = None
        self.header = None
        self.boxes = []
        self.lb_hint.configure(text=os.path.basename(path))
        self.log("正在读视频信息…")
        threading.Thread(target=self._probe_bg, args=(path,), daemon=True).start()

    def _probe_bg(self, path):
        try:
            info = vs.probe(path)
            self.after(0, lambda: self._after_probe(info))
        except Exception as e:
            self.after(0, lambda error=e: self.log("读信息失败: %s" % error))

    def _after_probe(self, info):
        dur = info.get("duration") or 0
        self.scale_t.configure(state="normal", from_=0, to=max(0.1, dur))
        self.scale_t.set(min(1.0, dur * 0.25))
        self.lb_time.configure(text="%.1f s" % self.scale_t.get())
        self.log("时长 %.2fs  %dx%d" % (dur, info.get("width", 0), info.get("height", 0)))
        self.request_frame(delay=0)

    def load_seal(self, path):
        if self.busy:
            return
        try:
            h = vs.read_header(path)
        except Exception as e:
            messagebox.showerror("打不开", str(e))
            return
        self.seal_path = path
        self.video_path = None
        self.header = h
        self.boxes = []
        self.cover = h["cover"].get("image")
        self.scale_t.configure(state="disabled")
        self.lb_hint.configure(text=os.path.basename(path))
        self.bt_play.configure(state="normal")
        self.bt_save.configure(state="normal")
        self.log("已载入 %s  %.1fs  %dx%d  输密码解锁" % (
            h.get("name", "?"), h.get("dur", 0), h.get("w", 0), h.get("h", 0)))
        self.redraw()

    # ── 抽帧 ──
    def request_frame(self, delay=180):
        if not self.video_path or self.busy:
            return
        if self._frame_job:
            try:
                self.after_cancel(self._frame_job)
            except Exception:
                pass
        self._frame_job = self.after(delay, self._grab_bg)

    def _grab_bg(self):
        self._frame_job = None
        path = self.video_path
        t = self.scale_t.get()
        self.lb_time.configure(text="%.1f s" % t)

        def work():
            try:
                im = vs.grab_frame(path, t)
                self.after(0, lambda: self._after_frame(im, t))
            except Exception as e:
                self.after(0, lambda error=e: self.log("抽帧失败: %s" % error))

        threading.Thread(target=work, daemon=True).start()

    def _after_frame(self, im, t):
        if self.video_path is None:
            return
        self.cover = im
        self.boxes = []
        self.redraw()
        self.log("封面帧 %.1fs" % t)

    # ── 画布 ──
    def redraw(self):
        c = self.canvas
        c.delete("all")
        paint_surface(c, self.app)
        if self.cover is None:
            empty_preview(c, self.app, "选择视频或封存文件", "拖入视频设置封面，或打开 .vseal 解锁播放")
            return
        cw, ch = max(1, c.winfo_width()), max(1, c.winfo_height())
        if cw < 40 or ch < 40:
            return
        W, H = self.cover.size
        s = min(cw / W, ch / H)
        self.scale = s
        dw, dh = max(1, int(W * s)), max(1, int(H * s))
        self.ox, self.oy = (cw - dw) // 2, (ch - dh) // 2

        view = self.cover
        if self.boxes and self.header is None:
            rects = vs.rects_from_boxes(self.boxes, W, H)
            view = vs.mask_image(view, rects, self.var_mode.get(),
                                 self.var_strength.get())
        self.cover_tk = ImageTk.PhotoImage(view.resize((dw, dh), Image.LANCZOS))
        c.create_image(self.ox, self.oy, anchor="nw", image=self.cover_tk)
        for (x1, y1, x2, y2) in self.boxes:
            c.create_rectangle(self.ox + x1 * s, self.oy + y1 * s,
                               self.ox + x2 * s, self.oy + y2 * s,
                               outline=th.derive(self.app.theme)["selection"], width=2, dash=(5, 3))

    def to_img(self, ex, ey):
        if self.cover is None:
            return 0, 0
        W, H = self.cover.size
        return (max(0, min(W, (ex - self.ox) / self.scale)),
                max(0, min(H, (ey - self.oy) / self.scale)))

    def on_press(self, e):
        if self.cover is None or self.header is not None:
            return
        self._drag = self.to_img(e.x, e.y)

    def on_drag_motion(self, e):
        if self._drag is None:
            return
        x0, y0 = self._drag
        x1, y1 = self.to_img(e.x, e.y)
        self.canvas.delete("rubber")
        s, ox, oy = self.scale, self.ox, self.oy
        self.canvas.create_rectangle(ox + x0 * s, oy + y0 * s, ox + x1 * s, oy + y1 * s,
                                     outline=th.derive(self.app.theme)["selection"], width=1, dash=(4, 2), tags="rubber")

    def on_release(self, e):
        if self._drag is None:
            return
        x0, y0 = self._drag
        x1, y1 = self.to_img(e.x, e.y)
        self._drag = None
        self.canvas.delete("rubber")
        if abs(x1 - x0) >= 4 and abs(y1 - y0) >= 4:
            self.boxes.append((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
            self.redraw()
            self.log("已加框 %d 个" % len(self.boxes))

    def undo_box(self):
        if self.boxes:
            self.boxes.pop()
            self.redraw()

    def clear_boxes(self):
        self.boxes = []
        self.redraw()

    # ── 密码库 ──
    def refresh_pw_sel(self):
        try:
            names = [it["name"] for it in self.app_pwdb_load()]
        except Exception:
            names = []
        cur = self.pw_sel.get()
        self.pw_sel["values"] = names
        if cur not in names:
            self.pw_sel.set("")

    def app_pwdb_load(self):
        return self.app.pwdb_load()

    def on_pw_pick(self, event=None):
        name = self.pw_sel.get()
        pw = self.app._pw_lookup(name)
        if pw is None:
            return
        for w in (self.pw1, self.pw2):
            w.delete(0, "end")
            w.insert(0, pw)

    def on_pw_store(self):
        password = self.pw1.get()
        if self.header is None and self.pw2.get() and self.pw2.get() != password:
            messagebox.showwarning("保存密码", "两次输入不一致，请先确认密码。", parent=self)
            return
        self.app.save_password(password, self.pw_sel)

    def on_pw_delete(self):
        self.app.delete_password(self.pw_sel)

    # ── 操作 ──
    def log(self, msg):
        colors = th.derive(self.app.theme)
        error = "失败" in msg or "错误" in msg
        self.lb_log._theme_role = "danger" if error else "muted"
        self.lb_log.configure(text=msg, fg=colors["danger"] if error else colors["muted"])

    def set_progress(self, done, total):
        self.pb["maximum"] = max(1, total)
        self.pb["value"] = done

    def do_seal(self):
        if self.busy or not self.video_path:
            return
        pw = self.pw1.get()
        if len(pw) < 4:
            messagebox.showwarning("密码太短", "至少 4 位")
            return
        if self.pw2.get() and self.pw2.get() != pw:
            messagebox.showwarning("不一致", "两次密码不一样")
            return
        if self.cover is None:
            messagebox.showwarning("没有封面", "等封面帧出来再封存")
            return
        base, _ = os.path.splitext(self.video_path)
        out = base + ".vseal"
        if os.path.exists(out) and not messagebox.askyesno("已存在", "覆盖 %s？" % out):
            return
        self.busy = True
        self.log("正在加密…")
        cover, boxes = self.cover.copy(), list(self.boxes)
        mode, strength = self.var_mode.get(), self.var_strength.get()
        src = self.video_path

        def work():
            try:
                out_path, n = vs.seal_video(
                    src, pw, cover_image=cover, cover_rects=boxes,
                    cover_mode=mode, cover_strength=strength, out_path=out,
                    progress=lambda d, t: self.after(0, lambda: self.set_progress(d, t)))
                self.after(0, lambda: self._seal_done(out_path, n))
            except Exception as e:
                self.after(0, lambda error=e: self._seal_fail(error))

        threading.Thread(target=work, daemon=True).start()

    def _seal_done(self, out_path, n):
        self.busy = False
        self.pb["value"] = self.pb["maximum"]
        size = os.path.getsize(out_path) / 1048576
        self.log("完成：%s（%.1f MB，%d 框）" % (os.path.basename(out_path), size, n))
        messagebox.showinfo("封存完成", "已生成：\n%s\n\n%.1f MB" % (out_path, size))

    def _seal_fail(self, e):
        self.busy = False
        self.log("失败: %s" % e)
        messagebox.showerror("加密失败", str(e))

    def do_unseal(self):
        if self.busy or not self.seal_path:
            return
        pw = self.pw1.get()
        if not pw:
            messagebox.showwarning("要密码", "输入封存时设的密码")
            return
        self.busy = True
        self.bt_play.configure(state="disabled")
        self.bt_save.configure(state="disabled")
        self.log("正在解密…")
        path = self.seal_path

        def work():
            try:
                out_dir = tempfile.mkdtemp(prefix="vidseal_")
                out, hdr = vs.unseal_video(
                    path, pw, out_dir=out_dir,
                    progress=lambda d, t: self.after(0, lambda: self.set_progress(d, t)))
                self.after(0, lambda: self._unseal_done(out, out_dir, hdr))
            except Exception as e:
                self.after(0, lambda error=e: self._unseal_fail(error))

        threading.Thread(target=work, daemon=True).start()

    def _unseal_done(self, out, out_dir, hdr):
        self.busy = False
        self.bt_play.configure(state="normal")
        self.bt_save.configure(state="normal")
        self.temp_dirs.append(out_dir)
        self.pb["value"] = self.pb["maximum"]
        self.log("已解密，正在打开播放器…")
        try:
            os.startfile(out)
        except Exception as e:
            messagebox.showwarning("打不开播放器", "%s\n\n文件在：\n%s" % (e, out))

    def _unseal_fail(self, e):
        self.busy = False
        self.bt_play.configure(state="normal")
        self.bt_save.configure(state="normal")
        if type(e).__name__ == "InvalidTag":
            messagebox.showerror("解不开", "密码不对，或者文件被改过")
        else:
            messagebox.showerror("解密失败", str(e))

    def do_unseal_save(self):
        if self.busy or not self.seal_path:
            return
        pw = self.pw1.get()
        if not pw:
            messagebox.showwarning("要密码", "输入封存时设的密码", parent=self)
            return
        name = (self.header or {}).get("name") or "video.mp4"
        ext = os.path.splitext(name)[1] or ".mp4"
        default_dir = os.path.dirname(os.path.abspath(self.seal_path))
        target = filedialog.asksaveasfilename(
            title="解密后另存为",
            parent=self,
            initialdir=default_dir,
            initialfile=name,
            defaultextension=ext,
            filetypes=[("视频", "*.mp4 *.mov *.mkv *.webm *.m4v"), ("所有文件", "*")])
        if not target:
            return
        self.busy = True
        self.bt_play.configure(state="disabled")
        self.bt_save.configure(state="disabled")
        self.log("正在解密并保存…")
        path = self.seal_path

        def work():
            try:
                out, _hdr = vs.unseal_video(
                    path, pw, out_path=target,
                    progress=lambda d, t: self.after(0, lambda: self.set_progress(d, t)))
                self.after(0, lambda: self._saved_done(out))
            except Exception as e:
                self.after(0, lambda error=e: self._unseal_fail(error))

        threading.Thread(target=work, daemon=True).start()

    def _saved_done(self, out):
        self.busy = False
        self.bt_play.configure(state="normal")
        self.bt_save.configure(state="normal")
        self.pb["value"] = self.pb["maximum"]
        mb = os.path.getsize(out) / 1048576.0
        self.log("已保存：%s（%.1f MB）" % (out, mb))
        if messagebox.askyesno("已保存",
                               "解密文件已保存到：\n%s\n\n现在打开所在文件夹？" % out,
                               parent=self):
            try:
                os.startfile(os.path.dirname(os.path.abspath(out)))
            except Exception:
                pass

    def cleanup(self):
        for d in self.temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
