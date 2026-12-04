"""KODEX assistant panel: header, conversation, welcome screen and the message box."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import GLib, Gtk  # noqa: E402

from .ui_chat_items import ChatItems  # noqa: E402
from .ui_composer import Composer  # noqa: E402

SUGGESTIONS = ('Explain this project', 'Where does it start?', 'Find possible bugs')


class ChatPanel(ChatItems, Gtk.Box):
    def __init__(self, on_send: Callable[[str], None], on_stop: Callable[[], None], on_new: Callable[[], None] = lambda: None):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL, css_classes=['kodex-chat'])
        self.on_send, self.on_new = on_send, on_new
        self.set_size_request(400, -1)
        self._spinner_id = 0
        self._assistant_message = None
        self._assistant_text = ''
        self._build_header()
        self.transcript = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12, margin_bottom=12, margin_start=14, margin_end=14)
        self.scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.scroller.set_child(self.transcript)
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(self._welcome(), 'welcome')
        self.stack.add_named(self.scroller, 'chat')
        self.append(self.stack)
        self.busy_label = Gtk.Label(label='', xalign=0, margin_start=16, margin_bottom=4, css_classes=['kodex-busy'], visible=False)
        self.append(self.busy_label)
        self.composer = Composer(on_send, on_stop)
        self.append(self.composer)

    def _build_header(self) -> None:
        self.model_label = Gtk.Label(label='', xalign=0, css_classes=['kodex-model'])
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        titles.append(Gtk.Label(label='KODEX', xalign=0, css_classes=['kodex-brand']))
        titles.append(self.model_label)
        new_chat = Gtk.Button(icon_name='edit-clear-all-symbolic', css_classes=['flat'], tooltip_text='Start a new conversation')
        new_chat.connect('clicked', lambda *_: self.new_conversation())
        header = Gtk.Box(css_classes=['kodex-chat-header'])
        header.append(titles)
        header.append(new_chat)
        self.append(header)

    def _welcome(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER,
                       margin_start=20, margin_end=20)
        page.append(Gtk.Label(label='What should we build?', css_classes=['kodex-hero']))
        page.append(Gtk.Label(label='I read the project first, then change it.\nEvery edit waits for your approval.',
                              justify=Gtk.Justification.CENTER, css_classes=['dim-label'], margin_bottom=10))
        for text in SUGGESTIONS:
            button = Gtk.Button(label=text, css_classes=['kodex-suggest'], halign=Gtk.Align.CENTER)
            button.connect('clicked', lambda _b, t=text: self.on_send(t))
            page.append(button)
        return page

    def set_model(self, model: str) -> None:
        self.model_label.set_label(f'{model}  ·  runs on this computer')

    def new_conversation(self) -> None:
        child = self.transcript.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.transcript.remove(child)
            child = following
        self._pending_step = None
        self.stack.set_visible_child_name('welcome')
        self.on_new()

    def set_busy(self, busy: bool, text: str = 'KODEX is working') -> None:
        self.composer.set_busy(busy)
        self.busy_label.set_visible(busy)
        if self._spinner_id:
            GLib.source_remove(self._spinner_id)
            self._spinner_id = 0
        if busy:
            state = {'n': 0}

            def tick() -> bool:
                state['n'] += 1
                self.busy_label.set_label(text + '.' * (state['n'] % 4))
                return True

            self.busy_label.set_label(text)
            self._spinner_id = GLib.timeout_add(450, tick)

    def _to_bottom(self) -> bool:
        adjustment = self.scroller.get_vadjustment()
        adjustment.set_value(adjustment.get_upper() - adjustment.get_page_size())
        return False

    def _add(self, widget: Gtk.Widget) -> None:
        self.stack.set_visible_child_name('chat')
        self.transcript.append(widget)
        # Sizes settle over a few frames (code blocks and diffs measure late), so scroll again after they have.
        for delay in (80, 300, 700):
            GLib.timeout_add(delay, self._to_bottom)
