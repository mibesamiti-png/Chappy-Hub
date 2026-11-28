"""Browser-level interaction checks against an offline artificial page only."""
import pathlib
import unittest
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent
FIXTURE = ROOT / "tests/fixtures/offline_interaction.html"


class OfflineInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch(headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.context = self.browser.new_context(
            viewport={"width": 1000, "height": 800},
            service_workers="block", offline=True)
        self.addCleanup(self.context.close)
        self.context.route("**/*", lambda route: route.abort())
        self.page = self.context.new_page()
        self.page.set_content(FIXTURE.read_text(encoding="utf-8"))
        self.editor = self.page.locator("#sample-editor")
        self.action = self.page.locator("#sample-action")

    def stats(self):
        return self.page.evaluate("window.fixtureStats()")

    def test_I_focus(self):
        self.editor.click()
        self.assertTrue(self.editor.evaluate("(el) => document.activeElement === el"))
        self.assertEqual(self.stats()["focus"], 1)

    def test_J_keyboard_input(self):
        self.editor.click()
        self.page.keyboard.type("test input")
        self.assertEqual(self.editor.input_value(), "test input")
        self.assertGreater(self.stats()["input"], 0)

    def test_K_text_match(self):
        self.editor.click()
        self.page.keyboard.insert_text("テスト入力")
        self.assertEqual(self.editor.input_value(), "テスト入力")
        self.assertEqual(self.stats()["click"], 0)

    def test_L_edit_and_preserve(self):
        self.editor.click()
        self.page.keyboard.type("keep edit")
        self.page.keyboard.press("End")
        self.page.keyboard.press("Backspace")
        self.page.keyboard.type("s")
        self.assertEqual(self.editor.input_value(), "keep edis")
        self.assertEqual(self.stats()["click"], 0)

    def test_M_button_event(self):
        self.editor.click()
        self.page.keyboard.type("local only")
        self.action.click()
        self.assertEqual(self.stats()["click"], 1)
        self.assertEqual(self.stats()["value"], "local only")
        self.assertEqual(self.page.locator("#result").inner_text(), "1")

    def test_N_disabled_button(self):
        button = self.page.locator("#disabled-action")
        self.assertTrue(button.is_disabled())
        rect = button.bounding_box()
        self.assertIsNotNone(rect)
        self.page.mouse.click(rect["x"]+rect["width"]/2, rect["y"]+rect["height"]/2)
        self.assertEqual(self.stats()["disabledClick"], 0)
        self.assertEqual(self.stats()["click"], 0)

    def test_O_viewport_changes(self):
        for width, height in ((1000,800),(620,640),(1400,900)):
            with self.subTest(width=width,height=height):
                self.page.set_viewport_size({"width":width,"height":height})
                rect = self.editor.bounding_box()
                self.assertIsNotNone(rect)
                self.assertGreater(rect["width"],0)
                self.assertLessEqual(rect["x"]+rect["width"], width)
                self.page.mouse.click(rect["x"]+rect["width"]/2,
                                      rect["y"]+rect["height"]/2)
                self.assertTrue(self.editor.evaluate("(el) => document.activeElement === el"))
        self.assertEqual(self.stats()["click"], 0)

    def test_P_single_click_and_no_click_on_input(self):
        self.editor.click()
        self.page.keyboard.type("draft")
        self.assertEqual(self.stats()["click"], 0)
        self.action.click()
        self.assertEqual(self.stats()["click"], 1)
        self.page.wait_for_timeout(100)
        self.assertEqual(self.stats()["click"], 1)
        self.assertEqual(self.page.url, "about:blank")


if __name__ == "__main__":
    unittest.main(verbosity=2)
