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
            model=str(self.settings.get('model')),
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

    def _layout(self) -> Adw.ToolbarView:
        header = Adw.HeaderBar(title_widget=self.title_widget)
        open_button = Gtk.Button(label='Open Folder', tooltip_text='Open a project folder (Ctrl+O)')
        open_button.connect('clicked', lambda *_: self.choose_folder())
        header.pack_start(open_button)
        self.model_dropdown = Gtk.DropDown.new_from_strings([str(self.settings.get('model'))])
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
        def work() -> None:
            try:
                names = self.provider.models()
            except ProviderError as error:
                GLib.idle_add(self.status.say, str(error))
                return
            GLib.idle_add(self._set_models, names)

        threading.Thread(target=work, daemon=True).start()

    def _set_models(self, names: list[str]) -> bool:
        if names:
            self.model_dropdown.set_model(Gtk.StringList.new(names))
            preferred = str(self.settings.get('model'))
            if preferred in names:
                self.model_dropdown.set_selected(names.index(preferred))
        return False

    def _model_changed(self, *_args: Any) -> None:
        item = self.model_dropdown.get_selected_item()
        if item is not None:
            model = item.get_string()
            self.controller.set_model(model)
            try:
                self.settings.set('model', model)
            except (KeyError, ValueError, TypeError):
                pass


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
