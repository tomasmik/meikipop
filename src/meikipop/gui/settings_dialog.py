# meikipop/gui/settings_dialog.py
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QIcon, QFontDatabase
from PyQt6.QtWidgets import (QWidget, QDialog, QFormLayout, QComboBox,
                             QSpinBox, QCheckBox, QPushButton, QColorDialog, QVBoxLayout, QHBoxLayout,
                             QGroupBox, QDialogButtonBox, QLabel, QSlider, QDoubleSpinBox,
                             QTabWidget, QSizePolicy, QFontComboBox, QLineEdit, QMessageBox,
                             QPlainTextEdit)

from meikipop.dictionary.lookup import Lookup
from meikipop.config.config import config, APP_NAME, IS_WINDOWS
from meikipop.gui.input import InputLoop
from meikipop.gui.popup import Popup
from meikipop.ai_explain import DEFAULT_PROMPT, PROVIDERS as AI_PROVIDERS
from meikipop.history import CopyTemplateError, validate_copy_template
from meikipop.ocr.ocr import OcrProcessor

THEMES = {
    "Nazeka": {
        "color_background": "#2E2E2E", "color_foreground": "#F0F0F0",
        "color_highlight_word": "#88D8FF", "color_highlight_reading": "#90EE90",
        "background_opacity": 245,
    },
    "Celestial Indigo": {
        "color_background": "#281E50", "color_foreground": "#EAEFF5",
        "color_highlight_word": "#D4C58A", "color_highlight_reading": "#B5A2D4",
        "background_opacity": 245,
    },
    "Neutral Slate": {
        "color_background": "#5D5C5B", "color_foreground": "#EFEBE8",
        "color_highlight_word": "#A3B8A3", "color_highlight_reading": "#A3B8A3",
        "background_opacity": 245,
    },
    "Academic": {
        "color_background": "#FDFBF7", "color_foreground": "#212121",
        "color_highlight_word": "#8C2121", "color_highlight_reading": "#005A9C",
        "background_opacity": 245,
    },
    "Custom": {}
}


class SettingsDialog(QDialog):
    def __init__(self, ocr_processor: OcrProcessor, popup_window: Popup, input_loop: InputLoop, lookup: Lookup,
                 tray_icon, parent=None):
        super().__init__(parent)
        self.ocr_processor = ocr_processor
        self.popup_window = popup_window
        self.input_loop = input_loop
        self.tray_icon = tray_icon
        self.lookup = lookup

        self.setWindowTitle(f"{APP_NAME} Settings")
        self.setWindowIcon(QIcon("icon.ico"))
        self.setMinimumWidth(400)

        # Keep track of all form layouts to unify their spacing later
        self.form_layouts = []

        # Main vertical layout for the Dialog
        main_layout = QVBoxLayout(self)

        # Create the Tab Widget
        self.tabs = QTabWidget()

        # ==========================================
        # TAB 1: General
        # ==========================================
        self.tab_general = QWidget()
        self.tab_general_layout = QVBoxLayout(self.tab_general)

        # --- Group 1: Core Settings ---
        core_group = QGroupBox("Core Settings")
        core_layout = QFormLayout()
        self.form_layouts.append(core_layout)

        self.hotkey_combo = QComboBox()
        self.hotkey_combo.addItems(['ctrl', 'shift', 'alt', 'ctrl+shift', 'ctrl+alt', 'shift+alt', 'ctrl+shift+alt'])
        self.hotkey_combo.setCurrentText(config.hotkey)
        self._set_expanding(self.hotkey_combo)
        core_layout.addRow("Hotkey:", self.hotkey_combo)

        self.ocr_provider_combo = QComboBox()
        self.ocr_provider_combo.addItems(self.ocr_processor.available_providers.keys())
        self.ocr_provider_combo.setCurrentText(config.ocr_provider)
        self.ocr_provider_combo.currentTextChanged.connect(self._update_glens_state)
        self._set_expanding(self.ocr_provider_combo)
        core_layout.addRow("OCR Provider:", self.ocr_provider_combo)

        # Google Lens specific option
        self.glens_compression_check_label = QLabel("Google Lens Compression:")
        self.glens_compression_check = QCheckBox()
        self.glens_compression_check.setChecked(config.glens_low_bandwidth)
        self.glens_compression_check.setToolTip(
            "Compresses screenshots before sending them to Google Lens\nSignificantly improves ocr latency on slow internet connections, but slightly worsens ocr accuracy and system load"
        )
        core_layout.addRow(self.glens_compression_check_label, self.glens_compression_check)

        self.max_lookup_spin = QSpinBox()
        self.max_lookup_spin.setRange(5, 100)
        self.max_lookup_spin.setValue(config.max_lookup_length)
        core_layout.addRow("Max Lookup Length:", self.max_lookup_spin)

        if IS_WINDOWS:
            self.magpie_check = QCheckBox()
            self.magpie_check.setChecked(config.magpie_compatibility)
            self.magpie_check.setToolTip("Enable transformations for compatibility with Magpie game scaler.")
            core_layout.addRow("Magpie Compatibility:", self.magpie_check)

        core_group.setLayout(core_layout)
        self.tab_general_layout.addWidget(core_group)

        # --- Group 2: Auto Scan Mode ---
        auto_group = QGroupBox("Auto Scan Mode")
        auto_layout = QFormLayout()
        self.form_layouts.append(auto_layout)

        self.auto_scan_check = QCheckBox()
        self.auto_scan_check.setChecked(config.auto_scan_mode)
        self.auto_scan_check.setToolTip(
            "Permanently ocr screen region\nImproves perceived latency, but worsens system load")
        self.auto_scan_check.toggled.connect(self._update_auto_scan_state)
        auto_layout.addRow("Enable Auto Scan:", self.auto_scan_check)

        self.auto_scan_mouse_move_check_label = QLabel("Only Scan on Mouse Move:")
        self.auto_scan_mouse_move_check = QCheckBox()
        self.auto_scan_mouse_move_check.setChecked(config.auto_scan_on_mouse_move)
        self.auto_scan_mouse_move_check.setToolTip(
            "Prevents auto ocr to occur, if mouse is not moved\nCan reduce system load, but worsen perceived latency")
        auto_layout.addRow(self.auto_scan_mouse_move_check_label, self.auto_scan_mouse_move_check)

        self.auto_scan_interval_spin_label = QLabel("Scan Interval (Cooldown):")
        self.auto_scan_interval_spin = QDoubleSpinBox()
        self.auto_scan_interval_spin.setRange(0.0, 60.0)
        self.auto_scan_interval_spin.setDecimals(1)
        self.auto_scan_interval_spin.setSingleStep(0.1)
        self.auto_scan_interval_spin.setValue(config.auto_scan_interval_seconds)
        self.auto_scan_interval_spin.setSuffix(" s")
        self.auto_scan_interval_spin.setToolTip(
            "Prevents auto ocr to occur with a high frequency\nCan reduce system load, but worsens perceived latency")
        auto_layout.addRow(self.auto_scan_interval_spin_label, self.auto_scan_interval_spin)

        self.auto_scan_no_hotkey_check_label = QLabel("Show Popup without Hotkey:")
        self.auto_scan_no_hotkey_check = QCheckBox()
        self.auto_scan_no_hotkey_check.setChecked(config.auto_scan_mode_lookups_without_hotkey)
        auto_layout.addRow(self.auto_scan_no_hotkey_check_label, self.auto_scan_no_hotkey_check)

        auto_group.setLayout(auto_layout)
        self.tab_general_layout.addWidget(auto_group)

        # --- Group 3: Popup Behavior ---
        behavior_group = QGroupBox("Popup Behavior")
        behavior_layout = QFormLayout()
        self.form_layouts.append(behavior_layout)

        self.popup_position_combo = QComboBox()
        self.popup_position_combo.addItems(["Flip Both", "Flip Vertically", "Flip Horizontally", "Visual Novel Mode"])
        self.popup_mode_map = {
            "Flip Both": "flip_both",
            "Flip Vertically": "flip_vertically",
            "Flip Horizontally": "flip_horizontally",
            "Visual Novel Mode": "visual_novel_mode"
        }
        current_friendly_name = next(
            (k for k, v in self.popup_mode_map.items() if v == config.popup_position_mode), "Flip Vertically"
        )
        self.popup_position_combo.setCurrentText(current_friendly_name)
        self._set_expanding(self.popup_position_combo)
        behavior_layout.addRow("Position Mode:", self.popup_position_combo)

        self.compact_check = QCheckBox()
        self.compact_check.setChecked(config.compact_mode)
        behavior_layout.addRow("Compact Mode:", self.compact_check)

        behavior_group.setLayout(behavior_layout)
        self.tab_general_layout.addWidget(behavior_group)
        self.tab_general_layout.addStretch()

        # ==========================================
        # TAB 2: Popup Content
        # ==========================================
        self.tab_content = QWidget()
        self.tab_content_layout = QVBoxLayout(self.tab_content)

        # --- Group 1: Vocab Entry Content ---
        vocab_group = QGroupBox("Vocab Entry Content")
        vocab_layout = QFormLayout()
        self.form_layouts.append(vocab_layout)

        self.show_glosses_check = QCheckBox()
        self.show_glosses_check.setChecked(config.show_all_glosses)
        vocab_layout.addRow("Show All Glosses:", self.show_glosses_check)

        self.show_deconj_check = QCheckBox()
        self.show_deconj_check.setChecked(config.show_deconjugation)
        vocab_layout.addRow("Show Deconjugation:", self.show_deconj_check)

        self.show_pos_check = QCheckBox()
        self.show_pos_check.setChecked(config.show_pos)
        vocab_layout.addRow("Show Part of Speech:", self.show_pos_check)

        self.show_tags_check = QCheckBox()
        self.show_tags_check.setChecked(config.show_tags)
        vocab_layout.addRow("Show Tags:", self.show_tags_check)

        self.show_frequency_check = QCheckBox()
        self.show_frequency_check.setChecked(config.show_frequency)
        vocab_layout.addRow("Show Frequency:", self.show_frequency_check)

        vocab_group.setLayout(vocab_layout)
        self.tab_content_layout.addWidget(vocab_group)

        # --- Group 2: Kanji Entry Content ---
        kanji_group = QGroupBox("Kanji Entry Content")
        kanji_layout = QFormLayout()
        self.form_layouts.append(kanji_layout)

        self.show_kanji_check = QCheckBox()
        self.show_kanji_check.setChecked(config.show_kanji)
        self.show_kanji_check.toggled.connect(self._update_kanji_options_state)
        kanji_layout.addRow("Show Kanji Entries:", self.show_kanji_check)

        self.show_examples_check = QCheckBox()
        self.show_examples_check.setChecked(config.show_examples)
        kanji_layout.addRow("Show Examples:", self.show_examples_check)

        self.show_components_check = QCheckBox()
        self.show_components_check.setChecked(config.show_components)
        kanji_layout.addRow("Show Components:", self.show_components_check)

        kanji_group.setLayout(kanji_layout)
        self.tab_content_layout.addWidget(kanji_group)
        self.tab_content_layout.addStretch()

        # ==========================================
        # TAB 3: Lookup Tools
        # ==========================================
        self.tab_lookup_tools = QWidget()
        lookup_tools_layout = QVBoxLayout(self.tab_lookup_tools)

        clipboard_group = QGroupBox("Clipboard")
        clipboard_layout = QFormLayout()
        self.form_layouts.append(clipboard_layout)

        self.clipboard_mode_combo = QComboBox()
        self.clipboard_modes = {
            "Off": "off",
            "Looked-up Text": "looked_up_text",
            "Dictionary Form": "dictionary_form",
            "Custom Template": "custom_template",
        }
        self.clipboard_mode_combo.addItems(self.clipboard_modes.keys())
        current_clipboard_mode = next(
            (
                label for label, value in self.clipboard_modes.items()
                if value == config.clipboard_copy_mode
            ),
            "Off",
        )
        self.clipboard_mode_combo.setCurrentText(current_clipboard_mode)
        self.clipboard_mode_combo.setToolTip(
            "Looked-up Text copies the exact OCR form. "
            "Dictionary Form copies the first vocabulary result."
        )
        self.clipboard_mode_combo.currentTextChanged.connect(
            self._update_clipboard_template_state
        )
        clipboard_layout.addRow("Copy after Lookup:", self.clipboard_mode_combo)

        self.clipboard_template_label = QLabel("Copy Template:")
        self.clipboard_template_edit = QLineEdit(config.clipboard_copy_template)
        self.clipboard_template_edit.setToolTip(
            r"Available placeholders: {surface}, {dictionary}, {reading}, {context}. "
            r"Use \t or \n as separators."
        )
        clipboard_layout.addRow(
            self.clipboard_template_label,
            self.clipboard_template_edit,
        )
        clipboard_note = QLabel(
            "The selected value is placed on the system clipboard whenever a "
            "vocabulary popup is shown. "
            r"Templates support {surface}, {dictionary}, {reading}, {context}, \t, and \n."
        )
        clipboard_note.setWordWrap(True)
        clipboard_layout.addRow('', clipboard_note)
        clipboard_group.setLayout(clipboard_layout)
        lookup_tools_layout.addWidget(clipboard_group)

        mining_group = QGroupBox("Mining Behavior")
        mining_layout = QFormLayout()
        self.form_layouts.append(mining_layout)

        self.mining_delay_label = QLabel("Hover Before Mining:")
        self.mining_delay_spin = QSpinBox()
        self.mining_delay_spin.setRange(0, 5000)
        self.mining_delay_spin.setSingleStep(50)
        self.mining_delay_spin.setValue(config.lookup_mining_delay_ms)
        self.mining_delay_spin.setSuffix(" ms")
        self.mining_delay_spin.setToolTip(
            "How long a lookup must remain under the pointer before it is "
            "copied or added to history."
        )
        mining_layout.addRow(self.mining_delay_label, self.mining_delay_spin)

        mining_note = QLabel(
            "The popup appears immediately. Only clipboard copying and history "
            "recording wait for this delay."
        )
        mining_note.setWordWrap(True)
        mining_layout.addRow('', mining_note)
        mining_group.setLayout(mining_layout)
        lookup_tools_layout.addWidget(mining_group)

        history_group = QGroupBox("Session History")
        history_layout = QFormLayout()
        self.form_layouts.append(history_layout)

        self.history_enabled_check = QCheckBox()
        self.history_enabled_check.setChecked(config.lookup_history_enabled)
        self.history_enabled_check.toggled.connect(self._update_history_state)
        history_layout.addRow(
            "Record Vocabulary Lookups:",
            self.history_enabled_check,
        )

        self.history_context_check_label = QLabel("Include OCR Context:")
        self.history_context_check = QCheckBox()
        self.history_context_check.setChecked(config.lookup_history_include_context)
        self.history_context_check.setToolTip(
            "Keep the OCR paragraph surrounding each looked-up word "
            "in session memory."
        )
        history_layout.addRow(
            self.history_context_check_label,
            self.history_context_check,
        )

        history_note = QLabel(
            "History is limited to 500 vocabulary lookups, kept only in memory, "
            "and cleared when Meikipop exits. Open it from the tray menu."
        )
        history_note.setWordWrap(True)
        history_layout.addRow('', history_note)
        history_group.setLayout(history_layout)
        lookup_tools_layout.addWidget(history_group)
        lookup_tools_layout.addStretch()

        self.clipboard_mode_combo.currentTextChanged.connect(
            self._update_mining_delay_state
        )
        self.history_enabled_check.toggled.connect(self._update_mining_delay_state)

        # ==========================================
        # TAB 4: Popup Appearance
        # ==========================================
        self.tab_appearance = QWidget()
        self.tab_appearance_layout = QVBoxLayout(self.tab_appearance)

        # --- Group 1: Theme ---
        theme_group = QGroupBox("Theme")
        theme_layout = QFormLayout()
        self.form_layouts.append(theme_layout)

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(THEMES.keys())
        self.theme_combo.setCurrentText(config.theme_name if config.theme_name in THEMES else "Custom")
        self.theme_combo.currentTextChanged.connect(self._apply_theme)
        self._set_expanding(self.theme_combo)
        theme_layout.addRow("Preset:", self.theme_combo)

        self.opacity_slider_container = QWidget()
        opacity_layout = QHBoxLayout(self.opacity_slider_container)
        opacity_layout.setContentsMargins(0, 0, 0, 0)
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(50, 255)
        self.opacity_slider.setValue(config.background_opacity)
        self.opacity_label = QLabel(f"{config.background_opacity}")
        self.opacity_label.setMinimumWidth(30)
        self.opacity_slider.valueChanged.connect(lambda val: self.opacity_label.setText(str(val)))
        self.opacity_slider.valueChanged.connect(self._mark_as_custom)
        opacity_layout.addWidget(self.opacity_slider)
        opacity_layout.addWidget(self.opacity_label)
        theme_layout.addRow("Background Opacity:", self.opacity_slider_container)

        theme_group.setLayout(theme_layout)
        self.tab_appearance_layout.addWidget(theme_group)

        # --- Group 2: Typography ---
        typo_group = QGroupBox("Typography")
        typo_layout = QFormLayout()
        self.form_layouts.append(typo_layout)

        self.font_family_combo = QFontComboBox()
        self.font_family_combo.setWritingSystem(QFontDatabase.WritingSystem.Japanese)
        self._set_expanding(self.font_family_combo)
        default_font_name = self.font().family()
        if self.font_family_combo.findText(default_font_name) == -1:
            self.font_family_combo.insertItem(0, default_font_name)
        target_font_name = config.font_family if config.font_family else default_font_name
        index = self.font_family_combo.findText(target_font_name)
        if index != -1:
            self.font_family_combo.setCurrentIndex(index)
        else:
            self.font_family_combo.setCurrentText(default_font_name)
        typo_layout.addRow("Font Family:", self.font_family_combo)

        self.font_size_header_spin = QSpinBox()
        self.font_size_header_spin.setRange(8, 72)
        self.font_size_header_spin.setValue(config.font_size_header)
        typo_layout.addRow("Font Size (Header):", self.font_size_header_spin)

        self.font_size_def_spin = QSpinBox()
        self.font_size_def_spin.setRange(8, 72)
        self.font_size_def_spin.setValue(config.font_size_definitions)
        typo_layout.addRow("Font Size (Definitions):", self.font_size_def_spin)

        typo_group.setLayout(typo_layout)
        self.tab_appearance_layout.addWidget(typo_group)

        # --- Group 3: Colors ---
        color_group = QGroupBox("Colors")
        color_layout = QFormLayout()
        self.form_layouts.append(color_layout)

        self.color_widgets = {}
        color_settings_map = {"Background": "color_background", "Foreground": "color_foreground",
                              "Highlight Word": "color_highlight_word", "Highlight Reading": "color_highlight_reading"}
        for name, key in color_settings_map.items():
            btn = QPushButton(getattr(config, key))
            btn.clicked.connect(lambda _, k=key, b=btn: self.pick_color(k, b))
            self.color_widgets[key] = btn
            color_layout.addRow(f"{name}:", btn)

        color_group.setLayout(color_layout)
        self.tab_appearance_layout.addWidget(color_group)
        self.tab_appearance_layout.addStretch()

        # ==========================================
        # TAB 5: AI
        # ==========================================
        self.tab_ai = QWidget()
        ai_tab_layout = QVBoxLayout(self.tab_ai)
        ai_group = QGroupBox("AI Sentence Explanations")
        ai_layout = QFormLayout()
        self.form_layouts.append(ai_layout)

        self.ai_enabled_check = QCheckBox()
        self.ai_enabled_check.setChecked(config.ai_enabled)
        ai_layout.addRow("Enable:", self.ai_enabled_check)

        self.ai_hotkey_combo = QComboBox()
        self.ai_hotkey_combo.addItems(['ctrl', 'shift', 'alt', 'ctrl+shift', 'ctrl+alt', 'shift+alt', 'ctrl+shift+alt'])
        self.ai_hotkey_combo.setCurrentText(config.ai_hotkey)
        self._set_expanding(self.ai_hotkey_combo)
        ai_layout.addRow("Explain Hotkey:", self.ai_hotkey_combo)

        self.ai_provider_combo = QComboBox()
        self.ai_provider_combo.addItems(list(AI_PROVIDERS))
        self.ai_provider_combo.setCurrentText(config.ai_provider if config.ai_provider in AI_PROVIDERS else 'openrouter')
        self._set_expanding(self.ai_provider_combo)
        ai_layout.addRow("Provider:", self.ai_provider_combo)

        self.ai_api_key_edit = QLineEdit(config.ai_api_key)
        self.ai_api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        ai_layout.addRow("API Key:", self.ai_api_key_edit)

        self.ai_model_edit = QLineEdit(config.ai_model)
        ai_layout.addRow("Model:", self.ai_model_edit)
        self.ai_provider_combo.currentTextChanged.connect(self._update_ai_provider)
        self._update_ai_provider(self.ai_provider_combo.currentText(), switch_model=False)

        self.ai_prompt_edit = QPlainTextEdit(config.ai_prompt or DEFAULT_PROMPT)
        self.ai_prompt_edit.setMinimumHeight(220)
        ai_layout.addRow("Prompt:", self.ai_prompt_edit)
        reset_prompt_button = QPushButton("Reset Prompt to Default")
        reset_prompt_button.clicked.connect(lambda: self.ai_prompt_edit.setPlainText(DEFAULT_PROMPT))
        ai_layout.addRow('', reset_prompt_button)

        ai_note = QLabel(
            "Hover a sentence and press the explain hotkey. The sentence and the surrounding "
            "OCR text are sent to the provider. Each sentence is only sent once per session. "
            "The API key is stored in plain text in the config file."
        )
        ai_note.setWordWrap(True)
        ai_layout.addRow('', ai_note)
        ai_group.setLayout(ai_layout)
        ai_tab_layout.addWidget(ai_group)
        ai_tab_layout.addStretch()

        # Add tabs to main layout
        self.tabs.addTab(self.tab_general, "General")
        self.tabs.addTab(self.tab_content, "Popup Content")
        self.tabs.addTab(self.tab_lookup_tools, "Lookup Tools")
        self.tabs.addTab(self.tab_appearance, "Popup Appearance")
        self.tabs.addTab(self.tab_ai, "AI")
        main_layout.addWidget(self.tabs)

        # Buttons
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save_and_accept)
        buttons.rejected.connect(self.reject)
        main_layout.addWidget(buttons)

        # Calculate Layout Alignment
        self._finalize_layout_styling()

        # Initialize UI States
        self._update_color_buttons()
        self._update_auto_scan_state(self.auto_scan_check.isChecked())
        self._update_glens_state(self.ocr_provider_combo.currentText())
        self._update_kanji_options_state(self.show_kanji_check.isChecked())
        self._update_clipboard_template_state(self.clipboard_mode_combo.currentText())
        self._update_history_state(self.history_enabled_check.isChecked())
        self._update_mining_delay_state()

    def _update_ai_provider(self, provider, switch_model=True):
        default_model, env_var = AI_PROVIDERS[provider]
        self.ai_api_key_edit.setPlaceholderText(f"Uses {env_var} if empty")
        # keys and model ids differ per provider, so swap a default model but keep a custom one
        if switch_model and self.ai_model_edit.text().strip() in {m for m, _ in AI_PROVIDERS.values()} | {''}:
            self.ai_model_edit.setText(default_model)

    def _set_expanding(self, widget):
        """Helper to let a widget expand horizontally"""
        widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _finalize_layout_styling(self):
        """ Sets all label columns to that width to align the controls perfectly"""
        max_label_width = 0

        # Pass 1: Measure largest label
        for layout in self.form_layouts:
            for i in range(layout.rowCount()):
                item = layout.itemAt(i, QFormLayout.ItemRole.LabelRole)
                if item and item.widget():
                    max_label_width = max(max_label_width, item.widget().sizeHint().width())

        # Add a little padding to be safe
        max_label_width += 5

        # Pass 2: Apply width and standard styling
        for layout in self.form_layouts:
            # Important: AllNonFixedFieldsGrow ensures combo boxes fill the space
            layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            layout.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
            layout.setHorizontalSpacing(15)  # Unified gap size

            for i in range(layout.rowCount()):
                item = layout.itemAt(i, QFormLayout.ItemRole.LabelRole)
                if item and item.widget():
                    item.widget().setMinimumWidth(max_label_width)

    def _update_auto_scan_state(self, is_checked):
        """Grays out auto scan options if the main toggle is off."""
        self.auto_scan_interval_spin.setEnabled(is_checked)
        self.auto_scan_no_hotkey_check.setEnabled(is_checked)
        self.auto_scan_mouse_move_check.setEnabled(is_checked)
        self.auto_scan_interval_spin_label.setEnabled(is_checked)
        self.auto_scan_no_hotkey_check_label.setEnabled(is_checked)
        self.auto_scan_mouse_move_check_label.setEnabled(is_checked)

    def _update_glens_state(self, current_provider):
        """Grays out Google Lens options if another provider is selected."""
        is_glens = "Google Lens (remote)" in current_provider
        self.glens_compression_check.setEnabled(is_glens)
        self.glens_compression_check_label.setEnabled(is_glens)

    def _update_kanji_options_state(self, is_checked):
        """Enables/Disables kanji specific sub-options."""
        self.show_examples_check.setEnabled(is_checked)
        self.show_components_check.setEnabled(is_checked)
        self.lookup.clear_cache()

    def _update_history_state(self, is_checked):
        self.history_context_check.setEnabled(is_checked)
        self.history_context_check_label.setEnabled(is_checked)

    def _update_clipboard_template_state(self, current_mode):
        is_custom = self.clipboard_modes[current_mode] == 'custom_template'
        self.clipboard_template_edit.setEnabled(is_custom)
        self.clipboard_template_label.setEnabled(is_custom)

    def _update_mining_delay_state(self, *_):
        copy_mode = self.clipboard_modes[self.clipboard_mode_combo.currentText()]
        mining_enabled = copy_mode != 'off' or self.history_enabled_check.isChecked()
        self.mining_delay_spin.setEnabled(mining_enabled)
        self.mining_delay_label.setEnabled(mining_enabled)

    def _mark_as_custom(self):
        if self.theme_combo.currentText() != "Custom":
            self.theme_combo.setCurrentText("Custom")

    def _apply_theme(self, theme_name):
        if theme_name in THEMES and theme_name != "Custom":
            theme_data = THEMES[theme_name]
            for key, value in theme_data.items():
                setattr(config, key, value)
            self._update_color_buttons()
            self.opacity_slider.setValue(config.background_opacity)

    def _update_color_buttons(self):
        for key, btn in self.color_widgets.items():
            color_hex = getattr(config, key)
            btn.setText(color_hex)
            q_color = QColor(color_hex)
            text_color = "#000000" if q_color.lightness() > 127 else "#FFFFFF"
            btn.setStyleSheet(f"background-color: {color_hex}; color: {text_color};")

    def pick_color(self, key, btn):
        color = QColorDialog.getColor(QColor(getattr(config, key)), self)
        if color.isValid():
            setattr(config, key, color.name())
            self._update_color_buttons()
            self._mark_as_custom()

    def save_and_accept(self):
        clipboard_mode = self.clipboard_modes[self.clipboard_mode_combo.currentText()]
        if clipboard_mode == 'custom_template':
            try:
                validate_copy_template(self.clipboard_template_edit.text())
            except CopyTemplateError as exc:
                QMessageBox.warning(self, 'Invalid Copy Template', str(exc))
                return

        # Update OCR Provider
        selected_provider = self.ocr_provider_combo.currentText()
        if selected_provider != config.ocr_provider:
            self.ocr_processor.switch_provider(selected_provider)

        # Update all other config values
        config.hotkey = self.hotkey_combo.currentText()
        config.glens_low_bandwidth = self.glens_compression_check.isChecked()
        config.max_lookup_length = self.max_lookup_spin.value()
        config.auto_scan_mode = self.auto_scan_check.isChecked()
        config.auto_scan_interval_seconds = self.auto_scan_interval_spin.value()
        config.auto_scan_mode_lookups_without_hotkey = self.auto_scan_no_hotkey_check.isChecked()
        config.auto_scan_on_mouse_move = self.auto_scan_mouse_move_check.isChecked()

        if IS_WINDOWS:
            config.magpie_compatibility = self.magpie_check.isChecked()
        config.compact_mode = self.compact_check.isChecked()
        config.show_all_glosses = self.show_glosses_check.isChecked()
        config.show_deconjugation = self.show_deconj_check.isChecked()
        config.show_pos = self.show_pos_check.isChecked()
        config.show_tags = self.show_tags_check.isChecked()
        config.show_frequency = self.show_frequency_check.isChecked()
        config.show_kanji = self.show_kanji_check.isChecked()
        config.show_examples = self.show_examples_check.isChecked()
        config.show_components = self.show_components_check.isChecked()

        selected_friendly_name = self.popup_position_combo.currentText()
        config.popup_position_mode = self.popup_mode_map.get(selected_friendly_name, "flip_vertically")
        config.theme_name = self.theme_combo.currentText()
        config.background_opacity = self.opacity_slider.value()
        config.font_family = self.font_family_combo.currentFont().family()
        config.font_size_header = self.font_size_header_spin.value()
        config.font_size_definitions = self.font_size_def_spin.value()
        config.clipboard_copy_mode = clipboard_mode
        config.clipboard_copy_template = self.clipboard_template_edit.text()
        config.lookup_history_enabled = self.history_enabled_check.isChecked()
        config.lookup_history_include_context = self.history_context_check.isChecked()
        config.lookup_mining_delay_ms = self.mining_delay_spin.value()
        config.ai_enabled = self.ai_enabled_check.isChecked()
        config.ai_hotkey = self.ai_hotkey_combo.currentText()
        config.ai_provider = self.ai_provider_combo.currentText()
        config.ai_api_key = self.ai_api_key_edit.text().strip()
        config.ai_model = self.ai_model_edit.text().strip() or AI_PROVIDERS[config.ai_provider][0]
        ai_prompt = self.ai_prompt_edit.toPlainText().strip()
        config.ai_prompt = '' if ai_prompt == DEFAULT_PROMPT else ai_prompt
        config.save()

        # Tell the live components to re-apply settings
        self.input_loop.reapply_settings()
        self.popup_window.reapply_settings()
        self.tray_icon.reapply_settings()
        self.ocr_processor.shared_state.screenshot_trigger_event.set()

        self.accept()
