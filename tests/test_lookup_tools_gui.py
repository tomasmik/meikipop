import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtCore import QItemSelectionModel
from PyQt6.QtWidgets import QApplication

from meikipop.config.config import config
from meikipop.gui.history_dialog import LookupHistoryDialog
from meikipop.gui.popup import Popup
from meikipop.gui.settings_dialog import SettingsDialog
from meikipop.history import SessionLookupHistory
from tests.lookup_tools_helpers import resolved_lookup


class FakeInput:
    def __init__(self, lookup_visible=True):
        self.lookup_visible = lookup_visible

    def is_virtual_hotkey_down(self):
        return self.lookup_visible


class FakeOcrProcessor:
    available_providers = {'meikiocr (local)': object()}

    def __init__(self):
        self.shared_state = type(
            'SharedState',
            (),
            {'screenshot_trigger_event': threading.Event()},
        )()

    def switch_provider(self, _):
        pass


class FakeLookup:
    def clear_cache(self):
        pass


class FakeLiveComponent:
    def __init__(self):
        self.reapplied = False

    def reapply_settings(self):
        self.reapplied = True


class LookupToolsGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.old_config = {
            key: getattr(config, key)
            for key in (
                'clipboard_copy_mode',
                'clipboard_copy_template',
                'lookup_history_enabled',
                'lookup_history_include_context',
                'lookup_mining_delay_ms',
                'is_enabled',
            )
        }
        config.lookup_mining_delay_ms = 0

    def tearDown(self):
        for key, value in self.old_config.items():
            setattr(config, key, value)
        QApplication.clipboard().clear()

    def test_visible_lookup_updates_clipboard_and_history_once(self):
        config.clipboard_copy_mode = 'looked_up_text'
        config.lookup_history_enabled = True
        config.lookup_history_include_context = True
        config.is_enabled = True
        history = SessionLookupHistory()
        shared_state = type('SharedState', (), {'screen_lock': threading.RLock()})()
        popup = Popup(shared_state, FakeInput(), history)
        popup.timer.stop()
        popup.is_calibrated = True
        popup.max_content_width = 600
        popup.header_chars_per_line = 50
        popup.def_chars_per_line = 50
        popup.set_latest_data(resolved_lookup())

        try:
            with patch.object(popup, 'show_popup'), patch.object(popup, 'hide_popup'):
                popup.process_latest_data_loop()
                popup.process_latest_data_loop()

            self.assertEqual(QApplication.clipboard().text(), '食べました')
            self.assertEqual(len(history.snapshot()), 1)
        finally:
            popup.close()

    def test_context_change_does_not_rerender_identical_dictionary_entries(self):
        config.clipboard_copy_mode = 'off'
        config.lookup_history_enabled = False
        config.is_enabled = True
        popup = self._popup(SessionLookupHistory())
        first_lookup = resolved_lookup('猫', '猫がいる。', '猫', 'ねこ', 1)
        second_lookup = resolved_lookup('猫', 'さっき猫を見た。', '猫', 'ねこ', 1)

        try:
            with patch.object(
                popup,
                '_calculate_content_and_size_char_count',
                wraps=popup._calculate_content_and_size_char_count,
            ) as render, patch.object(popup, 'show_popup'), patch.object(
                popup,
                'hide_popup',
            ), patch.object(popup, 'move_to'):
                popup.set_latest_data(first_lookup)
                popup.process_latest_data_loop()
                popup.set_latest_data(second_lookup)
                popup.process_latest_data_loop()

            self.assertEqual(render.call_count, 1)
        finally:
            popup.close()

    def test_lookup_returning_after_no_result_renders_again(self):
        config.clipboard_copy_mode = 'off'
        config.lookup_history_enabled = False
        config.is_enabled = True
        popup = self._popup(SessionLookupHistory())
        lookup = resolved_lookup('猫', '猫がいる。', '猫', 'ねこ', 1)

        try:
            with patch.object(
                popup,
                '_calculate_content_and_size_char_count',
                wraps=popup._calculate_content_and_size_char_count,
            ) as render, patch.object(popup, 'show_popup'), patch.object(
                popup,
                'hide_popup',
            ), patch.object(popup, 'move_to'):
                popup.set_latest_data(lookup)
                popup.process_latest_data_loop()
                popup.set_latest_data(None)
                popup.process_latest_data_loop()
                popup.set_latest_data(lookup)
                popup.process_latest_data_loop()

            self.assertEqual(render.call_count, 2)
        finally:
            popup.close()

    def test_popup_update_error_is_logged_and_discards_bad_lookup(self):
        config.clipboard_copy_mode = 'off'
        config.lookup_history_enabled = False
        config.is_enabled = True
        popup = self._popup(SessionLookupHistory())
        popup.set_latest_data(resolved_lookup())

        try:
            with patch.object(
                popup,
                '_calculate_content_and_size_char_count',
                side_effect=RuntimeError('bad dictionary entry'),
            ), self.assertLogs('meikipop.gui.popup', level='ERROR'):
                popup.process_latest_data_loop()

            self.assertIsNone(popup.get_latest_data())
            self.assertIsNone(popup._last_rendered_entries)
        finally:
            popup.close()

    def test_mining_error_does_not_escape_the_qt_timer(self):
        config.clipboard_copy_mode = 'off'
        config.lookup_history_enabled = True
        config.is_enabled = True
        history = SessionLookupHistory()
        popup = self._popup(history)
        popup.set_latest_data(resolved_lookup())

        try:
            with patch.object(
                history,
                'record',
                side_effect=RuntimeError('bad history entry'),
            ), patch.object(popup, 'show_popup'), patch.object(
                popup,
                'hide_popup',
            ), patch.object(popup, 'move_to'), self.assertLogs(
                'meikipop.gui.popup',
                level='ERROR',
            ):
                popup.process_latest_data_loop()

            self.assertIsNotNone(popup.get_latest_data())
        finally:
            popup.close()

    def test_reapplying_settings_forces_one_rerender(self):
        config.clipboard_copy_mode = 'off'
        config.lookup_history_enabled = False
        config.is_enabled = True
        popup = self._popup(SessionLookupHistory())
        popup.set_latest_data(resolved_lookup())

        try:
            with patch.object(
                popup,
                '_calculate_content_and_size_char_count',
                wraps=popup._calculate_content_and_size_char_count,
            ) as render, patch.object(popup, 'show_popup'), patch.object(
                popup,
                'hide_popup',
            ), patch.object(popup, 'move_to'):
                popup.process_latest_data_loop()
                popup.reapply_settings()
                popup.is_calibrated = True
                popup.process_latest_data_loop()
                popup.process_latest_data_loop()

            self.assertEqual(render.call_count, 2)
        finally:
            popup.close()

    def test_hidden_lookup_does_not_change_clipboard_or_history(self):
        config.clipboard_copy_mode = 'dictionary_form'
        config.lookup_history_enabled = True
        config.lookup_history_include_context = True
        config.is_enabled = True
        history = SessionLookupHistory()
        shared_state = type('SharedState', (), {'screen_lock': threading.RLock()})()
        popup = Popup(shared_state, FakeInput(lookup_visible=False), history)
        popup.timer.stop()
        popup.is_calibrated = True
        popup.max_content_width = 600
        popup.header_chars_per_line = 50
        popup.def_chars_per_line = 50
        popup.set_latest_data(resolved_lookup())

        try:
            with patch.object(popup, 'show_popup'), patch.object(popup, 'hide_popup'):
                popup.process_latest_data_loop()

            self.assertEqual(QApplication.clipboard().text(), '')
            self.assertEqual(history.snapshot(), ())
        finally:
            popup.close()

    def test_mining_waits_until_the_lookup_has_remained_visible(self):
        config.clipboard_copy_mode = 'looked_up_text'
        config.lookup_history_enabled = True
        config.lookup_history_include_context = True
        config.lookup_mining_delay_ms = 300
        config.is_enabled = True
        history = SessionLookupHistory()
        popup = self._popup(history)
        popup.set_latest_data(resolved_lookup())

        try:
            with patch.object(popup, 'show_popup'), patch.object(
                popup,
                'hide_popup',
            ), patch(
                'meikipop.gui.popup.time.monotonic',
                side_effect=(10.0, 10.2, 10.31),
            ):
                popup.process_latest_data_loop()
                self.assertEqual(history.snapshot(), ())
                self.assertEqual(QApplication.clipboard().text(), '')

                popup.process_latest_data_loop()
                self.assertEqual(history.snapshot(), ())

                popup.process_latest_data_loop()

            self.assertEqual(len(history.snapshot()), 1)
            self.assertEqual(QApplication.clipboard().text(), '食べました')
        finally:
            popup.close()

    def test_changing_words_restarts_the_mining_delay(self):
        config.clipboard_copy_mode = 'off'
        config.lookup_history_enabled = True
        config.lookup_history_include_context = False
        config.lookup_mining_delay_ms = 300
        config.is_enabled = True
        history = SessionLookupHistory()
        popup = self._popup(history)
        first_lookup = resolved_lookup('猫', '猫がいる。', '猫', 'ねこ', 1)
        second_lookup = resolved_lookup('犬', '犬がいる。', '犬', 'いぬ', 1)
        popup.set_latest_data(first_lookup)

        try:
            with patch.object(popup, 'show_popup'), patch.object(
                popup,
                'hide_popup',
            ), patch(
                'meikipop.gui.popup.time.monotonic',
                side_effect=(10.0, 10.2, 10.4, 10.51),
            ):
                popup.process_latest_data_loop()
                popup.set_latest_data(second_lookup)
                popup.process_latest_data_loop()
                popup.process_latest_data_loop()
                self.assertEqual(history.snapshot(), ())
                popup.process_latest_data_loop()

            self.assertEqual(
                [entry.looked_up_text for entry in history.snapshot()],
                ['犬'],
            )
        finally:
            popup.close()

    def test_hiding_the_popup_cancels_the_pending_mining_delay(self):
        config.clipboard_copy_mode = 'off'
        config.lookup_history_enabled = True
        config.lookup_mining_delay_ms = 300
        config.is_enabled = True
        history = SessionLookupHistory()
        popup = self._popup(history)
        popup.set_latest_data(resolved_lookup())

        try:
            with patch.object(popup, 'show_popup'), patch.object(
                popup,
                'hide_popup',
            ), patch(
                'meikipop.gui.popup.time.monotonic',
                side_effect=(10.0, 11.0, 11.31),
            ):
                popup.process_latest_data_loop()
                popup.input_loop.lookup_visible = False
                popup.process_latest_data_loop()
                popup.input_loop.lookup_visible = True
                popup.process_latest_data_loop()
                self.assertEqual(history.snapshot(), ())
                popup.process_latest_data_loop()

            self.assertEqual(len(history.snapshot()), 1)
        finally:
            popup.close()

    def test_custom_template_copies_all_lookup_fields(self):
        config.clipboard_copy_mode = 'custom_template'
        config.clipboard_copy_template = r'{surface}\t{dictionary}\t{reading}\t{context}'
        config.lookup_history_enabled = False
        config.is_enabled = True
        history = SessionLookupHistory()
        shared_state = type('SharedState', (), {'screen_lock': threading.RLock()})()
        popup = Popup(shared_state, FakeInput(), history)
        popup.timer.stop()
        popup.is_calibrated = True
        popup.max_content_width = 600
        popup.header_chars_per_line = 50
        popup.def_chars_per_line = 50
        popup.set_latest_data(resolved_lookup())

        try:
            with patch.object(popup, 'show_popup'), patch.object(popup, 'hide_popup'):
                popup.process_latest_data_loop()

            self.assertEqual(
                QApplication.clipboard().text(),
                '食べました\t食べる\tたべる\t昨日、食べました。',
            )
            self.assertEqual(history.snapshot(), ())
        finally:
            popup.close()

    def test_dictionary_form_mode_copies_lemma_without_recording_history(self):
        config.clipboard_copy_mode = 'dictionary_form'
        config.lookup_history_enabled = False
        config.is_enabled = True
        history = SessionLookupHistory()
        popup = self._popup(history)
        popup.set_latest_data(resolved_lookup())

        try:
            with patch.object(popup, 'show_popup'), patch.object(popup, 'hide_popup'):
                popup.process_latest_data_loop()

            self.assertEqual(QApplication.clipboard().text(), '食べる')
            self.assertEqual(history.snapshot(), ())
        finally:
            popup.close()

    def test_off_mode_records_history_without_changing_clipboard(self):
        config.clipboard_copy_mode = 'off'
        config.lookup_history_enabled = True
        config.lookup_history_include_context = False
        config.is_enabled = True
        QApplication.clipboard().setText('existing clipboard')
        history = SessionLookupHistory()
        popup = self._popup(history)
        popup.set_latest_data(resolved_lookup())

        try:
            with patch.object(popup, 'show_popup'), patch.object(popup, 'hide_popup'):
                popup.process_latest_data_loop()

            self.assertEqual(QApplication.clipboard().text(), 'existing clipboard')
            self.assertEqual(len(history.snapshot()), 1)
            self.assertEqual(history.snapshot()[0].context, '')
        finally:
            popup.close()

    def test_invalid_runtime_template_leaves_clipboard_unchanged(self):
        config.clipboard_copy_mode = 'custom_template'
        config.clipboard_copy_template = '{missing}'
        config.lookup_history_enabled = False
        config.is_enabled = True
        QApplication.clipboard().setText('existing clipboard')
        popup = self._popup(SessionLookupHistory())
        popup.set_latest_data(resolved_lookup())

        try:
            with patch.object(popup, 'show_popup'), patch.object(popup, 'hide_popup'):
                with self.assertLogs('meikipop.gui.popup', level='WARNING'):
                    popup.process_latest_data_loop()
            self.assertEqual(QApplication.clipboard().text(), 'existing clipboard')
        finally:
            popup.close()

    def test_lookup_tools_settings_are_present_and_context_follows_history_toggle(self):
        config.clipboard_copy_mode = 'off'
        config.lookup_history_enabled = False
        dialog = SettingsDialog(
            FakeOcrProcessor(),
            object(),
            object(),
            FakeLookup(),
            object(),
        )
        try:
            tab_names = [dialog.tabs.tabText(index) for index in range(dialog.tabs.count())]
            self.assertIn('Lookup Tools', tab_names)
            self.assertFalse(dialog.history_context_check.isEnabled())
            self.assertFalse(dialog.mining_delay_spin.isEnabled())
            dialog.history_enabled_check.setChecked(True)
            self.assertTrue(dialog.history_context_check.isEnabled())
            self.assertTrue(dialog.mining_delay_spin.isEnabled())
            dialog.history_enabled_check.setChecked(False)
            dialog.clipboard_mode_combo.setCurrentText('Custom Template')
            self.assertTrue(dialog.clipboard_template_edit.isEnabled())
            self.assertTrue(dialog.mining_delay_spin.isEnabled())
            dialog.clipboard_mode_combo.setCurrentText('Off')
            self.assertFalse(dialog.clipboard_template_edit.isEnabled())
            self.assertFalse(dialog.mining_delay_spin.isEnabled())
        finally:
            dialog.close()

    def test_settings_reject_invalid_custom_template_before_saving(self):
        dialog = SettingsDialog(
            FakeOcrProcessor(),
            object(),
            object(),
            FakeLookup(),
            object(),
        )
        try:
            dialog.clipboard_mode_combo.setCurrentText('Custom Template')
            dialog.clipboard_template_edit.setText('{unknown}')
            with patch('meikipop.gui.settings_dialog.QMessageBox.warning') as warning:
                dialog.save_and_accept()
            warning.assert_called_once()
            self.assertEqual(dialog.result(), 0)
        finally:
            dialog.close()

    def test_settings_save_valid_custom_template_and_history_options(self):
        ocr = FakeOcrProcessor()
        popup_window = FakeLiveComponent()
        input_loop = FakeLiveComponent()
        tray = FakeLiveComponent()
        dialog = SettingsDialog(
            ocr,
            popup_window,
            input_loop,
            FakeLookup(),
            tray,
        )
        try:
            dialog.clipboard_mode_combo.setCurrentText('Custom Template')
            dialog.clipboard_template_edit.setText(r'{surface} 100%\t{context}')
            dialog.history_enabled_check.setChecked(True)
            dialog.history_context_check.setChecked(False)
            dialog.mining_delay_spin.setValue(450)

            with patch.object(config, 'save') as save:
                dialog.save_and_accept()

            save.assert_called_once()
            self.assertEqual(config.clipboard_copy_mode, 'custom_template')
            self.assertEqual(config.clipboard_copy_template, r'{surface} 100%\t{context}')
            self.assertTrue(config.lookup_history_enabled)
            self.assertFalse(config.lookup_history_include_context)
            self.assertEqual(config.lookup_mining_delay_ms, 450)
            self.assertTrue(popup_window.reapplied)
            self.assertTrue(input_loop.reapplied)
            self.assertTrue(tray.reapplied)
            self.assertTrue(ocr.shared_state.screenshot_trigger_event.is_set())
            self.assertNotEqual(dialog.result(), 0)
        finally:
            dialog.close()

    def test_history_dialog_copies_selected_context(self):
        history = SessionLookupHistory()
        history.record(resolved_lookup(), include_context=True)
        dialog = LookupHistoryDialog(history)
        dialog.refresh_timer.stop()
        try:
            dialog.table.selectRow(0)
            dialog._copy_context()
            self.assertEqual(QApplication.clipboard().text(), '昨日、食べました。')
            config.clipboard_copy_template = r'{surface}\t{dictionary}'
            dialog._copy_template()
            self.assertEqual(QApplication.clipboard().text(), '食べました\t食べる')
            self.assertTrue(dialog.export_selected_button.isEnabled())
            self.assertTrue(dialog.export_all_button.isEnabled())
        finally:
            dialog.close()

    def test_history_dialog_exports_all_entries_in_background(self):
        history = SessionLookupHistory()
        history.record(resolved_lookup(), include_context=True)
        dialog = LookupHistoryDialog(history)
        dialog.refresh_timer.stop()
        try:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory, 'lookups.csv')
                with patch(
                    'meikipop.gui.history_dialog.QFileDialog.getSaveFileName',
                    return_value=(str(path), 'Spreadsheet CSV (*.csv)'),
                ):
                    dialog._export_all()
                export_thread = dialog._export_thread
                export_thread.join(2)
                self.app.processEvents()

                self.assertFalse(export_thread.is_alive())
                self.assertTrue(path.exists())
                self.assertIn('食べました', path.read_text(encoding='utf-8-sig'))
                self.assertIn('Exported 1 entries as CSV.', dialog.status_label.text())
        finally:
            dialog.close()

    def test_history_dialog_exports_only_selected_rows_and_honors_csv_filter(self):
        history = SessionLookupHistory()
        history.record(resolved_lookup('猫', '猫がいる。', '猫', 'ねこ', 1), True)
        history.record(resolved_lookup('犬', '犬がいる。', '犬', 'いぬ', 1), True)
        history.record(resolved_lookup('鳥', '鳥がいる。', '鳥', 'とり', 1), True)
        dialog = LookupHistoryDialog(history)
        dialog.refresh_timer.stop()
        try:
            dialog.table.clearSelection()
            flags = (
                QItemSelectionModel.SelectionFlag.Select
                | QItemSelectionModel.SelectionFlag.Rows
            )
            selection = dialog.table.selectionModel()
            selection.select(dialog.table.model().index(0, 0), flags)
            selection.select(dialog.table.model().index(2, 0), flags)

            with tempfile.TemporaryDirectory() as directory:
                requested_path = Path(directory, 'selected.tsv')
                expected_path = Path(directory, 'selected.csv')
                with patch(
                    'meikipop.gui.history_dialog.QFileDialog.getSaveFileName',
                    return_value=(str(requested_path), 'Spreadsheet CSV (*.csv)'),
                ):
                    dialog._export_selected()
                export_thread = dialog._export_thread
                export_thread.join(2)
                self.app.processEvents()

                self.assertTrue(expected_path.exists())
                rows = expected_path.read_text(encoding='utf-8-sig').splitlines()
                self.assertEqual(len(rows), 3)
                self.assertIn('鳥', rows[1])
                self.assertIn('猫', rows[2])
                self.assertNotIn('犬', '\n'.join(rows))
        finally:
            dialog.close()

    def test_history_dialog_honors_anki_filter_over_csv_filename(self):
        history = SessionLookupHistory()
        history.record(resolved_lookup(), True)
        dialog = LookupHistoryDialog(history)
        dialog.refresh_timer.stop()
        try:
            with tempfile.TemporaryDirectory() as directory:
                requested_path = Path(directory, 'lookups.csv')
                expected_path = Path(directory, 'lookups.tsv')
                with patch(
                    'meikipop.gui.history_dialog.QFileDialog.getSaveFileName',
                    return_value=(str(requested_path), 'Anki TSV (*.tsv)'),
                ):
                    dialog._export_all()
                export_thread = dialog._export_thread
                export_thread.join(2)
                self.app.processEvents()

                self.assertTrue(expected_path.exists())
                self.assertTrue(
                    expected_path.read_text(encoding='utf-8').startswith('#separator:Tab\n')
                )
        finally:
            dialog.close()

    def test_history_dialog_reports_export_failure_and_reenables_actions(self):
        history = SessionLookupHistory()
        history.record(resolved_lookup(), True)
        dialog = LookupHistoryDialog(history)
        dialog.refresh_timer.stop()
        try:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory, 'lookups.csv')
                with patch(
                    'meikipop.gui.history_dialog.QFileDialog.getSaveFileName',
                    return_value=(str(path), 'Spreadsheet CSV (*.csv)'),
                ), patch(
                    'meikipop.gui.history_dialog.write_history_export',
                    side_effect=OSError('failed'),
                ):
                    with self.assertLogs('meikipop.gui.history_dialog', level='ERROR'):
                        dialog._export_all()
                        export_thread = dialog._export_thread
                        export_thread.join(2)
                self.app.processEvents()

                self.assertFalse(path.exists())
                self.assertEqual(dialog.status_label.text(), 'Could not export lookup history.')
                self.assertTrue(dialog.export_all_button.isEnabled())
        finally:
            dialog.close()

    def test_history_dialog_prevents_overlapping_exports(self):
        history = SessionLookupHistory()
        history.record(resolved_lookup(), True)
        dialog = LookupHistoryDialog(history)
        dialog.refresh_timer.stop()
        export_started = threading.Event()
        release_export = threading.Event()

        def blocked_export(*_):
            export_started.set()
            release_export.wait(2)

        try:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory, 'lookups.csv')
                with patch(
                    'meikipop.gui.history_dialog.QFileDialog.getSaveFileName',
                    return_value=(str(path), 'Spreadsheet CSV (*.csv)'),
                ), patch(
                    'meikipop.gui.history_dialog.write_history_export',
                    side_effect=blocked_export,
                ):
                    dialog._export_all()
                    self.assertTrue(export_started.wait(1))
                    self.assertFalse(dialog.export_all_button.isEnabled())
                    self.assertFalse(dialog.export_selected_button.isEnabled())
                    first_thread = dialog._export_thread

                    dialog._export_all()
                    self.assertIs(dialog._export_thread, first_thread)

                    release_export.set()
                    first_thread.join(2)
                self.app.processEvents()

                self.assertFalse(first_thread.is_alive())
                self.assertTrue(dialog.export_all_button.isEnabled())
        finally:
            release_export.set()
            dialog.close()

    @staticmethod
    def _popup(history, lookup_visible=True):
        shared_state = type('SharedState', (), {'screen_lock': threading.RLock()})()
        popup = Popup(shared_state, FakeInput(lookup_visible), history)
        popup.timer.stop()
        popup.is_calibrated = True
        popup.max_content_width = 600
        popup.header_chars_per_line = 50
        popup.def_chars_per_line = 50
        return popup


if __name__ == '__main__':
    unittest.main()
