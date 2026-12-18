"""Project files and Project Presets (folders, safe names, portable export/import)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .atomic_io import atomic_write_json

DEFAULT_PRESETS = Path('presets')
PRESET_FORMAT = 'ai-dubber-preset'
PRESET_VERSION = 1
EXPORT_SUFFIXES = ('.dd', '.json')
MAX_PRESET_BYTES = 1_000_000
# The settings a preset carries between episodes of one series.
PRESET_KEYS = ('mix_config', 'subtitle_style', 'cover_box', 'default_voice',
               'separation_mode', 'tts_engine', 'output_folder')

_RESERVED = {'con', 'prn', 'aux', 'nul', *(f'com{i}' for i in range(1, 10)), *(f'lpt{i}' for i in range(1, 10))}
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class PresetError(ValueError):
    """A preset name, folder or file that cannot be used safely."""


def save_project(path, data):
    atomic_write_json(path, data)


def load_project(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def clean_part(part: object) -> str:
    """Validate one file-name part (a preset or folder name) for Windows and the file system."""
    value = str(part).strip()
    if not value:
        raise PresetError('Name cannot be empty')
    if value in ('.', '..') or _BAD_CHARS.search(value):
        raise PresetError(f'"{value}" contains characters that cannot be used in a file name')
    if value.endswith('.') or value.split('.')[0].lower() in _RESERVED:
        raise PresetError(f'"{value}" is not a valid file name on Windows')
    if len(value) > 80:
        raise PresetError('Name is longer than 80 characters')
    return value


def _split(name: str) -> tuple[str, str]:
    parts = str(name).split('/')
    if len(parts) > 2:
        raise PresetError('Presets can sit in one folder level only (folder/name)')
    leaf = clean_part(parts[-1])
    folder = clean_part(parts[0]) if len(parts) == 2 else ''
    return folder, leaf


def _preset_path(name: str, presets_dir) -> Path:
    root = Path(presets_dir)
    folder, leaf = _split(name)
    path = (root / folder / f'{leaf}.json') if folder else (root / f'{leaf}.json')
    if root.resolve() not in path.resolve().parents:
        raise PresetError('Preset path escapes the presets folder')
    return path


def save_preset(name, data, presets_dir=DEFAULT_PRESETS):
    path = _preset_path(name, presets_dir)
    atomic_write_json(path, data)
    return path


def load_preset(name, presets_dir=DEFAULT_PRESETS):
    return json.loads(_preset_path(name, presets_dir).read_text(encoding='utf-8'))


def delete_preset(name, presets_dir=DEFAULT_PRESETS):
    _preset_path(name, presets_dir).unlink()


def list_presets(presets_dir=DEFAULT_PRESETS):
    """Preset names, with presets inside a folder listed as ``folder/name``."""
    root = Path(presets_dir)
    if not root.exists():
        return []
    names = [p.stem for p in root.glob('*.json') if p.is_file()]
    for folder in list_preset_folders(root):
        names += [f'{folder}/{p.stem}' for p in (root / folder).glob('*.json') if p.is_file()]
    return sorted(names, key=str.lower)


def list_preset_folders(presets_dir=DEFAULT_PRESETS):
    root = Path(presets_dir)
    return sorted((p.name for p in root.iterdir() if p.is_dir()), key=str.lower) if root.exists() else []


def create_preset_folder(name, presets_dir=DEFAULT_PRESETS):
    folder = clean_part(name)
    (Path(presets_dir) / folder).mkdir(parents=True, exist_ok=True)
    return folder


def delete_preset_folder(name, presets_dir=DEFAULT_PRESETS):
    folder = Path(presets_dir) / clean_part(name)
    if any(folder.iterdir()):
        raise PresetError('Move or delete the presets inside this folder first')
    folder.rmdir()


def move_preset(name, folder, presets_dir=DEFAULT_PRESETS):
    """Move a preset into ``folder`` ('' means the top level); never overwrites."""
    source = _preset_path(name, presets_dir)
    leaf = _split(name)[1]
    new_name = f'{clean_part(folder)}/{leaf}' if folder else leaf
    target = _preset_path(new_name, presets_dir)
    if target == source:
        return new_name
    if target.exists():
        raise PresetError(f'"{new_name}" already exists')
    target.parent.mkdir(parents=True, exist_ok=True)
    source.replace(target)
    return new_name


def export_preset(name, dest, presets_dir=DEFAULT_PRESETS):
    """Write a portable preset file (.dd or .json) that can be imported on another PC."""
    dest = Path(dest)
    if dest.suffix.lower() not in EXPORT_SUFFIXES:
        dest = dest.with_name(dest.name + '.dd')
    leaf = _split(name)[1]
    atomic_write_json(dest, {'format': PRESET_FORMAT, 'version': PRESET_VERSION, 'name': leaf,
                             'preset': load_preset(name, presets_dir)})
    return dest


def _unique_name(leaf, folder, presets_dir):
    base, n = leaf, 1
    while _preset_path(f'{folder}/{leaf}' if folder else leaf, presets_dir).exists():
        n += 1
        leaf = f'{base} ({n})'
    return f'{folder}/{leaf}' if folder else leaf


def import_preset(source, presets_dir=DEFAULT_PRESETS, folder=''):
    """Import an exported file; returns ``(name, ignored_keys)``. Existing presets are never overwritten."""
    path = Path(source)
    if path.stat().st_size > MAX_PRESET_BYTES:
        raise PresetError('File is too large to be a preset')
    try:
        raw = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise PresetError(f'Not a valid preset file: {exc}') from exc
    if not isinstance(raw, dict):
        raise PresetError('Not a valid preset file')
    if raw.get('format') == PRESET_FORMAT:
        if int(raw.get('version', 0)) > PRESET_VERSION:
            raise PresetError('This preset was made by a newer version of the app')
        data, leaf = raw.get('preset'), raw.get('name') or path.stem
    else:
        data, leaf = raw, path.stem
    if not isinstance(data, dict):
        raise PresetError('Preset contents are missing')
    kept = {key: value for key, value in data.items() if key in PRESET_KEYS}
    if not kept:
        raise PresetError('No preset settings found in this file')
    leaf = _BAD_CHARS.sub('_', str(leaf)).strip().rstrip('.') or 'imported'
    try:
        leaf = clean_part(leaf)
    except PresetError:
        leaf = 'imported'
    name = _unique_name(leaf, clean_part(folder) if folder else '', presets_dir)
    save_preset(name, kept, presets_dir)
    return name, sorted(set(data) - set(kept))
