"""Wave 1b backend: per-tab workspaces, tab manager, sessions and recent files."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.recent_files import add_recent, clear_recent, list_recent
from src.session_store import MAX_TABS, SessionError, build_session, load_session, save_session
from src.tab_manager import MAX_TABS as MAX_OPEN, TabManager
from src.workspace import Workspace, is_valid_rel, next_rel


def rows(n=2, prefix="temp"):
    return [{"id": i, "start_ms": i * 1000, "end_ms": i * 1000 + 800, "speaker": "M", "source_text": f"s{i}",
             "target_text": "សួស្តី", "tts_path": f"{prefix}/seg_{i:04d}.mp3"} for i in range(1, n + 1)]


class WorkspaceTests(unittest.TestCase):
    def test_valid_and_invalid_folders(self):
        for ok in ("temp", "temp/tabs/2", "temp/tabs/ab-3_x"):
            self.assertTrue(is_valid_rel(ok), ok)
        for bad in ("", "temp/", "../temp", "temp/tabs/../x", "temp/tabs/", "C:/temp", "/temp", "temp/other/2",
                    "temp/tabs/a/b", None, 5, "temp\\tabs\\2"):
            self.assertFalse(is_valid_rel(bad), bad)
        with self.assertRaises(ValueError):
            Workspace(Path("."), "../escape")

    def test_next_rel_fills_gaps(self):
        self.assertEqual(next_rel(set()), "temp")
        self.assertEqual(next_rel({"temp"}), "temp/tabs/2")
        self.assertEqual(next_rel({"temp", "temp/tabs/2", "temp/tabs/4"}), "temp/tabs/3")
        self.assertEqual(next_rel({"temp/tabs/2"}), "temp")

    def test_retarget_moves_clip_paths_and_keeps_extensions_and_unknown_paths(self):
        ws = Workspace(Path("."), "temp/tabs/3")
        data = rows(2)
        data[1]["tts_path"] = "temp/seg_0002.wav"
        data.append({"id": 3, "tts_path": ""})
        data.append({"id": 4, "tts_path": "D:/custom/voice.mp3"})
        ws.retarget(data)
        self.assertEqual([r["tts_path"] for r in data],
                         ["temp/tabs/3/seg_0001.mp3", "temp/tabs/3/seg_0002.wav", "temp/tabs/3/seg_0003.mp3", "D:/custom/voice.mp3"])

    def test_reset_only_deletes_inside_temp_tabs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tab_dir = root / "temp" / "tabs" / "2"
            tab_dir.mkdir(parents=True)
            (tab_dir / "seg_0001.mp3").write_bytes(b"x")
            shared = root / "temp"
            (shared / "timeline.json").write_text("[]", encoding="utf-8")
            self.assertTrue(Workspace(root, "temp/tabs/2").reset())
            self.assertFalse(tab_dir.exists())
            self.assertFalse(Workspace(root, "temp").reset())          # the shared folder is never removed
            self.assertTrue((shared / "timeline.json").exists())
            self.assertFalse(Workspace(root, "temp/tabs/9").reset())   # missing folder is a no-op


class TabManagerTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.m = TabManager(Path(self.td.name))

    def titles(self):
        return [t.title for t in self.m.tabs]

    def test_new_tabs_get_unique_folders_and_titles_and_become_active(self):
        self.m.add("Ep"); self.m.add("Ep"); self.m.add("Ep")
        self.assertEqual(self.titles(), ["Ep", "Ep (2)", "Ep (3)"])
        self.assertEqual([t.rel for t in self.m.tabs], ["temp", "temp/tabs/2", "temp/tabs/3"])
        self.assertEqual(self.m.active, 2)

    def test_a_clashing_requested_folder_is_replaced(self):
        self.m.add("a", rel="temp/tabs/5")
        self.assertEqual(self.m.add("b", rel="temp/tabs/5").rel, "temp")

    def test_close_keeps_the_same_tab_active_unless_it_was_the_one_closed(self):
        for i in range(4):
            self.m.add(f"T{i}")
        self.m.select(2)
        keep = self.m.current
        self.m.close(0)
        self.assertIs(self.m.current, keep)
        self.m.close(2)                                    # the last tab, while another stays active
        self.assertIs(self.m.current, keep)
        self.m.select(0)
        self.m.close(0)                                    # closing the active first tab
        self.assertEqual(self.m.active, 0)
        self.assertEqual(len(self.m), 1)
        self.m.close(0)
        self.assertEqual((len(self.m), self.m.active, self.m.current), (0, -1, None))

    def test_close_deletes_that_tabs_generated_files_only(self):
        a, b = self.m.add("A"), self.m.add("B")
        folder = Path(self.td.name) / b.rel
        folder.mkdir(parents=True)
        (folder / "seg_0001.mp3").write_bytes(b"x")
        shared = Path(self.td.name) / "temp"
        (shared / "keep.txt").write_text("k", encoding="utf-8")
        self.m.close(1)
        self.assertFalse(folder.exists())
        self.m.close(0)
        self.assertTrue((shared / "keep.txt").exists())

    def test_reordering_keeps_the_active_tab(self):
        for i in range(4):
            self.m.add(f"T{i}")
        self.m.select(1)
        active = self.m.current
        self.m.move(1, 3)
        self.assertEqual(self.titles(), ["T0", "T2", "T3", "T1"])
        self.assertIs(self.m.current, active)
        self.m.move(0, 99)
        self.m.move(-1, 0)
        self.assertEqual(self.titles(), ["T0", "T2", "T3", "T1"])

    def test_limits_and_bad_indexes(self):
        for i in range(MAX_OPEN):
            self.m.add(f"T{i}")
        with self.assertRaises(ValueError):
            self.m.add("one too many")
        with self.assertRaises(IndexError):
            self.m.close(99)
        with self.assertRaises(IndexError):
            self.m.select(-1)

    def test_snapshot_is_a_deep_copy(self):
        tab = self.m.add("A", segments=rows(2), settings={"output_name": "a.mp4"})
        snap = self.m.snapshot()
        tab.segments[0]["target_text"] = "changed"
        self.assertEqual(snap[0]["project"]["timeline"][0]["target_text"], "សួស្តី")
        self.assertEqual(snap[0]["project"]["output_name"], "a.mp4")

    def test_dirty_tabs_are_reported(self):
        a = self.m.add("A"); self.m.add("B")
        a.dirty = True
        self.assertEqual([t.title for t in self.m.any_dirty()], ["A"])


class SessionStoreTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.path = Path(self.td.name) / "work" / "series.dubsession.json"

    def tab(self, title="A", rel="temp", **kw):
        return {"title": title, "rel": rel, "blank": False, "project_path": None,
                "project": {"video_path": "", "timeline": rows(2)}, **kw}

    def test_round_trip_keeps_nine_tabs_order_and_active(self):
        tabs = [self.tab(f"Ep {i}", "temp" if i == 1 else f"temp/tabs/{i}") for i in range(1, 10)]
        save_session(self.path, tabs, 4)
        loaded, active = load_session(self.path)
        self.assertEqual((len(loaded), active), (9, 4))
        self.assertEqual([t["title"] for t in loaded], [f"Ep {i}" for i in range(1, 10)])
        self.assertEqual(loaded[3]["project"]["timeline"][0]["target_text"], "សួស្តី")

    def test_bad_or_duplicate_folders_are_reassigned_not_trusted(self):
        tabs = [self.tab("A", "temp"), self.tab("B", "temp"), self.tab("C", "../../Windows"), self.tab("D", "temp/tabs/2")]
        save_session(self.path, tabs, 0)
        loaded, _ = load_session(self.path)
        self.assertEqual([t["rel"] for t in loaded], ["temp", None, None, "temp/tabs/2"])

    def test_active_index_is_clamped_and_titles_defaulted(self):
        save_session(self.path, [self.tab("")], 7)
        loaded, active = load_session(self.path)
        self.assertEqual((active, loaded[0]["title"]), (0, "Project 1"))
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        raw["active"] = "oops"
        self.path.write_text(json.dumps(raw), encoding="utf-8")
        self.assertEqual(load_session(self.path)[1], 0)

    def test_invalid_files_raise_session_error(self):
        cases = {"not json": "{{{", "list": "[]", "wrong format": json.dumps({"format": "x", "tabs": []}),
                 "newer": json.dumps({**build_session([self.tab()], 0), "version": 99}),
                 "no tabs": json.dumps({**build_session([], 0)}),
                 "bad tab": json.dumps({**build_session([{"title": "x", "project": 5}], 0)}),
                 "bad timeline": json.dumps({**build_session([{"project": {"timeline": 5}}], 0)})}
        for label, text in cases.items():
            with self.subTest(label=label):
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(text, encoding="utf-8")
                with self.assertRaises(SessionError):
                    load_session(self.path)
        with self.assertRaises(SessionError):
            load_session(self.path.with_name("missing.json"))

    def test_save_rejects_empty_and_oversized_sessions(self):
        with self.assertRaises(SessionError):
            save_session(self.path, [], 0)
        with self.assertRaises(SessionError):
            save_session(self.path, [self.tab()] * (MAX_TABS + 1), 0)
        self.assertFalse(self.path.exists())


class RecentFilesTests(unittest.TestCase):
    def test_most_recent_first_deduplicated_limited_and_missing_files_hidden(self):
        with tempfile.TemporaryDirectory() as td:
            index = Path(td) / "config" / "recent.json"
            files = []
            for i in range(14):
                f = Path(td) / f"p{i}.dubproj.json"
                f.write_text("{}", encoding="utf-8")
                files.append(f)
                add_recent(index, "project", f)
            add_recent(index, "project", files[5])                       # moves to the front
            listed = list_recent(index, "project")
            self.assertEqual(len(listed), 10)
            self.assertEqual(Path(listed[0]).name, "p5.dubproj.json")
            self.assertEqual(len(set(map(str.lower, listed))), 10)
            files[13].unlink()
            self.assertNotIn(str(files[13].resolve()), list_recent(index, "project"))
            self.assertEqual(list_recent(index, "session"), [])
            clear_recent(index, "project")
            self.assertEqual(list_recent(index, "project"), [])

    def test_unknown_kind_and_corrupt_index(self):
        with tempfile.TemporaryDirectory() as td:
            index = Path(td) / "recent.json"
            with self.assertRaises(ValueError):
                add_recent(index, "movie", Path(td) / "a")
            index.write_text("{{{", encoding="utf-8")
            self.assertEqual(list_recent(index, "project"), [])
            f = Path(td) / "a.json"; f.write_text("{}", encoding="utf-8")
            add_recent(index, "session", f)                                  # overwrites the corrupt file
            self.assertEqual(len(list_recent(index, "session")), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
