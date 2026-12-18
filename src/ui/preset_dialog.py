"""Manage Presets: folders, move, export / import, delete."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QMessageBox,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from src.project_store import (PresetError, create_preset_folder, delete_preset, delete_preset_folder,
                               export_preset, import_preset, list_preset_folders, list_presets, move_preset)
from .theme import card_meta

NAME_ROLE = Qt.UserRole
FOLDER_ROLE = Qt.UserRole + 1


class PresetManagerDialog(QDialog):
    def __init__(self, parent=None, presets_dir="presets"):
        super().__init__(parent)
        self.presets_dir = Path(presets_dir)
        self.last_error = ""
        self.setWindowTitle("Manage Presets")
        self.resize(640, 560)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(10)
        title = QLabel("Preset Library")
        title.setObjectName("brandTitle")
        subtitle = card_meta("Group presets in folders — for example, one folder per drama series.")
        subtitle.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(subtitle)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Preset"])
        self.tree.setAlternatingRowColors(True)
        root.addWidget(self.tree, 1)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.folder_btn = QPushButton("New Folder")
        self.move_btn = QPushButton("Move to Folder")
        self.export_btn = QPushButton("Export")
        self.import_btn = QPushButton("Import")
        self.delete_btn = QPushButton("Delete")
        self.close_btn = QPushButton("Close")
        for button in (self.folder_btn, self.move_btn, self.export_btn, self.import_btn, self.delete_btn, self.close_btn):
            button.setObjectName("smallButton")
            row.addWidget(button)
        self.close_btn.setObjectName("primaryButton")
        root.addLayout(row)

        self.folder_btn.clicked.connect(self.new_folder)
        self.move_btn.clicked.connect(self.move_selected)
        self.export_btn.clicked.connect(self.export_selected)
        self.import_btn.clicked.connect(self.import_file)
        self.delete_btn.clicked.connect(self.delete_selected)
        self.close_btn.clicked.connect(self.accept)
        self.refresh()

    # ---- display ----------------------------------------------------------------------
    def refresh(self):
        self.tree.clear()
        folders = {name: QTreeWidgetItem([f"{name}  (folder)"]) for name in list_preset_folders(self.presets_dir)}
        for name, item in folders.items():
            item.setData(0, FOLDER_ROLE, name)
            self.tree.addTopLevelItem(item)
        for full in list_presets(self.presets_dir):
            folder, _, leaf = full.rpartition("/")
            item = QTreeWidgetItem([leaf])
            item.setData(0, NAME_ROLE, full)
            (folders[folder] if folder else self.tree.invisibleRootItem()).addChild(item)
        self.tree.expandAll()

    def selected_preset(self):
        item = self.tree.currentItem()
        return item.data(0, NAME_ROLE) if item else None

    def selected_folder(self):
        item = self.tree.currentItem()
        if not item:
            return ""
        return item.data(0, FOLDER_ROLE) or (item.parent().data(0, FOLDER_ROLE) if item.parent() else "") or ""

    def report(self, message):
        self.last_error = message
        QMessageBox.warning(self, "Presets", message)

    # ---- operations (no prompts, so they are directly testable) --------------------------
    def do_new_folder(self, name):
        try:
            folder = create_preset_folder(name, self.presets_dir)
        except (PresetError, OSError) as exc:
            self.report(str(exc))
            return None
        self.refresh()
        return folder

    def do_move(self, name, folder):
        try:
            new_name = move_preset(name, folder, self.presets_dir)
        except (PresetError, OSError) as exc:
            self.report(str(exc))
            return None
        self.refresh()
        return new_name

    def do_export(self, name, dest):
        try:
            return export_preset(name, dest, self.presets_dir)
        except (PresetError, OSError, ValueError) as exc:
            self.report(str(exc))
            return None

    def do_import(self, path, folder=""):
        try:
            name, ignored = import_preset(path, self.presets_dir, folder)
        except (PresetError, OSError) as exc:
            self.report(str(exc))
            return None
        self.refresh()
        if ignored:
            QMessageBox.information(self, "Presets", f"Imported as \"{name}\". Ignored unknown settings: {', '.join(ignored)}")
        return name

    def do_delete(self, name):
        try:
            delete_preset(name, self.presets_dir)
        except (PresetError, OSError) as exc:
            self.report(str(exc))
            return False
        self.refresh()
        return True

    def do_delete_folder(self, name):
        try:
            delete_preset_folder(name, self.presets_dir)
        except (PresetError, OSError) as exc:
            self.report(str(exc))
            return False
        self.refresh()
        return True

    # ---- button slots -----------------------------------------------------------------
    def new_folder(self):
        name, ok = QInputDialog.getText(self, "New Folder", "Folder name")
        if ok:
            self.do_new_folder(name)

    def move_selected(self):
        name = self.selected_preset()
        if not name:
            return self.report("Select a preset first.")
        choices = ["(no folder)"] + list_preset_folders(self.presets_dir)
        choice, ok = QInputDialog.getItem(self, "Move Preset", "Move to", choices, 0, False)
        if ok:
            self.do_move(name, "" if choice == "(no folder)" else choice)

    def export_selected(self):
        name = self.selected_preset()
        if not name:
            return self.report("Select a preset first.")
        dest, _ = QFileDialog.getSaveFileName(self, "Export Preset", f"{name.rpartition('/')[2]}.dd", "Dubber preset (*.dd *.json)")
        if dest:
            self.do_export(name, dest)

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import Preset", "", "Dubber preset (*.dd *.json)")
        if path:
            self.do_import(path, self.selected_folder())

    def delete_selected(self):
        name, item = self.selected_preset(), self.tree.currentItem()
        if name:
            if QMessageBox.question(self, "Delete Preset", f"Delete preset \"{name}\"?") == QMessageBox.Yes:
                self.do_delete(name)
        elif item is not None and item.data(0, FOLDER_ROLE):
            self.do_delete_folder(item.data(0, FOLDER_ROLE))
        else:
            self.report("Select a preset or an empty folder first.")
