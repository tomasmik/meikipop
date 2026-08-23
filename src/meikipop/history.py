import csv
import os
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from string import Formatter
from typing import Optional

from meikipop.dictionary.lookup import DictionaryEntry
from meikipop.pipeline import ResolvedLookup


MAX_SESSION_HISTORY = 500
COPY_TEMPLATE_FIELDS = {'surface', 'dictionary', 'reading', 'context'}
ANKI_TSV_EXPORT = 'anki_tsv'
SPREADSHEET_CSV_EXPORT = 'spreadsheet_csv'
EXPORT_COLUMNS = ('Surface', 'Dictionary', 'Reading', 'Context')


class CopyTemplateError(ValueError):
    pass


@dataclass(frozen=True)
class HistoryEntry:
    looked_up_text: str
    dictionary_form: str
    reading: str
    context: str
    recorded_at: datetime


def _parse_copy_template(template: str):
    if not template:
        raise CopyTemplateError('The clipboard template cannot be empty')
    try:
        parsed = list(Formatter().parse(template))
    except ValueError as exc:
        raise CopyTemplateError('The clipboard template has unmatched braces') from exc

    for _, field_name, format_spec, conversion in parsed:
        if field_name is None:
            continue
        if field_name not in COPY_TEMPLATE_FIELDS:
            raise CopyTemplateError(f'Unknown clipboard placeholder: {field_name}')
        if format_spec or conversion:
            raise CopyTemplateError('Clipboard placeholders do not support formatting options')
    return parsed


def validate_copy_template(template: str):
    _parse_copy_template(template)


def _decode_template_literal(literal: str) -> str:
    decoded = []
    index = 0
    while index < len(literal):
        character = literal[index]
        if character == '\\' and index + 1 < len(literal):
            escaped = literal[index + 1]
            if escaped == 't':
                decoded.append('\t')
                index += 2
                continue
            if escaped == 'n':
                decoded.append('\n')
                index += 2
                continue
            if escaped == '\\':
                decoded.append('\\')
                index += 2
                continue
        decoded.append(character)
        index += 1
    return ''.join(decoded)


def render_copy_template(template: str, entry: HistoryEntry) -> str:
    parsed = _parse_copy_template(template)
    values = {
        'surface': entry.looked_up_text,
        'dictionary': entry.dictionary_form,
        'reading': entry.reading,
        'context': entry.context,
    }
    output = []
    for literal, field_name, _, _ in parsed:
        output.append(_decode_template_literal(literal))
        if field_name is not None:
            output.append(values[field_name])
    return ''.join(output)


def _clean_text(value) -> str:
    return value.strip() if isinstance(value, str) else ''


def history_entry_from_lookup(
    resolved: ResolvedLookup,
    include_context: bool,
) -> Optional[HistoryEntry]:
    vocabulary = next(
        (entry for entry in resolved.entries if isinstance(entry, DictionaryEntry)),
        None,
    )
    if vocabulary is None:
        return None

    match_length = vocabulary.match_length
    if not isinstance(match_length, int) or match_length <= 0:
        return None

    lookup_text = resolved.target.lookup_text
    if not isinstance(lookup_text, str):
        return None

    looked_up_text = lookup_text[:match_length].strip()
    dictionary_form = _clean_text(vocabulary.written_form)
    if not looked_up_text or not dictionary_form:
        return None

    return HistoryEntry(
        looked_up_text=looked_up_text,
        dictionary_form=dictionary_form,
        reading=_clean_text(vocabulary.reading),
        context=_clean_text(resolved.target.paragraph_text) if include_context else '',
        recorded_at=datetime.now(),
    )


def copy_text_for_lookup(
    resolved: ResolvedLookup,
    copy_mode: str,
    copy_template: str,
) -> Optional[str]:
    if copy_mode == 'off':
        return None

    entry = history_entry_from_lookup(resolved, include_context=True)
    if entry is None:
        return None
    if copy_mode == 'looked_up_text':
        return entry.looked_up_text
    if copy_mode == 'dictionary_form':
        return entry.dictionary_form
    if copy_mode == 'custom_template':
        return render_copy_template(copy_template, entry)
    return None


def write_history_export(path, entries, export_format):
    if export_format == ANKI_TSV_EXPORT:
        encoding = 'utf-8'
        delimiter = '\t'
        preamble = (
            '#separator:Tab',
            '#html:false',
            f'#columns:{delimiter.join(EXPORT_COLUMNS)}',
        )
        include_header_row = False
    elif export_format == SPREADSHEET_CSV_EXPORT:
        encoding = 'utf-8-sig'
        delimiter = ','
        preamble = ()
        include_header_row = True
    else:
        raise ValueError('Unsupported history export format')

    target = Path(path)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='w',
            encoding=encoding,
            newline='',
            dir=target.parent,
            prefix=f'.{target.name}.',
            suffix='.tmp',
            delete=False,
        ) as output:
            temporary_path = Path(output.name)
            for line in preamble:
                output.write(line + '\n')

            writer = csv.writer(output, delimiter=delimiter, lineterminator='\n')
            if include_header_row:
                writer.writerow(EXPORT_COLUMNS)
            for entry in entries:
                writer.writerow((
                    entry.looked_up_text,
                    entry.dictionary_form,
                    entry.reading,
                    entry.context,
                ))
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, target)
        temporary_path = None
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


class SessionLookupHistory:
    def __init__(self, max_entries=MAX_SESSION_HISTORY):
        if max_entries <= 0:
            raise ValueError('History size must be positive')
        self.max_entries = max_entries
        self._entries = []
        self._revision = 0
        self._lock = threading.Lock()

    def record(self, resolved: ResolvedLookup, include_context: bool) -> Optional[HistoryEntry]:
        entry = history_entry_from_lookup(resolved, include_context)
        if entry is None:
            return None

        with self._lock:
            if self._entries and self._same_lookup(self._entries[-1], entry):
                return self._entries[-1]
            self._entries.append(entry)
            if len(self._entries) > self.max_entries:
                del self._entries[:-self.max_entries]
            self._revision += 1
        return entry

    def snapshot(self):
        with self._lock:
            return tuple(self._entries)

    def clear(self):
        with self._lock:
            if not self._entries:
                return
            self._entries.clear()
            self._revision += 1

    @property
    def revision(self):
        with self._lock:
            return self._revision

    @staticmethod
    def _same_lookup(left: HistoryEntry, right: HistoryEntry) -> bool:
        return (
            left.looked_up_text == right.looked_up_text
            and left.dictionary_form == right.dictionary_form
            and left.reading == right.reading
            and left.context == right.context
        )
