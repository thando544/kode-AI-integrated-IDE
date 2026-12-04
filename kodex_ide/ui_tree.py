from __future__ import annotations
from typing import Callable
import threading
import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from . import ui_tree_rows as rows  # noqa: E402
from .safety import Project  # noqa: E402
from .tree_data import list_children  # noqa: E402
from .ignore import IgnoreMatcher  # noqa: E402

Node = rows.Node


class FileTree(Gtk.Box):
    def __init__(self, on_open: Callable[[str], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=['kodex-side'])
        self.on_open = on_open
        self.project: Project | None = None
        self.ignore_matcher: IgnoreMatcher | None = None
        self._monitors: dict[str, Gio.FileMonitor] = {}
        self._refresh_source = 0
        self._load_generation = 0
        self._closed = False
        self.dirty: set[str] = set()
        self.root = Gio.ListStore.new(Node)
        self.model = Gtk.TreeListModel.new(self.root, False, False, self._children)
        self.model.connect('items-changed', self._visible_rows_changed)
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
        if not node.is_dir or self.project is None or self._closed:
            return None
        store = Gio.ListStore.new(Node)
        node.children_store = store
        node.children_loaded = False
        project, matcher = self.project, self.ignore_matcher
        generation = self._load_generation
        self._watch_directory(node.rel)

        def load() -> None:
            entries = list_children(project, node.rel, matcher)

            def publish() -> bool:
                if (not self._closed and self.project is project and self._load_generation == generation
                        and getattr(node, 'children_store', None) is store):
                    store.splice(0, 0, [Node(name, rel, is_dir) for name, rel, is_dir in entries])
                    node.children_loaded = True
                return False

            GLib.idle_add(publish)

        threading.Thread(target=load, daemon=True).start()
        return store

    def load(self, project: Project) -> None:
        self._closed = False
        self._cancel_refresh()
        for monitor in self._monitors.values():
            monitor.cancel()
        self._monitors.clear()
        self.project = project
        self.ignore_matcher = IgnoreMatcher(project)
        self._watch_directory('')
        self.title.set_label(project.name.upper())
        self.reload()

    def reload(self) -> None:
        """Re-read the project from disk. Folders that were open stay open where they still exist."""
        if self.project is None or self._closed:
            return
        project = self.project
        self.ignore_matcher = IgnoreMatcher(self.project)
        matcher = self.ignore_matcher
        opened = self._open_folders()
        self._prune_monitors(opened)
        self.root.remove_all()
        self._load_generation += 1
        generation = self._load_generation

        def load_root() -> None:
            entries = list_children(project, '', matcher)

            def publish() -> bool:
                if self.project is not project or self._load_generation != generation:
                    return False
                self.root.splice(0, 0, [Node(name, rel, is_dir) for name, rel, is_dir in entries])
                self._restore_open_folders(
                    sorted(opened, key=lambda value: value.count('/')), project, generation
                )
                return False

            GLib.idle_add(publish)

        threading.Thread(target=load_root, daemon=True).start()

    def _restore_open_folders(self, folders: list[str], project: Project, generation: int) -> None:
        def expand_next(index: int, attempts: int = 0) -> bool:
            if self.project is not project or self._load_generation != generation:
                return False
            if index >= len(folders):
                return False
            position = self._find(folders[index], expand=True)
            if position is None:
                parts = folders[index].split('/')
                ancestors = ['/'.join(parts[:depth]) for depth in range(len(parts) - 1, 0, -1)]
                pending_parent = False
                for ancestor in ancestors:
                    parent_position = self._find(ancestor)
                    if parent_position is None:
                        continue
                    parent_row = self.model.get_item(parent_position)
                    parent_node = parent_row.get_item() if parent_row is not None else None
                    if parent_node is not None and not getattr(parent_node, 'children_loaded', False):
                        pending_parent = True
                    break
                if not pending_parent or attempts >= 150:
                    return expand_next(index + 1)
                GLib.timeout_add(40, lambda: expand_next(index, attempts + 1))
                return False
            GLib.timeout_add(40, lambda: expand_next(index + 1))
            return False

        expand_next(0)

    def _watch_directory(self, rel: str) -> None:
        if self._closed or self.project is None or rel in self._monitors:
            return
        path = self.project.root / rel if rel else self.project.root
        try:
            monitor = Gio.File.new_for_path(str(path)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
        except GLib.Error:
            return
        project = self.project
        monitor.connect('changed', lambda current, *_args: self._directory_changed(rel, project, current))
        self._monitors[rel] = monitor

    def _directory_changed(self, rel: str, project: Project, monitor: Gio.FileMonitor) -> None:
        if self._closed or self.project is not project or self._monitors.get(rel) is not monitor:
            return
        if self._refresh_source:
            self._cancel_refresh()
        self._refresh_source = GLib.timeout_add(180, self._refresh_after_change, project)

    def _cancel_refresh(self) -> None:
        if self._refresh_source:
            GLib.source_remove(self._refresh_source)
            self._refresh_source = 0

    def close(self) -> None:
        """Stop monitors and invalidate outstanding workers before the window exits."""
        self._closed = True
        self._load_generation += 1
        self._cancel_refresh()
        for monitor in self._monitors.values():
            monitor.cancel()
        self._monitors.clear()

    def _refresh_after_change(self, project: Project) -> bool:
        self._refresh_source = 0
        if self.project is project:
            self.reload()
        return False

    def _prune_monitors(self, opened: set[str]) -> None:
        keep = opened | {''}
        for rel in set(self._monitors) - keep:
            self._monitors.pop(rel).cancel()

    def _visible_rows_changed(self, *_args) -> None:
        self._prune_monitors(self._open_folders())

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
        self._prune_monitors(set())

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
