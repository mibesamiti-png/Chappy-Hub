import json
import sys
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from app.codex_probe_dialog import CodexProbeDialog
from app.codex_probe import CodexProbe


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_probe_dialog(self):
        from dev_codex_probe_test import FAKE
        dialog = CodexProbeDialog()
        self.addCleanup(dialog.deleteLater)
        dialog.path_edit.setText(sys.executable)
        with patch("app.codex_probe_dialog.CodexProbe",
                   side_effect=lambda argv: CodexProbe([sys.executable, "-u", "-c", FAKE], timeout=2)):
            dialog.start_btn.click()
            deadline = time.monotonic() + 10
            while dialog.worker is not None and time.monotonic() < deadline:
                QTest.qWait(20)
            self.assertIsNone(dialog.worker)
        self.assertTrue(dialog.copy_btn.isEnabled())
        report = json.loads(dialog.output.toPlainText())
        self.assertTrue(report["ok"])
        self.assertEqual(report["account_type"], "chatgpt")
        self.assertEqual(report["catalog_count"], 1)
        self.assertFalse(report["inference_verified"])
        self.assertNotIn("secret", dialog.output.toPlainText())

    def test_missing_executable(self):
        dialog = CodexProbeDialog()
        self.addCleanup(dialog.deleteLater)
        dialog.path_edit.clear()
        dialog.start_btn.click()
        self.assertIsNone(dialog.worker)
        self.assertFalse(dialog.copy_btn.isEnabled())
