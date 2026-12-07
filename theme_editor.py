# -*- coding: utf-8 -*-
"""Responsive live appearance editor. Changes are transactional until Save."""
import copy
import json
import tkinter as tk
from tkinter import ttk
import ui_dialogs as colorchooser
import ui_dialogs as filedialog
import ui_dialogs as messagebox
from PIL import Image, ImageDraw, ImageFilter, ImageTk
import theme as th

DEVELOPERS = (
    ('主要制作', 'dsh-阿在'),
    ('辅助制作', 'codex-澄序'),
    ('主要美化', 'codex-澄序'),
)


class ThemeDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.initial = copy.deepcopy(app.theme)
        self.draft = th.normalize(self.initial)
        self.variables = {}
        self.swatches = {}
        self.labels = {}
        self._timer = None
        self._suspend = False
        self._closing = False
        self._compact = None
        self.title('设置与外观 · ImgSeal')
        self.configure(bg='#101d32')
        self.transient(app)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        width, height = min(1040, sw-60), min(800, sh-90)
        self.geometry(f'{width}x{height}+{max(0,(sw-width)//2)}+{max(0,(sh-height)//2)}')
        self.minsize(min(640,sw-40),min(520,sh-80))
        self.protocol('WM_DELETE_WINDOW', self.cancel)
        self.after_idle(lambda: messagebox.style_caption(self))
        self.bind('<Escape>', lambda e:self.cancel())
        self.bind('<MouseWheel>', self._wheel)
        self.columnconfigure(0,weight=1)
        self.rowconfigure(1,weight=1)
        header = tk.Frame(self,bg='#101d32',padx=20,pady=14)
        header.grid(row=0,column=0,sticky='ew')
        tk.Label(header,text='设置与外观',font=('Microsoft YaHei UI',17,'bold'),bg='#101d32',fg='#f2f6ff').pack(anchor='w')
        tk.Label(header,text='调整立即预览 · 取消可还原 · 图片背景将在保存时备份',bg='#101d32',fg='#a3b3ca').pack(anchor='w',pady=(4,0))
        self.body = tk.Frame(self,bg='#101d32')
        self.body.grid(row=1,column=0,sticky='nsew',padx=16)
        self.controls = tk.Frame(self.body,bg='#101d32')
        self.controls.columnconfigure(0,weight=1)
        self.controls.rowconfigure(0,weight=1)
        self.scroll = tk.Canvas(self.controls,bg='#101d32',highlightthickness=0,width=360)
        self.scroll.grid(row=0,column=0,sticky='nsew')
        sb = ttk.Scrollbar(self.controls,orient='vertical',command=self.scroll.yview)
        sb.grid(row=0,column=1,sticky='ns')
        self.scroll.configure(yscrollcommand=sb.set)
        self.form = tk.Frame(self.scroll,bg='#101d32',padx=4)
        self.form.columnconfigure(1,weight=1)
        self._form_id = self.scroll.create_window(0,0,window=self.form,anchor='nw')
        self.form.bind('<Configure>',lambda e:self.scroll.configure(scrollregion=self.scroll.bbox('all')))
        self.scroll.bind('<Configure>',lambda e:self.scroll.itemconfigure(self._form_id,width=e.width))
        self.preview_frame = tk.Frame(self.body,bg='#101d32')
        self.preview_frame.columnconfigure(0,weight=1)
        self.preview_frame.rowconfigure(1,weight=1)
        tk.Label(self.preview_frame,text='实时预览',bg='#101d32',fg='#a3b3ca',anchor='w').grid(row=0,column=0,sticky='ew',pady=(0,8))
        self.preview = tk.Canvas(self.preview_frame,bg='#080e1a',highlightthickness=0,width=450,height=400)
        self.preview.grid(row=1,column=0,sticky='nsew')
        self.preview.bind('<Configure>',self._schedule)
        footer = tk.Frame(self,bg='#101d32',padx=20,pady=14)
        footer.grid(row=2,column=0,sticky='ew')
        footer.columnconfigure(0,weight=1)
        self.status = tk.StringVar(value='背景、玻璃和控件均可独立调整')
        tk.Label(footer,textvariable=self.status,bg='#101d32',fg='#a3b3ca',anchor='w',wraplength=360).grid(row=0,column=0,sticky='w')
        self._button(footer,'取消',self.cancel).grid(row=0,column=1,padx=6)
        self._button(footer,'保存外观',self.save,True).grid(row=0,column=2)
        self._row = 0
        self._build_controls()
        self.bind('<Configure>',self._layout)
        self._layout()
        self._schedule()
        self.grab_set()

    def _button(self,parent,text,command,primary=False):
        return tk.Button(parent,text=text,command=command,relief='flat',bd=0,padx=12,pady=7,
            bg='#e4b863' if primary else '#243750',fg='#151b27' if primary else '#f2f6ff',
            activebackground='#cad8ec',activeforeground='#101d32',cursor='hand2')

    def _label(self,text):
        tk.Label(self.form,text=text,bg='#101d32',fg='#a3b3ca',anchor='w').grid(row=self._row,column=0,sticky='w',pady=6,padx=(0,8))

    def _heading(self,text):
        tk.Label(self.form,text=text,bg='#101d32',fg='#f2f6ff',font=('Microsoft YaHei UI',11,'bold'),anchor='w').grid(row=self._row,column=0,columnspan=2,sticky='ew',pady=(18,6))
        self._row += 1

    def _variable(self,key,value):
        var = tk.StringVar(value=str(value))
        self.variables[key] = var
        var.trace_add('write',self._schedule)
        return var

    def _color(self,key,label,value):
        self.labels[key] = label
        self._label(label)
        row = tk.Frame(self.form,bg='#101d32')
        row.grid(row=self._row,column=1,sticky='ew')
        row.columnconfigure(1,weight=1)
        var = self._variable(key,value)
        def choose():
            chosen = colorchooser.askcolor(color=th._color(var.get(),value),parent=self)[1]
            if chosen:
                var.set(chosen)
        button = tk.Button(row,bg=value,command=choose,width=3,relief='flat',bd=0,cursor='hand2')
        button.grid(row=0,column=0,padx=(0,8),ipady=3)
        self.swatches[key] = button
        tk.Entry(row,textvariable=var,width=12,bg='#192a40',fg='#f2f6ff',insertbackground='#f2f6ff',relief='flat').grid(row=0,column=1,sticky='ew',ipady=5)
        self._row += 1

    def _slider(self,key,label,lo,hi,res):
        self.labels[key] = label
        self._label(label)
        row = tk.Frame(self.form,bg='#101d32')
        row.grid(row=self._row,column=1,sticky='ew')
        row.columnconfigure(0,weight=1)
        var = self._variable(key,self.draft[key])
        # A Scale refuses an empty/non-numeric variable, whereas an Entry must
        # allow intermediate edits (empty string, a decimal point, etc.). Keep
        # their variables separate and synchronize only valid numeric values.
        slider_var = tk.DoubleVar(value=self.draft[key])
        updating = False
        def slider_changed(*args):
            nonlocal updating
            if updating:
                return
            updating = True
            try:
                var.set(f'{slider_var.get():g}')
            finally:
                updating = False
        def entry_changed(*args):
            nonlocal updating
            if updating:
                return
            try:
                import math
                value = float(var.get())
                if not math.isfinite(value):
                    return
            except ValueError:
                return
            updating = True
            try:
                slider_var.set(max(lo,min(hi,value)))
            finally:
                updating = False
        slider_var.trace_add('write',slider_changed)
        var.trace_add('write',entry_changed)
        tk.Scale(row,variable=slider_var,from_=lo,to=hi,resolution=res,orient='horizontal',showvalue=False,
            bg='#101d32',fg='#f2f6ff',troughcolor='#263c57',highlightthickness=0,bd=0,length=120).grid(row=0,column=0,sticky='ew')
        tk.Entry(row,textvariable=var,width=6,bg='#192a40',fg='#f2f6ff',insertbackground='#f2f6ff',relief='flat').grid(row=0,column=1,padx=(6,0),ipady=4)
        self._row += 1

    def _build_controls(self):
        self._heading('主题与背景')
        self._label('预设')
        presets = ttk.Combobox(self.form,values=list(th.PRESETS),state='readonly',width=16)
        presets.set(self.draft['name'] if self.draft['name'] in th.PRESETS else '自定义')
        presets.grid(row=self._row,column=1,sticky='ew',pady=4)
        presets.bind('<<ComboboxSelected>>',lambda e:self._set_draft(th.PRESETS[presets.get()]))
        self._row += 1
        self._label('背景模式')
        self._mode_labels = {'渐变':'gradient','纯色':'solid','图片':'image'}
        mode = self._variable('bg_mode',next(k for k,v in self._mode_labels.items() if v==self.draft['bg_mode']))
        ttk.Combobox(self.form,textvariable=mode,values=list(self._mode_labels),state='readonly',width=16).grid(row=self._row,column=1,sticky='ew',pady=4)
        self._row += 1
        for i,label in enumerate(['背景 · 深色','背景 · 中间','背景 · 亮色']):
            self._color('bg_'+str(i),label,self.draft['bg_colors'][i])
        self._label('背景图片')
        self._button(self.form,'选择图片…',self._pick_image).grid(row=self._row,column=1,sticky='ew')
        self._row += 1
        self.image_path = self._variable('bg_image',self.draft['bg_image'])
        tk.Label(self.form,textvariable=self.image_path,wraplength=290,justify='left',bg='#101d32',fg='#a3b3ca').grid(row=self._row,column=0,columnspan=2,sticky='ew',pady=6)
        self._row += 1
        self._slider('blur','图片模糊半径',0,60,1)
        self._slider('dim','图片压暗',0,.8,.01)
        self._slider('grain','细腻颗粒',0,.08,.002)
        self._heading('玻璃材质')
        self._color('glass_tint','玻璃染色',self.draft['glass_tint'])
        self._slider('glass_alpha','玻璃不透明度',.04,.9,.01)
        self._color('border_color','玻璃边框',self.draft['border_color'])
        self._slider('border_alpha','边框不透明度',0,1,.01)
        self._slider('radius','圆角半径',8,28,1)
        self._heading('界面配色与文字')
        for key,label in [('accent','强调 / 主按钮'),('on_accent','主按钮文字'),('text','正文'),('muted','辅助文字'),('field','输入框'),('selection','选中区域'),('danger','错误提示')]:
            self._color(key,label,self.draft[key])
        self._slider('font_scale','字号比例',.85,1.3,.01)
        self._heading('主题文件')
        actions = tk.Frame(self.form,bg='#101d32')
        actions.grid(row=self._row,column=0,columnspan=2,sticky='ew',pady=(0,16))
        for label,cmd in [('导入',self._import),('导出',self._export),('恢复默认',lambda:self._set_draft(th.DEFAULT))]:
            self._button(actions,label,cmd).pack(side='left',padx=(0,6))
        self._row += 1
        self._heading('开发人员名单')
        self.credits_card = tk.Frame(self.form, padx=14, pady=10, highlightthickness=1)
        self.credits_card.grid(row=self._row,column=0,columnspan=2,sticky='ew',pady=(0,20))
        self.credits_card.columnconfigure(1,weight=1)
        self.credit_labels = []
        for row,(role,name) in enumerate(DEVELOPERS):
            role_label = tk.Label(self.credits_card,text=role,anchor='w')
            role_label.grid(row=row,column=0,sticky='w',padx=(0,16),pady=8)
            name_label = tk.Label(self.credits_card,text=name,anchor='e')
            name_label.grid(row=row,column=1,sticky='ew',pady=8)
            self.credit_labels.append((role_label,name_label))
        self._style_credits(self.draft)

    def _style_credits(self,t):
        colors = th.derive(t)
        self.credits_card.configure(bg=colors['panel'],highlightbackground=colors['line'])
        size = round(10*t['font_scale'])
        for role,name in self.credit_labels:
            role.configure(bg=colors['panel'],fg=t['muted'],font=('Microsoft YaHei UI',size))
            name.configure(bg=colors['panel'],fg=t['text'],font=('Microsoft YaHei UI',size,'bold'))

    def _layout(self,event=None):
        if event is not None and event.widget is not self:
            return
        compact = self.winfo_width()<850
        if compact==self._compact:
            return
        self._compact = compact
        self.controls.grid_forget()
        self.preview_frame.grid_forget()
        if compact:
            self.body.columnconfigure(0,weight=1,minsize=0)
            self.body.columnconfigure(1,weight=0,minsize=0)
            self.body.rowconfigure(0,weight=0,minsize=180)
            self.body.rowconfigure(1,weight=1)
            self.preview.configure(height=170)
            self.preview_frame.grid(row=0,column=0,sticky='nsew',pady=(0,12))
            self.controls.grid(row=1,column=0,sticky='nsew')
        else:
            self.body.columnconfigure(0,weight=0,minsize=380)
            self.body.columnconfigure(1,weight=1,minsize=0)
            self.body.rowconfigure(0,weight=1,minsize=0)
            self.body.rowconfigure(1,weight=0)
            self.controls.grid(row=0,column=0,sticky='nsew',padx=(0,18))
            self.preview_frame.grid(row=0,column=1,sticky='nsew')
        self._schedule()

    def _wheel(self,event):
        pointer = self.winfo_containing(event.x_root,event.y_root)
        if pointer and str(pointer).startswith(str(self.controls)):
            self.scroll.yview_scroll(-int(event.delta/120),'units')

    def _schedule(self,*args):
        if self._suspend or self._closing:
            return
        if self._timer:
            self.after_cancel(self._timer)
        self._timer = self.after(140,self._refresh)

    def _collect(self,strict=False):
        t = copy.deepcopy(self.draft)
        invalid = []
        for key,var in self.variables.items():
            value = var.get()
            if key in self.swatches:
                color = th._color(value,None)
                if color is None:
                    invalid.append(key)
                    continue
                self.swatches[key].configure(bg=color)
                if key.startswith('bg_') and key[-1:].isdigit():
                    t['bg_colors'][int(key[-1])] = color
                else:
                    t[key] = color
            elif key=='bg_mode':
                t[key] = self._mode_labels.get(value,'gradient')
            elif key=='bg_image':
                t[key] = value
            else:
                try:
                    import math
                    number = float(value)
                    if not math.isfinite(number):
                        raise ValueError()
                    t[key] = number
                except ValueError:
                    invalid.append(key)
        if strict and invalid:
            raise ValueError('请检查颜色（#RRGGBB）或数值：'+'、'.join(self.labels.get(k,k) for k in invalid))
        if invalid:
            self.status.set('输入中：颜色格式为 #RRGGBB；数值需有效')
        else:
            self.status.set('正在实时预览 · 保存后将记住此设置')
        return th.normalize(t)

    def _apply(self,t):
        self.app.theme = copy.deepcopy(t)
        self.app.apply_theme()
        self.app._bw = self.app._bh = 0
        self.app._paint_bg()
        messagebox.style_caption(self)
        self._style_credits(t)

    def _refresh(self):
        self._timer = None
        t = self._collect()
        self.draft = t
        self._apply(t)
        self._draw_preview(t)

    def _draw_preview(self,t):
        w,h = max(200,self.preview.winfo_width()),max(140,self.preview.winfo_height())
        background = th.render_background(w,h,t)
        margin = max(14,min(32,w//14))
        box = (margin,margin,w-margin,h-margin)
        glass = background.crop(box).filter(ImageFilter.GaussianBlur(t['blur']))
        glass = Image.blend(glass,Image.new('RGBA',glass.size,t['glass_tint']),t['glass_alpha'])
        mask = Image.new('L',glass.size)
        ImageDraw.Draw(mask).rounded_rectangle((0,0,glass.width-1,glass.height-1),radius=t['radius'],fill=255)
        background.paste(glass,(margin,margin),mask)
        border = Image.new('RGBA',background.size)
        ImageDraw.Draw(border).rounded_rectangle(box,radius=t['radius'],outline=th._rgb(t['border_color'])+(round(255*t['border_alpha']),),width=1)
        background = Image.alpha_composite(background,border)
        self._photo = ImageTk.PhotoImage(background,master=self)
        c = self.preview
        c.delete('all')
        c.create_image(0,0,image=self._photo,anchor='nw')
        left,top = margin+20,margin+18
        scale = t['font_scale']
        c.create_text(left,top,text='ImgSeal · 图片封存',anchor='nw',fill=t['text'],font=('Microsoft YaHei UI',round(16*scale),'bold'))
        if h>240:
            c.create_text(left,top+42,text='框选需要隐藏的区域，凭密码恢复。',anchor='nw',fill=t['muted'],width=w-margin*2-40,font=('Microsoft YaHei UI',round(10*scale)))
            field_y = top+90
            c.create_rectangle(left,field_y,w-margin-20,field_y+42,fill=t['field'],outline=th.derive(t)['line'])
            c.create_text(left+12,field_y+21,text='输入密码  • • • • • •',anchor='w',fill=t['muted'],font=('Microsoft YaHei UI',round(10*scale)))
            by = min(h-margin-54,field_y+66)
        else:
            by = h-margin-48
        c.create_rectangle(left,by,min(w-margin-20,left+162),by+36,fill=t['accent'],outline='')
        c.create_text(left+16,by+18,text='封存并导出',anchor='w',fill=t['on_accent'],font=('Microsoft YaHei UI',round(10*scale),'bold'))

    def _set_draft(self,t):
        self.draft = th.normalize(t)
        self._suspend = True
        try:
            for key,var in self.variables.items():
                if key.startswith('bg_') and key[-1:].isdigit():
                    value = self.draft['bg_colors'][int(key[-1])]
                elif key=='bg_mode':
                    value = next(k for k,v in self._mode_labels.items() if v==self.draft[key])
                else:
                    value = self.draft[key]
                var.set(str(value))
        finally:
            self._suspend = False
        self._schedule()

    def _pick_image(self):
        path = filedialog.askopenfilename(parent=self,title='选择背景图片',filetypes=[('图片','*.png *.jpg *.jpeg *.webp *.bmp'),('所有文件','*.*')])
        if path:
            try:
                with Image.open(path) as source:
                    source.verify()
            except Exception as error:
                messagebox.showerror('无法读取图片',str(error),parent=self)
                return
            self.variables['bg_image'].set(path)
            self.variables['bg_mode'].set('图片')

    def _import(self):
        path = filedialog.askopenfilename(parent=self,title='导入主题',filetypes=[('主题 JSON','*.json')])
        if not path:
            return
        try:
            with open(path,encoding='utf-8-sig') as f:
                t = json.load(f)
            if not isinstance(t,dict):
                raise ValueError('主题文件应是 JSON 对象')
            # Resolve portable relative wallpaper paths beside the imported JSON.
            import os
            if isinstance(t.get('bg_image'),str) and t['bg_image'] and not os.path.isabs(t['bg_image']):
                t['bg_image'] = os.path.join(os.path.dirname(path),t['bg_image'])
            self._set_draft(t)
        except Exception as error:
            messagebox.showerror('导入失败',str(error),parent=self)

    def _export(self):
        try:
            t = self._collect(strict=True)
        except ValueError as error:
            messagebox.showerror('请检查输入',str(error),parent=self)
            return
        path = filedialog.asksaveasfilename(parent=self,title='导出主题',defaultextension='.json',filetypes=[('主题 JSON','*.json')])
        if path:
            try:
                # Export never changes the application's persisted configuration.
                th._atomic_bytes(path,json.dumps(t,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8'))
                self.status.set('主题已导出；图片路径记录在 JSON 中')
            except Exception as error:
                messagebox.showerror('导出失败',str(error),parent=self)

    def save(self):
        try:
            t = self._collect(strict=True)
            th.save(t)
            self._apply(t)
        except Exception as error:
            messagebox.showerror('保存失败','外观尚未保存。\n'+str(error),parent=self)
            return
        self._close()

    def cancel(self):
        if self._closing:
            return
        self._apply(self.initial)
        self._close()

    def _close(self):
        self._closing = True
        if self._timer:
            self.after_cancel(self._timer)
            self._timer = None
        self.grab_release()
        self.destroy()
