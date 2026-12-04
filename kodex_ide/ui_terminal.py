"""A user-operated VTE terminal panel, separate from the AI tool system."""
from __future__ import annotations

import os
import shutil
import signal
from pathlib import Path
from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('Vte', '3.91')
from gi.repository import Gdk, GLib, Gtk, Vte  # noqa: E402

from .safety import Project  # noqa: E402
from .terminal_safety import CommandRisk, classify_command, required_confirmations  # noqa: E402
from .terminal_suggestions import (  # noqa: E402
    DebouncedSuggestions, SuggestionResponse, TerminalSuggestion, TerminalSuggestionService,
)
from .ui_dialogs import ask  # noqa: E402


def shell_argv(environ: dict[str, str] | None = None) -> list[str]:
    """Choose the configured interactive shell, with a POSIX shell fallback."""
    values = environ if environ is not None else os.environ
    configured = values.get('SHELL', '')
    shell = configured if configured and os.path.isfile(configured) and os.access(configured, os.X_OK) else None
    shell = shell or shutil.which('bash') or shutil.which('sh') or '/bin/sh'
    return [shell, '-i']


class TerminalPanel(Gtk.Box):
    def __init__(self, working_directory: Callable[[], str], on_close: Callable[[], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                         margin_start=8, margin_end=8, margin_top=6, margin_bottom=6,
                         css_classes=['kodex-terminal-panel'])
        self._working_directory = working_directory
        self._on_close = on_close
        self._closed = False
        self._session_sequence = 0
        self._sessions: dict[str, dict[str, object]] = {}
        self._debouncer: DebouncedSuggestions | None = None
        self._suggestion_generation = 0
        self._suggestions: list[TerminalSuggestion] = []
        self._selected_suggestion = -1

        header = Gtk.Box(spacing=6)
        header.append(Gtk.Label(label='Terminal', xalign=0, css_classes=['kodex-terminal-title']))
        self.view_stack = Gtk.Stack(hexpand=True, vexpand=True, transition_type=Gtk.StackTransitionType.NONE)
        self.session_stack = Gtk.Stack(hexpand=True, vexpand=True, transition_type=Gtk.StackTransitionType.NONE)
        self.session_stack.connect('notify::visible-child-name', self._active_session_changed)
        terminal_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        terminal_page.append(self.session_stack)
        self.view_stack.add_titled(terminal_page, 'terminal', 'Terminal')
        output_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        output_header = Gtk.Box(spacing=6, margin_start=8, margin_end=8, margin_top=5, margin_bottom=3)
        output_header.append(Gtk.Label(label='IDE messages', xalign=0, hexpand=True, css_classes=['kodex-info']))
        clear_output = Gtk.Button(icon_name='edit-clear-symbolic', css_classes=['flat'], tooltip_text='Clear IDE output')
        clear_output.connect('clicked', lambda *_: self.clear_output())
        output_header.append(clear_output)
        output_page.append(output_header)
        self.output_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True, css_classes=['kodex-output'],
                                        wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=10, right_margin=10,
                                        top_margin=6, bottom_margin=6)
        output_scroll = Gtk.ScrolledWindow(vexpand=True, child=self.output_view)
        output_page.append(output_scroll)
        self.output_view.get_buffer().set_text('No IDE messages yet. Shell output appears in the Terminal panel.')
        self.view_stack.add_titled(output_page, 'output', 'Output')
        self.view_stack.connect('notify::visible-child-name', self._panel_page_changed)
        self.panel_switcher = Gtk.StackSwitcher(stack=self.view_stack)
        header.append(self.panel_switcher)
        self.status = Gtk.Label(label='Stopped', xalign=1, css_classes=['kodex-info'])
        header.append(self.status)
        self.session_switcher = Gtk.StackSwitcher(stack=self.session_stack)
        header.append(self.session_switcher)
        add_session = Gtk.Button(icon_name='list-add-symbolic', css_classes=['flat'], tooltip_text='New terminal session')
        add_session.connect('clicked', lambda *_: self.new_session(start=True))
        header.append(add_session)
        close_session = Gtk.Button(icon_name='window-close-symbolic', css_classes=['flat'], tooltip_text='Close current terminal session')
        close_session.connect('clicked', lambda *_: self.close_session())
        header.append(close_session)
        self.suggest_button = Gtk.MenuButton(label='Suggest', tooltip_text='Find project commands and request contextual suggestions')
        self.suggest_popover = Gtk.Popover()
        self.suggest_popover.set_child(self._suggestion_widget())
        self.suggest_button.set_popover(self.suggest_popover)
        header.append(self.suggest_button)
        close = Gtk.Button(icon_name='window-close-symbolic', css_classes=['flat'],
                           tooltip_text='Hide terminal')
        close.connect('clicked', lambda *_: self._on_close())
        header.append(close)

        self.append(header)
        self.append(self.view_stack)
        self.new_session(start=False)
        self.set_size_request(-1, 160)

    def _panel_page_changed(self, *_args) -> None:
        self.session_switcher.set_visible(self.view_stack.get_visible_child_name() == 'terminal')

    def append_output(self, text: str) -> None:
        """Mirror concise IDE status messages in the Output page; shell output stays in VTE."""
        buffer = self.output_view.get_buffer()
        begin, end = buffer.get_bounds()
        lines = buffer.get_text(begin, end, False).splitlines()
        if lines == ['No IDE messages yet. Shell output appears in the Terminal panel.']:
            lines.clear()
        lines.append(text)
        buffer.set_text('\n'.join(lines[-500:]))
        end = buffer.get_end_iter()
        self.output_view.scroll_to_iter(end, 0, False, 0, 1)

    def clear_output(self) -> None:
        self.output_view.get_buffer().set_text('No IDE messages yet. Shell output appears in the Terminal panel.')

    def _suggestion_widget(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                      margin_start=10, margin_end=10, margin_top=10, margin_bottom=10)
        box.set_size_request(440, 340)
        box.append(Gtk.Label(label='Describe what you want to do', xalign=0))
        self.suggestion_entry = Gtk.Entry(placeholder_text='e.g. run the backend tests', activates_default=False)
        self.suggestion_entry.connect('changed', self._query_changed)
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._suggestion_key)
        self.suggestion_entry.add_controller(keys)
        box.append(self.suggestion_entry)
        self.suggestion_status = Gtk.Label(label='Project commands are discovered locally. AI suggestions are optional.',
                                           xalign=0, wrap=True, css_classes=['dim-label'])
        box.append(self.suggestion_status)
        self.suggestion_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE,
                                           css_classes=['boxed-list'])
        scroll = Gtk.ScrolledWindow(vexpand=True, child=self.suggestion_list)
        box.append(scroll)
        dismiss = Gtk.Button(label='Dismiss', halign=Gtk.Align.END)
        dismiss.connect('clicked', lambda *_: self.suggest_popover.popdown())
        box.append(dismiss)
        return box

    def configure_suggestions(self, project: Project | None, provider=None, model: str = '') -> None:
        """Replace project/provider context and invalidate all outstanding suggestion work."""
        self._suggestion_generation += 1
        if self._debouncer:
            self._debouncer.close()
            self._debouncer = None
        if project is None:
            self.suggestion_status.set_label('Open a project to discover its commands.')
        elif provider is not None:
            self._debouncer = DebouncedSuggestions(
                TerminalSuggestionService(project, provider, model),
                lambda _response: None,
            )
            self.suggestion_status.set_label('Type at least 4 characters. Project commands are matched locally.')
        else:
            self.suggestion_status.set_label('AI suggestions are unavailable. The terminal remains usable.')
        self._clear_suggestions()

    def current_working_directory(self) -> str | None:
        state = self._active_state()
        pid = state.get('pid') if state else None
        if pid is None:
            return str(state.get('cwd') or self._working_directory()) if state else self._working_directory()
        try:
            return os.readlink(f'/proc/{pid}/cwd')
        except OSError:
            return self._working_directory()

    def _active_state(self) -> dict[str, object] | None:
        name = self.session_stack.get_visible_child_name()
        return self._sessions.get(name) if name else None

    def _active_session_changed(self, *_args) -> None:
        state = self._active_state()
        if state:
            self.terminal = state['terminal']
            self.status.set_label('Running' if state.get('pid') else
                                  'Starting…' if state.get('starting') else 'Stopped')
        else:
            self.terminal = None
            self.status.set_label('No session')

    def new_session(self, *, start: bool = True) -> None:
        if self._closed:
            return
        cwd = self.current_working_directory()
        self._session_sequence += 1
        name = f'terminal-{self._session_sequence}'
        terminal = Vte.Terminal()
        terminal.set_scrollback_lines(10000)
        terminal.set_scroll_on_output(False)
        terminal.set_audible_bell(False)
        terminal.set_size(100, 18)
        terminal.set_vexpand(True)
        terminal.set_hexpand(True)
        self._sessions[name] = {'terminal': terminal, 'pid': None, 'starting': False, 'cwd': cwd}
        terminal.connect('child-exited', lambda _terminal, status, key=name: self._child_exited(key, status))
        self.session_stack.add_titled(terminal, name, f'Terminal {self._session_sequence}')
        self.session_stack.set_visible_child_name(name)
        if start:
            self._start_session(name)

    def close_session(self) -> None:
        name = self.session_stack.get_visible_child_name()
        if not name:
            return
        state = self._sessions.pop(name, None)
        if state:
            pid = state.get('pid')
            if pid:
                try:
                    os.kill(pid, signal.SIGHUP)
                except ProcessLookupError:
                    pass
            self.session_stack.remove(state['terminal'])
        if not self._sessions:
            self.terminal = None
            self.status.set_label('No session')

    def _start_session(self, name: str) -> None:
        state = self._sessions.get(name)
        if self._closed or state is None or state.get('starting') or state.get('pid'):
            return
        cwd = str(state.get('cwd') or self._working_directory())
        if not Path(cwd).is_dir():
            cwd = str(Path.home())
        state['starting'] = True
        if self.session_stack.get_visible_child_name() == name:
            self.status.set_label('Starting…')
        terminal = state['terminal']
        terminal.spawn_async(
            pty_flags=Vte.PtyFlags.DEFAULT,
            working_directory=cwd,
            argv=shell_argv(),
            envv=None,
            spawn_flags=GLib.SpawnFlags.DEFAULT,
            child_setup=None,
            timeout=-1,
            cancellable=None,
            callback=self._spawned,
            user_data=name,
        )

    def _start_active_session(self) -> None:
        name = self.session_stack.get_visible_child_name()
        if name:
            self._start_session(name)

    def _query_changed(self, entry: Gtk.Entry) -> None:
        self._suggestion_generation += 1
        if not self._debouncer:
            return
        generation = self._suggestion_generation
        # The debouncer invalidates its worker result; this generation also guards
        # callbacks already queued on GTK's main context.
        self._debouncer.request(
            entry.get_text(), self.current_working_directory() or '',
            lambda response: GLib.idle_add(self._show_suggestions_if_current, generation, response),
            lambda response: GLib.idle_add(self._show_suggestions_if_current, generation, response),
        )
        self.suggestion_status.set_label('Looking for matching project commands…')

    def show_suggestions(self, query: str = '') -> None:
        """Reveal the optional suggestion UI for an explicit palette request."""
        self.suggestion_entry.set_text(query)
        self.suggest_popover.popup()
        self.suggestion_entry.grab_focus()

    def _show_suggestions_if_current(self, generation: int, response: SuggestionResponse) -> bool:
        if generation != self._suggestion_generation:
            return False
        return self._show_suggestions(response)

    def _show_suggestions(self, response: SuggestionResponse) -> bool:
        self._suggestions = list(response.local + response.contextual)
        self._selected_suggestion = -1
        self._clear_suggestion_rows()
        for suggestion in self._suggestions:
            risk_label = f' · {suggestion.risk.level.upper()} review' if suggestion.risk.level != 'normal' else ''
            row_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=5, margin_bottom=5,
                              margin_start=6, margin_end=6)
            row_box.append(Gtk.Label(label=suggestion.command, xalign=0, wrap=True,
                                     selectable=True, css_classes=['monospace']))
            row_box.append(Gtk.Label(label=f'{suggestion.source}{risk_label} — {suggestion.explanation}',
                                     xalign=0, wrap=True, css_classes=['dim-label']))
            row = Gtk.ListBoxRow(child=row_box)
            row.set_activatable(True)
            row.connect('activate', lambda _row, item=suggestion: self._review_suggestion(item))
            self.suggestion_list.append(row)
        if response.pending:
            self.suggestion_status.set_label('Project matches are ready. Getting contextual suggestions…')
        elif response.error:
            self.suggestion_status.set_label(f'AI unavailable: {response.error} Local project matches remain available.')
        elif not self._suggestions:
            self.suggestion_status.set_label('No matching project commands or AI suggestions.')
        else:
            self.suggestion_status.set_label('Select a command to review it. Copying never runs it.')
        return False

    def _clear_suggestions(self) -> None:
        self._suggestions = []
        self._selected_suggestion = -1
        self._clear_suggestion_rows()

    def _clear_suggestion_rows(self) -> None:
        child = self.suggestion_list.get_first_child()
        while child:
            following = child.get_next_sibling()
            self.suggestion_list.remove(child)
            child = following

    def _suggestion_key(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.suggest_popover.popdown()
            return True
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up) and self._suggestions:
            delta = 1 if keyval == Gdk.KEY_Down else -1
            self._selected_suggestion = (self._selected_suggestion + delta) % len(self._suggestions)
            self.suggestion_list.select_row(self.suggestion_list.get_row_at_index(self._selected_suggestion))
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and 0 <= self._selected_suggestion < len(self._suggestions):
            self._review_suggestion(self._suggestions[self._selected_suggestion])
            return True
        return False

    def _review_suggestion(self, suggestion: TerminalSuggestion) -> None:
        risk = classify_command(suggestion.command, source=suggestion.source)
        if risk.blocked:
            self.suggestion_status.set_label('This command is blocked from suggestion handoff.')
            return
        self._confirm_copy(suggestion.command, risk)

    def _confirm_copy(self, command: str, risk: CommandRisk, *, approvals: int = 0) -> None:
        required = required_confirmations(risk)
        if risk.blocked or required == 0:
            self.suggestion_status.set_label('This command is blocked from suggestion handoff.')
            return
        if risk.level in {'production', 'destructive'} and approvals < required - 1:
            heading = 'Confirm production command' if risk.level == 'production' else 'Confirm destructive command'
            ask(self, heading, f'Review this complete command before copying:\n\n{command}\n\n{risk.reason}',
                [('cancel', 'Cancel', None), ('continue', 'Review again', 'destructive')], 'cancel', 'cancel',
                lambda choice: self._confirm_copy(command, risk, approvals=approvals + 1) if choice == 'continue' else None)
            return
        if approvals < required:
            ask(self, 'Confirm command copy', f'The complete command will be copied to the clipboard only. It will not run:\n\n{command}\n\n{risk.reason}',
                [('cancel', 'Cancel', None), ('copy', 'Copy command', 'destructive')], 'cancel', 'cancel',
                lambda choice: self._copy_command(command) if choice == 'copy' else None)
            return
        ask(self, 'Review command', f'Copy this complete command to the clipboard? It will not run.\n\n{command}',
            [('cancel', 'Cancel', None), ('copy', 'Copy command', 'suggested')], 'copy', 'cancel',
            lambda choice: self._copy_command(command) if choice == 'copy' else None)

    def _copy_command(self, command: str) -> None:
        display = Gdk.Display.get_default()
        if display:
            display.get_clipboard().set_text(command)
            self.suggestion_status.set_label('Command copied. Paste and run it yourself in the terminal.')

    def start(self) -> None:
        if self._closed:
            return
        if not self._sessions:
            self.new_session(start=True)
        else:
            self._start_active_session()

    def _spawned(self, _terminal, pid: int, error, name: str) -> None:
        state = self._sessions.get(name)
        if state is None:
            if pid:
                try:
                    os.kill(pid, signal.SIGHUP)
                except ProcessLookupError:
                    pass
            return
        state['starting'] = False
        if error is not None:
            state['error'] = str(error)
            if self.session_stack.get_visible_child_name() == name:
                self.status.set_label(f'Shell failed: {error}')
            return
        if self._closed:
            try:
                os.kill(pid, signal.SIGHUP)
            except ProcessLookupError:
                pass
            return
        state['pid'] = pid
        if self.session_stack.get_visible_child_name() == name:
            self.status.set_label('Running')

    def _child_exited(self, name: str, status: int) -> None:
        state = self._sessions.get(name)
        if state is None:
            return
        state['pid'] = None
        state['starting'] = False
        state['exit_status'] = status
        if self.session_stack.get_visible_child_name() == name:
            self.status.set_label(f'Exited ({status})')

    def close(self) -> None:
        """Hang up the shell when the application window closes."""
        if self._closed:
            return
        self._closed = True
        if self._debouncer:
            self._debouncer.close()
            self._debouncer = None
        self._suggestion_generation += 1
        for state in self._sessions.values():
            pid = state.get('pid')
            if not pid:
                continue
            try:
                os.kill(pid, signal.SIGHUP)
            except ProcessLookupError:
                pass
        self._sessions.clear()

