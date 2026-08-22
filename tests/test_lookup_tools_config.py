import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import meikipop.config.config as config_module
from meikipop.config.config import Config


@contextmanager
def temporary_config():
    original_instance = Config._instance
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory, 'config.ini')
        with patch.object(config_module, 'CONFIG_PATH', path):
            Config._instance = None
            try:
                yield Config()
            finally:
                Config._instance = original_instance


class LookupToolsConfigTests(unittest.TestCase):
    def test_lookup_tool_defaults_are_safe_and_opt_in(self):
        with temporary_config() as loaded:
            self.assertEqual(loaded.clipboard_copy_mode, 'off')
            self.assertEqual(
                loaded.clipboard_copy_template,
                r'{surface}\t{dictionary}\t{reading}\t{context}',
            )
            self.assertFalse(loaded.lookup_history_enabled)
            self.assertTrue(loaded.lookup_history_include_context)
            self.assertEqual(loaded.lookup_mining_delay_ms, 300)

    def test_copy_template_round_trips_percent_braces_and_backslashes(self):
        template = r'100% {{word}} {surface}\t{dictionary}\n{context}\\end'
        with temporary_config() as loaded:
            loaded.clipboard_copy_mode = 'custom_template'
            loaded.clipboard_copy_template = template
            loaded.lookup_history_enabled = True
            loaded.lookup_history_include_context = False
            loaded.lookup_mining_delay_ms = 450
            loaded.save()

            Config._instance = None
            restored = Config()

            self.assertEqual(restored.clipboard_copy_mode, 'custom_template')
            self.assertEqual(restored.clipboard_copy_template, template)
            self.assertTrue(restored.lookup_history_enabled)
            self.assertFalse(restored.lookup_history_include_context)
            self.assertEqual(restored.lookup_mining_delay_ms, 450)


if __name__ == '__main__':
    unittest.main()
