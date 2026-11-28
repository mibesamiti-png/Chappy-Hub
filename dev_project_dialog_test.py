"""Exercise the real Qt dialog and both project creation entry points."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QDialog
from app.control_panel import ControlPanel, ProjectDialog
from app.library.chat_manager import ChatManager
from app.library.project_manager import ProjectManager
from app.library.memo_manager import MemoManager
from app.library.people_manager import PeopleManager
from app.presets.manager import PresetManager

class ProjectDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.projects = ProjectManager(self.root/"projects.json")
        self.chats = ChatManager(self.root/"chats.json")

    def panel(self):
        p = ControlPanel(PresetManager(self.root/"presets.json"),self.chats,
                         self.projects,MemoManager(self.root/"memos.json"),
                         PeopleManager(self.root/"people.json"))
        self.addCleanup(p.deleteLater)
        return p

    def test_blank_dialog_value(self):
        d = ProjectDialog()
        self.assertEqual(d.value()["chat_titles"], {})
        self.assertEqual(d.value()["chat_urls"], [])

    def test_existing_titles_preserved_only_for_remaining_urls(self):
        a,b,c = ["https://chatgpt.com/c/"+v for v in ("a","b","c")]
        d = ProjectDialog(item={"name":"試験","chat_url":a,"chat_urls":[a,b,c],
                                "chat_titles":{a:"主",b:"残す",c:"削除"}})
        d._remove_related_chat_value(c)
        d.related_chat_list.addItem("https://chatgpt.com/c/new")
        result = d.value()
        self.assertEqual(result["chat_titles"],{a:"主",b:"残す"})
        self.assertEqual(result["chat_urls"],[a,b,"https://chatgpt.com/c/new"])
        self.projects.add(result)
        self.assertEqual(ProjectManager(self.root/"projects.json").all()[0]["chat_titles"],
                         {a:"主",b:"残す"})

    def test_add_project_button(self):
        p = self.panel()
        url = "https://chatgpt.com/c/current"
        p.capture_current_project_requested.connect(
            lambda:p.add_project_with_current_page(url,"追加試験"))
        with patch.object(ProjectDialog,"exec",return_value=QDialog.Accepted):
            p.project_add_btn.click()
        items = self.projects.all()
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]["chat_titles"],{url:"追加試験"})
        self.assertEqual(p._selected_project_index(),0)

    def test_pinned_chat_to_project(self):
        p = self.panel()
        chat = self.chats.all()[0]
        with patch.object(p,"_selected_chat_index",return_value=0), \
             patch.object(ProjectDialog,"exec",return_value=QDialog.Accepted):
            p.project_from_selected_chat()
        items = self.projects.all()
        self.assertEqual(len(items),1)
        self.assertEqual(items[0]["name"],chat["name"])
        self.assertEqual(items[0]["chat_titles"],{chat["url"]:chat["name"]})
        self.assertEqual(len(self.chats.all()),1)

    def test_edit_and_cancel(self):
        self.projects.add({"name":"元","chat_url":"https://chatgpt.com/c/a",
                           "chat_titles":{"https://chatgpt.com/c/a":"主"}})
        p = self.panel()
        p._select_project_by_index(0)
        def edit(d):
            d.name_edit.setText("変更後")
            return QDialog.Accepted
        with patch.object(ProjectDialog,"exec",edit):
            p.edit_project()
        self.assertEqual(self.projects.all()[0]["name"],"変更後")
        with patch.object(ProjectDialog,"exec",return_value=QDialog.Rejected):
            p.add_project_with_current_page("https://chatgpt.com/c/b","取消")
        self.assertEqual(len(self.projects.all()),1)

if __name__=="__main__":
    unittest.main()
