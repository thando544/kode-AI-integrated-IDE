from __future__ import annotations
from typing import Callable
import threading
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import ui_tree_rows as rows  # noqa: E402
from .safety import Project  # noqa: E402
from .tree_data import list_children  # noqa: E402
from .ignore import IgnoreMatcher  # noqa: E402
from .explorer_ops import create_file, create_folder, delete_item, rename_item  # noqa: E402
from .ui_dialogs import ask  # noqa: E402

Node = rows.Node


class FileTree(Gtk.Box):
    def __init__(self, on_open: Callable[[str], None], on_status: Callable[[str], None] | None = None,
                 mutation_guard: Callable[[str, str], bool] | None = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=['kodex-side'])
        self.on_open = on_open
        self.on_status = on_status or (lambda _text: None)
        self.mutation_guard = mutation_guard or (lambda _rel, _operation: True)
        self._context_popover: Gtk.Popover | None = None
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
        factory.connect('setup', lambda _f, item: rows.setup(item, self._row_context))
        factory.connect('bind', lambda _f, item: rows.bind(item, self.dirty))
        factory.connect('unbind', lambda _f, item: rows.unbind(item))
        self.view = Gtk.ListView(model=self.selection, factory=factory, single_click_activate=True, css_classes=['kodex-explorer'])
        self.view.connect('activate', self._activated)
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._key_pressed)
        self.view.add_controller(keys)

        self.title = Gtk.Label(label='EXPLORER', xalign=0, hexpand=True, ellipsize=3, css_classes=['kodex-tree-header'])
        refresh = Gtk.Button(icon_name='view-refresh-symbolic', css_classes=['flat'], tooltip_text='Refresh')
        collapse = Gtk.Button(icon_name='go-up-symbolic', css_classes=['flat'], tooltip_text='Collapse all folders')
        new_file = Gtk.Button(icon_name='document-new-symbolic', css_classes=['flat'], tooltip_text='New file')
        new_folder = Gtk.Button(icon_name='folder-new-symbolic', css_classes=['flat'], tooltip_text='New folder')
        refresh.connect('clicked', lambda *_: self.reload())
        collapse.connect('clicked', lambda *_: self.collapse_all())
        new_file.connect('clicked', lambda *_: self._create_prompt(False))
        new_folder.connect('clicked', lambda *_: self._create_prompt(True))
        header = Gtk.Box(margin_end=6)
        for widget in (self.title, new_file, new_folder, refresh, collapse):
            header.append(widget)
        scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroller.set_child(self.view)
        self.append(header)
        self.append(scroller)
        self.set_size_request(190, -1)

    def _selected_node(self):
        position = self.selection.get_selected()
        if position == Gtk.INVALID_LIST_POSITION:
            return None
        row = self.model.get_item(position)
        return row.get_item() if row is not None else None

    def _target_directory(self) -> str:
        node = self._selected_node()
        if node is None:
            return ''
        if node.is_dir:
            return node.rel
        return node.rel.rsplit('/', 1)[0] if '/' in node.rel else ''

    def _row_context(self, item: Gtk.ListItem, x: float, y: float) -> None:
        row = item.get_item()
        if row is None:
            return
        position = item.get_position()
        if position != Gtk.INVALID_LIST_POSITION:
            self.selection.set_selected(position)
        self._show_context_menu(item.get_child(), x, y)

    def _show_context_menu(self, anchor: Gtk.Widget, x: float = 0, y: float = 0) -> None:
        if self._context_popover:
            self._context_popover.unparent()
        node = self._selected_node()
        popover = Gtk.Popover()
        self._context_popover = popover
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=5, margin_bottom=5,
                      margin_start=5, margin_end=5)
        actions = [
            ('New File', lambda: self._create_prompt(False)),
            ('New Folder', lambda: self._create_prompt(True)),
        ]
        if node is not None:
            if not node.is_dir:
                actions.insert(0, ('Open', lambda: self.on_open(node.rel)))
            actions.extend([
                ('Rename…', lambda: self._rename_prompt(node.rel)),
                ('Delete…', lambda: self._confirm_delete(node.rel)),
            ])
        actions.append(('Refresh', self.reload))
        for label, callback in actions:
            button = Gtk.Button(label=label, halign=Gtk.Align.FILL, css_classes=['flat'])
            button.connect('clicked', lambda _button, action=callback: (popover.popdown(), action()))
            box.append(button)
        popover.set_child(box)
        popover.set_parent(anchor)
        popover.set_pointing_to(Gdk.Rectangle(x=int(x), y=int(y), width=1, height=1))
        popover.popup()

    def _key_pressed(self, _controller, keyval: int, _keycode: int, state: int) -> bool:
        if keyval == Gdk.KEY_F2:
            node = self._selected_node()
            if node:
                self._rename_prompt(node.rel)
                return True
        if keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
            node = self._selected_node()
            if node:
                self._confirm_delete(node.rel)
                return True
        if keyval == Gdk.KEY_n and state & Gdk.ModifierType.CONTROL_MASK and state & Gdk.ModifierType.SHIFT_MASK:
            self._create_prompt(False)
            return True
        if keyval == Gdk.KEY_F10 and state & Gdk.ModifierType.SHIFT_MASK:
            self._show_context_menu(self.view)
            return True
        return False

    def _prompt_name(self, title: str, initial: str, on_submit: Callable[[str], None]) -> None:
        parent = self.get_root()
        window = Gtk.Window(title=title, modal=True, transient_for=parent if isinstance(parent, Gtk.Window) else None,
                            default_width=380, resizable=False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=16, margin_bottom=16,
                      margin_start=16, margin_end=16)
        entry = Gtk.Entry(text=initial, activates_default=True)
        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        cancel = Gtk.Button(label='Cancel')
        submit = Gtk.Button(label='Create' if title.startswith('New') else 'Rename', css_classes=['suggested-action'])
        buttons.append(cancel)
        buttons.append(submit)
        box.append(Gtk.Label(label=title, xalign=0, css_classes=['heading']))
        box.append(entry)
        box.append(buttons)
        window.set_child(box)
        cancel.connect('clicked', lambda *_: window.close())

        def done(*_args) -> None:
            value = entry.get_text().strip()
            if value:
                window.close()
                on_submit(value)

        submit.connect('clicked', done)
        entry.connect('activate', done)
        window.present()
        entry.grab_focus()
        entry.select_region(0, -1)

    def _create_prompt(self, folder: bool) -> None:
        kind = 'folder' if folder else 'file'
        self._prompt_name(f'New {kind}', '', lambda name: self._create_item(name, folder))

    def new_file(self) -> None:
        self._create_prompt(False)

    def new_folder(self) -> None:
        self._create_prompt(True)

    def _create_item(self, name: str, folder: bool) -> None:
        if self.project is None:
            return
        project = self.project
        rel = '/'.join(part for part in (self._target_directory(), name) if part)
        if not self.mutation_guard(rel, 'create'):
            return
        self._run_operation(project, lambda: (create_folder if folder else create_file)(project, rel))

    def _rename_prompt(self, rel: str) -> None:
        self._prompt_name('Rename item', rel.rsplit('/', 1)[-1],
                          lambda name: self._rename_item(rel, name))

    def _rename_item(self, rel: str, new_name: str) -> None:
        if self.project is None:
            return
        project = self.project
        if not self.mutation_guard(rel, 'rename'):
            return
        self._run_operation(project, lambda: rename_item(project, rel, new_name))

    def _confirm_delete(self, rel: str) -> None:
        if self.project is None:
            return
        path = self.project.root / rel
        noun = 'folder and everything in it' if path.is_dir() else 'file'
        ask(self.get_root() if isinstance(self.get_root(), Gtk.Widget) else None,
            f'Delete {path.name}?', f'This permanently deletes the {noun}: {rel}',
            [('cancel', 'Cancel', None), ('delete', 'Delete', 'destructive')], 'cancel', 'cancel',
            lambda choice: self._delete_item(rel) if choice == 'delete' else None)

    def _delete_item(self, rel: str) -> None:
        if self.project is None:
            return
        project = self.project
        if not self.mutation_guard(rel, 'delete'):
            return
        self._run_operation(project, lambda: (delete_item(project, rel), None)[1])

    def _run_operation(self, project: Project, operation: Callable[[], str | None]) -> None:
        def work() -> None:
            try:
                result, error = operation(), None
            except Exception as exception:
                result, error = None, str(exception)

            def publish() -> bool:
                if self.project is not project:
                    return False
                if error:
                    self.on_status(error)
                else:
                    self.on_status('Explorer updated')
                    self.reload()
                return False

            GLib.idle_add(publish)

        threading.Thread(target=work, daemon=True).start()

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
        self.selection.set_selected(position)
        node: Node = row.get_item()
        if node.is_dir:
            row.set_expanded(not row.get_expanded())
        else:
            self.on_open(node.rel)
