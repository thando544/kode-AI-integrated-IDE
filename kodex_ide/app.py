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
from .controller import Controller  # noqa: E402
from .documents import Documents  # noqa: E402
from .providers import ProviderError, create_provider_from_settings  # noqa: E402
from .providers.kodex import PROVIDER_ID as KODEX_PROVIDER_ID  # noqa: E402
from .providers.ollama import PROVIDER_ID as OLLAMA_PROVIDER_ID  # noqa: E402

from .safety import Project  # noqa: E402
from .settings import Settings  # noqa: E402
from .ui_chat import ChatPanel  # noqa: E402
from .ui_editor import Editor  # noqa: E402
from .ui_menu import AppearanceMenu  # noqa: E402
from .ui_status import StatusBar  # noqa: E402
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
        self.tree = FileTree(self.open_file)
        self.editor = Editor(self.status.say, self.dirty_changed, self.cursor_moved, self.tab_changed)
        self.chat = ChatPanel(lambda text: self.controller.send(text), lambda: self.controller.stop(), lambda: self.controller.new_conversation())
        self.controller = Controller(
            self.provider, self.chat, self.open_file, self.reload_tree, self.edit_guard, self.assistant_edited,
            model=str(self.settings.provider_values()['model']),
            editor_context=self._agent_editor_context,
        )
        self.title_widget = Adw.WindowTitle(title='KODEX IDE', subtitle='No project open')
        self.menu = AppearanceMenu(self.choose_theme, self.change_font)
        self.set_content(self._layout())
        app_keys.install(self, {
            '<Control>s': lambda: self.editor.save(), '<Control><Shift>s': self.editor.save_all, '<Control>w': self.editor.close_current,
            '<Control>o': self.choose_folder, '<Control>equal': lambda: self.change_font(1), '<Control>plus': lambda: self.change_font(1),
            '<Control>minus': lambda: self.change_font(-1), '<Control>0': self.reset_font,
            '<Control>k': lambda: self.chat.composer.entry.grab_focus(), '<Control>b': lambda: self.tree.set_visible(not self.tree.get_visible()),
            '<Control>f': self.find_in_file, '<Control>h': self.replace_in_file, 'F3': self.find_next, '<Shift>F3': self.find_previous,
            '<Control>g': self.go_to_line, '<Control>p': self.quick_open,
        })
        self.connect('close-request', self.close_request)
        self.connect('notify::is-active', lambda *_: self.editor.check_disk() if self.is_active() else None)
        self.refresh_menu()
        self._refresh_models()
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
            'Active editor contents:',
        ])

        if len(source) > 6000:
            source = source[:6000] + (
                '\n\n[Editor context truncated. '
                'Use read_file to inspect the remaining contents.]'
            )

        lines.append(source or '[The active file is empty.]')
        return 'IDE CONTEXT (captured when the request was sent)\n' + '\n'.join(lines)

    def _layout(self) -> Adw.ToolbarView:
        header = Adw.HeaderBar(title_widget=self.title_widget)
        open_button = Gtk.Button(label='Open Folder', tooltip_text='Open a project folder (Ctrl+O)')
        open_button.connect('clicked', lambda *_: self.choose_folder())
        header.pack_start(open_button)
        self.provider_ids = [OLLAMA_PROVIDER_ID, KODEX_PROVIDER_ID]
        provider_names = ['Ollama', 'KODEX (llama.cpp)']

        self.provider_dropdown = Gtk.DropDown.new_from_strings(provider_names)
        self.provider_dropdown.set_selected(
            self.provider_ids.index(str(self.settings.get('provider')))
        )
        self.provider_dropdown.connect('notify::selected', self._provider_changed)
        header.pack_end(self.provider_dropdown)

        self.model_dropdown = Gtk.DropDown.new_from_strings([
            str(self.settings.provider_values()['model'])
        ])
        self.model_dropdown.connect('notify::selected', self._model_changed)
        header.pack_end(self.model_dropdown)
        header.pack_end(self.menu)
        inner = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, start_child=self.editor, end_child=self.chat, position=700, shrink_start_child=False)
        outer = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, start_child=self.tree, end_child=inner, position=250, shrink_start_child=False)
        view = Adw.ToolbarView(content=outer)
        view.add_top_bar(header)
        view.add_bottom_bar(self.status)
        return view

    def _refresh_models(self) -> None:
        provider = self.provider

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
            self.status.say(message)
        return False

    def _set_models(self, provider, names: list[str]) -> bool:
        # Ignore stale results if the user switched providers meanwhile.
        if provider is not self.provider:
            return False

        if not names:
            self.status.say('No models found for the selected provider.')
            return False

        self.model_dropdown.set_model(Gtk.StringList.new(names))

        preferred = str(self.settings.provider_values()['model'])
        selected = names.index(preferred) if preferred in names else 0
        self.model_dropdown.set_selected(selected)

        item = self.model_dropdown.get_selected_item()
        if item is not None:
            model = item.get_string()
            self.controller.set_model(model)
            self.settings.set('model', model)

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
            self.model_dropdown.set_model(Gtk.StringList.new([preferred_model]))
            self.model_dropdown.set_selected(0)

        except (ProviderError, ValueError, RuntimeError) as error:
            self.status.say(f'Could not switch provider: {error}')
            return

        self.status.say(f'Switched to {provider_id}. Loading models...')
        self._refresh_models()

    def _model_changed(self, *_args: Any) -> None:
        item = self.model_dropdown.get_selected_item()
        if item is not None:
            model = item.get_string()
            self.controller.set_model(model)
            self.settings.set('model', model)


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
