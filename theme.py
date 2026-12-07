# -*- coding: utf-8 -*-
"""Pillow-only theme configuration and rendering; no optional runtime dependencies."""
import copy
import hashlib
import io
import json
import math
import os
import random
import re
import tempfile
from functools import lru_cache
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

APP_DIR_NAME = 'ImgSeal'
DEFAULT = dict(name='Nocturne', bg_mode='gradient',
    bg_colors=['#080e1a', '#101d32', '#1d324b'], bg_image='',
    accent='#e4b863', on_accent='#151b27', text='#f2f6ff', muted='#a3b3ca',
    glass_tint='#ffffff', glass_alpha=.09, border_color='#c5d9f5', border_alpha=.18,
    field='#111e32', selection='#5178a4', danger='#ed8892',
    blur=24, dim=.25, grain=.018, radius=18, font_scale=1.0)
PRESETS = {
    'Nocturne': copy.deepcopy(DEFAULT),
    'Moonlight': dict(copy.deepcopy(DEFAULT), name='Moonlight', bg_colors=['#101725','#20364b','#36596d'],
        accent='#a9d7ee', field='#192b3b', selection='#497f99', glass_alpha=.12),
    'Rose': dict(copy.deepcopy(DEFAULT), name='Rose', bg_colors=['#1c111e','#352035','#573548'],
        accent='#efb4bd', field='#291b2b', selection='#8c526c', muted='#c9abba')}


def _color(value, fallback):
    if isinstance(value, str) and re.fullmatch(r'#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?', value.strip()):
        v = value.strip().lower()
        return '#' + ''.join(c * 2 for c in v[1:]) if len(v) == 4 else v
    return fallback


def _number(value, default, low, high):
    try:
        v = float(value)
        return max(low, min(high, v)) if math.isfinite(v) else default
    except (TypeError, ValueError, OverflowError):
        return default


def normalize(theme=None):
    src = theme if isinstance(theme, dict) else {}
    t = copy.deepcopy(DEFAULT)
    t.update(copy.deepcopy(src))
    colors = src.get('bg_colors', DEFAULT['bg_colors'])
    if isinstance(colors, str):
        colors = [colors]
    if not isinstance(colors, (tuple, list)):
        colors = []
    t['bg_colors'] = [_color(colors[i], DEFAULT['bg_colors'][i]) if i < len(colors)
                      else DEFAULT['bg_colors'][i] for i in range(3)]
    for key, default in DEFAULT.items():
        if isinstance(default, str) and default.startswith('#'):
            t[key] = _color(src.get(key), default)
    for key, lo, hi in [('glass_alpha',.04,.9),('blur',0,60),('dim',0,.8),
                        ('grain',0,.08),('border_alpha',0,1),('radius',8,28),('font_scale',.85,1.3)]:
        t[key] = _number(src.get(key, DEFAULT[key]), DEFAULT[key], lo, hi)
    t['radius'] = int(round(t['radius']))
    if t.get('bg_mode') not in ('solid','gradient','image'):
        t['bg_mode'] = 'gradient'
    t['bg_image'] = src.get('bg_image','') if isinstance(src.get('bg_image',''), str) else ''
    t['name'] = str(src.get('name') or 'Custom')[:100]
    return t


def config_dir():
    d = os.path.join(os.environ.get('APPDATA') or os.path.expanduser('~'), APP_DIR_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def theme_path():
    return os.path.join(config_dir(), 'theme.json')


def load():
    try:
        with open(theme_path(), encoding='utf-8-sig') as f:
            return normalize(json.load(f))
    except (OSError, ValueError, TypeError):
        return normalize(DEFAULT)


def _atomic_bytes(path, data):
    fd, temp = tempfile.mkstemp(prefix='.theme-', dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def save(theme):
    """Atomic save; errors propagate. Snapshot wallpaper so moving its source is safe."""
    t = normalize(theme)
    folder = config_dir()
    if t['bg_image'] and (t['bg_mode'] == 'image' or os.path.isfile(t['bg_image'])):
        with Image.open(t['bg_image']) as source:
            image = ImageOps.exif_transpose(source).convert('RGB')
            image.thumbnail((4096,4096), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            image.save(buffer, 'PNG')
        content = buffer.getvalue()
        path = os.path.join(folder, 'wallpaper-' + hashlib.sha256(content).hexdigest()[:20] + '.png')
        if not os.path.isfile(path):
            _atomic_bytes(path, content)
        t['bg_image'] = path
    _atomic_bytes(os.path.join(folder,'theme.json'),
                  json.dumps(t, ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8'))
    if isinstance(theme, dict):
        theme.clear()
        theme.update(t)
    return True


def _rgb(s):
    s = _color(s, '#000000')
    return tuple(int(s[i:i+2],16) for i in (1,3,5))


def _hex(rgb):
    return '#%02x%02x%02x' % tuple(max(0,min(255,int(v))) for v in rgb)


def mix(bottom, top, alpha):
    b, t = _rgb(bottom), _rgb(top)
    a = _number(alpha,0,0,1)
    return _hex([b[i]*(1-a)+t[i]*a for i in range(3)])


def panel_color(theme, bg_sample=None):
    t = normalize(theme)
    return mix(bg_sample or t['bg_colors'][1], t['glass_tint'], t['glass_alpha'])


def derive(theme):
    t = normalize(theme)
    bg = t['bg_colors'][0] if t['bg_mode']=='solid' else t['bg_colors'][1]
    p = mix(bg,t['glass_tint'],t['glass_alpha'])
    p2 = mix(bg,t['glass_tint'],min(.95,t['glass_alpha']*1.6))
    return dict(bg=bg,panel=p,panel2=p2,panel_hi=p2,field=t['field'],
        canvas=mix(t['bg_colors'][0],'#000000',.24),
        line=mix(p,t['border_color'],t['border_alpha']),
        line_hi=mix(p,t['border_color'],min(1,t['border_alpha']*1.8)),
        **{k:t[k] for k in ('text','muted','accent','on_accent','selection','danger')})


def _vertical_gradient(w,h,colors):
    stops = [_rgb(c) for c in colors]
    segments = len(stops)-1
    pixels = []
    for y in range(h):
        pos = y/max(1,h-1)*segments
        i = min(segments-1,int(pos))
        f = pos-i
        pixels.append(tuple(round(a+(b-a)*f) for a,b in zip(stops[i],stops[i+1])))
    strip = Image.new('RGB',(1,h))
    strip.putdata(pixels)
    return strip.resize((w,h),Image.Resampling.NEAREST)


@lru_cache(maxsize=1)
def _grain_tile():
    rng = random.Random(417)
    return bytes(rng.randrange(80,176) for _ in range(128*128))


def render_background(w,h,theme):
    t = normalize(theme)
    w,h = max(1,int(w)),max(1,int(h))
    base = None
    if t['bg_mode']=='image' and t['bg_image']:
        try:
            with Image.open(t['bg_image']) as source:
                base = ImageOps.fit(ImageOps.exif_transpose(source).convert('RGB'),(w,h),method=Image.Resampling.LANCZOS)
            if t['blur']:
                base = base.filter(ImageFilter.GaussianBlur(t['blur']))
            base = ImageEnhance.Brightness(base).enhance(1-t['dim'])
        except (OSError,ValueError,Image.DecompressionBombError):
            base = None
    if base is None:
        if t['bg_mode']=='solid':
            base = Image.new('RGB',(w,h),t['bg_colors'][0])
        else:
            base = _vertical_gradient(w,h,t['bg_colors'])
            overlay = Image.new('RGBA',(w,h))
            for color,alpha,cx,cy,ratio in [(t['muted'],.12,.9,.05,.95),(t['accent'],.055,.08,.75,.8)]:
                diameter = max(16,int(min(w,h)*ratio))
                mask = ImageOps.invert(Image.radial_gradient('L')).resize((diameter,diameter))
                mask = mask.point(lambda v:int(v*alpha))
                well = Image.new('RGBA',mask.size,color)
                well.putalpha(mask)
                overlay.alpha_composite(well,(int(w*cx)-diameter//2,int(h*cy)-diameter//2))
            base = Image.alpha_composite(base.convert('RGBA'),overlay).convert('RGB')
    if t['grain']:
        tile = Image.frombytes('L',(128,128),_grain_tile())
        noise = Image.new('L',(w,h))
        for y in range(0,h,128):
            for x in range(0,w,128):
                noise.paste(tile,(x,y))
        base = Image.blend(base,noise.convert('RGB'),t['grain'])
    return base.convert('RGBA')


def save_background_preview(path,w,h,theme):
    render_background(w,h,theme).convert('RGB').save(path,'PNG')
    return path
