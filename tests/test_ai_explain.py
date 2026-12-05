import json
import os
import threading
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtWidgets import QApplication

from meikipop.ai_explain import DEFAULT_PROMPT, build_user_message, explain_sentence, read_sse, sentence_with_context
from meikipop.config.config import config
from meikipop.gui.ai_window import AiExplainWindow, DONE, render_explanation_html
from tests.lookup_tools_helpers import resolved_lookup
from tests.test_lookup_tools_config import temporary_config


def sentence_at(text, index):
    return sentence_with_context(text, index)[1]


class SentenceSplitTests(unittest.TestCase):
    def test_picks_sentence_containing_index(self):
        text = '昨日は雨だった。今日は晴れ！明日は？'
        self.assertEqual(sentence_at(text, 0), '昨日は雨だった。')
        self.assertEqual(sentence_at(text, 8), '今日は晴れ！')
        self.assertEqual(sentence_at(text, len(text) - 1), '明日は？')

    def test_end_marks_inside_quotes_do_not_split(self):
        self.assertEqual(sentence_at('「なんで？せっかく死んでるのに」', 6), '「なんで？せっかく死んでるのに」')
        text = '「なんで？」と言った。次だ。'
        self.assertEqual(sentence_at(text, 2), '「なんで？」と言った。')

    def test_back_to_back_quotes_and_narration_are_separate(self):
        text = '「誰か先生呼んできて!」「誰か止めて!」悲鳴があがり、周囲は絶叫に包まれ、'
        self.assertEqual(
            sentence_with_context(text, 3),
            ('', '「誰か先生呼んできて!」', '「誰か止めて!」'),
        )
        self.assertEqual(
            sentence_with_context(text, 14),
            ('「誰か先生呼んできて!」', '「誰か止めて!」', '悲鳴があがり、周囲は絶叫に包まれ、'),
        )
        self.assertEqual(sentence_at(text, len(text) - 1), '悲鳴があがり、周囲は絶叫に包まれ、')

    def test_repeated_marks_unbalanced_and_empty(self):
        self.assertEqual(sentence_at('えっ！？本当', 0), 'えっ！？')
        self.assertEqual(sentence_at('えっ！？本当', 5), '本当')
        self.assertEqual(sentence_at('」変だ。次', 1), '」変だ。')
        self.assertEqual(sentence_with_context('', 0), ('', '', ''))

    def test_manga_style_text(self):
        # one bubble without end marks: the whole bubble, no context
        self.assertEqual(sentence_with_context('そんなの知らないよ', 2), ('', 'そんなの知らないよ', ''))
        # ellipses inside a sentence don't split it
        self.assertEqual(sentence_at('えっと…それは…その…', 6), 'えっと…それは…その…')
        # an opening bracket the OCR never closed doesn't swallow the rest
        self.assertEqual(
            sentence_with_context('「待って！行かないで', 7), ('「待って！', '行かないで', ''))
        # manga punctuation and vertical brackets
        self.assertEqual(sentence_with_context('うわっ‼逃げろ', 5), ('うわっ‼', '逃げろ', ''))
        self.assertEqual(sentence_at('﹁なんで？﹂と言った。次。', 2), '﹁なんで？﹂と言った。')
        # a stray closing bracket or an index past the end never raises
        self.assertEqual(sentence_at('﹂です。', 0), '﹂です。')
        self.assertEqual(sentence_at('あ。い', 99), 'い')

    def test_message_marks_only_target_for_explanation(self):
        self.assertEqual(build_user_message('今日だ。'), 'Sentence to explain: 「今日だ。」')
        message = build_user_message('今日だ。', '昨日だ。', '明日だ。')
        self.assertIn('Context before (do not translate or explain): 昨日だ。', message)
        self.assertIn('Context after (do not translate or explain): 明日だ。', message)


class FakeResponse:
    def __init__(self, status_code, lines=(), error=''):
        self.status_code, self.lines, self.error = status_code, lines, error
        self.ok = status_code < 400
        self.text = error

    def json(self):
        return {'error': {'message': self.error}}

    def iter_lines(self, decode_unicode=False):
        return iter(self.lines)


def sse(*pieces):
    lines = [': OPENROUTER PROCESSING', '']
    for piece in pieces:
        lines += ['data: ' + json.dumps({'choices': [{'delta': {'content': piece}}]}), '']
    return lines + ['data: [DONE]']


class OpenRouterTests(unittest.TestCase):
    def test_read_sse_streams_text_and_skips_keepalives(self):
        seen = []
        self.assertEqual(read_sse(sse('"Hi', '."', ''), seen.append), '"Hi."')
        self.assertEqual(seen, ['"Hi', '"Hi."'])

    def test_read_sse_raises_on_error_chunk_and_empty_answer(self):
        with self.assertRaisesRegex(RuntimeError, 'overloaded'):
            read_sse(['data: {"error": {"message": "overloaded"}}'], lambda _: None)
        with self.assertRaisesRegex(RuntimeError, 'empty'):
            read_sse(['data: [DONE]'], lambda _: None)

    def test_retries_without_reasoning_when_model_rejects_it(self):
        bodies = []

        def fake_post(url, json, **kwargs):
            bodies.append(dict(json))
            return FakeResponse(400, error='bad') if len(bodies) == 1 else FakeResponse(200, sse('ok'))

        with patch('meikipop.ai_explain.requests.post', side_effect=fake_post):
            result = explain_sentence('今日だ。', '', '', 'key', 'some/model', 'prompt', 'openrouter')
        self.assertEqual(result, 'ok')
        self.assertEqual(bodies[0]['reasoning'], {'enabled': False})
        self.assertNotIn('reasoning', bodies[1])
        self.assertTrue(bodies[0]['stream'])

    def test_http_error_message_is_reported(self):
        with patch('meikipop.ai_explain.requests.post', return_value=FakeResponse(401, error='No auth')):
            with self.assertRaisesRegex(RuntimeError, '401: No auth'):
                explain_sentence('今日だ。', '', '', 'key', 'm', 'p', 'openrouter')


class RenderTests(unittest.TestCase):
    def test_answer_shape_becomes_themed_html(self):
        answer = ('"Why? Even though <it> died."\n\n(Text: 「なんで？」)\n\n'
                  '- **Concessive のに**: even though,\n  with surprise.\n- **Adverb せっかく**: *trouble*.')
        rendered = render_explanation_html(answer)
        self.assertIn('<p class="translation">&quot;Why? Even though &lt;it&gt; died.&quot;</p>', rendered)
        self.assertIn('<p class="original">(Text: 「なんで？」)</p>', rendered)
        self.assertIn('<li><span class="pattern">Concessive のに</span>: even though, with surprise.</li>', rendered)
        self.assertIn('<i>trouble</i>', rendered)
        self.assertEqual(rendered.count('<ul>'), 1)


class AiConfigTests(unittest.TestCase):
    def test_custom_multiline_prompt_round_trips(self):
        prompt = 'Line one\n\n- bullet with 100% {braces}\n\nlast'
        with temporary_config() as loaded:
            self.assertEqual(loaded.ai_prompt, '')
            self.assertFalse(loaded.ai_enabled)
            loaded.ai_prompt = prompt
            loaded.save()
            loaded._load()
            self.assertEqual(loaded.ai_prompt, prompt)


class FakePopup:
    def __init__(self, data):
        self.data = data

    def get_latest_data(self):
        return self.data


class AiWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for(self, condition):
        deadline = time.monotonic() + 2
        while not condition() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(condition())

    def test_each_sentence_is_requested_once_and_errors_can_retry(self):
        calls = []
        release = threading.Event()

        def fake_request(sentence, before, after, api_key, model, prompt, provider, on_text):
            calls.append((sentence, after, prompt))
            on_text('**partial')
            release.wait(2)
            if len(calls) == 1:
                raise RuntimeError('boom')
            return f'**explained** {sentence}'

        lookup = resolved_lookup(paragraph_text='昨日、食べました。次。')
        with patch.object(config, 'ai_enabled', False), patch.object(config, 'ai_api_key', 'key'), \
                patch.object(config, 'ai_prompt', ''):
            window = AiExplainWindow(FakePopup(lookup), request_fn=fake_request)
            try:
                window.request_current()
                window.request_current()  # still pending: no second call
                release.set()
                self.wait_for(lambda: window.results['昨日、食べました。'][0] != 'pending')
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0][1:], ('次。', DEFAULT_PROMPT))

                window.request_current()  # failed before: retry
                self.wait_for(lambda: window.results['昨日、食べました。'][0] == DONE)
                window.request_current()  # done: served from cache
                self.assertEqual(len(calls), 2)
                self.assertEqual(window.sentence_list.count(), 1)
                self.assertIn('explained', window.browser.toPlainText())
            finally:
                window.close()

    def test_missing_api_key_shows_status_without_request(self):
        with patch.object(config, 'ai_enabled', False), patch.object(config, 'ai_api_key', ''), \
                patch.object(config, 'ai_provider', 'openrouter'), \
                patch.dict(os.environ, {'OPENROUTER_API_KEY': ''}):
            window = AiExplainWindow(FakePopup(resolved_lookup()), request_fn=self.fail)
            try:
                window.request_current()
                self.assertIn('API key', window.status_label.text())
            finally:
                window.close()


if __name__ == '__main__':
    unittest.main()
