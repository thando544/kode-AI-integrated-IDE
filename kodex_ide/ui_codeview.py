"""One editable code view (one per open tab): gutter, live syntax colours and the current-line highlight."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Pango', '1.0')
from gi.repository import GLib, Gtk, Pango

from . import ui_layout, ui_theme  # noqa: E402
from .code_suggestions import (  # noqa: E402
    CodeSuggestionTarget,
    diagnostic_summaries,
    surrounding_code,
)
from .diagnostics import Diagnostic  # noqa: E402
from .documents import Document  # noqa: E402
from .highlight import KINDS, tokenize  # noqa: E402
from .languages_more import language_for  # noqa: E402
from .ui_find import FindBar  # noqa: E402
from .ui_keys import EditKeys, as_iter  # noqa: E402
from .ui_marks import Marks, gutter_width  # noqa: E402

BIG = 200_000  # beyond this many characters, recolour less often while typing


class CodeView(EditKeys, Marks, Gtk.Box):
    def __init__(self, document: Document, on_edit: Callable[[str], None], on_cursor: Callable[[int, int], None],
                 on_reload: Callable[[], None], on_check: Callable[[], None],
                 on_suggest: Callable[[CodeSuggestionTarget, str], None]):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.on_edit, self.on_cursor = on_edit, on_cursor
        self.on_check, self.on_suggest = on_check, on_suggest
        self.editable = document.editable
        self.language = language_for(document.rel)
        self.language_name = self.language.name if self.language else None
        self.cursor = (1, 1)
        self._loading, self._timer, self._lines = False, 0, 0
        self._diagnostics: list[Diagnostic] = []
        self._diagnostics_checked = False
        self._suggestion_target: CodeSuggestionTarget | None = None
        self.rel = document.rel
        parts = ui_layout.build(document.rel.replace('/', '  ›  '), document.editable, on_reload)
        self.path_label, self.chip, self.note, self.reload_button = parts.path_label, parts.chip, parts.note, parts.reload_button
        self.buffer, self.gutter_buffer, self.view, self.gutter, self.scroller = parts.buffer, parts.gutter_buffer, parts.view, parts.gutter, parts.scroller
        self.check_button = Gtk.Button(
            label='Check',
            css_classes=['flat'],
            tooltip_text='Run safe diagnostics on this file',
        )
        self.check_button.connect('clicked', lambda *_: self.on_check())
        self.problems_button = Gtk.MenuButton(
            label='Problems',
            css_classes=['flat'],
            tooltip_text='File problems (not checked)',
        )
        self.problems_popover, self.problems_list = self._build_problems_popover()
        self.problems_button.set_popover(self.problems_popover)
        self.suggest_button = Gtk.MenuButton(
            label='Suggest',
            css_classes=['flat'],
            tooltip_text='Request an AI code suggestion',
            sensitive=document.editable,
        )
        self.suggestion_stack, self.suggestion_entry, self.suggestion_status = self._build_suggestion_popover()
        self.suggest_button.set_popover(self.suggestion_popover)
        parts.bar.append(self.check_button)
        parts.bar.append(self.problems_button)
        parts.bar.append(self.suggest_button)
        self.append(parts.bar)
        self.append(parts.body)
        self.chip.set_label(self.language_name or 'Plain text')
        self.chip.set_visible(True)
        table = self.buffer.get_tag_table()
        for name in ('cline', *KINDS, 'agent-read'):  # later tags win, so the assistant marker sits above everything
            table.add(Gtk.TextTag(name=name))
        table.add(Gtk.TextTag(name='diagnostic-error', underline=Pango.Underline.ERROR))
        table.add(Gtk.TextTag(name='diagnostic-warning', underline=Pango.Underline.SINGLE))
        self.attach_keys()
        self.find = FindBar(self.buffer, self.view, self.editable, self.focus_text)
        self.insert_child_after(self.find, parts.bar)
        self.buffer.connect('changed', self._changed)
        self.buffer.connect('notify::cursor-position', self._moved)
        ui_theme.on_change(self.recolor)
        self.recolor()
        self.set_text(document.text)
        if not document.editable:
            self.note.set_label('Read-only')
            self.note.set_tooltip_text(document.reason)
            self.note.set_visible(True)

    def text(self) -> str:
        return self.buffer.get_text(self.buffer.get_start_iter(), self.buffer.get_end_iter(), False)

    @property
    def diagnostics(self) -> tuple[Diagnostic, ...]:
        return tuple(self._diagnostics)

    @property
    def diagnostics_checked(self) -> bool:
        return self._diagnostics_checked

    def set_text(self, text: str, keep_position: bool = False) -> None:
        """Replace everything without it counting as the person's typing or as an undoable edit."""
        offset = self.buffer.get_iter_at_mark(self.buffer.get_insert()).get_offset()
        self.clear_diagnostics()
        self._loading = True
        self.buffer.begin_irreversible_action()
        self.buffer.set_text(text)
        self.buffer.end_irreversible_action()
        self._loading = False
        self._sync_gutter()
        self._retokenize()
        self.buffer.place_cursor(self.buffer.get_iter_at_offset(min(offset, self.buffer.get_char_count()) if keep_position else 0))
        self._moved()

    def _changed(self, _buffer: Gtk.TextBuffer) -> None:
        if self._loading:
            return
        self.clear_highlight()
        self.clear_diagnostics()
        self.on_edit(self.text())
        self._sync_gutter()
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(1000 if self.buffer.get_char_count() > BIG else 200, self._tokens_due)

    def _tokens_due(self) -> bool:
        self._timer = 0
        self._retokenize()
        return False

    def _retokenize(self) -> None:
        start, end = self.buffer.get_start_iter(), self.buffer.get_end_iter()
        for kind in KINDS:
            self.buffer.remove_tag_by_name(kind, start, end)
        for first, last, kind in tokenize(self.text(), self.language):
            self.buffer.apply_tag_by_name(kind, self.buffer.get_iter_at_offset(first), self.buffer.get_iter_at_offset(last))

    def _sync_gutter(self) -> None:
        lines = self.buffer.get_line_count()
        if lines != self._lines:
            self._lines = lines
            self.gutter_buffer.set_text('\n'.join(str(n) for n in range(1, lines + 1)))
            self.gutter.set_size_request(gutter_width(lines, ui_theme.font_size()), -1)

    def _moved(self, *_args: object) -> None:
        cursor = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        self.cursor = (cursor.get_line() + 1, cursor.get_line_offset() + 1)
        self.buffer.remove_tag_by_name('cline', self.buffer.get_start_iter(), self.buffer.get_end_iter())
        if not self.buffer.get_has_selection():
            first, last = cursor.copy(), cursor.copy()
            first.set_line_offset(0)
            if not last.ends_line():
                last.forward_to_line_end()
            last.forward_char()
            self.buffer.apply_tag_by_name('cline', first, last)
        self.on_cursor(*self.cursor)

    def focus_text(self) -> None:
        self.view.grab_focus()

    def show_find(self, replace: bool = False) -> None:
        self.find.open(replace)

    def find_step(self, direction: int) -> None:
        """F3 / Shift+F3. Opens the bar first when it is hidden and nothing has been searched for yet."""
        if not self.find.get_visible():
            self.find.open()
        else:
            self.find.step(direction)

    def line_count(self) -> int:
        return self.buffer.get_line_count()

    def set_diagnostics(self, diagnostics: list[Diagnostic], *, checked: bool = True) -> None:
        self._diagnostics = diagnostics
        self._diagnostics_checked = checked
        start, end = self.buffer.get_bounds()
        for name in ('diagnostic-error', 'diagnostic-warning'):
            self.buffer.remove_tag_by_name(name, start, end)
        if checked:
            for diagnostic in diagnostics:
                line = min(max(diagnostic.line, 1), self.buffer.get_line_count())
                first = as_iter(self.buffer.get_iter_at_line(line - 1))
                last = first.copy()
                last.forward_to_line_end()
                if last.equal(first):
                    last.forward_char()
                tag = 'diagnostic-error' if diagnostic.severity == 'error' else 'diagnostic-warning'
                self.buffer.apply_tag_by_name(tag, first, last)
        self._refresh_problems()

    def clear_diagnostics(self) -> None:
        if not self._diagnostics and not self._diagnostics_checked:
            return
        self.set_diagnostics([], checked=False)

    def _build_problems_popover(self) -> tuple[Gtk.Popover, Gtk.Box]:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_start=8, margin_end=8,
                      margin_top=8, margin_bottom=8)
        box.set_size_request(380, -1)
        title = Gtk.Label(label='File Problems', xalign=0, css_classes=['heading'])
        box.append(title)
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.append(rows)
        popover = Gtk.Popover(child=box, position=Gtk.PositionType.BOTTOM)
        return popover, rows

    def _refresh_problems(self) -> None:
        while child := self.problems_list.get_first_child():
            self.problems_list.remove(child)
        if not self._diagnostics_checked:
            self.problems_list.append(Gtk.Label(label='Run Check to analyze this file.', xalign=0))
            self.problems_button.set_tooltip_text('File problems (not checked)')
            return
        if not self._diagnostics:
            self.problems_list.append(Gtk.Label(label='No issues found by built-in checks.', xalign=0))
            self.problems_button.set_tooltip_text('File problems (none found)')
            return
        self.problems_button.set_tooltip_text(f'{len(self._diagnostics)} file problem(s)')
        for diagnostic in self._diagnostics:
            content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, margin_top=3, margin_bottom=3,
                              margin_start=4, margin_end=4)
            content.append(Gtk.Label(label=f'{diagnostic.line}:{diagnostic.column}', valign=Gtk.Align.START))
            content.append(Gtk.Label(label=diagnostic.message, xalign=0, wrap=True, hexpand=True))
            button = Gtk.Button(child=content, halign=Gtk.Align.FILL, css_classes=['flat'])
            button.connect('clicked', lambda *_args, item=diagnostic: self._open_diagnostic(item))
            self.problems_list.append(button)

    def _open_diagnostic(self, diagnostic: Diagnostic) -> None:
        self.problems_popover.popdown()
        self.go_to(diagnostic.line, diagnostic.column)

    def _build_suggestion_popover(self) -> tuple[Gtk.Stack, Gtk.Entry, Gtk.Label]:
        stack = Gtk.Stack()
        stack.set_size_request(420, 300)
        prompt_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                              margin_start=10, margin_end=10, margin_top=10, margin_bottom=10)
        self.suggestion_prompt_page = prompt_page
        prompt_page.append(Gtk.Label(label='Describe the code change', xalign=0))
        entry = Gtk.Entry(placeholder_text='e.g. Add input validation')
        entry.connect('activate', lambda *_: self._generate_suggestion())
        prompt_page.append(entry)
        status = Gtk.Label(label='The AI suggestion will be previewed before insertion.',
                           xalign=0, wrap=True, css_classes=['dim-label'])
        prompt_page.append(status)
        generate = Gtk.Button(label='Generate suggestion', halign=Gtk.Align.END,
                              css_classes=['suggested-action'])
        generate.connect('clicked', lambda *_: self._generate_suggestion())
        prompt_page.append(generate)
        stack.add_named(prompt_page, 'prompt')

        preview_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                               margin_start=10, margin_end=10, margin_top=10, margin_bottom=10)
        preview_page.append(Gtk.Label(label='Review the suggestion before inserting it.', xalign=0))
        self.suggestion_preview = Gtk.TextView(
            editable=False, cursor_visible=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
            css_classes=['kodex-diff'],
        )
        self.suggestion_preview.set_size_request(400, 220)
        preview_page.append(Gtk.ScrolledWindow(vexpand=True, child=self.suggestion_preview))
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        dismiss = Gtk.Button(label='Dismiss')
        dismiss.connect('clicked', lambda *_: self._dismiss_suggestion())
        accept = Gtk.Button(label='Accept', css_classes=['suggested-action'])
        accept.connect('clicked', lambda *_: self._accept_suggestion())
        actions.append(dismiss)
        actions.append(accept)
        preview_page.append(actions)
        stack.add_named(preview_page, 'preview')
        popover = Gtk.Popover(child=stack, position=Gtk.PositionType.BOTTOM)
        self.suggestion_popover = popover
        return stack, entry, status

    def _generate_suggestion(self) -> None:
        task = self.suggestion_entry.get_text().strip()
        if not task:
            self.suggestion_status.set_label('Describe the code change you want first.')
            return
        source = self.text()
        bounds = self.buffer.get_selection_bounds()
        if bounds:
            first, last = bounds
        else:
            first = last = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        start_offset, end_offset = first.get_offset(), last.get_offset()
        selection = source[start_offset:end_offset]
        if len(selection) > MAX_SUGGESTION_SELECTION_CHARS:
            self.suggestion_status.set_label('Select a smaller code range before requesting a suggestion.')
            return
        target = CodeSuggestionTarget(
            path=self.rel,
            language=self.language_name or 'unknown',
            snapshot=source,
            selection=selection,
            surrounding_code=surrounding_code(source, start_offset, end_offset),
            start_offset=start_offset,
            end_offset=end_offset,
            line=first.get_line() + 1,
            column=first.get_line_offset() + 1,
            diagnostics=diagnostic_summaries([item.to_dict() for item in self._diagnostics]),
        )
        self._suggestion_target = target
        self.suggestion_status.set_label('Generating suggestion…')
        self.suggestion_prompt_page.set_sensitive(False)
        self.on_suggest(target, task)

    def show_suggestion(self, target: CodeSuggestionTarget, suggestion: str) -> None:
        if self.text() != target.snapshot:
            self._suggestion_target = None
            self.suggestion_status.set_label('This file changed while the suggestion was being generated. Try again.')
            self.suggestion_prompt_page.set_sensitive(True)
            return
        self._suggestion_target = target
        self.suggestion_preview.get_buffer().set_text(suggestion)
        self.suggestion_stack.set_visible_child_name('preview')
        self.suggestion_popover.popup()

    def suggestion_failed(self, message: str) -> None:
        self._suggestion_target = None
        self.suggestion_status.set_label(message)
        self.suggestion_prompt_page.set_sensitive(True)
        self.suggestion_stack.set_visible_child_name('prompt')
        self.suggestion_popover.popup()

    def _accept_suggestion(self) -> None:
        target = self._suggestion_target
        if target is None or self.text() != target.snapshot:
            self.suggestion_failed('This file changed; generate a fresh suggestion before accepting.')
            return
        replacement = self.suggestion_preview.get_buffer().get_text(
            *self.suggestion_preview.get_buffer().get_bounds(), False,
        )
        self.buffer.begin_user_action()
        self.buffer.delete(
            self.buffer.get_iter_at_offset(target.start_offset),
            self.buffer.get_iter_at_offset(target.end_offset),
        )
        insertion = self.buffer.get_iter_at_offset(target.start_offset)
        self.buffer.insert(insertion, replacement)
        self.buffer.place_cursor(self.buffer.get_iter_at_offset(target.start_offset + len(replacement)))
        self.buffer.end_user_action()
        self._suggestion_target = None
        self.suggestion_entry.set_text('')
        self.suggestion_status.set_label('Suggestion inserted in the editor. Save when ready.')
        self.suggestion_prompt_page.set_sensitive(True)
        self.suggestion_stack.set_visible_child_name('prompt')
        self.suggestion_popover.popdown()

    def _dismiss_suggestion(self) -> None:
        self._suggestion_target = None
        self.suggestion_prompt_page.set_sensitive(True)
        self.suggestion_stack.set_visible_child_name('prompt')
        self.suggestion_popover.popdown()

    def go_to(self, line: int, column: int = 1) -> None:
        """Put the caret on a 1-based line and column (clamped to the text) and scroll it into view."""
        line = min(max(line, 1), self.buffer.get_line_count())
        cursor = as_iter(self.buffer.get_iter_at_line(line - 1))
        cursor.set_line_offset(min(max(column, 1) - 1, max(cursor.get_chars_in_line() - 1, 0)))
        self.buffer.place_cursor(cursor)
        mark = self.buffer.create_mark(None, cursor, True)

        def scroll() -> bool:
            self.view.scroll_to_mark(mark, 0.1, True, 0.0, 0.4)
            self.buffer.delete_mark(mark)
            return False

        GLib.idle_add(scroll)
        self.view.grab_focus()

    def dispose(self) -> None:
        ui_theme.off_change(self.recolor)
        self.find.dispose()
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0


MAX_SUGGESTION_SELECTION_CHARS = 12_000
