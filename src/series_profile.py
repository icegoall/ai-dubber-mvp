from __future__ import annotations
import json,re
from pathlib import Path
from .atomic_io import atomic_write_json
DEFAULT_SERIES=Path('series')

def _slug(value):
    slug=re.sub(r'[^a-z0-9]+','_',str(value).lower()).strip('_')
    if not slug: raise ValueError('Series name must contain letters or numbers')
    return slug

def list_series(series_dir=DEFAULT_SERIES):
    root=Path(series_dir); return sorted(p.name[:-12] for p in root.glob('*.series.json')) if root.exists() else []

def load_series(name,series_dir=DEFAULT_SERIES):
    p=Path(name); path=p if p.is_file() else Path(series_dir)/f'{_slug(name)}.series.json'
    return json.loads(path.read_text(encoding='utf-8'))

def save_series(name,profile=None,series_dir=DEFAULT_SERIES):
    if profile is None: profile=name; name=profile.get('name','series')
    data=dict(profile); data.setdefault('name',str(name)); root=Path(series_dir); root.mkdir(parents=True,exist_ok=True)
    path=root/f'{_slug(name)}.series.json'; atomic_write_json(path,data); return path

def delete_series(name,series_dir=DEFAULT_SERIES):
    path=Path(series_dir)/f'{_slug(name)}.series.json'; path.unlink()

def format_glossary_prompt(profile):
    entries=profile.get('glossary',[]) if profile else []
    if not entries:return ''
    lines=['Series glossary — use the exact Khmer spellings below consistently:']
    for e in entries:
        variants=', '.join(e.get('forbidden_variants',[]))
        line=f"- {e.get('source_term','')} → {e.get('target_khmer','')}"
        if variants:line+=f"; never use: {variants}"
        if e.get('note'):line+=f" ({e['note']})"
        lines.append(line)
    return '\n'.join(lines)

def apply_glossary_postprocess(text,profile):
    result=text
    entries=sorted(profile.get('glossary',[]) if profile else [],key=lambda e:max((len(v) for v in e.get('forbidden_variants',[])),default=0),reverse=True)
    for entry in entries:
        for variant in entry.get('forbidden_variants',[]):
            if variant:result=result.replace(variant,entry.get('target_khmer',''))
    return result
