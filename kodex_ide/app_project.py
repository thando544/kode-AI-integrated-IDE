"""Window behaviour about projects and files: opening folders, opening files, and sharing files with the assistant."""
from __future__ import annotations

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from .documents import Documents  # noqa: E402
from .safety import PathError, Project  # noqa: E402
from .settings import Settings  # noqa: E402
from .ui_dialogs import ask  # noqa: E402


class ProjectActions:
    """Mixin for Window. Needs: settings, status, tree, editor, controller, chat, title_widget, project, docs."""

    settings: Settings
    project: Project | None
    docs: Documents | None

    def choose_folder(self) -> None:
        dialog = Gtk.FileDialog(title='Open a project folder')

        def done(source: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
            try:
                folder = source.select_folder_finish(result)
            except GLib.Error:
                return
            if folder and folder.get_path():
                self.switch_project(folder.get_path())

        dialog.select_folder(self, None, done)  # type: ignore[arg-type]

    def switch_project(self, folder: str) -> None:
        unsaved = self.editor.unsaved()  # type: ignore[attr-defined]
        if not unsaved:
            self.open_project(folder)
            return
        ask(self, 'Unsaved changes', f'{len(unsaved)} file(s) have unsaved changes. Opening another folder will discard them.',  # type: ignore[arg-type]
            [('cancel', 'Cancel', None), ('discard', 'Discard and open', 'destructive')], 'cancel', 'cancel',
            lambda choice: self.open_project(folder) if choice == 'discard' else None)

    def open_project(self, folder: str) -> None:
        try:
            project = Project(folder)
        except PathError as error:
            self.chat.notice(str(error))  # type: ignore[attr-defined]
            return
        self.project, self.docs = project, Documents(project)
        self.configure_terminal_suggestions()  # type: ignore[attr-defined]
        self.settings.set('last_project', str(project.root))
        self.title_widget.set_subtitle(str(project.root))  # type: ignore[attr-defined]
        self.tree.load(project)  # type: ignore[attr-defined]
        self.editor.set_project(self.docs)  # type: ignore[attr-defined]
        self.controller.set_project(project)  # type: ignore[attr-defined]
        self.chat.info(f'Opened {project.root}')  # type: ignore[attr-defined]
        if hasattr(self, '_refresh_palette'):
            self._refresh_palette()  # type: ignore[attr-defined]
        self.status.say('Ready')  # type: ignore[attr-defined]

    def reload_tree(self) -> None:
        self.tree.reload()  # type: ignore[attr-defined]

    def open_file(self, rel: str, first: int = 0, last: int = 0) -> None:
        """Open a file in a tab. Called by a click in the explorer and by the assistant when it reads a file."""
        if self.editor.open_file(rel, first, last, focus=not first):  # type: ignore[attr-defined]
            self.tree.select(Documents.normalize(rel))  # type: ignore[attr-defined]
            self.status.say(rel)  # type: ignore[attr-defined]

    def edit_guard(self, rel: str) -> str | None:
        """Runs on the assistant's thread. It only reads, so it cannot disturb the editor."""
        return self.docs.assistant_may_edit(rel) if self.docs else None

    def assistant_edited(self, rel: str) -> None:
        """The assistant wrote a file: show the new text in its tab (or open it) and tell the person."""
        rel = Documents.normalize(rel)
        self.editor.reload(rel)  # type: ignore[attr-defined]
        self.open_file(rel)
        self.status.say(f'KODEX changed {rel}')  # type: ignore[attr-defined]

