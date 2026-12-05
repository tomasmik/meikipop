# meikipop/gui/ai_window.py
import html
import logging
import re
import threading

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QSplitter, QTextBrowser, QVBoxLayout, QWidget

from meikipop.ai_explain import DEFAULT_PROMPT, PROVIDERS, explain_sentence, resolve_api_key, sentence_with_context
from meikipop.config.config import config
from meikipop.gui.input import make_keyboard_controller

logger = logging.getLogger(__name__)

PENDING, DONE, ERROR = 'pending', 'done', 'error'
BULLET = re.compile(r'^\s*[-*•]\s+')


def _mix(color_a, color_b, weight):
    a, b = QColor(color_a), QColor(color_b)
    return QColor(*(round(x * (1 - weight) + y * weight) for x, y in
                    zip((a.red(), a.green(), a.blue()), (b.red(), b.green(), b.blue())))).name()


def _inline(text):
    text = html.escape(text)
    text = re.sub(r'\*\*(.+?)\*\*', r'<span class="pattern">\1</span>', text)
    return re.sub(r'(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)', r'<i>\1</i>', text)


def render_explanation_html(text):
    """Turns the model's markdown-ish answer into themed HTML: translation, original line, grammar bullets."""
    blocks, bullets, seen_translation = [], [], False

    def flush_bullets():
        if bullets:
            blocks.append('<ul>' + ''.join(f'<li>{item}</li>' for item in bullets) + '</ul>')
            bullets.clear()

    for line in text.splitlines():
        if not line.strip():
            flush_bullets()
        elif BULLET.match(line):
            bullets.append(_inline(BULLET.sub('', line)))
        elif bullets and line.startswith(('  ', '\t')):
            bullets[-1] += ' ' + _inline(line.strip())  # wrapped bullet continuation
        else:
            flush_bullets()
            stripped = line.strip()
            if stripped.startswith('(Text:') or stripped.startswith('（Text:'):
                css = 'original'
            elif not seen_translation:
                css, seen_translation = 'translation', True
            else:
                css = 'body'
            blocks.append(f'<p class="{css}">{_inline(stripped)}</p>')
    flush_bullets()
    return ''.join(blocks)


class AiExplainWindow(QWidget):
    """Explains the hovered sentence when the AI hotkey is pressed. Each sentence is asked once per session."""
    partial = pyqtSignal(str, str)
    finished = pyqtSignal(str, str, bool)

    def __init__(self, popup, request_fn=explain_sentence):
        super().__init__()
        self.popup = popup
        self.request_fn = request_fn
        self.results = {}  # sentence -> (state, text)
        self.keyboard_controller = None
        self._hotkey_was_pressed = False
        self.partial.connect(self._on_partial)
        self.finished.connect(self._on_finished)

        self.setWindowTitle('AI Sentence Explanations')
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)  # don't steal focus from the game
        self.resize(820, 440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.hide()
        layout.addWidget(self.status_label)

        splitter = QSplitter()
        self.sentence_list = QListWidget()
        self.sentence_list.setWordWrap(True)
        self.sentence_list.currentItemChanged.connect(self._show_selected)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        splitter.addWidget(self.sentence_list)
        splitter.addWidget(self.browser)
        splitter.setSizes([230, 590])
        layout.addWidget(splitter)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll_hotkey)
        self.reapply_settings()
        self.timer.start(30)

    def reapply_settings(self):
        self.keyboard_controller = make_keyboard_controller(config.ai_hotkey.lower()) if config.ai_enabled else None
        self._apply_theme()
        self._show_selected(self.sentence_list.currentItem())

    def _apply_theme(self):
        bg, fg = config.color_background, config.color_foreground
        word, reading = config.color_highlight_word, config.color_highlight_reading
        muted, panel, border = _mix(fg, bg, 0.4), _mix(bg, fg, 0.06), _mix(bg, fg, 0.18)
        font = f"font-family: '{config.font_family}';" if config.font_family else ''
        self.setStyleSheet(f"""
            QWidget {{ background: {bg}; color: {fg}; {font} }}
            QListWidget, QTextBrowser {{ background: {panel}; border: 1px solid {border}; border-radius: 6px; }}
            QListWidget {{ padding: 4px; font-size: {config.font_size_definitions}pt; }}
            QListWidget::item {{ padding: 6px; border-radius: 4px; color: {muted}; }}
            QListWidget::item:selected {{ background: {border}; color: {fg}; }}
            QTextBrowser {{ padding: 10px 14px; }}
            QSplitter::handle {{ background: {bg}; width: 6px; }}
            QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
            QScrollBar::handle:vertical {{ background: {border}; border-radius: 3px; min-height: 24px; }}
            QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
            QLabel {{ color: {word}; }}
        """)
        self.browser.document().setDefaultStyleSheet(f"""
            p, li {{ font-size: {config.font_size_definitions}pt; line-height: 120%; }}
            .translation {{ font-size: {config.font_size_definitions + 3}pt; font-weight: 600; margin-bottom: 6px; }}
            .original {{ color: {reading}; margin-bottom: 10px; }}
            .pattern {{ color: {word}; font-weight: 600; }}
            .muted {{ color: {muted}; font-style: italic; }}
            ul {{ margin-left: 0px; -qt-list-indent: 1; }}
            li {{ margin-bottom: 6px; }}
        """)

    def _poll_hotkey(self):
        if not self.keyboard_controller or not config.is_enabled:
            return
        try:
            pressed = self.keyboard_controller.is_hotkey_pressed()
        except Exception:
            pressed = False
        if pressed and not self._hotkey_was_pressed:
            self.request_current()
        self._hotkey_was_pressed = pressed

    def request_current(self):
        resolved = self.popup.get_latest_data()
        if not resolved:
            return
        before, sentence, after = sentence_with_context(
            resolved.target.paragraph_text, resolved.target.character_index)
        if sentence:
            self.request(sentence, before, after)

    def request(self, sentence, before='', after=''):
        self.show()
        if sentence in self.results and self.results[sentence][0] != ERROR:
            self._select(sentence)
            return

        provider = config.ai_provider if config.ai_provider in PROVIDERS else 'openrouter'
        api_key = resolve_api_key(config.ai_api_key, provider)
        if not api_key:
            self._set_status(f'Add an API key in Settings → AI (or set {PROVIDERS[provider][1]}).')
            return
        self._set_status('')

        self.results[sentence] = (PENDING, '')
        self._select(sentence)
        threading.Thread(
            target=self._run_request,
            args=(sentence, before, after, api_key, config.ai_model, config.ai_prompt or DEFAULT_PROMPT, provider),
            daemon=True,
            name='AiExplain',
        ).start()

    def _run_request(self, sentence, before, after, api_key, model, prompt, provider):
        try:
            text = self.request_fn(sentence, before, after, api_key, model, prompt, provider,
                                   lambda so_far: self.partial.emit(sentence, so_far))
            self.finished.emit(sentence, text, True)
        except Exception as exc:
            logger.warning('AI explanation failed: %s', exc)
            self.finished.emit(sentence, f'**Could not get an explanation.** Press the hotkey again to retry.\n\n{exc}', False)

    def _on_partial(self, sentence, text):
        if self.results.get(sentence, (None,))[0] == PENDING:
            self.results[sentence] = (PENDING, text)
            self._refresh_if_current(sentence)

    def _on_finished(self, sentence, text, ok):
        self.results[sentence] = (DONE if ok else ERROR, text)
        self._refresh_if_current(sentence)

    def _refresh_if_current(self, sentence):
        item = self._item_for(sentence)
        if item and item is self.sentence_list.currentItem():
            self._show_selected(item)

    def _select(self, sentence):
        item = self._item_for(sentence)
        if item is None:
            item = QListWidgetItem(sentence)
            item.setToolTip(sentence)
            self.sentence_list.insertItem(0, item)
        self.sentence_list.setCurrentItem(item)
        self._show_selected(item)

    def _item_for(self, sentence):
        matches = [self.sentence_list.item(i) for i in range(self.sentence_list.count())
                   if self.sentence_list.item(i).text() == sentence]
        return matches[0] if matches else None

    def _show_selected(self, item, *_):
        if item is None:
            return
        state, text = self.results.get(item.text(), (DONE, ''))
        if state == PENDING and not text:
            self.browser.setHtml(f'<p class="original">{html.escape(item.text())}</p><p class="muted">Thinking…</p>')
        else:
            self.browser.setHtml(render_explanation_html(text))

    def _set_status(self, text):
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))
