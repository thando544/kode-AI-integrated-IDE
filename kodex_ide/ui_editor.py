"""The tabbed editor: open files, edit them, and keep the rest of the window told about unsaved changes."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gtk  # noqa: E402

from .documents import DocumentError, Documents  # noqa: E402
from .ui_codeview import CodeView  # noqa: E402
from .ui_editor_save import SaveFlow  # noqa: E402


class Editor(SaveFlow, Gtk.Box):
    def __init__(self, on_status: Callable[[str], None], on_dirty: Callable[[set[str]], None],
                 on_cursor: Callable[[str, int, int], None], on_active: Callable[[str | None], None],
                 on_open_folder: Callable[[], None] | None = None):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.on_status, self.on_dirty, self.on_cursor, self.on_active = on_status, on_dirty, on_cursor, on_active
        self.docs: Documents | None = None
        self.views: dict[str, CodeView] = {}
        self.pages: dict[str, Adw.TabPage] = {}
        self.tabs = Adw.TabView()
        self.tabs.connect('close-page', self.on_close_page)
        self.tabs.connect('notify::selected-page', self._selected)
        self.bar = Adw.TabBar(view=self.tabs, autohide=False, expand_tabs=False, visible=False)
        empty = Adw.StatusPage(title='Open a file', description='Click any file in the explorer, or ask KODEX about the project.',
                               icon_name='text-x-generic-symbolic', css_classes=['kodex-empty-code'], vexpand=True)
        if on_open_folder is not None:
            open_folder = Gtk.Button(label='Open Folder…', halign=Gtk.Align.CENTER,
                                     css_classes=['suggested-action'])
            open_folder.connect('clicked', lambda *_: on_open_folder())
            empty.set_child(open_folder)
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(empty, 'empty')
        self.stack.add_named(self.tabs, 'tabs')
        self.append(self.bar)
        self.append(self.stack)

    def set_project(self, docs: Documents) -> None:
        """Switch projects. The new Documents knows none of the old tabs, so they close without asking."""
        old = list(self.pages.values())
        self.docs = docs
        for page in old:
            self.tabs.close_page(page)
        self.refresh()

    def current(self) -> str | None:
        page = self.tabs.get_selected_page()
        return self.rel_of(page) if page is not None else None

    def view_for(self, rel: str) -> CodeView | None:
        return self.views.get(rel)

    def open_file(self, rel: str, first: int = 0, last: int = 0, focus: bool = False) -> CodeView | None:
        if self.docs is None:
            return None
        rel = Documents.normalize(rel)
        try:
            document = self.docs.load(rel)
        except DocumentError as error:
            self.on_status(str(error))
            return None
        if rel not in self.views:
            view = CodeView(document, lambda text, r=rel: self._edited(r, text),
                            lambda line, col, r=rel: self.on_cursor(r, line, col), lambda r=rel: self.reload(r))
            page = self.tabs.append(view)
            page.set_title(rel.rsplit('/', 1)[-1])
            page.set_tooltip(rel)
            self.views[rel], self.pages[rel] = view, page
        self.tabs.set_selected_page(self.pages[rel])
        view = self.views[rel]
        if first:
            view.highlight(first, last or first)
        if focus:
            view.focus_text()
        self.refresh()
        return view

    def _edited(self, rel: str, text: str) -> None:
        if self.docs is not None and rel in self.docs.open:
            self.docs.set_text(rel, text)
            self.refresh()

    def reload(self, rel: str) -> None:
        """Show what is on disk (after an outside change or an assistant edit). Unsaved typing in that tab is replaced."""
        if self.docs is None or rel not in self.docs.open:
            return
        try:
            document = self.docs.reload(rel)
        except DocumentError as error:
            self.on_status(str(error))
            return
        view = self.views.get(rel)
        if view:
            view.set_text(document.text, keep_position=True)
            view.show_changed_on_disk(False)
        self.refresh()

    def forget(self, rel: str) -> None:
        """Drop everything about a tab that is closing. The tab itself is closed by the caller."""
        view = self.views.pop(rel, None)
        self.pages.pop(rel, None)
        if view:
            view.dispose()
        if self.docs:
            self.docs.close(rel)
        self.refresh()

    def close_current(self) -> None:
        page = self.tabs.get_selected_page()
        if page is not None:
            self.tabs.close_page(page)

    def _selected(self, *_args: object) -> None:
        self.on_active(self.current())

    def refresh(self) -> None:
        dirty = set(self.docs.dirty_files()) if self.docs else set()
        for rel, page in self.pages.items():
            page.set_title(('● ' if rel in dirty else '') + rel.rsplit('/', 1)[-1])
        self.stack.set_visible_child_name('tabs' if self.views else 'empty')
        self.bar.set_visible(bool(self.views))
        self.on_dirty(dirty)

    def check_disk(self) -> None:
        """When the window regains focus: files changed outside the editor reload if clean, or show a banner if edited."""
        if self.docs is None:
            return
        for rel, view in list(self.views.items()):
            state = self.docs.check_disk(rel)
            if state == 'changed' and not self.docs.open[rel].dirty:
                self.reload(rel)
            else:
                view.show_changed_on_disk(state == 'changed')
