"""Checks single-click behaviour of the file tree. Run by hand: python3 -m tests.click_check (needs a graphical session)."""
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from kodex_ide.app import Window  # noqa: E402


def main() -> None:
    app = Adw.Application(application_id='dev.kodex.ide.clickcheck')
    results: dict[str, object] = {}

    def activate(application: Adw.Application) -> None:
        window = Window(application, '/tmp/kodex-demo')
        window.present()

        def check() -> bool:
            tree = window.tree
            results['single_click_property'] = tree.view.get_activate_on_single_click()
            store = tree.store
            # Expand "src" by activating it once, as a single click would.
            src = store.get_iter_first()
            src_path = store.get_path(src)
            tree.view.row_activated(src_path, tree.view.get_column(0))
            results['folder_expanded_after_one_activation'] = tree.view.row_expanded(src_path)
            child = store.iter_children(src)
            results['child_name'] = store.get_value(child, 0)
            tree.view.row_activated(store.get_path(child), tree.view.get_column(0))
            results['file_open_after_one_activation'] = window.code.path
            results['editor_shows_text'] = 'def add' in window.code.text
            results['tree_selection_synced'] = tree.view.get_selection().count_selected_rows() == 1
            for key, value in results.items():
                print(f'{key}: {value}')
            application.quit()
            return False

        GLib.timeout_add(800, check)

    app.connect('activate', activate)
    app.run([])


if __name__ == '__main__':
    main()
