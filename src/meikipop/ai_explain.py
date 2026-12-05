# meikipop/ai_explain.py
import json
import os

import requests

GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
# no …: manga and dialogue use it mid-sentence (えっと…それは…), and merging is safer than cutting a sentence
SENTENCE_END = '。！？!?‼⁇⁈⁉'
OPENING_BRACKETS = '「『（(【〈《﹁﹃'
CLOSING_BRACKETS = '」』）)】〉》﹂﹄'
QUOTATIVE_START = 'とっ'  # と / って right after a quote keep it inside the sentence

DEFAULT_PROMPT = """You are my Japanese reading assistant. I am in the middle of reading and will send you one sentence to explain, marked "Sentence to explain", sometimes with the sentences before and after it as context. Help me understand it and get me back to reading fast.

Reply in exactly this shape and nothing else:

"Natural English translation." If a word is ambiguous here, give the readings in brackets, e.g. [for us / nicely].

(Text: 「the sentence to explain」)

- **Pattern name (the words from the sentence)**: what it is, what it means here and what nuance it adds, in one or two sentences.
- one bullet per grammar point that matters for understanding this sentence

Rules:
- Translate and explain only the sentence to explain. Use the context only to understand it (who is speaking, what a word refers to); never translate or explain the context sentences.
- Explain only the grammar and nuance I need to follow the sentence: conjugations, contractions, sentence-ending particles, set expressions, tricky adverbs. Skip obvious particles and plain vocabulary.
- The text comes from OCR and may have small recognition errors. Quietly read it as the most likely intended Japanese.
- No greetings, no ratings, no tables, no diagrams, no summaries, no follow-up questions or offers.

Example of a good answer:

"Why? Even though it went to the trouble of dying [for us / nicely]."

(Text: 「なんで？せっかく死んでるのに」)

- **Contraction 〜てる (死んでる)**: Spoken contraction of 死んでいる ("is dead"), describing a state rather than an ongoing action.
- **Concessive 〜のに (死んでるのに)**: "Even though / despite the fact that", with an undertone of surprise or "what's the point when...".
- **Adverb せっかく**: "Taking the trouble to / as a special opportunity"; frames the dying as something already done that shouldn't be wasted."""


def split_sentences(text: str) -> list[tuple[int, int]]:
    """(start, end) spans of the sentences in text.

    End marks inside 「」-style brackets don't split, so 「なんで？…のに」 stays whole. A closed quote ends
    its own sentence unless a quotative particle follows, so 「来て!」「止めて!」 are two sentences but
    「なんで？」と言った。 is one.
    """
    openers = _matched_openers(text)
    spans, start, depth, i = [], 0, 0, 0
    while i < len(text):
        char = text[i]
        i += 1
        if i - 1 in openers:
            depth += 1
            continue
        if char in CLOSING_BRACKETS and depth:
            depth -= 1
            ends = depth == 0 and (i == len(text) or text[i] not in QUOTATIVE_START)
        else:
            ends = char in SENTENCE_END and depth == 0
        if ends:
            while i < len(text) and text[i] in SENTENCE_END:
                i += 1
            spans.append((start, i))
            start = i
    if start < len(text):
        spans.append((start, len(text)))
    return [(a, b) for a, b in spans if text[a:b].strip()]


def _matched_openers(text: str) -> set[int]:
    """Indexes of opening brackets that get closed. OCR often drops a closing bracket (cut-off manga
    bubbles); an unclosed opener must not swallow every sentence after it."""
    stack, matched = [], set()
    for i, char in enumerate(text):
        if char in OPENING_BRACKETS:
            stack.append(i)
        elif char in CLOSING_BRACKETS and stack:
            matched.add(stack.pop())
    return matched


def sentence_with_context(text: str, index: int) -> tuple[str, str, str]:
    """(sentence before, sentence containing index, sentence after); missing neighbours are ''."""
    spans = split_sentences(text)
    if not spans:
        return '', '', ''
    pos = next((n for n, (a, b) in enumerate(spans) if index < b), len(spans) - 1)
    pick = lambda n: text[spans[n][0]:spans[n][1]].strip() if 0 <= n < len(spans) else ''
    return pick(pos - 1), pick(pos), pick(pos + 1)


def build_user_message(sentence: str, before: str = '', after: str = '') -> str:
    parts = []
    if before:
        parts.append(f'Context before (do not translate or explain): {before}')
    parts.append(f'Sentence to explain: 「{sentence}」')
    if after:
        parts.append(f'Context after (do not translate or explain): {after}')
    return '\n\n'.join(parts)


PROVIDERS = {
    # provider: (default model, env var used when no key is configured)
    'openrouter': ('anthropic/claude-haiku-5.5', 'OPENROUTER_API_KEY'),
    'gemini': ('gemini-3.8-flash', 'GEMINI_API_KEY'),
}
OPENROUTER_URL = 'https://openrouter.ai/api/v1/chat/completions'


def resolve_api_key(configured_key: str, provider: str) -> str:
    return configured_key.strip() or os.environ.get(PROVIDERS[provider][1], '')


def explain_sentence(sentence, before, after, api_key, model, prompt, provider='openrouter', on_text=None) -> str:
    """Returns the explanation. on_text(text_so_far) is called as streamed text arrives."""
    message = build_user_message(sentence, before, after)
    if provider == 'gemini':
        return _explain_gemini(message, api_key, model, prompt)
    return _explain_openrouter(message, api_key, model, prompt, on_text or (lambda _: None))


def _error_detail(response) -> str:
    try:
        return response.json()['error']['message']
    except Exception:
        return response.text[:300]


def _explain_openrouter(message, api_key, model, prompt, on_text) -> str:
    body = {
        'model': model.strip(),
        'messages': [{'role': 'system', 'content': prompt}, {'role': 'user', 'content': message}],
        'stream': True,
        'reasoning': {'enabled': False},  # thinking only adds latency here
    }
    headers = {'Authorization': f'Bearer {api_key}', 'X-Title': 'meikipop'}
    response = requests.post(OPENROUTER_URL, headers=headers, json=body, stream=True, timeout=60)
    if response.status_code == 400:  # some models can't turn reasoning off: retry with their default
        del body['reasoning']
        response = requests.post(OPENROUTER_URL, headers=headers, json=body, stream=True, timeout=60)
    if not response.ok:
        raise RuntimeError(f'OpenRouter error {response.status_code}: {_error_detail(response)}')
    response.encoding = 'utf-8'
    return read_sse(response.iter_lines(decode_unicode=True), on_text)


def read_sse(lines, on_text) -> str:
    """Collects the text of an OpenAI-style chat completion event stream."""
    text = ''
    for line in lines:
        if not line or not line.startswith('data:'):
            continue  # blank separators and ': OPENROUTER PROCESSING' keep-alives
        data = line[5:].strip()
        if data == '[DONE]':
            break
        chunk = json.loads(data)
        if 'error' in chunk:
            raise RuntimeError(f"OpenRouter error: {chunk['error'].get('message', chunk['error'])}")
        delta = (chunk.get('choices') or [{}])[0].get('delta') or {}
        if delta.get('content'):
            text += delta['content']
            on_text(text)
    if not text.strip():
        raise RuntimeError('The model returned an empty answer.')
    return text.strip()


def _explain_gemini(message, api_key, model, prompt) -> str:
    response = requests.post(
        GEMINI_URL.format(model=model.strip()),
        headers={'x-goog-api-key': api_key},
        json={
            'system_instruction': {'parts': [{'text': prompt}]},
            'contents': [{'role': 'user', 'parts': [{'text': message}]}],
        },
        timeout=60,
    )
    if not response.ok:
        raise RuntimeError(f'Gemini API error {response.status_code}: {_error_detail(response)}')
    data = response.json()
    try:
        parts = data['candidates'][0]['content']['parts']
    except (KeyError, IndexError):
        raise RuntimeError(f'Gemini returned no answer: {str(data)[:300]}')
    return ''.join(part.get('text', '') for part in parts if not part.get('thought')).strip()
