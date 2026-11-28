"""Qt WebEngine interaction tests on a standalone, offline HTML fixture."""
import json
import pathlib
import time
import unittest

from PySide6.QtCore import QPoint, Qt, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

FIXTURE = pathlib.Path(__file__).resolve().parent / "tests/fixtures/offline_interaction.html"


class OfflineOnly(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        if info.requestUrl().scheme() not in ("about", "data"):
            info.block(True)


class QtOfflineInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        cls.profile = QWebEngineProfile()
        cls.interceptor = OfflineOnly(cls.profile)
        cls.profile.setUrlRequestInterceptor(cls.interceptor)
        cls.view = QWebEngineView()
        cls.page = QWebEnginePage(cls.profile, cls.view)
        cls.view.setPage(cls.page)
        cls.view.setZoomFactor(1.0)
        cls.view.resize(1000, 800)
        cls.view.show()
        cls.view.activateWindow()
        cls.addClassCleanup(cls.view.close)
        QTest.qWait(250)

    def wait_until(self, predicate, timeout=6):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            QTest.qWait(25)
        self.fail("Timed out waiting for fixture state")

    def js(self, expression):
        result = []
        # Qt 6.8's callback does not reliably convert JS objects/arrays.
        # Serialize the fixture-only result before crossing the Qt boundary.
        self.page.runJavaScript("JSON.stringify((" + expression + "))", result.append)
        self.wait_until(lambda: bool(result))
        self.assertIsInstance(result[0], str)
        self.assertTrue(result[0], "Empty JavaScript result")
        return json.loads(result[0])

    def setUp(self):
        self.view.resize(1000, 800)
        loaded = []
        self.page.loadFinished.connect(loaded.append)
        try:
            self.view.setHtml(FIXTURE.read_text(encoding="utf-8"), QUrl("about:blank"))
            self.wait_until(lambda: bool(loaded), timeout=20)
            self.assertTrue(loaded[-1])
        finally:
            self.page.loadFinished.disconnect(loaded.append)
        self.wait_until(lambda: self.js("typeof window.fixtureStats") == "function")
        self.assertEqual(self.stats()["click"], 0)

    def stats(self):
        return self.js("window.fixtureStats()")

    def value(self):
        return self.js("document.getElementById('sample-editor').value")

    def target(self):
        widget = self.view.focusProxy()
        self.assertIsNotNone(widget, "WebEngine rendering widget unavailable")
        return widget

    def click(self, element_id):
        # CSS viewport coordinates mapped only within this synthetic Qt widget.
        rect = self.js(
            "(function(){const r=document.getElementById(" + repr(element_id) +
            ").getBoundingClientRect();return [r.x,r.y,r.width,r.height];})()"
        )
        self.assertGreater(rect[2], 0)
        self.assertGreater(rect[3], 0)
        point = QPoint(round(rect[0] + rect[2]/2), round(rect[1] + rect[3]/2))
        self.assertTrue(self.view.rect().contains(point))
        widget = self.target()
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier,
                         widget.mapFromGlobal(self.view.mapToGlobal(point)))
        QTest.qWait(50)

    def focus_editor(self):
        self.click("sample-editor")
        self.wait_until(lambda: self.js("document.activeElement.id") == "sample-editor")

    def type_ascii(self, text):
        QTest.keyClicks(self.target(), text)
        QTest.qWait(50)

    def test_packaged_manual_dialog(self):
        import json
        from app.browser.offline_interaction import OfflineInteractionDialog
        dialog = OfflineInteractionDialog()
        dialog.show()
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        self.wait_until(dialog.capture_btn.isEnabled, timeout=20)
        self.assertTrue(dialog.profile.isOffTheRecord())
        self.assertIsNot(dialog.profile, self.profile)

        def js(expression):
            result = []
            dialog.page.runJavaScript("JSON.stringify((" + expression + "))", result.append)
            self.wait_until(lambda: bool(result))
            return json.loads(result[0])

        def click_fixture(element_id):
            x, y = js("(function(){const r=document.getElementById(" + repr(element_id) +
                      ").getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2];})()")
            widget = dialog.view.focusProxy()
            self.assertIsNotNone(widget)
            QTest.mouseClick(widget, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier,
                             widget.mapFromGlobal(dialog.view.mapToGlobal(QPoint(round(x),round(y)))))
            QTest.qWait(50)

        click_fixture("sample-editor")
        self.wait_until(lambda: js("document.activeElement.id") == "sample-editor")
        clipboard = self.app.clipboard()
        clipboard.setText("テスト入力")
        try:
            QTest.keyClick(dialog.view.focusProxy(), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
            self.wait_until(lambda: js("window.fixtureStats().currentMatch"))
        finally:
            clipboard.clear()
        click_fixture("disabled-action")
        click_fixture("sample-action")
        self.wait_until(lambda: js("window.fixtureStats().click") == 1)
        dialog.capture_btn.click()
        self.wait_until(dialog.copy_btn.isEnabled)
        report = json.loads(dialog.report.toPlainText())
        self.assertTrue(all(report["checks"].values()))
        self.assertNotIn("テスト入力", dialog.report.toPlainText())
        dialog.reset_btn.click()
        self.wait_until(dialog.capture_btn.isEnabled)
        self.assertEqual(js("window.fixtureStats().click"), 0)
        self.assertFalse(dialog.copy_btn.isEnabled())

    def test_packaged_one_shot(self):
        from app.browser.offline_interaction import OfflineInteractionDialog
        dialog = OfflineInteractionDialog()
        dialog.show()
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        self.wait_until(dialog.auto_btn.isEnabled, timeout=20)
        dialog.auto_btn.click()
        self.wait_until(lambda: dialog.copy_btn.isEnabled() or
                        bool(dialog.report.toPlainText()))
        self.assertTrue(dialog.copy_btn.isEnabled(), dialog.report.toPlainText())
        report = json.loads(dialog.report.toPlainText())
        self.assertEqual(report["scope"], "one_shot_offline_fixture")
        self.assertEqual(report["method"], "synthetic_fixture_dom_events")
        self.assertTrue(all(report["checks"].values()), report)
        self.assertEqual(report["counts"]["input"], 1)
        self.assertEqual(report["counts"]["click"], 1)
        self.assertFalse(dialog.auto_btn.isEnabled())
        dialog.auto_btn.click()
        dialog.capture_btn.click()
        self.wait_until(dialog.copy_btn.isEnabled)
        self.assertEqual(json.loads(dialog.report.toPlainText())["counts"]["click"], 1)
        dialog.reset_btn.click()
        self.wait_until(dialog.auto_btn.isEnabled)
        # Dirty artificial draft must not be overwritten.
        result = []
        dialog.page.runJavaScript("document.getElementById('sample-editor').value='draft'; true", result.append)
        self.wait_until(lambda: bool(result))
        dialog.auto_btn.click()
        self.wait_until(dialog.capture_btn.isEnabled)
        self.assertFalse(dialog.copy_btn.isEnabled())
        dialog.capture_btn.click()
        self.wait_until(dialog.copy_btn.isEnabled)
        dirty = json.loads(dialog.report.toPlainText())
        self.assertEqual(dirty["counts"]["click"], 0)
        self.assertEqual(dirty["scope"], "manual_offline_fixture")
        result = []
        dialog.page.runJavaScript("document.getElementById('sample-editor').value", result.append)
        self.wait_until(lambda: bool(result))
        self.assertEqual(result[0], "draft")

    def test_I_focus(self):
        self.focus_editor()
        self.assertGreaterEqual(self.stats()["focus"], 1)

    def test_J_keyboard_input(self):
        self.focus_editor()
        self.type_ascii("test input")
        self.wait_until(lambda: self.value() == "test input")
        self.assertGreater(self.stats()["input"], 0)

    def test_K_unicode_clipboard(self):
        # CI-only synthetic clipboard data; does not test an IME.
        self.focus_editor()
        clipboard = self.app.clipboard()
        clipboard.setText("テスト入力")
        try:
            QTest.keyClick(self.target(), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
            self.wait_until(lambda: self.value() == "テスト入力")
        finally:
            clipboard.clear()
        self.assertEqual(self.stats()["click"], 0)

    def test_L_partial_edit(self):
        self.focus_editor()
        self.type_ascii("keep edit")
        self.wait_until(lambda: self.value() == "keep edit")
        QTest.keyClick(self.target(), Qt.Key.Key_End)
        QTest.keyClick(self.target(), Qt.Key.Key_Backspace)
        self.type_ascii("s")
        self.wait_until(lambda: self.value() == "keep edis")
        self.assertEqual(self.stats()["click"], 0)

    def test_M_button_event(self):
        self.focus_editor()
        self.type_ascii("local only")
        self.wait_until(lambda: self.value() == "local only")
        self.click("sample-action")
        self.wait_until(lambda: self.stats()["click"] == 1)
        self.assertEqual(self.stats()["value"], "local only")

    def test_N_disabled_button(self):
        self.assertTrue(self.js("document.getElementById('disabled-action').disabled"))
        self.click("disabled-action")
        QTest.qWait(100)
        self.assertEqual(self.stats()["disabledClick"], 0)
        self.assertEqual(self.stats()["click"], 0)

    def test_O_viewport_changes(self):
        for width, height in ((1000,800),(620,640),(1400,900)):
            with self.subTest(width=width, height=height):
                self.view.resize(width, height)
                self.wait_until(lambda: self.js("window.innerWidth") == width)
                self.focus_editor()
        self.assertEqual(self.stats()["click"], 0)

    def test_P_single_explicit_click(self):
        self.focus_editor()
        self.type_ascii("draft")
        self.wait_until(lambda: self.value() == "draft")
        self.assertEqual(self.stats()["click"], 0)
        self.click("sample-action")
        self.wait_until(lambda: self.stats()["click"] == 1)
        QTest.qWait(150)
        self.assertEqual(self.stats()["click"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
