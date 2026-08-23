import unittest
from unittest.mock import patch

from PyQt6.QtCore import QtMsgType

from meikipop.main import log_uncaught_exception, qt_message_handler


class QtLoggingTests(unittest.TestCase):
    def test_qt_messages_are_forwarded_to_python_logging(self):
        with self.assertLogs('qt', level='WARNING') as captured:
            qt_message_handler(QtMsgType.QtWarningMsg, None, 'clipboard warning')

        self.assertEqual(captured.output, ['WARNING:qt:clipboard warning'])

    def test_known_windows_geometry_warning_is_ignored(self):
        with self.assertNoLogs('qt'):
            qt_message_handler(
                QtMsgType.QtWarningMsg,
                None,
                'QWindowsWindow::setGeometry: Unable to set geometry',
            )

    def test_uncaught_exceptions_are_logged(self):
        error = RuntimeError('slot failed')
        with self.assertLogs('meikipop.main', level='CRITICAL') as captured:
            log_uncaught_exception(RuntimeError, error, error.__traceback__)

        self.assertIn('Unhandled exception in the application.', captured.output[0])

    def test_keyboard_interrupt_uses_the_default_exception_hook(self):
        error = KeyboardInterrupt()
        with patch('meikipop.main.sys.__excepthook__') as default_hook:
            log_uncaught_exception(KeyboardInterrupt, error, error.__traceback__)

        default_hook.assert_called_once_with(KeyboardInterrupt, error, None)


if __name__ == '__main__':
    unittest.main()
