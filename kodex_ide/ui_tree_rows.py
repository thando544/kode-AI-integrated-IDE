"""How one explorer row looks: expander arrow, folder icon or file-type badge, name and an unsaved dot."""
from __future__ import annotations

from dataclasses import dataclass

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import GObject, Gtk  # noqa: E402

from .filetypes import badge_for, icon_for  # noqa: E402


class Node(GObject.Object):
    def __init__(self, name: str, rel: str, is_dir: bool):
        super().__init__()
        self.name, self.rel, self.is_dir = name, rel, is_dir


@dataclass
class RowParts:
    expander: Gtk.TreeExpander
    slot: Gtk.Stack
    icon: Gtk.Image
    badge: Gtk.Label
    file_icon: Gtk.Image
    name: Gtk.Label
    dot: Gtk.Label
    handler: int = 0


def setup(item: Gtk.ListItem, on_context=None) -> None:
    icon = Gtk.Image(pixel_size=16, css_classes=['kodex-folder'])
    badge = Gtk.Label(width_chars=3, xalign=0.5, css_classes=['kodex-badge'])
    file_icon = Gtk.Image(pixel_size=13)
    file_box = Gtk.Box(spacing=3, halign=Gtk.Align.CENTER)
    file_box.append(file_icon)
    file_box.append(badge)
    slot = Gtk.Stack()
    slot.add_named(icon, 'folder')
    slot.add_named(file_box, 'file')
    name = Gtk.Label(xalign=0, hexpand=True, ellipsize=3)
    dot = Gtk.Label(label='●', css_classes=['kodex-step-bad'], visible=False, tooltip_text='Unsaved changes')
    content = Gtk.Box(spacing=8)
    for widget in (slot, name, dot):
        content.append(widget)
    expander = Gtk.TreeExpander(child=content, indent_for_icon=True)
    if on_context is not None:
        gesture = Gtk.GestureClick(button=3)
        gesture.connect('pressed', lambda _gesture, _count, x, y: on_context(item, x, y))
        expander.add_controller(gesture)
    item.set_child(expander)
    item.parts = RowParts(expander, slot, icon, badge, file_icon, name, dot)  # type: ignore[attr-defined]


def _folder_icon(row: Gtk.TreeListRow) -> str:
    return 'folder-open-symbolic' if row.get_expanded() else 'folder-symbolic'


def bind(item: Gtk.ListItem, dirty: set[str]) -> None:
    parts: RowParts = item.parts  # type: ignore[attr-defined]
    row = item.get_item()
    node: Node = row.get_item()
    parts.expander.set_list_row(row)
    parts.name.set_label(node.name)
    parts.dot.set_visible(node.rel in dirty)
    if node.is_dir:
        parts.slot.set_visible_child_name('folder')
        parts.icon.set_from_icon_name(_folder_icon(row))
        parts.handler = row.connect('notify::expanded', lambda r, _p: parts.icon.set_from_icon_name(_folder_icon(r)))
        parts.row = row  # type: ignore[attr-defined]
        return
    kind = badge_for(node.name)
    parts.slot.set_visible_child_name('file')
    parts.file_icon.set_from_icon_name(icon_for(node.name))
    for css in list(parts.badge.get_css_classes()):
        if css.startswith('kodex-badge-'):
            parts.badge.remove_css_class(css)
    parts.badge.add_css_class(f'kodex-badge-{kind.key}')
    parts.badge.set_label(kind.text or '·')


def unbind(item: Gtk.ListItem) -> None:
    """A recycled row must stop listening to the folder it showed before, or icons flicker on the wrong rows."""
    parts: RowParts | None = getattr(item, 'parts', None)
    row = getattr(parts, 'row', None) if parts else None
    if parts and row is not None and parts.handler:
        row.disconnect(parts.handler)
        parts.handler = 0
        parts.row = None  # type: ignore[attr-defined]
