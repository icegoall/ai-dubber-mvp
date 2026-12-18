from __future__ import annotations
from pathlib import Path
from .audio_mixer import probe_duration

def check_ready_to_render(timeline, video_path, max_tts_speed=1.5):
    issues=[]
    def add(severity,row_id,message): issues.append({'severity':severity,'row_id':row_id,'message':message})
    if not Path(video_path).is_file(): add('error',None,'Video file is missing')
    if not timeline: add('error',None,'Timeline is empty')
    prev=None
    for seg in timeline:
        rid=seg.get('id')
        if not str(seg.get('target_text','')).strip() and not seg.get('keep_original'): add('error',rid,'Khmer translation is empty')
        clip=Path(seg.get('tts_path',''))
        if not seg.get('keep_original') and (not seg.get('tts_path') or not clip.is_file()): add('error',rid,'TTS clip is missing')
        start,end=int(seg.get('start_ms',0)),int(seg.get('end_ms',0))
        if end<=start: add('error',rid,'Invalid timing: end must be after start')
        if prev and start < int(prev['end_ms']): add('error',rid,f"Overlaps row {prev.get('id')}")
        if clip.is_file() and end>start:
            factor=probe_duration(clip)/((end-start)/1000)
            if factor>float(max_tts_speed): add('warning',rid,f'TTS requires {factor:.2f}x speed, above the {float(max_tts_speed):.2f}x limit; shorten the Khmer line')
        prev=seg
    return issues
