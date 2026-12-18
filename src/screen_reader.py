from __future__ import annotations
import difflib, importlib.util, json, re, shutil, subprocess
from collections import Counter
from pathlib import Path
from typing import Any
from .timeline import new_segment
from .app_settings import resolve_ffmpeg_binaries
from .proc import text_kwargs

FFMPEG,FFPROBE=resolve_ffmpeg_binaries()
DEFAULT_ROI=(0.05,0.72,0.90,0.25)
def ocr_backend_name():
 return 'rapidocr' if any(importlib.util.find_spec(n) is not None for n in ('rapidocr','rapidocr_onnxruntime')) else 'unavailable'
def _run(args):
 r=subprocess.run(args,**text_kwargs())
 if r.returncode:raise RuntimeError(f"FFmpeg helper failed: {r.stderr.strip()}")
 return r
def _probe(video):
 data=json.loads(_run([FFPROBE,'-v','error','-show_entries','format=duration:stream=width,height','-of','json',str(video)]).stdout)
 stream=next(s for s in data['streams'] if 'width' in s)
 return float(data['format']['duration']),int(stream['width']),int(stream['height'])
def extract_preview_frame(video_path,time_ms,out_image_path):
 out=Path(out_image_path);out.parent.mkdir(parents=True,exist_ok=True)
 _run([FFMPEG,'-y','-ss',f'{max(0,int(time_ms))/1000:.3f}','-i',str(video_path),'-frames:v','1',str(out)])
 return out
def _crop_expr(roi):
 x,y,w,h=map(float,roi)
 return f"crop=iw*{w:.8f}:ih*{h:.8f}:iw*{x:.8f}:ih*{y:.8f}"
def sample_roi_frames(video_path,work_dir,fps=2.0,roi=DEFAULT_ROI):
 if fps<=0:raise ValueError('fps must be positive')
 root=Path(work_dir)/'ocr_frames';root.mkdir(parents=True,exist_ok=True)
 for old in root.glob('frame_*.jpg'):old.unlink()
 _run([FFMPEG,'-y','-i',str(video_path),'-vf',f"fps={float(fps):g},{_crop_expr(roi)}",'-q:v','3',str(root/'frame_%06d.jpg')])
 return [(round((i-1)*1000/float(fps)),p) for i,p in enumerate(sorted(root.glob('frame_*.jpg')),1)]
_ENGINE=None
def _engine():
 # Building RapidOCR loads three ONNX models, so create it once and reuse it for every frame.
 global _ENGINE
 if _ENGINE is None:
  try:from rapidocr_onnxruntime import RapidOCR
  except ImportError:from rapidocr import RapidOCR
  _ENGINE=RapidOCR()
 return _ENGINE
def _rapid_ocr(image_path):
 result=_engine()(str(image_path))
 if hasattr(result,'txts'):
  # rapidocr >= 3 returns an object with parallel txts/boxes/scores sequences.
  txts=list(result.txts) if result.txts is not None else []
  boxes=[b.tolist() if hasattr(b,'tolist') else b for b in (result.boxes if result.boxes is not None else [])]
  return ' '.join(map(str,txts)),boxes
 # rapidocr-onnxruntime 1.x returns (list of [polygon, text, score], timings).
 result=result[0] if isinstance(result,tuple) else result
 if not result:return '',[]
 lines=[];boxes=[]
 for item in result:
  if len(item)>=2:boxes.append(item[0]);lines.append(str(item[1]))
 return ' '.join(lines),boxes
def _ocr_result(ocr_fn,path):
 result=(ocr_fn or _rapid_ocr)(path)
 if isinstance(result,tuple) and len(result)>=2:return str(result[0] or ''),result[1] or []
 if isinstance(result,str):return result,[]
 # RapidOCR raw result list: [polygon, text, score].
 if isinstance(result,list):
  lines=[]; boxes=[]
  for item in result:
   if isinstance(item,(tuple,list)) and len(item)>=2:boxes.append(item[0]);lines.append(str(item[1]))
  return ' '.join(lines),boxes
 return str(result or ''),[]
def _clean(text):return ' '.join(str(text).split()).strip()
# Captions are Chinese dialogue. Logos, shop signs, adverts and phone numbers also appear
# in the frame, so drop lines that look like signage instead of speech. Only strings no
# speaker would say are listed here: words like 扫码 or 优惠 do appear in real dialogue
# ("你这个还没办法扫码。"), so they must stay.
_NOISE_HINTS=('http','www.','.com','.cn','@','关注','点赞','订阅','广告','微信','淘宝',
              '拼多多','抖音','快手','联系电话')
_PHONE_RE=re.compile(r'(?:1[3-9]\d{9}|\d{3,4}[-\s]\d{7,8}|400[-\s]?\d{3}[-\s]?\d{4})')
_HANDLE_RE=re.compile(r'^[A-Za-z0-9_.\-]*(?:id|vx|wx|qq)[:：]?\s*[A-Za-z0-9_.\-]+$',re.IGNORECASE)
_LATIN_ONLY_RE=re.compile(r'^[A-Za-z0-9\s.,!?\'"()\-+/&%#*]+$')
# A price is signage when it is the whole line; "这个100元" is still spoken dialogue.
_PRICE_RE=re.compile(r'[¥$€￥]\s*\d|\d+\s*元|\d+\s*折|\d+\.\d+')
# A bare promo imperative ("扫码下单", "立即抢购") is an overlay, not a spoken line;
# the same word inside a sentence ("你这个还没办法扫码。") is dialogue.
_PROMO_RE=re.compile(r'^(?:扫码|立即|马上|点击|赶快|速来)?(?:下单|购买|抢购|领取|关注|进店|咨询)$')
def _looks_like_caption(text):
 text=_clean(text)
 if not text:return False
 low=text.lower()
 if any(h in low for h in _NOISE_HINTS):return False
 # A bare phone number, price or handle is signage, not spoken dialogue.
 if re.fullmatch(r'[\d\s\-+()（）*#.]{6,}',text):return False
 if _PHONE_RE.search(text) or _HANDLE_RE.match(text):return False
 # Latin-only UI chrome ("KFC", "www…", "SALE 50%") is never caption dialogue.
 if _LATIN_ONLY_RE.match(text):return False
 digits=sum(ch.isdigit() for ch in text)
 if digits and digits/len(text)>0.5:return False
 han=sum('\u4e00'<=ch<='\u9fff' for ch in text)
 if _PRICE_RE.search(text) and han<=2:return False
 if han<=6 and _PROMO_RE.match(text.replace(' ','')):return False
 # Require Chinese text so Latin-only UI chrome is ignored.
 return han>=2
def _boxes_union(boxes):
 pts=[]
 for box in boxes or []:
  try:
   if isinstance(box,dict):
    vals=[box.get(k) for k in ('x1','y1','x2','y2')]; x1,y1,x2,y2=map(float,vals)
   else:
    flat=[p for point in box for p in point] if box and isinstance(box[0],(list,tuple)) else list(box)
    xs=flat[0::2];ys=flat[1::2];x1,y1,x2,y2=min(xs),min(ys),max(xs),max(ys)
   pts.append((x1,y1,x2,y2))
  except (TypeError,ValueError,IndexError):continue
 if not pts:return None
 return min(x[0] for x in pts),min(x[1] for x in pts),max(x[2] for x in pts),max(x[3] for x in pts)
def detect_subtitle_region(video_path,work_dir,sample_count=8,ocr_fn=None):
 if ocr_fn is None and ocr_backend_name()=='unavailable':return DEFAULT_ROI
 duration,width,height=_probe(video_path); sample_count=max(1,int(sample_count)); root=Path(work_dir)/'ocr_region_samples';root.mkdir(parents=True,exist_ok=True); boxes=[]
 for i in range(sample_count):
  t=round((i+.5)*duration*1000/sample_count); image=root/f'frame_{i+1:03d}.jpg';extract_preview_frame(video_path,t,image)
  _text,found=_ocr_result(ocr_fn,image); union=_boxes_union(found)
  if union and (union[1]+union[3])/2>=height*.5:boxes.append(union)
 if not boxes:return DEFAULT_ROI
 x1,y1,x2,y2=min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes)
 padx=max(12,(x2-x1)*.08);pady=max(8,(y2-y1)*.25)
 left=max(0,x1-padx);top=max(0,y1-pady);right=min(width,x2+padx);bottom=min(height,y2+pady)
 return (left/width,top/height,(right-left)/width,(bottom-top)/height)
def read_screen_subtitles(video_path,work_dir,fps=2.0,roi=DEFAULT_ROI,similarity_threshold=.80,min_duration_ms=300,default_speaker='M',ocr_fn=None,translate=False,series_profile=None,translate_fn=None,on_progress=None):
 if ocr_fn is None and ocr_backend_name()=='unavailable':raise RuntimeError('RapidOCR is not installed. Install it with: pip install rapidocr-onnxruntime')
 frames=sample_roi_frames(video_path,work_dir,fps,roi); observed=[]
 for index,(time,path) in enumerate(frames):
  text,_boxes=_ocr_result(ocr_fn,path);text=_clean(text)
  if text and _looks_like_caption(text):observed.append((time,text))
  if on_progress:
   try:on_progress(index+1,len(frames))
   except TypeError:on_progress(round((index+1)*100/max(1,len(frames))))
 # Consecutive OCR samples with similar text form a subtitle event.
 groups=[]
 for time,text in observed:
  if groups and time-groups[-1][-1][0] <= round(1000/fps*1.5) and difflib.SequenceMatcher(None,groups[-1][-1][1].lower(),text.lower()).ratio()>=similarity_threshold:
   groups[-1].append((time,text))
  else:groups.append([(time,text)])
 segments=[]; frame_duration=round(1000/fps)
 for group in groups:
  start=group[0][0];end=group[-1][0]+frame_duration
  if end-start<min_duration_ms:continue
  counts=Counter(t for _,t in group)
  text=max(counts,key=lambda s:(counts[s],sum(ch.isalnum() for ch in s),len(s)))
  seg=new_segment(len(segments)+1,start,end,default_speaker,text);seg['source_kind']='ocr';seg['keep_original']=False;segments.append(seg)
 if translate and segments:
  if translate_fn is None:
   from .translator import translate_segments
   translate_fn=translate_segments
  try:params=__import__('inspect').signature(translate_fn).parameters
  except (TypeError,ValueError):params={}
  # A Read Screen pass is a one-off preview timeline, so it must not write over the
  # app-wide translation checkpoint the main pipeline resumes from.
  extra={}
  if 'series_profile' in params:extra['series_profile']=series_profile
  if 'checkpoint_path' in params:extra['checkpoint_path']=None
  translate_fn(segments,**extra)
 return {'segments':segments,'detected_roi':tuple(map(float,roi)),'frames_processed':len(frames)}
