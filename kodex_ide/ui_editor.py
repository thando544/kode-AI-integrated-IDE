"""The tabbed editor: open files, edit them, and keep the rest of the window told about unsaved changes."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('Gdk', '4.0')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from .documents import DocumentError, Documents  # noqa: E402
from .code_suggestions import CodeSuggestionTarget  # noqa: E402
from .diagnostics import diagnose_text, supports_diagnostics  # noqa: E402
from .filetypes import IMAGE_EXTENSIONS  # noqa: E402
from .safety import PathError  # noqa: E402
from .ui_codeview import CodeView  # noqa: E402
from .ui_editor_save import SaveFlow  # noqa: E402


class Editor(SaveFlow, Gtk.Box):
    def __init__(self, on_status: Callable[[str], None], on_dirty: Callable[[set[str]], None],
                 on_cursor: Callable[[str, int, int], None], on_active: Callable[[str | None], None],
                 on_open_folder: Callable[[], None] | None = None,
                 on_suggest: Callable[[str, CodeSuggestionTarget, str], None] | None = None):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.on_status, self.on_dirty, self.on_cursor, self.on_active = on_status, on_dirty, on_cursor, on_active
        self.on_suggest = on_suggest
        self.docs: Documents | None = None
        self.views: dict[str, CodeView] = {}
        self.image_previews: dict[str, tuple[Gtk.Picture, Gtk.Label]] = {}
        self.pages: dict[str, Adw.TabPage] = {}
        self.tabs = Adw.TabView()
        self.tabs.connect('close-page', self.on_close_page)
        self.tabs.connect('notify::selected-page', self._selected)
        self.bar = Adw.TabBar(view=self.tabs, autohide=False, expand_tabs=False, visible=False,
                              css_classes=['kodex-editor-tabs'])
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

    def open_file(self, rel: str, first: int = 0, last: int = 0,
                  focus: bool = False) -> CodeView | Gtk.Picture | None:
        if self.docs is None:
            return None
        rel = Documents.normalize(rel)
        if self._is_image(rel):
            return self._open_image(rel)
        try:
            document = self.docs.load(rel)
        except DocumentError as error:
            self.on_status(str(error))
            return None
        if rel not in self.views:
            view = CodeView(document, lambda text, r=rel: self._edited(r, text),
                            lambda line, col, r=rel: self.on_cursor(r, line, col),
                            lambda r=rel: self.reload(r),
                            lambda r=rel: self.check_file(r),
                            lambda target, task, r=rel: self._request_suggestion(r, target, task))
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
        self.on_active(self.current())
        return view

    def diagnose_saved_file(self, rel: str) -> None:
        if supports_diagnostics(rel):
            self.check_file(rel)

    def check_file(self, rel: str) -> None:
        view = self.views.get(rel)
        if self.docs is None or view is None:
            return
        if not supports_diagnostics(rel):
            view.set_diagnostics([], checked=False)
            self.on_status(f'No safe built-in diagnostics are available for {rel}.')
            return
        diagnostics = diagnose_text(self.docs.project, rel, view.text())
        view.set_diagnostics(diagnostics)
        if diagnostics:
            self.on_status(f'{len(diagnostics)} issue(s) found in {rel}.')
        else:
            self.on_status(f'No issues found in {rel}.')

    def _request_suggestion(self, rel: str, target: CodeSuggestionTarget, task: str) -> None:
        view = self.views.get(rel)
        if view is None:
            return
        if self.on_suggest is None:
            view.suggestion_failed('AI code suggestions are unavailable.')
            return
        self.on_suggest(rel, target, task)

    @staticmethod
    def _is_image(rel: str) -> bool:
        return Path(rel).suffix.casefold() in IMAGE_EXTENSIONS

    def _open_image(self, rel: str) -> Gtk.Picture | None:
        assert self.docs is not None
        try:
            path = self.docs.project.resolve(rel)
            if not path.is_file():
                self.on_status('That is not a file.')
                return None
            texture = Gdk.Texture.new_from_file(Gio.File.new_for_path(str(path)))
        except (PathError, GLib.Error, OSError) as error:
            self.on_status(f'Could not preview image {rel}: {error}')
            return None

        dimensions = f'{texture.get_width()} × {texture.get_height()} px'
        if rel in self.image_previews:
            picture, metadata = self.image_previews[rel]
            picture.set_paintable(texture)
            metadata.set_label(dimensions)
        else:
            picture = Gtk.Picture.new_for_paintable(texture)
            picture.set_can_shrink(True)
            picture.set_content_fit(Gtk.ContentFit.CONTAIN)
            picture.set_hexpand(True)
            picture.set_vexpand(True)
            canvas = Gtk.Box(hexpand=True, vexpand=True, css_classes=['kodex-image-canvas'])
            canvas.append(picture)

            title = Gtk.Label(label=rel, xalign=0, hexpand=True, ellipsize=3,
                              css_classes=['kodex-image-title'])
            metadata = Gtk.Label(label=dimensions, xalign=1, css_classes=['kodex-image-meta'])
            toolbar = Gtk.Box(spacing=12, margin_start=12, margin_end=12,
                              margin_top=7, margin_bottom=7, css_classes=['kodex-image-toolbar'])
            toolbar.append(title)
            toolbar.append(metadata)
            page_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
            page_content.append(toolbar)
            page_content.append(canvas)

            page = self.tabs.append(page_content)
            page.set_title(rel.rsplit('/', 1)[-1])
            page.set_tooltip(rel)
            self.image_previews[rel] = picture, metadata
            self.pages[rel] = page

        self.tabs.set_selected_page(self.pages[rel])
        self.refresh()
        self.on_active(self.current())
        return picture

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
        self.image_previews.pop(rel, None)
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
        self.stack.set_visible_child_name('tabs' if self.pages else 'empty')
        self.bar.set_visible(bool(self.pages))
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
