"""Checks the local install and the window icon. Run by hand after ./install.sh: python3 -m tests.install_check

Needs a graphical session. Not part of the unit tests.
"""
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('Gio', '2.0')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from kodex_ide.app import APP_ID, Window  

def main() -> None:
    info = Gio.DesktopAppInfo.new(f'{APP_ID}.desktop')
    print('desktop entry found by GIO:', info is not None)
    if info:
        print('  name:', info.get_name())
        print('  icon:', info.get_icon().to_string())
        print('  command:', info.get_commandline())
    app = Adw.Application(application_id=APP_ID)

    def activate(application: Adw.Application) -> None:
        window = Window(application, None)
        window.present()

        def check() -> bool:
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
            print('application id matches launcher:', application.get_application_id() == APP_ID)
            print('icon theme has the app icon:', theme.has_icon(APP_ID))
            icon = theme.lookup_icon(APP_ID, None, 64, 1, Gtk.TextDirection.NONE, 0)
            print('64px icon resolves to:', icon.get_file().get_path() if icon.get_file() else None)
            application.quit()
            return False

        GLib.timeout_add(700, check)

    app.connect('activate', activate)
    app.run([])


if __name__ == '__main__':
    main()
