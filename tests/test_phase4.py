from __future__ import annotations
import tempfile,unittest
from pathlib import Path
from src.series_profile import save_series,load_series,delete_series,apply_glossary_postprocess,format_glossary_prompt
from src.batch_runner import scan_episodes,run_batch

class Phase4BackendTests(unittest.TestCase):
 def test_series_crud_and_glossary(self):
  with tempfile.TemporaryDirectory() as td:
   data={'name':'My Drama','glossary':[{'source_term':'Lin Feng','target_khmer':'លីន ហ្វឹង','forbidden_variants':['លីន ហេង','លីន ហ្វុង'],'note':'Lead'}]}
   path=save_series('My Drama',data,td); self.assertEqual(load_series('my_drama',td),data)
   self.assertEqual(apply_glossary_postprocess('លីន ហេង met លីន ហ្វុង',data),'លីន ហ្វឹង met លីន ហ្វឹង')
   self.assertIn('Lin Feng',format_glossary_prompt(data)); delete_series('my drama',td); self.assertFalse(path.exists())
 def test_natural_sort_and_srt_pairing(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td)
   for n in ('ep10.mkv','ep2.mp4','ep1.mov'): (root/n).touch()
   (root/'ep2.srt').write_text('sample',encoding='utf-8')
   episodes=scan_episodes(root); self.assertEqual([e['stem'] for e in episodes],['ep1','ep2','ep10']); self.assertIsNone(episodes[0]['srt']); self.assertEqual(episodes[1]['srt'].name,'ep2.srt')
 def test_batch_isolation_skip_and_failure_isolation(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td); inp=root/'in'; inp.mkdir(); out=root/'out'; scratch=root/'temp'/'batch'
   for n in ('ep1.mp4','ep2.mp4'):(inp/n).touch()
   calls=[]
   def fake(ep,target,workspace,preset,series):
    calls.append(ep['stem']); workspace.mkdir(parents=True,exist_ok=True); (workspace/'timeline.json').write_text(ep['stem']);
    if ep['stem']=='ep1':raise RuntimeError('synthetic error')
    target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(b'ok'); return target
   results=run_batch(inp,out,skip_existing=True,max_retries=0,temp_root=scratch,pipeline_runner=fake)
   self.assertEqual([r['status'] for r in results],['Failed','Completed']); self.assertTrue((scratch/'ep1'/'timeline.json').exists()); self.assertTrue((scratch/'ep2'/'timeline.json').exists())
   calls.clear(); results=run_batch(inp,out,skip_existing=True,max_retries=0,temp_root=scratch,pipeline_runner=fake)
   self.assertEqual(results[0]['status'],'Failed'); self.assertEqual(results[1]['status'],'Skipped'); self.assertEqual(calls,['ep1'])
if __name__=='__main__':unittest.main(verbosity=2)
