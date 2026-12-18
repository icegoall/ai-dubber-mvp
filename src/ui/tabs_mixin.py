"""Tab bar, File menu, sessions and blank projects for MainWindow.

The window keeps its widgets and one set of fields. Switching tabs copies the active tab's data in
and the previous tab's data out, so every existing handler keeps working unchanged.
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox, QTabBar

from src.project_store import load_project, save_project
from src.recent_files import add_recent, clear_recent, list_recent
from src.session_store import SessionError, load_session, save_session
from src.tab_manager import MAX_TABS, Tab, TabManager
from src.workspace import Workspace

PROJECT_FILTER = "Dubber Project (*.dubproj.json)"
SESSION_FILTER = "Dubber Session (*.dubsession.json)"
SETTINGS_KEYS_DROPPED = ("timeline", "video_path")


class TabsMixin:
    """Needs the host window to provide ``_project_data``, ``load_project_data`` and the widgets they use."""

    # ---- setup -----------------------------------------------------------------------------------
    def _init_tabs(self, root_layout):
        from src.ui.main_window import ROOT  # late import: the module defines ROOT after this file loads

        self.tab_manager = TabManager(ROOT)
        self._switching = False
        self.tab_bar = QTabBar()
        self.tab_bar.setMovable(True)
        self.tab_bar.setTabsClosable(True)
        self.tab_bar.setExpanding(False)
        self.tab_bar.setDocumentMode(True)
        self.tab_bar.setUsesScrollButtons(True)
        self.tab_bar.setElideMode(Qt.ElideRight)
        self.tab_bar.installEventFilter(self)
        root_layout.insertWidget(0, self.tab_bar)
        self.tab_bar.currentChanged.connect(self._on_tab_changed)
        self.tab_bar.tabCloseRequested.connect(self.close_tab)
        self.tab_bar.tabMoved.connect(self._on_tab_moved)
        self._build_file_menu()
        first = self.tab_manager.add("Project 1", rel="temp")
        self.tab_bar.addTab(first.title)
        self._switching = True
        self.tab_bar.setCurrentIndex(0)
        self._switching = False

    def _build_file_menu(self):
        menu = self.menuBar().addMenu("&File")
        def action(text, slot, shortcut=None):
            act = QAction(text, self)
            if shortcut:
                act.setShortcut(QKeySequence(shortcut))
            act.triggered.connect(lambda _checked=False: slot())
            menu.addAction(act)
            return act
        action("New Project Tab", self.new_tab, "Ctrl+T")
        action("New Blank Project (audio only)", self.new_blank_tab)
        menu.addSeparator()
        action("Open Project…", self.open_project_dialog, "Ctrl+O")
        action("Save Project", self.save_project_dialog, "Ctrl+S")
        action("Save Project As…", lambda: self.save_project_dialog(force_dialog=True))
        self.recent_projects_menu = menu.addMenu("Recent Projects")
        menu.addSeparator()
        action("Open Session…", self.open_session_dialog)
        action("Save Session…", self.save_session_dialog)
        self.recent_sessions_menu = menu.addMenu("Recent Sessions")
        menu.addSeparator()
        action("Close Tab", lambda: self.close_tab(self.tab_bar.currentIndex()), "Ctrl+W")
        menu.aboutToShow.connect(self.refresh_recent_menus)
        self.refresh_recent_menus()

    # ---- helpers -------------------------------------------------------------------------------------
    @property
    def recent_file(self) -> Path:
        from src.ui.main_window import ROOT
        return ROOT / "config" / "recent.json"

    def default_save_dir(self) -> str:
        from src.ui.main_window import ROOT
        raw = (self.settings.default_save_dir or "").strip()
        folder = Path(raw) if raw else ROOT / "projects"
        folder = folder if folder.is_absolute() else ROOT / folder
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            folder = ROOT
        return str(folder)

    def refresh_recent_menus(self):
        for menu, kind, opener in ((self.recent_projects_menu, "project", self.open_project_path),
                                   (self.recent_sessions_menu, "session", self.open_session_path)):
            menu.clear()
            paths = list_recent(self.recent_file, kind)
            for path in paths:
                act = QAction(Path(path).name, self)
                act.setToolTip(path)
                act.triggered.connect(lambda _c=False, p=path, f=opener: f(p))
                menu.addAction(act)
            if not paths:
                none = QAction("(none yet)", self)
                none.setEnabled(False)
                menu.addAction(none)
            else:
                menu.addSeparator()
                clear = QAction("Clear List", self)
                clear.triggered.connect(lambda _c=False, k=kind: (clear_recent(self.recent_file, k), self.refresh_recent_menus()))
                menu.addAction(clear)

    def _remember(self, kind, path):
        try:
            add_recent(self.recent_file, kind, path)
        except OSError:
            pass
        self.refresh_recent_menus()

    # ---- moving state between the window and the active tab --------------------------------------
    def _capture_into(self, tab: Tab):
        data = self._project_data()
        tab.segments = self.segments
        tab.video_path = self.video_path
        tab.srt_path = self.srt_path
        tab.project_path = str(self.project_path) if self.project_path else None
        tab.last_render = self.last_render
        tab.dirty = bool(self._dirty)
        tab.history, tab.redo, tab.history_state = self._history, self._redo, self._history_state
        tab.settings = {k: v for k, v in data.items() if k not in SETTINGS_KEYS_DROPPED}

    def _load_from(self, tab: Tab):
        from src.ui.main_window import ROOT
        self._switching = True
        try:
            data = dict(tab.settings)
            data["video_path"] = tab.video_path
            data["timeline"] = tab.segments
            self._apply_workspace(tab)
            self.load_project_data(data, write_timeline=False)
            self.srt_path = tab.srt_path
            self.project_path = Path(tab.project_path) if tab.project_path else None
            self.last_render = tab.last_render
            self._history, self._redo = tab.history, tab.redo
            self._history_state = tab.history_state or json.loads(json.dumps(self.segments))
            self._dirty = tab.dirty
            self.preflight_issues = []
            self.update_source_toggle()
            self.setWindowTitle(f"AI Dubber Studio — {tab.title}")
        finally:
            self._switching = False

    def _apply_workspace(self, tab: Tab):
        """Point every path the window uses at this tab's folder."""
        import src.ui.main_window as mw
        ws = Workspace(mw.ROOT, tab.rel)
        mw.TIMELINE = ws.timeline
        self.workspace = ws

    def current_workspace(self) -> Workspace:
        return self.tab_manager.workspace()

    def _on_tab_changed(self, index):
        if self._switching or not getattr(self, '_tabs_ready', False) or index < 0 or index >= len(self.tab_manager):
            return
        if self.worker_handle:
            self._switching = True
            self.tab_bar.setCurrentIndex(self.tab_manager.active)
            self._switching = False
            QMessageBox.information(self, "Job running", "Wait for the running job to finish before switching tabs.")
            return
        current = self.tab_manager.current
        if current is not None:
            self._capture_into(current)
        self.tab_manager.select(index)
        self._load_from(self.tab_manager.current)

    def _on_tab_moved(self, src, dst):
        self.tab_manager.move(src, dst)

    def _sync_tab_title(self):
        tab = self.tab_manager.current
        if tab is not None and 0 <= self.tab_manager.active < self.tab_bar.count():
            self.tab_bar.setTabText(self.tab_manager.active, ("● " if self._dirty else "") + tab.title)

    # ---- opening and closing --------------------------------------------------------------------
    def _add_tab(self, title, project=None, project_path=None, blank=False, rel=None):
        if len(self.tab_manager) >= MAX_TABS:
            QMessageBox.warning(self, "Too many tabs", f"At most {MAX_TABS} tabs can be open.")
            return None
        if self.worker_handle:
            QMessageBox.information(self, "Job running", "Wait for the running job to finish before opening another tab.")
            return None
        current = self.tab_manager.current
        if current is not None:
            self._capture_into(current)
        project = dict(project or {})
        tab = self.tab_manager.add(title, rel=rel, segments=[dict(r) for r in project.get("timeline", [])],
                                   settings={k: v for k, v in project.items() if k not in SETTINGS_KEYS_DROPPED},
                                   video_path=project.get("video_path", ""), project_path=str(project_path) if project_path else None,
                                   blank=blank)
        self.tab_manager.workspace(tab).retarget(tab.segments)
        self._switching = True
        self.tab_bar.addTab(tab.title)
        self.tab_bar.setCurrentIndex(self.tab_manager.active)
        self._switching = False
        if getattr(self, '_tabs_ready', False): self._load_from(tab)
        return tab

    def new_tab(self):
        return self._add_tab(f"Project {len(self.tab_manager) + 1}")

    def new_blank_tab(self):
        tab = self._add_tab(f"Blank {len(self.tab_manager) + 1}", blank=True)
        if tab is not None:
            self.log_line("Blank project: type text into the table, generate speech, add BGM, and export audio.")
        return tab

    def close_tab(self, index):
        if not 0 <= index < len(self.tab_manager):
            return False
        if self.worker_handle and index == self.tab_manager.active:
            QMessageBox.information(self, "Job running", "Wait for the running job to finish before closing this tab.")
            return False
        if index == self.tab_manager.active:
            self._capture_into(self.tab_manager.current)
        tab = self.tab_manager.tabs[index]
        if tab.dirty:
            answer = QMessageBox.question(self, "Close tab", f"\"{tab.title}\" has unsaved changes. Close it anyway?")
            if answer != QMessageBox.Yes:
                return False
        was_active = index == self.tab_manager.active
        if len(self.tab_manager) == 1:
            self._reset_only_tab()
            return True
        self.tab_manager.close(index)
        self._switching = True
        self.tab_bar.removeTab(index)
        self.tab_bar.setCurrentIndex(self.tab_manager.active)
        self._switching = False
        if was_active:
            self._load_from(self.tab_manager.current)
        return True

    def _reset_only_tab(self):
        """Closing the last tab leaves one clean empty tab, so the window never has zero tabs."""
        tab = self.tab_manager.current
        tab.segments, tab.settings, tab.video_path, tab.srt_path = [], {}, "", ""
        tab.project_path, tab.last_render, tab.blank, tab.dirty = None, None, False, False
        tab.history, tab.redo, tab.history_state, tab.title = [], [], [], "Project 1"
        self.tab_bar.setTabText(0, tab.title)
        self._load_from(tab)

    # ---- projects ------------------------------------------------------------------------------------
    def save_project_dialog(self, force_dialog=False):
        from src.ui.main_window import AUTOSAVE
        path = str(self.project_path) if (self.project_path and not force_dialog) else QFileDialog.getSaveFileName(
            self, "Save Project", str(Path(self.default_save_dir()) / f"{self.tab_manager.current.title}.dubproj.json"), PROJECT_FILTER)[0]
        if not path:
            return False
        self.project_path = Path(path)
        save_project(path, self._project_data())
        self._dirty = False
        tab = self.tab_manager.current
        tab.dirty, tab.project_path, tab.title = False, str(path), self.tab_manager.unique_title(Path(path).name.replace(".dubproj.json", ""))
        self._sync_tab_title()
        self._remember("project", path)
        return True

    def open_project_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Project", self.default_save_dir(), PROJECT_FILTER)
        if path:
            self.open_project_path(path)

    def open_project_path(self, path):
        try:
            project = load_project(path)
            if not isinstance(project, dict):
                raise ValueError("not a project file")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Open Project", f"Could not open {Path(path).name}: {exc}")
            return None
        current = self.tab_manager.current
        reuse = current is not None and not current.segments and not current.video_path and not self._dirty
        title = Path(path).name.replace(".dubproj.json", "")
        if reuse:
            current.title = self.tab_manager.unique_title(title)
            self.tab_bar.setTabText(self.tab_manager.active, current.title)
            current.settings = {k: v for k, v in project.items() if k not in SETTINGS_KEYS_DROPPED}
            current.segments = [dict(r) for r in project.get("timeline", [])]
            current.video_path, current.project_path = project.get("video_path", ""), str(path)
            self.tab_manager.workspace(current).retarget(current.segments)
            self._load_from(current)
            tab = current
        else:
            tab = self._add_tab(title, project, project_path=path)
        if tab is not None:
            self._remember("project", path)
        return tab

    # ---- sessions -----------------------------------------------------------------------------------
    def save_session_dialog(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save Session", str(Path(self.default_save_dir()) / "session.dubsession.json"), SESSION_FILTER)
        return self.save_session_path(path) if path else False

    def save_session_path(self, path):
        self._capture_into(self.tab_manager.current)
        try:
            save_session(path, self.tab_manager.snapshot(), self.tab_manager.active)
        except (SessionError, OSError) as exc:
            QMessageBox.warning(self, "Save Session", str(exc))
            return False
        for tab in self.tab_manager.tabs:
            tab.dirty = False
        self._dirty = False
        self._sync_tab_title()
        self._remember("session", path)
        return True

    def open_session_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Session", self.default_save_dir(), SESSION_FILTER)
        if path:
            self.open_session_path(path)

    def open_session_path(self, path):
        if self.worker_handle:
            QMessageBox.information(self, "Job running", "Wait for the running job to finish before opening a session.")
            return False
        try:
            tabs, active = load_session(path)
        except SessionError as exc:
            QMessageBox.warning(self, "Open Session", str(exc))
            return False
        if self.tab_manager.any_dirty() or self._dirty:
            if QMessageBox.question(self, "Open Session", "Replace the open tabs? Unsaved changes in them will be lost.") != QMessageBox.Yes:
                return False
        self._replace_all_tabs(tabs, active)
        self._remember("session", path)
        return True

    def _replace_all_tabs(self, tabs, active):
        from src.ui.main_window import ROOT
        for old in list(self.tab_manager.tabs):
            Workspace(ROOT, old.rel).reset()
        self._switching = True
        while self.tab_bar.count():
            self.tab_bar.removeTab(0)
        self.tab_manager.tabs.clear()
        self.tab_manager.active = -1
        for item in tabs:
            project = item["project"]
            tab = self.tab_manager.add(item["title"], rel=item["rel"], segments=[dict(r) for r in project.get("timeline", [])],
                                       settings={k: v for k, v in project.items() if k not in SETTINGS_KEYS_DROPPED},
                                       video_path=project.get("video_path", ""), project_path=item.get("project_path"),
                                       blank=item["blank"])
            self.tab_manager.workspace(tab).retarget(tab.segments)
            self.tab_bar.addTab(tab.title)
        self.tab_manager.select(active)
        self.tab_bar.setCurrentIndex(active)
        self._switching = False
        self._load_from(self.tab_manager.current)
