import logging
import threading
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from meikipop.config.config import config
from meikipop.history import (
    ANKI_TSV_EXPORT,
    CopyTemplateError,
    SPREADSHEET_CSV_EXPORT,
    SessionLookupHistory,
    render_copy_template,
    write_history_export,
)


logger = logging.getLogger(__name__)


class LookupHistoryDialog(QDialog):
    export_succeeded = pyqtSignal(str)
    export_failed = pyqtSignal()

    def __init__(self, lookup_history: SessionLookupHistory, parent=None):
        super().__init__(parent)
        self.lookup_history = lookup_history
        self._shown_revision = -1
        self._displayed_entries = []
        self._export_thread = None
        self.export_succeeded.connect(self._on_export_succeeded)
        self.export_failed.connect(self._on_export_failed)

        self.setWindowTitle('Session Lookup History')
        self.resize(900, 480)

        layout = QVBoxLayout(self)
        description = QLabel(
            'Vocabulary lookups from this Meikipop session. '
            'The list is kept in memory and cleared when Meikipop exits.'
        )
        description.setWordWrap(True)
        layout.addWidget(description)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ['Time', 'Looked up', 'Dictionary form', 'Reading', 'OCR context']
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.cellDoubleClicked.connect(self._copy_looked_up_text)

        header = self.table.horizontalHeader()
        for column in range(4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)

        action_layout = QHBoxLayout()
        self.copy_looked_up_button = QPushButton('Copy Looked-up Text')
        self.copy_looked_up_button.clicked.connect(self._copy_looked_up_text)
        self.copy_dictionary_button = QPushButton('Copy Dictionary Form')
        self.copy_dictionary_button.clicked.connect(self._copy_dictionary_form)
        self.copy_context_button = QPushButton('Copy Context')
        self.copy_context_button.clicked.connect(self._copy_context)
        self.copy_template_button = QPushButton('Copy Template')
        self.copy_template_button.clicked.connect(self._copy_template)
        self.export_selected_button = QPushButton('Export Selected…')
        self.export_selected_button.clicked.connect(self._export_selected)
        self.export_all_button = QPushButton('Export All…')
        self.export_all_button.clicked.connect(self._export_all)
        self.clear_button = QPushButton('Clear History')
        self.clear_button.clicked.connect(self._clear_history)
        action_layout.addWidget(self.copy_looked_up_button)
        action_layout.addWidget(self.copy_dictionary_button)
        action_layout.addWidget(self.copy_context_button)
        action_layout.addWidget(self.copy_template_button)
        action_layout.addWidget(self.export_selected_button)
        action_layout.addWidget(self.export_all_button)
        action_layout.addStretch()
        action_layout.addWidget(self.clear_button)
        layout.addLayout(action_layout)

        self.status_label = QLabel()
        layout.addWidget(self.status_label)

        close_buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_buttons.rejected.connect(self.reject)
        layout.addWidget(close_buttons)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self._refresh)
        self.refresh_timer.start(500)
        self.table.itemSelectionChanged.connect(self._update_button_state)
        self._refresh()

    def _refresh(self):
        revision = self.lookup_history.revision
        if revision == self._shown_revision:
            return

        selected_entry = self._selected_entry()
        self._displayed_entries = list(reversed(self.lookup_history.snapshot()))
        self.table.setRowCount(len(self._displayed_entries))
        selected_row = None

        for row, entry in enumerate(self._displayed_entries):
            values = (
                entry.recorded_at.strftime('%H:%M:%S'),
                entry.looked_up_text,
                entry.dictionary_form,
                entry.reading,
                entry.context,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 4 and value:
                    item.setToolTip(value)
                self.table.setItem(row, column, item)
            if entry == selected_entry:
                selected_row = row

        if selected_row is not None:
            self.table.selectRow(selected_row)
        elif self._displayed_entries:
            self.table.selectRow(0)
        self._shown_revision = revision
        self._update_button_state()

    def _selected_entry(self):
        selected_rows = sorted(
            index.row() for index in self.table.selectionModel().selectedRows()
        )
        if not selected_rows:
            return None
        row = selected_rows[0]
        if row >= len(self._displayed_entries):
            return None
        return self._displayed_entries[row]

    def _update_button_state(self):
        entry = self._selected_entry()
        has_entry = entry is not None
        self.copy_looked_up_button.setEnabled(has_entry)
        self.copy_dictionary_button.setEnabled(has_entry)
        self.copy_context_button.setEnabled(bool(entry and entry.context))
        self.copy_template_button.setEnabled(has_entry)
        self.export_selected_button.setEnabled(has_entry and self._export_thread is None)
        self.export_all_button.setEnabled(
            bool(self._displayed_entries) and self._export_thread is None
        )
        self.clear_button.setEnabled(bool(self._displayed_entries))

    def _copy_looked_up_text(self, *_):
        entry = self._selected_entry()
        if entry:
            self._copy(entry.looked_up_text, 'Copied looked-up text.')

    def _copy_dictionary_form(self):
        entry = self._selected_entry()
        if entry:
            self._copy(entry.dictionary_form, 'Copied dictionary form.')

    def _copy_context(self):
        entry = self._selected_entry()
        if entry and entry.context:
            self._copy(entry.context, 'Copied OCR context.')

    def _copy_template(self):
        entry = self._selected_entry()
        if not entry:
            return
        try:
            text = render_copy_template(config.clipboard_copy_template, entry)
        except CopyTemplateError:
            self.status_label.setText('The copy template is invalid.')
            return
        if text:
            self._copy(text, 'Copied using the template.')

    def _copy(self, text, status):
        QApplication.clipboard().setText(text)
        self.status_label.setText(status)

    def _export_selected(self):
        selected_rows = sorted(
            index.row() for index in self.table.selectionModel().selectedRows()
        )
        entries = [self._displayed_entries[row] for row in selected_rows]
        self._choose_export(entries)

    def _export_all(self):
        self._choose_export(list(self._displayed_entries))

    def _choose_export(self, entries):
        if not entries or self._export_thread is not None:
            return
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            'Export Lookup History',
            'meikipop-history.tsv',
            'Anki TSV (*.tsv);;Spreadsheet CSV (*.csv)',
        )
        if not path:
            return

        suffix = Path(path).suffix.lower()
        if selected_filter.startswith('Spreadsheet CSV'):
            export_format = SPREADSHEET_CSV_EXPORT
            expected_suffix = '.csv'
        elif selected_filter.startswith('Anki TSV'):
            export_format = ANKI_TSV_EXPORT
            expected_suffix = '.tsv'
        elif suffix == '.csv':
            export_format = SPREADSHEET_CSV_EXPORT
            expected_suffix = '.csv'
        else:
            export_format = ANKI_TSV_EXPORT
            expected_suffix = '.tsv'

        if suffix != expected_suffix:
            path = str(Path(path).with_suffix(expected_suffix))

        format_name = 'CSV' if export_format == SPREADSHEET_CSV_EXPORT else 'Anki TSV'
        self._export_thread = threading.Thread(
            target=self._write_export,
            args=(path, tuple(entries), export_format, format_name),
            daemon=False,
            name='LookupHistoryExport',
        )
        self.status_label.setText(f'Exporting {len(entries)} entries…')
        self._update_button_state()
        self._export_thread.start()

    def _write_export(self, path, entries, export_format, format_name):
        try:
            write_history_export(path, entries, export_format)
        except Exception:
            logger.exception('Could not export lookup history.')
            self.export_failed.emit()
            return
        self.export_succeeded.emit(f'Exported {len(entries)} entries as {format_name}.')

    def _on_export_succeeded(self, message):
        self._export_thread = None
        self.status_label.setText(message)
        self._update_button_state()

    def _on_export_failed(self):
        self._export_thread = None
        self.status_label.setText('Could not export lookup history.')
        self._update_button_state()

    def _clear_history(self):
        response = QMessageBox.question(
            self,
            'Clear Lookup History',
            'Clear every lookup recorded in this session?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if response != QMessageBox.StandardButton.Yes:
            return
        self.lookup_history.clear()
        self.status_label.setText('History cleared.')
        self._refresh()
