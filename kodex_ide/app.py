"""KODEX IDE main window (GTK4 + libadwaita)."""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Any

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import app_keys, ui_theme  # noqa: E402
from .app_chrome import ChromeActions  # noqa: E402
from .app_jump import JumpActions  # noqa: E402
from .app_project import ProjectActions  # noqa: E402
from .code_suggestions import CodeSuggestionTarget, generate_code_suggestion  # noqa: E402
from .controller import Controller  # noqa: E402
from .documents import Documents  # noqa: E402
from .providers import ProviderError, create_provider_from_settings  # noqa: E402
from .providers.kodex import PROVIDER_ID as KODEX_PROVIDER_ID  # noqa: E402
from .providers.ollama import PROVIDER_ID as OLLAMA_PROVIDER_ID  # noqa: E402

from .safety import Project  # noqa: E402
from .settings import Settings  # noqa: E402
from .ui_chat import ChatPanel  # noqa: E402
from .ui_codeview import CodeView  # noqa: E402
from .ui_editor import Editor  # noqa: E402
from .ui_menu import AppearanceMenu  # noqa: E402
from .ui_palette import Command, CommandPalette  # noqa: E402
from .ui_status import StatusBar  # noqa: E402
from .ui_terminal import TerminalPanel  # noqa: E402
from .ui_tree import FileTree  # noqa: E402

APP_ID = 'dev.kodex.ide'
ICON_DIR = Path(__file__).resolve().parent.parent / 'assets' / 'icons'


def use_app_icon() -> None:
    """Make the icon available even when the app has not been installed, and use it for every window."""
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.IconTheme.get_for_display(display).add_search_path(str(ICON_DIR))
    Gtk.Window.set_default_icon_name(APP_ID)


class Window(ProjectActions, ChromeActions, JumpActions, Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, folder: str | None, settings: Settings | None = None):
        Adw.ApplicationWindow.__init__(self, application=app, title='KODEX IDE', default_width=1360, default_height=840)
        self.settings = settings or Settings()
        ui_theme.install(self.settings)
        use_app_icon()
        self.provider = create_provider_from_settings(self.settings.provider_values())
        self.client = self.provider  # compatibility alias
        self.project: Project | None = None
        self.docs: Documents | None = None
        self.status = StatusBar()
        self.tree = FileTree(self.open_file, self.status.say, self._explorer_mutation_guard)
        self.editor = Editor(self.status.say, self.dirty_changed, self.cursor_moved, self.tab_changed,
                             self.choose_folder, self._request_code_suggestion)
        self.chat = ChatPanel(
            lambda text: self.controller.send(text), lambda: self.controller.stop(),
            lambda: self.controller.new_conversation(), self._provider_changed, self._model_changed,
        )
        self.terminal_panel = TerminalPanel(self._terminal_working_directory, self._hide_terminal)
        self.status.listen(self.terminal_panel.append_output)
        self.controller = Controller(
            self.provider, self.chat, self.open_file, self.reload_tree, self.edit_guard, self.assistant_edited,
            model=str(self.settings.provider_values()['model']),
            editor_context=self._agent_editor_context,
        )
        self.title_widget = Adw.WindowTitle(title='KODEX IDE', subtitle='No project open')
        self.menu = AppearanceMenu(self.choose_theme, self.change_font)
        self.palette = CommandPalette()
        self.set_content(self._layout())
        app_keys.install(self, {
            '<Control>s': lambda: self.editor.save(), '<Control><Shift>s': self.editor.save_all, '<Control>w': self.editor.close_current,
            '<Control>o': self.choose_folder, '<Control>equal': lambda: self.change_font(1), '<Control>plus': lambda: self.change_font(1),
            '<Control>minus': lambda: self.change_font(-1), '<Control>0': self.reset_font,
            '<Control>k': lambda: self.chat.composer.entry.grab_focus(), '<Control>b': self._toggle_explorer,
            '<Control><Shift>b': self._toggle_assistant, '<Control><Shift>t': lambda: self.terminal_toggle.set_active(not self.terminal_toggle.get_active()),
            '<Control>f': self.find_in_file, '<Control>h': self.replace_in_file, 'F3': self.find_next, '<Shift>F3': self.find_previous,
            '<Control>g': self.go_to_line, '<Control>p': self.quick_open,
            '<Control><Shift>p': self.palette.open,
        })
        self.connect('close-request', self.close_request)
        self.connect('notify::is-active', lambda *_: self.editor.check_disk() if self.is_active() else None)
        self.refresh_menu()
        self._refresh_palette()
        self._refresh_models()
        GLib.idle_add(self._restore_workspace_positions)
        remembered = str(self.settings.get('last_project'))
        start = folder or (remembered if remembered and Path(remembered).is_dir() else None)
        if start:
            self.open_project(start)

    def _agent_editor_context(self) -> str:
        lines = []

        if self.project is None:
            return (
                'IDE CONTEXT (captured when the request was sent)\n'
                'No project is currently open.'
            )

        lines.append(f'Project root: {self.project.root}')

        rel = self.editor.current()
        if not rel:
            lines.append('Active editor file: none')
            return 'IDE CONTEXT (captured when the request was sent)\n' + '\n'.join(lines)

        view = self.editor.view_for(rel)
        if view is None:
            lines.append(f'Active editor file: {rel}')
            return 'IDE CONTEXT (captured when the request was sent)\n' + '\n'.join(lines)

        document = self.docs.open.get(rel) if self.docs else None
        source = view.text()
        cursor_line, cursor_column = view.cursor

        lines.extend([
            f'Active editor file: {rel}',
            f'Language: {view.language_name or "unknown"}',
            f'Cursor: line {cursor_line}, column {cursor_column}',
            f'Unsaved changes: {"yes" if document and document.dirty else "no"}',
        ])
        if not view.diagnostics_checked:
            lines.append('Diagnostics: not run since the active editor was last changed.')
        elif not view.diagnostics:
            lines.append('Diagnostics: no issues found by built-in checks in the current editor buffer.')
        else:
            lines.append('Current editor diagnostics (computed from the current buffer):')
            lines.extend(
                f'{item.path}:{item.line}:{item.column} {item.severity} ({item.code}): {item.message}'
                for item in view.diagnostics[:20]
            )
        lines.append('Active editor contents:')

        if len(source) > 6000:
            source = source[:6000] + (
                '\n\n[Editor context truncated. '
                'Use read_file to inspect the remaining contents.]'
            )

        lines.append(source or '[The active file is empty.]')
        return 'IDE CONTEXT (captured when the request was sent)\n' + '\n'.join(lines)

    def _request_code_suggestion(self, rel: str, target: CodeSuggestionTarget, task: str) -> None:
        view = self.editor.view_for(rel)
        if view is None:
            return
        provider, model = self.provider, str(self.settings.provider_values()['model'])

        def work() -> None:
            try:
                suggestion = generate_code_suggestion(provider, model, target, task)
            except (ProviderError, OSError, TimeoutError, ValueError) as error:
                GLib.idle_add(self._complete_code_suggestion, view, target, None, str(error))
                return
            GLib.idle_add(self._complete_code_suggestion, view, target, suggestion, '')

        threading.Thread(target=work, daemon=True).start()

    def _complete_code_suggestion(
        self,
        view: CodeView,
        target: CodeSuggestionTarget,
        suggestion: str | None,
        error: str,
    ) -> bool:
        if self.editor.view_for(target.path) is not view:
            return False
        if suggestion is None:
            view.suggestion_failed(error or 'The provider could not generate a code suggestion.')
        else:
            view.show_suggestion(target, suggestion)
        return False

    def _run_project_type_check(self) -> None:
        if self.controller.busy:
            self.status.say('Wait for the current AI request to finish before running project checks.')
            return
        self.controller.send(
            'Run the configured project type check using run_checks with check=typecheck. '
            'Do not edit files. Report the exact result.'
        )

    def _terminal_working_directory(self) -> str:
        return str(self.project.root) if self.project else str(Path.home())

    def configure_terminal_suggestions(self) -> None:
        if self.project is None:
            self.terminal_panel.configure_suggestions(None)
            return
        try:
            provider = create_provider_from_settings(self.settings.provider_values())
            # Keep suggestion latency bounded without changing the Agent provider timeout.
            if hasattr(provider, 'timeout'):
                provider.timeout = 15.0
            self.terminal_panel.configure_suggestions(
                self.project, provider, str(self.settings.provider_values()['model'])
            )
        except (ProviderError, ValueError, RuntimeError) as error:
            self.terminal_panel.configure_suggestions(self.project)
            self.status.say(f'Terminal suggestions unavailable: {error}')

    def _explorer_mutation_guard(self, rel: str, operation: str) -> bool:
        if self.docs is None:
            return True
        prefix = rel.rstrip('/') + '/'
        open_paths = [path for path in self.docs.open
                      if path == rel or (rel and path.startswith(prefix))]
        if open_paths:
            self.status.say(f'Close open editor tab(s) before you {operation} {rel}.')
            return False
        return True

    def _terminal_toggled(self, button: Gtk.ToggleButton) -> None:
        visible = button.get_active()
        self.terminal_panel.set_visible(visible)
        self.settings.set('terminal_visible', visible)
        if visible:
            height = self.workspace_paned.get_height()
            if height > 0:
                self.workspace_paned.set_position(max(350, height - int(self.settings.get('pane_terminal_height'))))
            self.terminal_panel.start()
        self._schedule_workspace_save()

    def _explorer_toggled(self, button: Gtk.ToggleButton) -> None:
        visible = button.get_active()
        self.tree.set_visible(visible)
        self.settings.set('show_explorer', visible)

    def _assistant_toggled(self, button: Gtk.ToggleButton) -> None:
        visible = button.get_active()
        self.chat.set_visible(visible)
        self.settings.set('show_chat', visible)
        if visible:
            self._schedule_assistant_width_restore()

    def _toggle_explorer(self) -> None:
        self.explorer_toggle.set_active(not self.explorer_toggle.get_active())

    def _toggle_assistant(self) -> None:
        self.assistant_toggle.set_active(not self.assistant_toggle.get_active())

    def _toggle_terminal(self) -> None:
        self.terminal_toggle.set_active(not self.terminal_toggle.get_active())

    def _show_terminal_suggestions(self) -> None:
        if not self.terminal_toggle.get_active():
            self.terminal_toggle.set_active(True)
        self.terminal_panel.show_suggestions('run project')

    def _new_file(self) -> None:
        if self.project is None:
            self.status.say('Open a folder before creating a file.')
            return
        self.tree.new_file()

    def _new_folder(self) -> None:
        if self.project is None:
            self.status.say('Open a folder before creating a folder.')
            return
        self.tree.new_folder()

    def _menu_button(self, icon: str, tooltip: str, actions: list[tuple[str, Any]]) -> Gtk.MenuButton:
        button = Gtk.MenuButton(icon_name=icon, tooltip_text=tooltip, css_classes=['flat'])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                      margin_start=5, margin_end=5, margin_top=5, margin_bottom=5)
        popover = Gtk.Popover(child=box)
        button.set_popover(popover)
        for label, callback in actions:
            item = Gtk.Button(label=label, halign=Gtk.Align.FILL, css_classes=['flat'])
            item.connect('clicked', lambda _item, action=callback: (popover.popdown(), action()))
            box.append(item)
        return button

    def _refresh_palette(self) -> None:
        commands = [
            Command('Open Folder…', 'Choose a workspace folder', self.choose_folder, 'project workspace folder'),
            Command('Search Files…', 'Find a file by name', self.quick_open, 'filename file search'),
            Command('Toggle Explorer', 'Show or hide project navigation', self._toggle_explorer, 'navigation sidebar'),
            Command('Toggle Terminal', 'Show or hide the VTE terminal', self._toggle_terminal, 'shell console'),
            Command('Choose Provider or Model…', 'Open the provider and model picker',
                    self.chat.open_model_picker, 'model llm'),
            Command('Run Project…', 'Open terminal command suggestions for this project',
                    self._show_terminal_suggestions, 'start run launch'),
            Command('Application Settings', 'Theme and editor text size',
                    lambda: self.menu.get_popover().popup(), 'preferences appearance'),
        ]
        if self.project is not None:
            commands[1:1] = [
                Command('New File…', 'Create a file in the selected explorer folder', self._new_file, 'file create'),
                Command('New Folder…', 'Create a folder in the selected explorer folder', self._new_folder, 'directory create'),
                Command('Run Project Type Check…', 'Run a configured project checker after approval',
                        self._run_project_type_check, 'typecheck diagnostics errors'),
            ]
        provider_names = ['Ollama', 'KODEX (llama.cpp)']
        for index, name in enumerate(provider_names):
            commands.append(Command(f'Use Provider: {name}', 'Switch the selected model provider',
                                    lambda i=index: self.provider_dropdown.set_selected(i), 'provider'))
        model = self.model_dropdown.get_model()
        if model is not None:
            for index in range(model.get_n_items()):
                item = model.get_item(index)
                if item is not None:
                    name = item.get_string()
                    commands.append(Command(f'Use Model: {name}', f'Model for {self.provider.identity.label}',
                                            lambda i=index: self.model_dropdown.set_selected(i), 'model'))
        self.palette.set_commands(commands)

    def _hide_terminal(self) -> None:
        self.terminal_toggle.set_active(False)

    def _layout(self) -> Adw.ToolbarView:
        header = Adw.HeaderBar()
        header.add_css_class('kodex-workspace-toolbar')
        file_menu = self._menu_button('document-open-symbolic', 'File actions', [
            ('Open Folder…', self.choose_folder), ('New File…', self._new_file), ('New Folder…', self._new_folder),
        ])
        header.pack_start(file_menu)
        brand = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER, css_classes=['kodex-shell-brand'])
        mark = Gtk.Label(label='K', css_classes=['kodex-brand-mark'])
        brand.append(mark)
        self.title_widget.set_title('KODEX IDE')
        brand.append(self.title_widget)
        header.pack_start(brand)
        header.set_title_widget(self.palette)
        self.terminal_toggle = Gtk.ToggleButton(icon_name='utilities-terminal-symbolic', tooltip_text='Show or hide terminal (Ctrl+Shift+T)')
        self.terminal_toggle.set_active(bool(self.settings.get('terminal_visible')))
        self.terminal_toggle.connect('toggled', self._terminal_toggled)
        self.explorer_toggle = Gtk.ToggleButton(icon_name='view-list-symbolic', tooltip_text='Show or hide Explorer (Ctrl+B)')
        self.explorer_toggle.set_active(bool(self.settings.get('show_explorer')))
        self.explorer_toggle.connect('toggled', self._explorer_toggled)
        self.assistant_toggle = Gtk.ToggleButton(icon_name='dialog-information-symbolic', tooltip_text='Show or hide assistant (Ctrl+Shift+B)')
        self.assistant_toggle.set_active(bool(self.settings.get('show_chat')))
        self.assistant_toggle.connect('toggled', self._assistant_toggled)
        activity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, css_classes=['kodex-activity-rail'])
        activity.append(self.explorer_toggle)
        search_button = Gtk.Button(icon_name='system-search-symbolic', tooltip_text='Search files (Ctrl+P)', css_classes=['flat'])
        search_button.connect('clicked', lambda *_: self.quick_open())
        activity.append(search_button)
        activity.append(self.assistant_toggle)
        self.provider_ids = [OLLAMA_PROVIDER_ID, KODEX_PROVIDER_ID]
        provider_names = ['Ollama', 'KODEX']
        self.provider_dropdown = self.chat.provider_dropdown
        self.model_dropdown = self.chat.model_dropdown
        self.provider_spinner = self.chat.provider_spinner
        self.provider_state = self.chat.provider_state
        self.chat.set_provider_options(
            provider_names, self.provider_ids.index(str(self.settings.get('provider')))
        )
        self.chat.set_model_options([str(self.settings.provider_values()['model'])], 0)
        header.pack_end(self._menu_button('view-more-symbolic', 'View panels', [
            ('Explorer', self._toggle_explorer), ('Terminal', self._toggle_terminal),
        ]))
        header.pack_end(self.menu)
        header.pack_end(self._menu_button('open-menu-symbolic', 'KODEX application menu', [
            ('Quit KODEX', lambda: self.get_application().quit()),
        ]))
        self.editor.set_size_request(300, -1)
        self.chat.set_visible(bool(self.settings.get('show_chat')))
        self.tree.set_visible(bool(self.settings.get('show_explorer')))
        self.editor_chat_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL,
                                           start_child=self.editor, end_child=self.chat,
                                           position=720, shrink_start_child=False)
        self.explorer_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL,
                                       start_child=self.tree, end_child=self.editor_chat_paned,
                                       position=int(self.settings.get('pane_explorer_width')),
                                       shrink_start_child=True)
        self.explorer_paned.set_vexpand(True)
        workspace = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        workspace.append(activity)
        workspace.append(self.explorer_paned)
        self.workspace_paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL,
                                         start_child=workspace, end_child=self.terminal_panel,
                                         position=580, shrink_start_child=False)
        self.terminal_panel.set_visible(bool(self.settings.get('terminal_visible')))
        self.workspace_paned.connect('notify::position', self._workspace_position_changed)
        self.explorer_paned.connect('notify::position', self._explorer_position_changed)
        self.editor_chat_paned.connect('notify::position', self._workspace_position_changed)
        self._workspace_save_source = 0
        view = Adw.ToolbarView(content=self.workspace_paned)
        view.add_top_bar(header)
        view.add_bottom_bar(self.status)
        return view

    def _restore_workspace_positions(self) -> bool:
        width = self.explorer_paned.get_width()
        height = self.workspace_paned.get_height()
        if width > 0:
            self.explorer_paned.set_position(int(self.settings.get('pane_explorer_width')))
            self._schedule_assistant_width_restore()
        if height > 0 and self.terminal_panel.get_visible():
            self.workspace_paned.set_position(max(350, height - int(self.settings.get('pane_terminal_height'))))
            self.terminal_panel.start()
        return False

    def _workspace_position_changed(self, *_args) -> None:
        self._schedule_workspace_save()

    def _explorer_position_changed(self, *_args) -> None:
        self._schedule_assistant_width_restore()
        self._schedule_workspace_save()

    def _schedule_assistant_width_restore(self) -> None:
        source = getattr(self, '_assistant_width_source', 0)
        if source:
            GLib.source_remove(source)
        self._assistant_width_source = GLib.timeout_add(35, self._restore_assistant_width)

    def _restore_assistant_width(self) -> bool:
        self._assistant_width_source = 0
        width = self.editor_chat_paned.get_width()
        if width <= 0 or not self.chat.get_visible():
            return False
        desired = int(self.settings.get('pane_assistant_width'))
        assistant_width = min(max(300, desired), max(300, width - 300))
        self.editor_chat_paned.set_position(max(300, width - assistant_width))
        return False

    def _schedule_workspace_save(self) -> None:
        if self._workspace_save_source:
            GLib.source_remove(self._workspace_save_source)
        self._workspace_save_source = GLib.timeout_add(350, self._save_workspace_positions)

    def _save_workspace_positions(self) -> bool:
        self._workspace_save_source = 0
        left = self.explorer_paned.get_position()
        inner_width = self.editor_chat_paned.get_width()
        assistant_width = inner_width - self.editor_chat_paned.get_position()
        total_height = self.workspace_paned.get_height()
        terminal_height = total_height - self.workspace_paned.get_position()
        self.settings.set_workspace_layout(
            explorer_width=left if left > 0 else None,
            assistant_width=assistant_width if assistant_width > 0 and self.chat.get_visible() else None,
            terminal_height=terminal_height if terminal_height > 0 and self.terminal_panel.get_visible() else None,
        )
        return False

    def _refresh_models(self) -> None:
        provider = self.provider
        self.provider_spinner.start()
        self.provider_spinner.set_visible(True)
        self.provider_state.set_label(f'Loading {provider.identity.label} models…')
        self.model_dropdown.set_sensitive(False)

        def work() -> None:
            try:
                names = provider.models()
            except ProviderError as error:
                GLib.idle_add(self._model_load_failed, provider, str(error))
                return

            GLib.idle_add(self._set_models, provider, names)

        threading.Thread(target=work, daemon=True).start()

    def _model_load_failed(self, provider, message: str) -> bool:
        if provider is self.provider:
            self.provider_spinner.stop()
            self.provider_spinner.set_visible(False)
            self.provider_state.set_label('Provider unavailable')
            self.status.say(f'Could not load models: {message}')
        return False

    def _set_models(self, provider, names: list[str]) -> bool:
        # Ignore stale results if the user switched providers meanwhile.
        if provider is not self.provider:
            return False

        if not names:
            self.provider_spinner.stop()
            self.provider_spinner.set_visible(False)
            self.provider_state.set_label('No models available')
            self.model_dropdown.set_sensitive(False)
            self.status.say('No models found for the selected provider.')
            return False

        self.provider_spinner.stop()
        self.provider_spinner.set_visible(False)
        self.model_dropdown.set_sensitive(True)
        self.model_dropdown.set_model(Gtk.StringList.new(names))

        preferred = str(self.settings.provider_values()['model'])
        selected = names.index(preferred) if preferred in names else 0
        self.model_dropdown.set_selected(selected)

        item = self.model_dropdown.get_selected_item()
        if item is not None:
            model = item.get_string()
            self.controller.set_model(model)
            self.settings.set('model', model)
            self.chat.set_model(model, provider.identity.label)
            self.provider_state.set_label(f'{provider.identity.label} · ready')
            self.configure_terminal_suggestions()
        self._refresh_palette()

        return False

    def _provider_changed(self, *_args: Any) -> None:
        if self.controller.busy:
            current = self.provider_ids.index(
                str(self.settings.get('provider'))
            )
            self.provider_dropdown.set_selected(current)
            self.status.say(
                'Wait for the current request to finish before switching providers.'
            )
            return

        selected = self.provider_dropdown.get_selected()
        if selected >= len(self.provider_ids):
            return

        provider_id = self.provider_ids[selected]

        if provider_id == self.settings.get('provider'):
            return

        try:
            self.settings.set('provider', provider_id)
            preferred_model = str(self.settings.provider_values()['model'])
            new_provider = create_provider_from_settings(
                self.settings.provider_values()
            )

            self.provider = new_provider
            self.client = new_provider
            self.controller.set_provider(new_provider)
            self.controller.set_model(preferred_model)
            self.chat.set_model(preferred_model, new_provider.identity.label)
            self.model_dropdown.set_model(Gtk.StringList.new([preferred_model]))
            self.model_dropdown.set_selected(0)
            self.configure_terminal_suggestions()

        except (ProviderError, ValueError, RuntimeError) as error:
            self.status.say(f'Could not switch provider: {error}')
            return

        self.status.say(f'Switched to {provider_id}. Loading models...')
        self._refresh_palette()
        self._refresh_models()

    def _model_changed(self, *_args: Any) -> None:
        item = self.model_dropdown.get_selected_item()
        if item is not None:
            model = item.get_string()
            self.controller.set_model(model)
            self.settings.set('model', model)
            self.chat.set_model(model, self.provider.identity.label)
            self.configure_terminal_suggestions()


class Application(Adw.Application):
    def __init__(self, folder: str | None):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.folder = folder

    def do_activate(self) -> None:
        (self.props.active_window or Window(self, self.folder)).present()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    folder = str(Path(args[0]).expanduser()) if args else None
    return Application(folder).run([sys.argv[0]])
