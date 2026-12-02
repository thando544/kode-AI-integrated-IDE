"""Window behaviour for finding things: find and replace in the open file, go to line, and quick open."""
from __future__ import annotations

from .documents import Documents
from .search import project_files
from .ui_jump import QuickOpen, ask_line


class JumpActions:
    """Mixin for Window. Needs: editor, project, status and open_file()."""

    def _view(self):
        name = self.editor.current()  # type: ignore[attr-defined]
        return self.editor.view_for(name) if name else None  # type: ignore[attr-defined]

    def find_in_file(self) -> None:
        view = self._view()
        if view:
            view.show_find(False)

    def replace_in_file(self) -> None:
        view = self._view()
        if view:
            view.show_find(True)

    def find_next(self) -> None:
        view = self._view()
        if view:
            view.find_step(1)

    def find_previous(self) -> None:
        view = self._view()
        if view:
            view.find_step(-1)

    def go_to_line(self) -> None:
        view = self._view()
        if view:
            ask_line(self, view.line_count(), lambda line, column, v=view: v.go_to(line, column))  # type: ignore[arg-type]

    def quick_open(self) -> None:
        if self.project is None:  # type: ignore[attr-defined]
            self.status.say('Open a folder first')  # type: ignore[attr-defined]
            return
        QuickOpen(project_files(self.project), lambda rel: self.open_file(Documents.normalize(rel))).present(self)  # type: ignore[attr-defined,arg-type]
