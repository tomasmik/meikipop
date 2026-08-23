import csv
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from meikipop.dictionary.deconjugator import Form
from meikipop.dictionary.lookup import DictionaryEntry, Lookup
from meikipop.history import (
    CopyTemplateError,
    HistoryEntry,
    SessionLookupHistory,
    history_entry_from_lookup,
    render_copy_template,
    validate_copy_template,
    write_history_export,
)
from meikipop.pipeline import LookupTarget, ResolvedLookup
from tests.lookup_tools_helpers import resolved_lookup


class SessionLookupHistoryTests(unittest.TestCase):
    def test_records_surface_dictionary_form_reading_and_context(self):
        history = SessionLookupHistory()

        history.record(resolved_lookup(), include_context=True)

        self.assertEqual(len(history.snapshot()), 1)
        entry = history.snapshot()[0]
        self.assertEqual(entry.looked_up_text, '食べました')
        self.assertEqual(entry.dictionary_form, '食べる')
        self.assertEqual(entry.reading, 'たべる')
        self.assertEqual(entry.context, '昨日、食べました。')

    def test_context_is_optional_and_consecutive_duplicates_are_collapsed(self):
        history = SessionLookupHistory()
        lookup = resolved_lookup()

        history.record(lookup, include_context=False)
        history.record(lookup, include_context=False)

        self.assertEqual(len(history.snapshot()), 1)
        self.assertEqual(history.snapshot()[0].context, '')

    def test_history_discards_oldest_entry_at_its_bound(self):
        history = SessionLookupHistory(max_entries=2)

        history.record(resolved_lookup('猫', '猫がいる。', '猫', 'ねこ', 1), True)
        history.record(resolved_lookup('犬', '犬がいる。', '犬', 'いぬ', 1), True)
        history.record(resolved_lookup('鳥', '鳥がいる。', '鳥', 'とり', 1), True)

        self.assertEqual(
            [entry.looked_up_text for entry in history.snapshot()],
            ['犬', '鳥'],
        )

    def test_history_rejects_non_positive_bound(self):
        for size in (0, -1):
            with self.subTest(size=size), self.assertRaises(ValueError):
                SessionLookupHistory(max_entries=size)

    def test_nonconsecutive_duplicate_and_changed_context_are_kept(self):
        history = SessionLookupHistory()
        first = resolved_lookup('猫', '猫がいる。', '猫', 'ねこ', 1)
        other = resolved_lookup('犬', '犬がいる。', '犬', 'いぬ', 1)
        changed_context = resolved_lookup('猫', '白い猫がいる。', '猫', 'ねこ', 1)

        history.record(first, True)
        history.record(other, True)
        history.record(first, True)
        history.record(changed_context, True)

        self.assertEqual(len(history.snapshot()), 4)
        self.assertEqual(history.snapshot()[-1].context, '白い猫がいる。')

    def test_history_revision_changes_only_when_contents_change(self):
        history = SessionLookupHistory()
        lookup = resolved_lookup()
        self.assertEqual(history.revision, 0)

        history.record(lookup, True)
        self.assertEqual(history.revision, 1)
        history.record(lookup, True)
        self.assertEqual(history.revision, 1)
        history.clear()
        self.assertEqual(history.revision, 2)
        history.clear()
        self.assertEqual(history.revision, 2)

    def test_history_ignores_empty_or_non_vocabulary_results(self):
        target = LookupTarget('猫', 0, '猫')
        empty = ResolvedLookup(target, ())
        invalid_entry = DictionaryEntry(1, '猫', 'ねこ', [], 1, (), match_length=0)
        invalid = ResolvedLookup(target, (invalid_entry,))
        history = SessionLookupHistory()

        self.assertIsNone(history.record(empty, True))
        self.assertIsNone(history.record(invalid, True))
        self.assertEqual(history.snapshot(), ())

    def test_malformed_optional_text_fields_do_not_raise(self):
        target = LookupTarget(None, 0, '猫')
        entry = DictionaryEntry(1, '猫', None, [], 1, (), match_length=1)
        resolved = ResolvedLookup(target, (entry,))

        history_entry = history_entry_from_lookup(resolved, include_context=True)

        self.assertEqual(history_entry.looked_up_text, '猫')
        self.assertEqual(history_entry.dictionary_form, '猫')
        self.assertEqual(history_entry.reading, '')
        self.assertEqual(history_entry.context, '')

    def test_malformed_lookup_or_dictionary_form_is_ignored(self):
        invalid_lookup = ResolvedLookup(
            LookupTarget('猫', 0, None),
            (DictionaryEntry(1, '猫', '', [], 1, (), match_length=1),),
        )
        invalid_dictionary_form = ResolvedLookup(
            LookupTarget('猫', 0, '猫'),
            (DictionaryEntry(1, None, '', [], 1, (), match_length=1),),
        )
        invalid_match_length = ResolvedLookup(
            LookupTarget('猫', 0, '猫'),
            (DictionaryEntry(1, '猫', '', [], 1, (), match_length=None),),
        )

        self.assertIsNone(history_entry_from_lookup(invalid_lookup, True))
        self.assertIsNone(history_entry_from_lookup(invalid_dictionary_form, True))
        self.assertIsNone(history_entry_from_lookup(invalid_match_length, True))

    def test_concurrent_duplicate_records_remain_single_and_bounded(self):
        history = SessionLookupHistory(max_entries=5)
        lookup = resolved_lookup()
        barrier = threading.Barrier(16)

        def record():
            barrier.wait()
            history.record(lookup, True)

        threads = [threading.Thread(target=record) for _ in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(2)

        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(len(history.snapshot()), 1)

    def test_dictionary_format_preserves_winning_match_length(self):
        lookup = Lookup.__new__(Lookup)
        lookup.dictionary = SimpleNamespace(entries={1: []})

        entries = lookup._format_and_sort(
            [(('食べる', 'たべる', 100, 1), Form(text='食べる'), 5)],
            '食べました',
        )

        self.assertEqual(entries[0].match_length, 5)

    def test_copy_template_supports_fields_tabs_newlines_and_literal_backslashes(self):
        history = SessionLookupHistory()
        entry = history.record(resolved_lookup(), include_context=True)

        rendered = render_copy_template(
            r'{surface}\t{dictionary}\t{reading}\n{context}\\done',
            entry,
        )

        self.assertEqual(
            rendered,
            '食べました\t食べる\tたべる\n昨日、食べました。\\done',
        )

    def test_copy_template_rejects_unknown_placeholder(self):
        history = SessionLookupHistory()
        entry = history.record(resolved_lookup(), include_context=True)

        with self.assertRaises(CopyTemplateError):
            render_copy_template('{surface}\t{meaning}', entry)

    def test_copy_template_rejects_malformed_or_advanced_fields(self):
        invalid_templates = (
            '',
            '{surface',
            'surface}',
            '{surface!r}',
            '{surface:>10}',
            '{surface.__class__}',
            '{surface[0]}',
        )
        for template in invalid_templates:
            with self.subTest(template=template), self.assertRaises(CopyTemplateError):
                validate_copy_template(template)

    def test_copy_template_preserves_unicode_values_braces_percent_and_unknown_escapes(self):
        entry = HistoryEntry(
            looked_up_text='{猫}',
            dictionary_form='猫%',
            reading='ねこ',
            context=r'文脈\x',
            recorded_at=datetime.now(),
        )

        rendered = render_copy_template(
            r'{{{surface}}} 100% {dictionary} {context}\q',
            entry,
        )

        self.assertEqual(rendered, r'{{猫}} 100% 猫% 文脈\x\q')

    def test_anki_tsv_export_has_import_headers_and_no_data_header_row(self):
        history = SessionLookupHistory()
        entry = history.record(resolved_lookup(), include_context=True)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'history.tsv')

            write_history_export(path, [entry], 'anki_tsv')

            lines = path.read_text(encoding='utf-8').splitlines()
            self.assertEqual(lines[:3], [
                '#separator:Tab',
                '#html:false',
                '#columns:Surface\tDictionary\tReading\tContext',
            ])
            self.assertEqual(
                next(csv.reader(lines[3:], delimiter='\t')),
                ['食べました', '食べる', 'たべる', '昨日、食べました。'],
            )

    def test_spreadsheet_csv_export_has_utf8_header_and_quoted_fields(self):
        history = SessionLookupHistory()
        entry = history.record(
            resolved_lookup(paragraph_text='昨日、\n食べました。'),
            include_context=True,
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'history.csv')

            write_history_export(path, [entry], 'spreadsheet_csv')

            with open(path, encoding='utf-8-sig', newline='') as source:
                rows = list(csv.reader(source))
            self.assertEqual(rows[0], ['Surface', 'Dictionary', 'Reading', 'Context'])
            self.assertEqual(
                rows[1],
                ['食べました', '食べる', 'たべる', '昨日、\n食べました。'],
            )
            self.assertEqual(path.read_bytes()[:3], b'\xef\xbb\xbf')

    def test_exports_preserve_entry_order_and_escape_all_delimiters(self):
        entries = [
            HistoryEntry('猫,犬', '"猫"', 'ね\tこ', '一行目\n二行目', datetime.now()),
            HistoryEntry('鳥', '鳥', '', '', datetime.now()),
        ]
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory, 'history.csv')
            tsv_path = Path(directory, 'history.tsv')

            write_history_export(csv_path, entries, 'spreadsheet_csv')
            write_history_export(tsv_path, entries, 'anki_tsv')

            with open(csv_path, encoding='utf-8-sig', newline='') as source:
                csv_rows = list(csv.reader(source))
            with open(tsv_path, encoding='utf-8', newline='') as source:
                for _ in range(3):
                    next(source)
                tsv_rows = list(csv.reader(source, delimiter='\t'))
            expected = [
                ['猫,犬', '"猫"', 'ね\tこ', '一行目\n二行目'],
                ['鳥', '鳥', '', ''],
            ]
            self.assertEqual(csv_rows[1:], expected)
            self.assertEqual(tsv_rows, expected)
            self.assertFalse(tsv_path.read_bytes().startswith(b'\xef\xbb\xbf'))

    def test_export_replaces_existing_file_atomically(self):
        entry = SessionLookupHistory().record(resolved_lookup(), True)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'history.csv')
            path.write_text('old contents', encoding='utf-8')

            write_history_export(path, [entry], 'spreadsheet_csv')

            self.assertNotIn('old contents', path.read_text(encoding='utf-8-sig'))
            self.assertEqual(list(Path(directory).glob('.history.csv.*.tmp')), [])

    def test_export_failure_preserves_existing_file_and_cleans_temporary_file(self):
        entry = SessionLookupHistory().record(resolved_lookup(), True)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'history.csv')
            path.write_text('old contents', encoding='utf-8')

            with patch('meikipop.history.os.replace', side_effect=OSError('failed')):
                with self.assertRaises(OSError):
                    write_history_export(path, [entry], 'spreadsheet_csv')

            self.assertEqual(path.read_text(encoding='utf-8'), 'old contents')
            self.assertEqual(list(Path(directory).glob('.history.csv.*.tmp')), [])

    def test_export_rejects_unknown_format_without_creating_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'history.txt')
            with self.assertRaises(ValueError):
                write_history_export(path, [], 'unknown')
            self.assertFalse(path.exists())

    def test_full_size_session_exports_exactly_the_latest_500_entries(self):
        history = SessionLookupHistory()
        for index in range(750):
            surface = f'単語{index}'
            history.record(
                resolved_lookup(
                    looked_up_text=surface,
                    paragraph_text=f'文脈{index}',
                    dictionary_form=surface,
                    reading=f'たんご{index}',
                    match_length=len(surface),
                ),
                include_context=True,
            )

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'history.csv')
            write_history_export(path, history.snapshot(), 'spreadsheet_csv')
            with open(path, encoding='utf-8-sig', newline='') as source:
                rows = list(csv.reader(source))

        self.assertEqual(len(history.snapshot()), 500)
        self.assertEqual(len(rows), 501)
        self.assertEqual(rows[1][0], '単語250')
        self.assertEqual(rows[-1][0], '単語749')


if __name__ == '__main__':
    unittest.main()
