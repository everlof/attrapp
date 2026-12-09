"""`attrapp setup`: what it puts in place, what it leaves, and that it says what stands in the way. No test here
installs into the user's folders, reads the real journal or runs a program."""
import pathlib
import tempfile
import unittest
from unittest import mock

import set_up
import settings


class SetUpTests(unittest.TestCase):
    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.folder, ignore_errors=True))

    def test_the_command_is_linked_once_and_nothing_else_is_replaced(self):
        made = set_up.link(self.folder / "bin")
        self.assertEqual(made["done"], "linked")
        self.assertEqual((self.folder / "bin/attrapp").resolve(), (settings.ROOT / "bin/attrapp").resolve())
        self.assertEqual(set_up.link(self.folder / "bin")["done"], "in place")
        (self.folder / "other").mkdir()
        (self.folder / "other/attrapp").symlink_to(self.folder / "another-copy/bin/attrapp")
        left = set_up.link(self.folder / "other")
        self.assertEqual(left["done"], "left")
        self.assertIn("another-copy", left["why"])
        self.assertIn("`rm ", left["do"])
        (self.folder / "file").mkdir()
        (self.folder / "file/attrapp").write_text("the user's own")
        self.assertEqual(set_up.link(self.folder / "file")["done"], "left")
        self.assertEqual((self.folder / "file/attrapp").read_text(), "the user's own")

    def test_an_xcrun_that_is_not_attrapps_is_left_where_it_is(self):
        with mock.patch.object(set_up.simctl, "manage", return_value=dict(standIn="/somewhere/xcrun")) as manage:
            self.assertEqual(set_up.stand_in(None), dict(done="in place", at="/somewhere/xcrun"))
        manage.assert_called_once_with("install", None)
        refused = ValueError("/somewhere/xcrun exists and is not attrapp's stand-in; move it away first")
        with mock.patch.object(set_up.simctl, "manage", side_effect=refused):
            self.assertEqual(set_up.stand_in(None)["done"], "left")

    def test_new_iphones_boot_empty_unless_this_mac_chose_a_level(self):
        local = self.folder / "settings.local.json"
        with mock.patch.object(settings, "LOCAL", local):
            self.assertEqual(set_up.light(), dict(done="set", level="empty"))
            self.assertEqual(settings.value("simctl.light"), "empty")
            settings.store("simctl.light", "off")
            self.assertEqual(set_up.light(), dict(done="kept", level="off"))
            self.assertEqual(settings.value("simctl.light"), "off")

    def test_it_ends_with_what_stands_in_the_way_and_writes_no_shell_file(self):
        found = dict(verdict="broken", findings=[
            dict(weight="broken", seen="The stand-in is at X, but PATH finds /usr/bin/xcrun first.", means="m", do="Add `export PATH=...`"),
            dict(weight="note", seen="Whole Simulators are running: A phone 6.1 GB.", means="m", do="d")])
        with mock.patch.object(set_up, "link", return_value=dict(done="linked")), \
                mock.patch.object(set_up, "stand_in", return_value=dict(done="in place")), \
                mock.patch.object(set_up, "light", return_value=dict(done="set", level="empty")), \
                mock.patch.object(set_up.health, "findings", return_value=found) as findings:
            made = set_up.setup(str(self.folder))
        findings.assert_called_once_with(directory=str(self.folder))
        self.assertEqual(made["verdict"], "broken")
        self.assertEqual([each["seen"] for each in made["findings"]], [found["findings"][0]["seen"]])   # notes are left out
        self.assertIn("wrote into no shell file", made["next"])
        with mock.patch.object(set_up, "link", return_value=dict(done="in place")), \
                mock.patch.object(set_up, "stand_in", return_value=dict(done="in place")), \
                mock.patch.object(set_up, "light", return_value=dict(done="kept", level="empty")), \
                mock.patch.object(set_up.health, "findings", return_value=dict(verdict="well", findings=[])):
            self.assertIn("Nothing stands in the way", set_up.setup()["next"])


if __name__ == "__main__":
    unittest.main()
