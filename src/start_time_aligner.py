from __future__ import annotations
from dataclasses import dataclass
from .vad_utils import detect_speech_regions
@dataclass
class StartTimeAdjustment:
 row_id:int
 old_start_ms:int
 new_start_ms:int
 shift_ms:int
 text_preview:str

def analyze_start_times(timeline,wav_path,max_shift_ms=1500,min_shift_ms=120,lead_in_ms=60):
 regions=detect_speech_regions(wav_path); adjustments=[]
 for seg in timeline:
  start,end=int(seg['start_ms']),int(seg['end_ms']); onset=next((max(start,a) for a,b in regions if b>start and a<end),None)
  if onset is None:continue
  shift=onset-start
  new=max(start,onset-int(lead_in_ms))
  if shift>=min_shift_ms and shift<=max_shift_ms and end-new>=400 and new>start:
   adjustments.append(StartTimeAdjustment(int(seg['id']),start,new,new-start, str(seg.get('source_text',''))[:80]))
 return adjustments

def apply_start_time_adjustments(timeline,adjustments,selected_row_ids=None):
 ids=None if selected_row_ids is None else set(selected_row_ids)
 changes={a.row_id:a.new_start_ms for a in adjustments if ids is None or a.row_id in ids}
 for seg in timeline:
  if int(seg['id']) in changes:seg['start_ms']=int(changes[int(seg['id'])])
 # Keep TTS clips: shifting the slot does not alter generated speech content.
 return timeline
