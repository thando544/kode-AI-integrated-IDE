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
    def __init__(self, on_send: Callable[[str], None], on_stop: Callable[[], None],
                 on_new: Callable[[], None] = lambda: None,
                 on_provider: Callable[[], None] = lambda: None,
                 on_model: Callable[[], None] = lambda: None):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL, css_classes=['kodex-chat'])
        self.on_send, self.on_new = on_send, on_new
        self.on_provider, self.on_model = on_provider, on_model
        self.set_size_request(300, -1)
        self._spinner_id = 0
        self._assistant_message = None
        self._assistant_text = ''
        self._active_title = ''
        self._archives: list[tuple[str, list[Gtk.Widget]]] = []
        self._showing_archive = False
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
        title_row = Gtk.Box(spacing=8)
        title_row.append(Gtk.Label(label='KODEX', xalign=0, hexpand=True, css_classes=['kodex-brand']))
        self.history_button = Gtk.MenuButton(icon_name='document-open-recent-symbolic',
                                             css_classes=['flat'], tooltip_text='Conversation history',
                                             sensitive=False)
        self._refresh_history_menu()
        title_row.append(self.history_button)
        new_chat = Gtk.Button(icon_name='edit-clear-all-symbolic', css_classes=['flat'], tooltip_text='Start a new conversation')
        new_chat.connect('clicked', lambda *_: self.new_conversation())
        title_row.append(new_chat)
        self.provider_dropdown = Gtk.DropDown.new_from_strings(['Ollama', 'KODEX'])
        self.provider_dropdown.set_hexpand(True)
        self.provider_dropdown.set_tooltip_text('AI provider (KODEX uses the llama.cpp server)')
        self.provider_dropdown.connect('notify::selected', lambda *_: self.on_provider())
        self.model_dropdown = Gtk.DropDown.new_from_strings(['Loading…'])
        self.model_dropdown.set_factory(self._model_display_factory())
        self.model_dropdown.set_hexpand(True)
        self.model_dropdown.set_size_request(0, -1)
        self.model_dropdown.set_tooltip_text('Select a model from the current provider')
        self.model_dropdown.connect('notify::selected', lambda *_: self.on_model())

        model_settings = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                                 margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        model_settings.set_size_request(260, -1)
        for label, widget in (
            ('PROVIDER', self.provider_dropdown),
            ('MODEL', self.model_dropdown),
        ):
            model_settings.append(Gtk.Label(label=label, xalign=0,
                                            css_classes=['kodex-model-section']))
            model_settings.append(widget)
        self.model_popover = Gtk.Popover(child=model_settings)
        self.model_picker_title = Gtk.Label(label='Choose a model', xalign=0, ellipsize=3,
                                            width_chars=10, max_width_chars=24,
                                            css_classes=['kodex-model-picker-title'])
        status_row = Gtk.Box(spacing=5)
        self.provider_spinner = Gtk.Spinner(visible=False, valign=Gtk.Align.CENTER)
        self.provider_state = Gtk.Label(label='Loading provider…', xalign=0, hexpand=True,
                                        ellipsize=3, max_width_chars=28,
                                        css_classes=['kodex-provider-state'])
        status_row.append(self.provider_spinner)
        status_row.append(self.provider_state)
        picker_labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        picker_labels.append(self.model_picker_title)
        picker_labels.append(status_row)
        picker_content = Gtk.Box(spacing=10, margin_start=10, margin_end=10,
                                 margin_top=6, margin_bottom=6)
        picker_content.append(picker_labels)
        picker_content.append(Gtk.Image(icon_name='pan-down-symbolic', valign=Gtk.Align.CENTER))
        self.model_picker = Gtk.MenuButton(
            child=picker_content, hexpand=True, halign=Gtk.Align.FILL,
            css_classes=['kodex-model-picker'], tooltip_text='Choose provider and model',
        )
        self.model_picker.set_popover(self.model_popover)

        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7,
                         css_classes=['kodex-chat-header'])
        header.append(title_row)
        header.append(self.model_picker)
        self.append(header)

    def open_model_picker(self) -> None:
        self.model_picker.set_active(True)

    @staticmethod
    def _model_display_factory() -> Gtk.SignalListItemFactory:
        factory = Gtk.SignalListItemFactory()
        factory.connect(
            'setup',
            lambda _factory, item: item.set_child(
                Gtk.Label(xalign=0, ellipsize=3, width_chars=8, max_width_chars=16,
                          margin_start=8, margin_end=8)
            ),
        )
        factory.connect(
            'bind',
            lambda _factory, item: item.get_child().set_text(item.get_item().get_string()),
        )
        return factory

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

    def set_model(self, model: str, provider: str = 'KODEX') -> None:
        self.model_picker_title.set_label(model)
        self.model_picker_title.set_tooltip_text(model)
        self.provider_dropdown.set_tooltip_text(f'Provider: {provider}')
        self.model_dropdown.set_tooltip_text(model)

    def set_provider_options(self, names: list[str], selected: int) -> None:
        self.provider_dropdown.set_model(Gtk.StringList.new(names))
        self.provider_dropdown.set_selected(selected)

    def set_model_options(self, names: list[str], selected: int) -> None:
        self.model_dropdown.set_model(Gtk.StringList.new(names))
        self.model_dropdown.set_selected(selected)

    def new_conversation(self) -> None:
        if self._showing_archive:
            self._clear_transcript()
        elif self.transcript.get_first_child() is not None:
            self._archive_current()
        self._showing_archive = False
        self.composer.set_sensitive(True)
        self._active_title = ''
        self._assistant_message = None
        self._assistant_text = ''
        self._clear_transcript()
        self._pending_step = None
        self.stack.set_visible_child_name('welcome')
        self.on_new()

    def _clear_transcript(self) -> None:
        child = self.transcript.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.transcript.remove(child)
            child = following

    def _record_user(self, text: str) -> None:
        if not self._active_title:
            self._active_title = ' '.join(text.split())[:64] or 'New conversation'

    def _archive_current(self) -> None:
        widgets: list[Gtk.Widget] = []
        child = self.transcript.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.transcript.remove(child)
            widgets.append(child)
            child = following
        if widgets:
            self._archives.append((self._active_title or 'Conversation', widgets))
            self._archives = self._archives[-20:]
            self._refresh_history_menu()

    def _refresh_history_menu(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                      margin_top=5, margin_bottom=5, margin_start=5, margin_end=5)
        if self._archives:
            for index, (title, _widgets) in enumerate(reversed(self._archives)):
                button = Gtk.Button(label=title, halign=Gtk.Align.FILL, css_classes=['flat'])
                archive_index = len(self._archives) - index - 1
                button.connect('clicked', lambda _button, i=archive_index: self._show_archive(i))
                box.append(button)
        else:
            box.append(Gtk.Label(label='No previous conversations', margin_start=8,
                                 margin_end=8, margin_top=6, margin_bottom=6,
                                 css_classes=['dim-label']))
        popover = Gtk.Popover(child=box)
        self.history_button.set_popover(popover)
        self.history_button.set_sensitive(bool(self._archives))

    def _show_archive(self, index: int) -> None:
        if not 0 <= index < len(self._archives):
            return
        selected = self._archives[index]
        if self.transcript.get_first_child() is not None and not self._showing_archive:
            self._archive_current()
            index = self._archives.index(selected)
        elif self._showing_archive:
            self._clear_transcript()
        if not 0 <= index < len(self._archives):
            return
        title, widgets = self._archives.pop(index)
        self._clear_transcript()
        self._archives.append((title, widgets))
        for widget in widgets:
            self.transcript.append(widget)
        self._active_title = title
        self._showing_archive = True
        self._assistant_message = None
        self._assistant_text = ''
        self.composer.set_sensitive(False)
        self.stack.set_visible_child_name('chat')
        self._refresh_history_menu()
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
        adjustment = self.scroller.get_vadjustment()
        was_at_bottom = adjustment.get_upper() - adjustment.get_value() - adjustment.get_page_size() < 48
        self.transcript.append(widget)
        # Sizes settle over a few frames (code blocks and diffs measure late), so scroll again after they have.
        if was_at_bottom:
            for delay in (80, 300, 700):
                GLib.timeout_add(delay, self._to_bottom)
