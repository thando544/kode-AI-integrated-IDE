from __future__ import annotations
from typing import Callable
import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gio, Gtk  # noqa: E402

from . import ui_tree_rows as rows  # noqa: E402
from .safety import Project  # noqa: E402
from .tree_data import list_children  # noqa: E402

Node = rows.Node


class FileTree(Gtk.Box):
    def __init__(self, on_open: Callable[[str], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=['kodex-side'])
        self.on_open = on_open
        self.project: Project | None = None
        self.dirty: set[str] = set()
        self.root = Gio.ListStore.new(Node)
        self.model = Gtk.TreeListModel.new(self.root, False, False, self._children)
        self.selection = Gtk.SingleSelection(model=self.model, autoselect=False, can_unselect=True)
        self.selection.set_selected(Gtk.INVALID_LIST_POSITION)
        factory = Gtk.SignalListItemFactory()
        factory.connect('setup', lambda _f, item: rows.setup(item))
        factory.connect('bind', lambda _f, item: rows.bind(item, self.dirty))
        factory.connect('unbind', lambda _f, item: rows.unbind(item))
        self.view = Gtk.ListView(model=self.selection, factory=factory, single_click_activate=True, css_classes=['kodex-explorer'])
        self.view.connect('activate', self._activated)

        self.title = Gtk.Label(label='EXPLORER', xalign=0, hexpand=True, ellipsize=3, css_classes=['kodex-tree-header'])
        refresh = Gtk.Button(icon_name='view-refresh-symbolic', css_classes=['flat'], tooltip_text='Refresh')
        collapse = Gtk.Button(icon_name='go-up-symbolic', css_classes=['flat'], tooltip_text='Collapse all folders')
        refresh.connect('clicked', lambda *_: self.reload())
        collapse.connect('clicked', lambda *_: self.collapse_all())
        header = Gtk.Box(margin_end=6)
        for widget in (self.title, refresh, collapse):
            header.append(widget)
        scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroller.set_child(self.view)
        self.append(header)
        self.append(scroller)
        self.set_size_request(240, -1)

    def _children(self, node: Node) -> Gio.ListModel | None:
        if not node.is_dir or self.project is None:
            return None
        store = Gio.ListStore.new(Node)
        for name, rel, is_dir in list_children(self.project, node.rel):
            store.append(Node(name, rel, is_dir))
        return store

    def load(self, project: Project) -> None:
        self.project = project
        self.title.set_label(project.name.upper())
        self.reload()

    def reload(self) -> None:
        """Re-read the project from disk. Folders that were open stay open where they still exist."""
        if self.project is None:
            return
        opened = self._open_folders()
        self.root.remove_all()
        for name, rel, is_dir in list_children(self.project, ''):
            self.root.append(Node(name, rel, is_dir))
        for rel in sorted(opened, key=lambda value: value.count('/')):
            self._find(rel, expand=True)

    def _open_folders(self) -> set[str]:
        found: set[str] = set()
        for position in range(self.model.get_n_items()):
            row = self.model.get_item(position)
            if row is not None and row.get_item().is_dir and row.get_expanded():
                found.add(row.get_item().rel)
        return found

    def _find(self, rel: str, expand: bool = False) -> int | None:
        for position in range(self.model.get_n_items()):
            row = self.model.get_item(position)
            if row is not None and row.get_item().rel == rel:
                if expand and row.get_item().is_dir:
                    row.set_expanded(True)
                return position
        return None

    def collapse_all(self) -> None:
        for position in range(self.model.get_n_items() - 1, -1, -1):
            row = self.model.get_item(position)
            if row is not None and row.get_item().is_dir:
                row.set_expanded(False)

    def select(self, rel: str) -> None:
        """Show and highlight a file that was opened some other way, opening its folders on the way."""
        parts = rel.split('/')
        for depth in range(1, len(parts)):
            self._find('/'.join(parts[:depth]), expand=True)
        position = self._find(rel)
        if position is not None:
            self.selection.set_selected(position)
            self.view.scroll_to(position, Gtk.ListScrollFlags.NONE, None)

    def mark_dirty(self, files: set[str]) -> None:
        """Show a dot beside files with unsaved changes. Rebinding happens by re-announcing the rows."""
        if files == self.dirty:
            return
        self.dirty = set(files)
        count = self.model.get_n_items()
        if count:
            self.model.items_changed(0, count, count)

    def _activated(self, _view: Gtk.ListView, position: int) -> None:
        row = self.model.get_item(position)
        if row is None:
            return
        node: Node = row.get_item()
        if node.is_dir:
            row.set_expanded(not row.get_expanded())
        else:
            self.on_open(node.rel)
