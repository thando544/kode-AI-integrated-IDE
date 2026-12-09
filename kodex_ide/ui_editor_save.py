"""Saving and closing for the tabbed editor: conflict prompts and the "save changes?" question."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version('Adw', '1')
from gi.repository import Adw  # noqa: E402

from .documents import DocumentError, Documents  # noqa: E402
from .ui_dialogs import ask  # noqa: E402


class SaveFlow:
    """Mixin for Editor. Needs self.docs, self.tabs, self.pages, self.on_status, self.current(), self.reload(), self.refresh(), self.forget()."""

    docs: Documents | None
    tabs: Adw.TabView
    pages: dict[str, Adw.TabPage]
    on_status: Callable[[str], None]
    diagnose_saved_file: Callable[[str], None]

    def rel_of(self, page: Adw.TabPage) -> str | None:
        return next((rel for rel, candidate in self.pages.items() if candidate == page), None)

    def save(self, rel: str | None = None) -> None:
        rel = rel or self.current()  # type: ignore[attr-defined]
        if rel is None or self.docs is None or rel not in self.docs.open:
            return
        document = self.docs.open[rel]
        if not document.editable:
            self.on_status(document.reason or 'This file is read-only.')
            return
        try:
            self.docs.save(rel)
        except DocumentError as error:
            if document.external_change:
                ask(self.get_root(), 'File changed on disk', str(error),  # type: ignore[attr-defined]
                    [('cancel', 'Cancel', None), ('reload', 'Reload from disk', None), ('overwrite', 'Save anyway', 'destructive')],
                    'cancel', 'cancel', lambda choice, r=rel: self._conflict_answer(r, choice))
            else:
                self.on_status(str(error))
            return
        self.on_status(f'Saved {rel}')
        self.refresh()  # type: ignore[attr-defined]
        self.diagnose_saved_file(rel)

    def _conflict_answer(self, rel: str, choice: str) -> None:
        if choice == 'reload':
            self.reload(rel)  # type: ignore[attr-defined]
        elif choice == 'overwrite' and self.docs is not None:
            try:
                self.docs.save(rel, overwrite=True)
            except DocumentError as error:
                self.on_status(str(error))
                return
            self.on_status(f'Saved {rel}')
            self.refresh()  # type: ignore[attr-defined]
            self.diagnose_saved_file(rel)

    def save_all(self) -> None:
        if self.docs is None:
            return
        for rel in self.docs.dirty_files():
            if self.docs.open[rel].editable:
                self.save(rel)

    def unsaved(self) -> list[str]:
        return self.docs.dirty_files() if self.docs else []

    def on_close_page(self, _tabs: Adw.TabView, page: Adw.TabPage) -> bool:
        """True means "I will answer later" (a question is on screen). False lets the tab close now."""
        rel = self.rel_of(page)
        document = self.docs.open.get(rel) if self.docs and rel else None
        if document is None or not document.dirty:
            if rel:
                self.forget(rel)  # type: ignore[attr-defined]
            return False
        ask(self.get_root(), f'Save changes to {rel.rsplit("/", 1)[-1]}?', 'Your changes will be lost if you do not save them.',  # type: ignore[attr-defined]
            [('cancel', 'Cancel', None), ('discard', 'Discard', 'destructive'), ('save', 'Save', 'suggested')], 'save', 'cancel',
            lambda choice, r=rel, p=page: self._close_answer(r, p, choice))
        return True

    def _close_answer(self, rel: str, page: Adw.TabPage, choice: str) -> None:
        if choice == 'save' and self.docs is not None:
            try:
                self.docs.save(rel)
            except DocumentError as error:
                self.on_status(str(error))  # for example "changed on disk": keep the tab open so nothing is lost
                self.tabs.close_page_finish(page, False)
                return
            choice = 'discard'  # saved, so closing now loses nothing
        if choice == 'discard':
            self.tabs.close_page_finish(page, True)
            self.forget(rel)  # type: ignore[attr-defined]
        else:
            self.tabs.close_page_finish(page, False)
