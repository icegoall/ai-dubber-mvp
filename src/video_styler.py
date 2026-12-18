from __future__ import annotations
from pathlib import Path


def _wrap_khmer(text, max_chars):
    """Wrap Khmer subtitle text at spaces so long lines stay inside portrait video."""
    wrapped = []
    for paragraph in str(text or '').splitlines() or ['']:
        line = ''
        import unicodedata
        words = []
        for token in paragraph.split():
            while len(token)>max_chars:
                cut=max_chars
                while cut<len(token) and (unicodedata.category(token[cut]).startswith('M') or token[cut-1]=='្'):
                    cut+=1
                words.append(token[:cut])
                token=token[cut:]
            if token:
                words.append(token)
        for word in words:
            if line and len(line) + 1 + len(word) > max_chars:
                wrapped.append(line)
                line = word
            else:
                line = (line + ' ' + word).strip()
        if line:
            wrapped.append(line)
    return '\n'.join(wrapped)


def caption_region(cover_box):
    """The normalized rectangle shared by the blur and Khmer subtitle positions."""
    x, y, w, h = (float(cover_box[key]) for key in ("x", "y", "w", "h"))
    if not (0 <= x < 1 and 0 <= y < 1 and w > 0 and h > 0):
        raise ValueError("Set a non-empty caption blur area in Visuals & Subtitles.")
    return x, y, min(w, 1 - x), min(h, 1 - y)


def make_ass(timeline, path='temp/subtitles.ass', *, font='Leelawadee UI', font_size=24, color='&H00FFFFFF', outline=2, shadow=0, margin_v=10, play_res=(1920,1080), caption_box=None):
    p=Path(path); p.parent.mkdir(parents=True,exist_ok=True)
    lines=['[Script Info]','ScriptType: v4.00+',f'PlayResX: {int(play_res[0])}',f'PlayResY: {int(play_res[1])}','WrapStyle: 2','[V4+ Styles]','Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding',f'Style: Default,{font},{font_size},{color},&H000000FF,&H00000000,&H80000000,0,0,1,{outline},{shadow},2,40,40,{int(margin_v)},1','[Events]','Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text']
    def ts(ms):
        cs=max(0,int(ms)//10); return f'{cs//360000:01d}:{(cs//6000)%60:02d}:{(cs//100)%60:02d}.{cs%100:02d}'
    placement = ""
    wrap_pixels = int(play_res[0]) - 80
    if caption_box and caption_box.get("enabled"):
        x, y, w, h = caption_region(caption_box)
        cx, cy = round((x + w / 2) * play_res[0]), round((y + h / 2) * play_res[1])
        placement = rf"{{\an5\pos({cx},{cy})}}"
        wrap_pixels = play_res[0] * w - 12
    for s in timeline:
        if s.get('keep_original'):
            continue
        text=str(s.get('target_text',''))
        if any('\u1780' <= char <= '\u17ff' for char in text):
            width=max(4,min(32,int(wrap_pixels/(max(1,int(font_size))*0.8))))
            text=_wrap_khmer(text,width)
        else:
            continue
        text=text.replace('{',r'\{').replace('}',r'\}').replace('\n',r'\N')
        lines.append(f"Dialogue: 0,{ts(s['start_ms'])},{ts(s['end_ms'])},Default,,0,0,0,,{placement}{text}")
    p.write_text('\n'.join(lines)+'\n',encoding='utf-8-sig'); return p

def build_video_filters(*, cover_box=None, subtitles_path=None, cover_mode='solid', color='black', opacity=1.0):
    filters=[]; graph_mode=False; current='[0:v]'
    if cover_box and cover_box.get('enabled'):
        x,y,w,h=caption_region(cover_box)
        if cover_mode=='solid': filters.append(f"[0:v]drawbox=x=iw*{x}:y=ih*{y}:w=iw*{w}:h=ih*{h}:color={color}@{opacity}:t=fill[covered]"); graph_mode=True; current='[covered]'
        else:
            crop=f"crop=iw*{w}:ih*{h}:iw*{x}:ih*{y}"
            # gblur is sigma-based, so it stays valid however small the cropped chroma plane
            # is; boxblur rejects a radius of 24 on a small crop ('must be >= 0 and < 16').
            effect='gblur=sigma=36:steps=3' if cover_mode=='blur' else 'scale=iw/20:ih/20:flags=neighbor,scale=iw*20:ih*20:flags=neighbor'
            filters.extend([f"[0:v]split[base][src]","[src]"+crop+f",{effect}[patch]",f"[base][patch]overlay=x=main_w*{x}:y=main_h*{y}[covered]"]); graph_mode=True; current='[covered]'
    if subtitles_path:
        raw=str(subtitles_path).replace('\\','/')
        if len(raw)>1 and raw[1]==':': raw=raw[0]+r'\:'+raw[2:]
        escaped=raw.replace("'",r"\'")
        filters.append(f"{current}ass='{escaped}'[vout]"); graph_mode=True
    if graph_mode:
        if not subtitles_path and filters[-1].endswith('[covered]'): filters[-1]=filters[-1][:-9]+'[vout]'
        return ';'.join(filters)
    return ''
