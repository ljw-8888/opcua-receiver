"""No server or Windows desktop needed for project and output review checks."""
import asyncio
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import main as b
from hd_usda_translator.mapping import Rule
from output_review import output_changes
from project import capture_project, load_project, write_project

URL = "opc.tcp://localhost:4840"
A = (URL, "urn:one", "i=7")
B = (URL, "urn:two", "i=7")


def field(name="Pressure", unit="barG"):
    return Rule("Stream 1", name, unit, "", "0" * 64)


def selection():
    return [dict(namespace_uri=k[1], node_id=k[2], identifier=b.rx.address_key(*k[1:]),
                 browse_name="P", data_type="Double", server_unit="") for k in (A, B)]


class OutputReview(TestCase):
    def test_address_change_preserves_output(self):
        self.assertEqual(output_changes({A: field()}, {B: field()}), [("원본 변경", field(), field())])

    def test_rename_and_units(self):
        rows = output_changes({A: field()}, {A: field("Line Pressure", "kPa")})
        self.assertCountEqual([r[0] for r in rows], ["명칭 변경", "단위 변경"])

    def test_different_address_not_automatically_matched(self):
        rows = output_changes({A: field("MassFlow")}, {B: field("Mass Flow")})
        self.assertCountEqual([r[0] for r in rows], ["추가", "누락"])

    def test_percent_scale_change(self):
        percent = field("Level", "%")
        self.assertEqual(output_changes({A: replace(percent, input_unit="fraction")},
                                       {A: percent})[0][0], "단위 변경")

    def test_exclusion_and_unchanged(self):
        disabled = Rule("", "", "", "", "0"*64, excluded=True)
        self.assertFalse(output_changes({A: field()}, {A: field(), B: disabled}))
        self.assertEqual(output_changes({A: field()}, {A: disabled})[0][0], "누락")


class Projects(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = b.QApplication.instance() or b.QApplication([])

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "line.json"
        b.configure(self.app, Path(folder.name))
        loop = asyncio.new_event_loop()
        self.ui = b.Bridge(loop)
        self.addCleanup(loop.close)
        self.addCleanup(lambda: loop.run_until_complete(self.ui.shutdown()))
        self.ui.show()
        self.addCleanup(self.ui.hide)
        project = capture_project(URL, "None", "Anonymous", selection(), {}, {A: field()})
        write_project(self.path, project)
        with patch.object(b.QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            self.ui.choose_project()
        self.app.processEvents()
        self.assertFalse(self.ui.project_changed())

    def test_security_fields_and_credentials(self):
        p = self.ui
        self.assertFalse(p.fields["username"].isVisible())
        self.assertFalse(p.fields["certificate"].isVisible())
        p.fields["mode"].setCurrentIndex(1)
        p.fields["auth"].setCurrentIndex(1)
        self.assertTrue(p.fields["username"].isVisible())
        self.assertTrue(p.fields["certificate"].isVisible())
        self.assertTrue(p.project_changed())
        for f in ("password", "username", "private_key", "certificate"):
            p.set_field(f, "secret_placeholder")
        p.write_settings(self.path)
        self.assertFalse(p.project_changed())
        self.assertNotIn("secret_placeholder", self.path.read_text(encoding="utf-8"))
        self.assertEqual(load_project(self.path).auth, "Username / Password")

    def test_close_saves_selection_and_alias_offline(self):
        p = self.ui
        p.receiver.tags = selection()
        k = p.receiver.tags[0]["identifier"]
        p.chosen = {k}
        p.manual_selection[k] = dict(metric="선택한 압력", unit_override="barG")
        p.update_controls()
        self.assertTrue(p.project_changed())
        def save():
            dialog = self.app.activeModalWidget()
            next(btn for btn in dialog.buttons() if btn.text() == "저장").click()
        with patch.object(p, "project_destination", return_value=self.path):
            b.QTimer.singleShot(1, save)
            self.assertTrue(p.close())
        self.assertEqual(load_project(self.path).choices(), {k: ("선택한 압력", "barG")})

    def test_changes_are_independent_of_export(self):
        p = self.ui
        p.editor.rules = {A: field("changed")}
        p.editor.dirty = False
        self.assertTrue(p.project_changed())
        p.write_settings(self.path)
        self.assertFalse(p.project_changed())
        self.assertEqual(load_project(self.path).rules, p.editor.rules)
        p.editor.rules = {}
        self.assertTrue(p.project_changed())

    def test_save_cancellation_does_not_close(self):
        p = self.ui
        p.fields["mode"].setCurrentIndex(1)
        def save():
            dialog = self.app.activeModalWidget()
            next(btn for btn in dialog.buttons() if btn.text() == "저장").click()
        with patch.object(p, "project_destination", return_value=None):
            b.QTimer.singleShot(1, save)
            self.assertFalse(p.close())
        self.assertFalse(p.closed)
        self.assertTrue(p.project_changed())
        self.assertEqual(load_project(self.path).mode, "None")

    def test_empty_selection_is_not_restored_from_previous_save(self):
        p = self.ui
        p.held = None
        self.assertTrue(p.project_changed())
        p.write_settings(self.path)
        self.assertEqual(load_project(self.path).choices(), {})
        self.assertEqual(load_project(self.path).rules, {A: field()})
