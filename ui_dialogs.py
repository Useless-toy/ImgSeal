# -*- coding: utf-8 -*-
"""Themed, local Tk dialogs with the return conventions of tkinter dialogs.

Import this module as messagebox, simpledialog, filedialog or colorchooser.
No native/system picker or process-wide tkinter monkeypatch is used.
"""
import datetime
import fnmatch
import os
import re
import shlex
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw, ImageFilter, ImageTk
import theme as th
from ui_glass import GlassButton


def _context(parent=None):
    parent = parent or tk._default_root
    owned = None
    if parent is None:
        owned = parent = tk.Tk()
        parent.withdraw()
    current = parent
    seen = set()
    theme = None
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        candidate = getattr(current, 'theme', None)
        if isinstance(candidate, dict):
            theme = candidate
            break
        app = getattr(current, 'app', None)
        if app is not None and isinstance(getattr(app, 'theme', None), dict):
            theme = app.theme
            break
        current = getattr(current, 'master', None)
    return parent, th.normalize(theme), owned


def style_caption(window):
    """Theme this owned window's Windows caption after it has mapped.

    Unsupported DWM attributes are harmless; no global/system settings change.
    Returns whether Windows accepted the immersive dark caption attribute.
    """
    if os.name!='nt':
        return False
    try:
        import ctypes
        from ctypes import wintypes
        _,theme,_=_context(window)
        colors=th.derive(theme)
        get_ancestor=ctypes.windll.user32.GetAncestor
        get_ancestor.argtypes=[wintypes.HWND,wintypes.UINT]
        get_ancestor.restype=wintypes.HWND
        hwnd=get_ancestor(window.winfo_toplevel().winfo_id(),2)
        setter=ctypes.windll.dwmapi.DwmSetWindowAttribute
        setter.argtypes=[wintypes.HWND,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD]
        setter.restype=ctypes.c_long
        enabled=ctypes.c_int(1)
        result=setter(hwnd,20,ctypes.byref(enabled),ctypes.sizeof(enabled))
        if result:
            result=setter(hwnd,19,ctypes.byref(enabled),ctypes.sizeof(enabled))
        for attr,color in ((35,colors['bg']),(36,colors['text'])):
            r,g,b=th._rgb(color)
            value=ctypes.c_int(r | (g<<8) | (b<<16))
            setter(hwnd,attr,ctypes.byref(value),ctypes.sizeof(value))
        return result==0
    except (AttributeError,OSError,tk.TclError):
        return False


class _Dialog(tk.Toplevel):
    def __init__(self, title='', parent=None, width=560, height=360, **kwargs):
        parent, theme, owned = _context(parent)
        super().__init__(parent)
        self.withdraw()
        self._owned_root = owned
        self.theme = theme
        self.colors = th.derive(theme)
        self.result = None
        self._paint_timer = None
        self._closed = False
        self._previous_grab = self.grab_current()
        self._previous_focus = self.focus_get()
        self._previous_grab_status = self._previous_grab.grab_status() if self._previous_grab else None
        self.title(title or 'ImgSeal')
        self.configure(bg=self.colors['bg'])
        # A transient of a withdrawn owner may never map, which would deadlock
        # wait_visibility (also relevant to standalone dialog-only launchers).
        if parent.winfo_toplevel().winfo_viewable():
            self.transient(parent.winfo_toplevel())
        self.protocol('WM_DELETE_WINDOW', self.cancel)
        self.bind('<Escape>', lambda e:self.cancel())
        self.bind('<Return>', self._return)
        self.font = ('Microsoft YaHei UI', max(9,round(10*theme['font_scale'])))
        self.columnconfigure(0,weight=1)
        self.rowconfigure(0,weight=1)
        self.backdrop = tk.Canvas(self,bg=self.colors['bg'],highlightthickness=0)
        self.backdrop.place(x=0,y=0,relwidth=1,relheight=1)
        self.main = tk.Frame(self,bg=self.colors['panel'],padx=20,pady=18)
        self.main.grid(row=0,column=0,sticky='nsew',padx=18,pady=18)
        self.main.columnconfigure(0,weight=1)
        self.content = tk.Frame(self.main,bg=self.colors['panel'])
        self.content.grid(row=1,column=0,sticky='nsew',pady=(12,14))
        self.content.columnconfigure(0,weight=1)
        self.main.rowconfigure(1,weight=1)
        self.heading = self.label(self.main,title or 'ImgSeal',size=15,bold=True)
        self.heading.grid(row=0,column=0,sticky='ew')
        self.footer = tk.Frame(self.main,bg=self.colors['panel'])
        self.footer.grid(row=2,column=0,sticky='ew')
        self.footer.columnconfigure(0,weight=1)
        self.status = tk.StringVar()
        self.status_label = self.label(self.footer,textvariable=self.status,muted=True)
        self.status_label.grid(row=0,column=0,sticky='ew',pady=(0,8),columnspan=3)
        self.status_label.bind('<Configure>',lambda e:self.status_label.configure(wraplength=max(120,e.width)))
        sw,sh = self.winfo_screenwidth(),self.winfo_screenheight()
        width,height = min(width,sw-48),min(height,sh-80)
        px,py = parent.winfo_rootx(),parent.winfo_rooty()
        pw,ph = parent.winfo_width(),parent.winfo_height()
        x = max(0,min(sw-width,px+(pw-width)//2))
        y = max(0,min(sh-height-40,py+(ph-height)//2))
        self.geometry(f'{width}x{height}+{x}+{y}')
        self.minsize(min(460,width),min(280,height))
        self.bind('<Configure>',self._schedule_paint)
        self.initial_focus = None

    def label(self,parent,text='',muted=False,size=None,bold=False,**kwargs):
        font = ('Microsoft YaHei UI',round((size or 10)*self.theme['font_scale']), 'bold' if bold else 'normal')
        return tk.Label(parent,text=text,bg=self.colors['panel'],fg=self.colors['muted'] if muted else self.colors['text'],
                        font=font,anchor='w',justify='left',**kwargs)

    def entry(self,parent,variable,show=None):
        entry = tk.Entry(parent,textvariable=variable,bg=self.colors['field'],fg=self.colors['text'],
            insertbackground=self.colors['text'],selectbackground=self.colors['selection'],
            selectforeground=self.colors['text'],relief='flat',font=self.font,
            highlightthickness=1,highlightbackground=self.colors['line'],highlightcolor=self.colors['accent'])
        if show is not None:
            entry.configure(show=show)
        return entry

    def button(self,parent,text,command,primary=False,width=104):
        return GlassButton(parent,text,command,self.colors,width=width,height=max(38,round(36*self.theme['font_scale'])),
            kind='primary' if primary else 'normal',bg=self.colors['panel'],font=self.font)

    def scrollbar(self,parent,orient,command):
        name=f'ImgSealDialog{id(self)}.'+('Vertical' if orient=='vertical' else 'Horizontal')+'.TScrollbar'
        style=ttk.Style(self)
        style.configure(name,background=self.colors['panel2'],troughcolor=self.colors['field'],
            arrowcolor=self.colors['muted'],bordercolor=self.colors['line'],
            lightcolor=self.colors['panel2'],darkcolor=self.colors['panel2'])
        style.map(name,background=[('active',self.colors['accent'])])
        return ttk.Scrollbar(parent,orient=orient,command=command,style=name)

    def buttons(self,affirm='确定',cancel=True):
        if cancel:
            self.cancel_button = self.button(self.footer,'取消',self.cancel)
            self.cancel_button.grid(row=1,column=1,padx=(8,8))
        self.ok_button = self.button(self.footer,affirm,self.accept,True)
        self.ok_button.grid(row=1,column=2)

    def error(self,message):
        self.status_label.configure(fg=self.colors['danger'])
        self.status.set(str(message))
        self.bell()

    def _return(self,event):
        # Canvas buttons already handle Return; don't run their command twice.
        if isinstance(event.widget,GlassButton):
            return
        self.accept()
        return 'break'

    def _schedule_paint(self,event=None):
        if event is not None and event.widget is not self:
            return
        if self._paint_timer:
            self.after_cancel(self._paint_timer)
        self._paint_timer = self.after(80,self._paint)

    def _paint(self):
        self._paint_timer = None
        w,h = self.winfo_width(),self.winfo_height()
        if w<20 or h<20:
            return
        background = th.render_background(w,h,self.theme)
        glass = background.filter(ImageFilter.GaussianBlur(self.theme['blur']))
        glass = Image.blend(glass,Image.new('RGBA',(w,h),self.theme['glass_tint']),self.theme['glass_alpha'])
        mask = Image.new('L',(w,h))
        ImageDraw.Draw(mask).rounded_rectangle((12,12,w-13,h-13),radius=self.theme['radius'],fill=255)
        background.paste(glass,(0,0),mask)
        ImageDraw.Draw(background).rounded_rectangle((12,12,w-13,h-13),radius=self.theme['radius'],outline=self.colors['line'])
        self._background_photo = ImageTk.PhotoImage(background,master=self)
        self.backdrop.delete('all')
        self.backdrop.create_image(0,0,image=self._background_photo,anchor='nw')
        self.tk.call('lower',self.backdrop._w)
        self.main.lift()

    def run(self):
        self.update_idletasks()
        # Account for DPI/font scaling before mapping. Fixed nominal heights
        # otherwise clip RGB presets and name fields at the largest font size.
        min_width,min_height=self.minsize()
        needed=min(self.main.winfo_reqheight()+36,self.winfo_screenheight()-80)
        self.minsize(min_width,max(min_height,needed))
        self.deiconify()
        self.wait_visibility()
        self._dark_titlebar()
        self.grab_set()
        (self.initial_focus or getattr(self,'ok_button',self)).focus_set()
        self.wait_window(self)
        result = self.result
        if self._owned_root:
            self._owned_root.destroy()
        return result

    def _dark_titlebar(self):
        style_caption(self)

    def accept(self):
        self.close(True)

    def cancel(self):
        self.close(None)

    def close(self,result=None):
        if self._closed:
            return
        self._closed = True
        self.result = result
        if self._paint_timer:
            self.after_cancel(self._paint_timer)
            self._paint_timer = None
        try:
            if self.grab_current() is self:
                self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        try:
            if self._previous_grab is not None and self._previous_grab.winfo_exists():
                if self._previous_grab_status=='global':
                    self._previous_grab.grab_set_global()
                else:
                    self._previous_grab.grab_set()
            if self._previous_focus is not None and self._previous_focus.winfo_exists():
                self._previous_focus.focus_set()
        except tk.TclError:
            pass


class _MessageDialog(_Dialog):
    def __init__(self,title,message,kind='info',question=False,**kwargs):
        super().__init__(title,parent=kwargs.get('parent'),height=390)
        severity = {'info':'提示','warning':'请留意','error':'遇到问题'}[kind]
        self.label(self.content,severity,muted=True).grid(row=0,column=0,sticky='w',pady=(0,8))
        self.content.rowconfigure(1,weight=1)
        text_frame = tk.Frame(self.content,bg=self.colors['panel'])
        text_frame.grid(row=1,column=0,sticky='nsew')
        text_frame.columnconfigure(0,weight=1);text_frame.rowconfigure(0,weight=1)
        self.text = tk.Text(text_frame,wrap='word',bg=self.colors['panel'],fg=self.colors['text'],font=self.font,
            relief='flat',bd=0,highlightthickness=0,padx=0,pady=3,height=5,cursor='arrow',
            selectbackground=self.colors['selection'],selectforeground=self.colors['text'])
        self.text.grid(row=0,column=0,sticky='nsew')
        sb = self.scrollbar(text_frame,'vertical',self.text.yview)
        sb.grid(row=0,column=1,sticky='ns');self.text.configure(yscrollcommand=sb.set)
        body = str(message or '')
        if kwargs.get('detail'):
            body += '\n\n'+str(kwargs['detail'])
        self.text.insert('1.0',body);self.text.configure(state='disabled')
        self.buttons('是' if question else '确定',cancel=question)
        if question:
            self.cancel_button.set_text('否' if kwargs.get('_yesno',True) else '取消')
            self.ok_button.set_text('是' if kwargs.get('_yesno',True) else '确定')
        if kind=='error':
            self.heading.configure(fg=self.colors['danger'])
        elif kind=='warning':
            self.heading.configure(fg=self.colors['accent'])
        if question and kwargs.get('default') in ('no','cancel'):
            self.initial_focus = self.cancel_button


def showinfo(title=None,message=None,**options):
    _MessageDialog(title,message,'info',**options).run()
    return 'ok'


def showwarning(title=None,message=None,**options):
    _MessageDialog(title,message,'warning',**options).run()
    return 'ok'


def showerror(title=None,message=None,**options):
    _MessageDialog(title,message,'error',**options).run()
    return 'ok'


def askyesno(title=None,message=None,**options):
    return bool(_MessageDialog(title,message,'warning',question=True,**options).run())


def askokcancel(title=None,message=None,**options):
    return bool(_MessageDialog(title,message,'info',question=True,_yesno=False,**options).run())


class _StringDialog(_Dialog):
    def __init__(self,title,prompt,**options):
        super().__init__(title,parent=options.get('parent'),height=300)
        label = self.label(self.content,str(prompt or ''),wraplength=450)
        label.grid(row=0,column=0,sticky='ew',pady=(0,14))
        label.bind('<Configure>',lambda e:label.configure(wraplength=max(100,e.width)))
        self.value = tk.StringVar(value=str(options.get('initialvalue') or ''))
        self.input = self.entry(self.content,self.value,options.get('show'))
        self.input.grid(row=1,column=0,sticky='ew',ipady=8)
        self.input.select_range(0,'end')
        self.initial_focus = self.input
        self.buttons()

    def accept(self):
        self.close(self.value.get())


def askstring(title,prompt,**options):
    return _StringDialog(title,prompt,**options).run()


class _ColorDialog(_Dialog):
    def __init__(self,color=None,**options):
        super().__init__(options.get('title','选择颜色'),parent=options.get('parent'),width=560,height=440)
        self.last = th._color(color or options.get('initialcolor'),self.colors['accent'])
        initial=color if color is not None else options.get('initialcolor')
        if isinstance(initial,(tuple,list)) and len(initial)>=3:
            self.last = th._hex(initial[:3])
        self.hex_value = tk.StringVar(value=self.last)
        self.swatch = tk.Canvas(self.content,height=82,bg=self.last,highlightthickness=1,highlightbackground=self.colors['line'])
        self.swatch.grid(row=0,column=0,sticky='ew',pady=(0,12))
        row = tk.Frame(self.content,bg=self.colors['panel']);row.grid(row=1,column=0,sticky='ew',pady=6);row.columnconfigure(1,weight=1)
        self.label(row,'HEX').grid(row=0,column=0,padx=(0,12))
        self.input = self.entry(row,self.hex_value);self.input.grid(row=0,column=1,sticky='ew',ipady=6)
        self.initial_focus = self.input
        rgbrow=tk.Frame(self.content,bg=self.colors['panel']);rgbrow.grid(row=2,column=0,sticky='ew',pady=8)
        self.rgb_values=[]
        self._syncing=False
        for i,name in enumerate(('R','G','B')):
            self.label(rgbrow,name).grid(row=0,column=i*2,padx=(0,5))
            value=tk.StringVar(value=str(th._rgb(self.last)[i]));self.rgb_values.append(value)
            entry=self.entry(rgbrow,value);entry.configure(width=5);entry.grid(row=0,column=i*2+1,padx=(0,12),ipady=5)
            value.trace_add('write',self._from_rgb)
        presets=tk.Frame(self.content,bg=self.colors['panel']);presets.grid(row=3,column=0,sticky='w',pady=8)
        for i,value in enumerate(('#080e1a','#ffffff','#e4b863','#a9d7ee','#efb4bd','#78c6a3','#ed8892','#5178a4')):
            tk.Button(presets,bg=value,activebackground=value,width=3,relief='flat',bd=0,command=lambda c=value:self.hex_value.set(c)).grid(row=0,column=i,padx=(0,6),ipady=5)
        self.hex_value.trace_add('write',self._from_hex)
        self.buttons('使用颜色')

    def _from_hex(self,*args):
        if self._syncing:
            return
        color=th._color(self.hex_value.get(),None)
        if color is None:
            return
        self.last=color;self.swatch.configure(bg=color)
        self._syncing=True
        try:
            for var,value in zip(self.rgb_values,th._rgb(color)):
                var.set(str(value))
        finally:
            self._syncing=False
        self.status.set('')

    def _from_rgb(self,*args):
        if self._syncing:
            return
        try:
            values=[int(v.get()) for v in self.rgb_values]
            if any(not 0<=v<=255 for v in values):
                return
        except ValueError:
            return
        self.hex_value.set(th._hex(values))

    def accept(self):
        color=th._color(self.hex_value.get(),None)
        try:
            rgb=tuple(int(v.get()) for v in self.rgb_values)
        except ValueError:
            rgb=()
        if color is None or len(rgb)!=3 or any(not 0<=v<=255 for v in rgb):
            self.error('请输入有效 HEX 颜色（例如 #e4b863），或 0–255 的 RGB 数值。')
            return
        self.close((th._rgb(color),color))


def askcolor(color=None,**options):
    return _ColorDialog(color,**options).run() or (None,None)


def _patterns(value):
    if isinstance(value,(tuple,list)):
        return [str(v) for v in value]
    # tkinter filetype specifications commonly use whitespace-separated globs.
    return str(value or '*').replace(';',' ').split()


def _drives():
    if os.name=='nt':
        import ctypes
        mask=ctypes.windll.kernel32.GetLogicalDrives()
        return [f'{chr(65+i)}:\\' for i in range(26) if mask & (1<<i)]
    return ['/']


class _FileDialog(_Dialog):
    def __init__(self,mode='open',multiple=False,**options):
        self.mode=mode;self.multiple=multiple
        titles={'open':'选择文件','save':'保存文件','directory':'选择文件夹'}
        super().__init__(options.get('title',titles[mode]),parent=options.get('parent'),width=880,height=620)
        self.minsize(660,460)
        self.options=options
        self.directory=''
        self.history=[]
        self.entries={}
        self._selected_display=''
        self.filetypes=list(options.get('filetypes') or [('所有文件','*')])
        self.location=tk.StringVar()
        self.filename=tk.StringVar(value='')
        self.content.rowconfigure(1,weight=1)
        toolbar=tk.Frame(self.content,bg=self.colors['panel']);toolbar.grid(row=0,column=0,sticky='ew',pady=(0,10));toolbar.columnconfigure(3,weight=1)
        self.button(toolbar,'返回',self.back,width=60).grid(row=0,column=0,padx=(0,5))
        self.button(toolbar,'上级',self.up,width=60).grid(row=0,column=1,padx=(0,8))
        self.drive=tk.StringVar()
        self.drive_combo=self.combo(toolbar,self.drive,_drives(),width=5)
        self.drive_combo.grid(row=0,column=2,padx=(0,8));self.drive_combo.bind('<<ComboboxSelected>>',lambda e:self.navigate(self.drive.get()))
        self.path_entry=self.entry(toolbar,self.location);self.path_entry.grid(row=0,column=3,sticky='ew',ipady=8)
        self.path_entry.bind('<Return>',lambda e:(self.navigate(self.location.get()),'break')[-1])
        self.button(toolbar,'新建文件夹',self.new_folder,width=110).grid(row=0,column=4,padx=(8,0))
        browser=tk.Frame(self.content,bg=self.colors['panel']);browser.grid(row=1,column=0,sticky='nsew');browser.columnconfigure(0,weight=1);browser.rowconfigure(0,weight=1)
        style=ttk.Style(self);self._style_prefix=f'ImgSealDialog{id(self)}'
        tree_style=self._style_prefix+'.Treeview'
        style.configure(tree_style,background=self.colors['field'],fieldbackground=self.colors['field'],foreground=self.colors['text'],
            bordercolor=self.colors['line'],font=self.font,rowheight=max(27,round(27*self.theme['font_scale'])))
        style.map(tree_style,background=[('selected',self.colors['selection'])],foreground=[('selected',self.colors['text'])])
        style.configure(tree_style+'.Heading',background=self.colors['panel2'],foreground=self.colors['muted'],font=self.font,relief='flat')
        style.map(tree_style+'.Heading',background=[('active',self.colors['panel_hi'])])
        self.tree=ttk.Treeview(browser,columns=('size','modified'),show='tree headings',selectmode='extended' if multiple else 'browse',style=tree_style)
        self.tree.heading('#0',text='名称');self.tree.heading('size',text='大小');self.tree.heading('modified',text='修改时间')
        self.tree.column('#0',width=390,minwidth=180,stretch=True);self.tree.column('size',width=90,minwidth=70,stretch=False,anchor='e');self.tree.column('modified',width=150,minwidth=125,stretch=False)
        self.tree.grid(row=0,column=0,sticky='nsew')
        scrollbar=self.scrollbar(browser,'vertical',self.tree.yview);scrollbar.grid(row=0,column=1,sticky='ns')
        hbar=self.scrollbar(browser,'horizontal',self.tree.xview);hbar.grid(row=1,column=0,sticky='ew')
        self.tree.configure(yscrollcommand=scrollbar.set,xscrollcommand=hbar.set)
        self.tree.bind('<<TreeviewSelect>>',self._selected)
        self.tree.bind('<Double-1>',self._double_click)
        self.tree.bind('<BackSpace>',lambda e:(self.up(),'break')[-1])
        self.tree.bind('<Return>',lambda e:(self._activate_selected(),'break')[-1])
        fields=tk.Frame(self.content,bg=self.colors['panel']);fields.grid(row=2,column=0,sticky='ew',pady=(10,0));fields.columnconfigure(1,weight=1)
        self.label(fields,'文件夹' if mode=='directory' else '文件名').grid(row=0,column=0,padx=(0,12))
        self.filename_entry=self.entry(fields,self.filename);self.filename_entry.grid(row=0,column=1,sticky='ew',ipady=7)
        self.filter_value=tk.StringVar(value=self._filter_labels()[0])
        if mode!='directory':
            self.label(fields,'文件类型').grid(row=1,column=0,padx=(0,12),pady=(8,0))
            combo=self.combo(fields,self.filter_value,self._filter_labels())
            combo.grid(row=1,column=1,sticky='ew',pady=(8,0));combo.bind('<<ComboboxSelected>>',lambda e:self.navigate(self.directory,remember=False))
        self.buttons('选择文件夹' if mode=='directory' else ('保存' if mode=='save' else '打开'))
        self.initial_focus=self.tree
        initial=options.get('initialdir') or os.path.expanduser('~')
        if not self.navigate(initial):
            self.navigate(os.getcwd())
        self.filename.set(options.get('initialfile') or '')

    def combo(self,parent,var,values,width=18):
        prefix=f'ImgSealDialog{id(self)}.TCombobox'
        style=ttk.Style(self)
        style.configure(prefix,fieldbackground=self.colors['field'],background=self.colors['panel2'],foreground=self.colors['text'],arrowcolor=self.colors['muted'],padding=6)
        style.map(prefix,fieldbackground=[('readonly',self.colors['field'])],foreground=[('readonly',self.colors['text'])],selectbackground=[('readonly',self.colors['field'])],selectforeground=[('readonly',self.colors['text'])])
        combo=ttk.Combobox(parent,textvariable=var,values=values,state='readonly',width=width,style=prefix,font=self.font)
        # Configure this combobox's popup directly, without changing app defaults.
        popup=combo.tk.call('ttk::combobox::PopdownWindow',str(combo))
        combo.tk.call(str(popup)+'.f.l','configure','-background',self.colors['field'],'-foreground',self.colors['text'],
            '-selectbackground',self.colors['selection'],'-selectforeground',self.colors['text'],'-font',self.font)
        return combo

    def _filter_labels(self):
        return [str(item[0])+' ('+' '.join(_patterns(item[1]))+')' for item in self.filetypes]

    def _matches(self,name):
        try:
            index=self._filter_labels().index(self.filter_value.get())
        except ValueError:
            index=0
        return any(pattern in ('*','*.*') or fnmatch.fnmatchcase(name.casefold(),pattern.casefold())
                   for pattern in _patterns(self.filetypes[index][1]))

    def _absolute(self,path):
        path=os.path.expanduser(os.path.expandvars(str(path)))
        return os.path.abspath(path if os.path.isabs(path) else os.path.join(self.directory or os.getcwd(),path))

    def navigate(self,path,remember=True):
        target=self._absolute(path)
        try:
            with os.scandir(target) as listing:
                rows=[]
                for entry in listing:
                    try:
                        directory=entry.is_dir()
                        if self.mode=='directory' and not directory:
                            continue
                        if not directory and not self._matches(entry.name):
                            continue
                        stat=entry.stat()
                        rows.append((not directory,entry.name.casefold(),entry.name,entry.path,directory,stat.st_size,stat.st_mtime))
                    except OSError:
                        # One inaccessible child must not hide the whole directory.
                        continue
        except (OSError,ValueError) as error:
            self.error('无法打开该位置：'+str(error))
            self.location.set(self.directory)
            return False
        if remember and self.directory and target!=self.directory:
            self.history.append(self.directory)
        self.directory=target;self.location.set(target)
        drive=os.path.splitdrive(target)[0]
        if drive:self.drive.set(drive+'\\')
        self.filename.set('');self._selected_display=''
        self.tree.delete(*self.tree.get_children());self.entries.clear()
        for index,row in enumerate(sorted(rows)):
            _,_,name,path,directory,size,modified=row
            iid=str(index);self.entries[iid]=(os.path.abspath(path),directory)
            size_text='文件夹' if directory else (f'{size/1048576:.1f} MB' if size>=1048576 else f'{size/1024:.1f} KB')
            try:
                modified_text=datetime.datetime.fromtimestamp(modified).strftime('%Y-%m-%d %H:%M')
            except (ValueError,OverflowError,OSError):
                modified_text='—'
            self.tree.insert('','end',iid=iid,text=name,values=(size_text,modified_text))
        self.status_label.configure(fg=self.colors['muted'])
        self.status.set(f'{len(rows)} 项'+(' · 按住 Ctrl 或 Shift 可多选' if self.multiple else ''))
        return True

    def back(self):
        if self.history:
            self.navigate(self.history.pop(),remember=False)

    def up(self):
        self.navigate(os.path.dirname(self.directory))

    def _selected(self,event=None):
        selected=[self.entries[i] for i in self.tree.selection() if i in self.entries]
        names=[os.path.basename(path) for path,directory in selected if self.mode=='directory' or not directory]
        if self.multiple:
            display=self.tk.call('list',*names)
            # tkinter can return a Python tuple for Tcl lists.
            display=tk._join(display) if isinstance(display,tuple) else str(display)
        else:
            display=names[0] if names else ''
        self._selected_display=display
        self.filename.set(display)

    def _double_click(self,event):
        item=self.tree.identify_row(event.y)
        if item:
            self.tree.selection_set(item)
            self._activate_selected()
        return 'break'

    def _activate_selected(self):
        selected=self.tree.selection()
        if selected and selected[0] in self.entries and self.entries[selected[0]][1]:
            self.navigate(self.entries[selected[0]][0])
        else:
            self.accept()

    def new_folder(self):
        name=askstring('新建文件夹','文件夹名称：',parent=self)
        if name is None:
            return
        name=name.strip()
        if not name or name in ('.','..') or '/' in name or '\\' in name:
            self.error('请填写有效的单个文件夹名称。')
            return
        try:
            path=os.path.join(self.directory,name)
            os.mkdir(path)
            self.navigate(path)
        except (OSError,ValueError) as error:
            self.error('无法创建文件夹：'+str(error))

    def accept(self):
        typed=self.filename.get()
        if not typed.strip():
            typed=''
        if not self.multiple and len(typed)>=2 and typed.startswith('"') and typed.endswith('"'):
            typed=typed[1:-1]
        if self.mode=='directory':
            path=self._absolute(typed) if typed else self.directory
            if not os.path.isdir(path):
                self.error('请选择已存在的文件夹。');return
            self.close(path);return
        selected=[self.entries[i] for i in self.tree.selection() if i in self.entries]
        if self.multiple and selected and typed==self._selected_display:
            paths=[p for p,isdir in selected if not isdir]
        elif self.multiple:
            try:
                # Keep Windows backslashes literal when users paste quoted
                # absolute paths; Tcl list parsing would interpret e.g. \n.
                names=shlex.split(typed,posix=False)
                paths=[self._absolute(p[1:-1] if p.startswith('"') and p.endswith('"') else p) for p in names]
            except ValueError:
                self.error('多个文件名请分别用双引号包裹。');return
        else:
            paths=[self._absolute(typed)] if typed else []
        if not paths:
            if len(selected)==1 and selected[0][1]:
                self.navigate(selected[0][0]);return
            self.error('请选择文件，或输入文件名。');return
        if len(paths)==1 and os.path.isdir(paths[0]):
            self.navigate(paths[0]);return
        if self.mode=='open':
            if any(not os.path.isfile(path) for path in paths):
                self.error('所选文件不存在，或不是可打开的文件。');return
            self.close(tuple(paths) if self.multiple else paths[0]);return
        path=paths[0]
        extension=str(self.options.get('defaultextension') or '')
        if extension and not os.path.splitext(os.path.basename(path))[1]:
            path+=extension if extension.startswith('.') else '.'+extension
        if not os.path.isdir(os.path.dirname(path)):
            self.error('保存位置不存在，请先选择文件夹。');return
        if any(ord(c)<32 for c in os.path.basename(path)) or (os.name=='nt' and re.search(r'[<>:"|?*]',os.path.basename(path))):
            self.error('文件名含有不可用字符，请修改后重试。');return
        if os.name=='nt' and (os.path.basename(path).endswith((' ','.')) or
                re.fullmatch(r'(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?',os.path.basename(path),re.IGNORECASE)):
            self.error('此名称由 Windows 保留，请使用其他文件名。');return
        if os.path.exists(path) and self.options.get('confirmoverwrite',True):
            if not askyesno('替换已有文件？','此位置已有同名文件，是否覆盖？\n\n'+path,parent=self,default='no'):
                return
        self.close(path)

    def cancel(self):
        self.close(() if self.multiple else '')


def askopenfilename(**options):
    return _FileDialog('open',**options).run()


def askopenfilenames(**options):
    options.pop('multiple',None)
    return _FileDialog('open',multiple=True,**options).run()


def asksaveasfilename(**options):
    return _FileDialog('save',**options).run()


def askdirectory(**options):
    return _FileDialog('directory',**options).run()
