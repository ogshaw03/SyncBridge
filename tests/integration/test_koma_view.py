"""The character list of the panel's tab "キャラのコマ割り" (D-57) with offscreen Qt. Skipped without PySide6."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "maya_plugin", "scripts"))

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtCore, QtGui, QtWidgets
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


def layer(layer_id, name, comp_id=12, comp="c010", index=1):
    return {"comp_id": comp_id, "comp": comp, "layer_id": layer_id, "layer": name, "index": index}


def character(char_id, name, link=None, link_by=None, **more):
    return dict({"id": char_id, "name": name, "enabled": True, "link": link, "link_by": link_by, "first_frame": None,
                 "members": [{"name": "|%s" % name, "uuid": char_id}], "read": link is not None,
                 "info": {"first": 1, "curves": 9, "active": True, "missing": []}, "error": None}, **more)


@unittest.skipUnless(HAVE_QT, "needs PySide6 (requirements-monitor.txt)")
class KomaViewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        from syncbridge_maya import koma_view
        self.kv = koma_view
        self.view = koma_view.KomaView()
        self.addCleanup(self.view.deleteLater)
        self.view.resize(316, 420)
        self.a, self.b = layer(1, "A_cel"), layer(2, "B_cel", index=2)
        self.data = {"connected": True, "comp": {"id": 12, "name": "c010"}, "candidates": [self.a, self.b],
                     "characters": [character("k1", "A", self.a, "auto"), character("k2", "B")]}
        self.view.set_data(self.data)

    def texts(self, column=0):
        tree = self.view.tree
        return [tree.topLevelItem(i).text(column) for i in range(tree.topLevelItemCount())]

    def test_layers_of_the_open_comp_only(self):
        combo = self.view._combos["k1"]
        self.assertEqual([t for t, _v in combo.entries], [u"名前で探す", u"つながない", "A_cel", "B_cel"])
        self.assertEqual(combo.currentText(), "A_cel")
        self.assertEqual(self.view._combos["k2"].currentText(), u"名前で探す")
        self.assertIn("B:", self.view.problems.text())                      # not found by name: told
        # the linked layer's comp is not the open one: it is shown with its comp, and cannot be mistaken for a choice
        other = layer(1, "X", comp_id=99, comp="c020")
        self.view.set_data(dict(self.data, comp={"id": 99, "name": "c020"}, candidates=[other]))
        self.assertEqual(combo.currentText(), u"A_cel（c010）")
        self.assertEqual([t for t, _v in combo.entries][2:], ["X", u"A_cel（c010）"])

    def test_same_names_have_their_numbers(self):
        self.view.set_data(dict(self.data, candidates=[self.a, layer(5, "A_cel", index=7)]))
        self.assertEqual([t for t, _v in self.view._combos["k1"].entries][2:], [u"A_cel（#1）", u"A_cel（#7）"])

    def test_choices(self):
        got = []
        self.view.layer_chosen.connect(lambda i, value: got.append((i, value)))
        combo = self.view._combos["k2"]
        for text in (u"名前で探す", u"つながない", "B_cel"):
            combo.activated.emit(combo.findText(text))
        self.assertEqual(got, [("k2", self.kv.AUTO), ("k2", self.kv.NONE), ("k2", self.b)])

    def test_used_frames(self):
        self.view.show_frames({"k1": (3, 2), "k2": (3, None)})
        self.assertEqual(self.texts(self.kv.USED), [u"3→2", u"—"])
        self.view.show_frames({"k1": (2, 2), "k2": (2.5, 2)})
        self.assertEqual(self.texts(self.kv.USED), ["2", u"2.50→2"])

    def test_editing_a_row(self):
        renamed, enabled = [], []
        self.view.renamed.connect(lambda i, name: renamed.append((i, name)))
        self.view.enabled_changed.connect(lambda i, on: enabled.append((i, on)))
        item = self.view.tree.topLevelItem(0)
        item.setText(self.kv.NAME, u"主人公")
        item.setText(self.kv.NAME, " ")                                     # empty: the old name stays
        self.assertEqual((renamed, item.text(self.kv.NAME)), ([("k1", u"主人公")], "A"))
        item.setCheckState(self.kv.NAME, QtCore.Qt.CheckState.Unchecked)
        self.assertEqual(enabled, [("k1", False)])
        self.view.set_data(self.data)                                       # showing data asks for nothing
        self.view.show_frames({"k1": (3, 2)})
        self.assertEqual((len(renamed), len(enabled)), (1, 1))

    def test_markers_check(self):
        got = []
        self.view.markers_changed.connect(got.append)
        self.assertTrue(self.view.markers_check.isChecked())
        self.view.markers_check.click()
        self.view.set_data(dict(self.data, markers=False))                  # showing data asks for nothing
        self.assertEqual((got, self.view.markers_check.isChecked()), ([False], False))

    def test_hold_check(self):
        got = []
        self.view.hold_changed.connect(got.append)
        self.assertFalse(self.view.hold_check.isChecked())                  # off until the user asks for it
        self.view.hold_check.click()
        self.view.set_data(dict(self.data, hold=True))                      # showing data asks for nothing
        self.assertEqual((got, self.view.hold_check.isChecked()), ([True], True))
        self.assertLessEqual(self.view.minimumSizeHint().width(), 316)

    def test_objects(self):
        got = []
        self.view.objects_remove_requested.connect(lambda i, names: got.append((i, names)))
        rows = [character("k1", "A", self.a, "auto", members=[{"name": "|g|A", "uuid": "1"}, {"name": "|prop", "uuid": "2"}],
                          info={"first": 1, "missing": ["prop"], "curves": 3, "reference": 2, "active": True})]
        self.view.set_data(dict(self.data, characters=rows))
        box = self.view._boxes["k1"]
        self.assertEqual([box.objects.item(i).text() for i in range(2)], ["A", u"prop（見つかりません）"])
        self.assertIn(u"リファレンスの中 2 本", box.note.text())
        self.assertFalse(box.remove_btn.isEnabled())
        box.objects.item(1).setSelected(True)
        box.remove_btn.click()
        self.assertEqual(got, [("k1", ["|prop"])])

    def test_opened_and_selected_rows_stay(self):
        self.view.tree.topLevelItem(1).setExpanded(True)
        self.view.tree.topLevelItem(1).setSelected(True)
        self.view.set_data(dict(self.data, characters=self.data["characters"] + [character("k3", "C")]))
        self.assertEqual([self.view.tree.topLevelItem(i).isExpanded() for i in range(3)], [False, True, False])
        self.assertEqual(self.view.selected(), ["k2"])

    def test_the_wheel_changes_nothing(self):
        combo, spin = self.view._combos["k1"], self.view._boxes["k1"].first
        before = (combo.currentIndex(), spin.value())
        for widget in (combo, spin):
            self.app.sendEvent(widget, QtGui.QWheelEvent(
                QtCore.QPointF(4, 4), QtCore.QPointF(4, 4), QtCore.QPoint(0, -120), QtCore.QPoint(0, -120),
                QtCore.Qt.MouseButton.NoButton, QtCore.Qt.KeyboardModifier.NoModifier,
                QtCore.Qt.ScrollPhase.NoScrollPhase, False))
        self.assertEqual((combo.currentIndex(), spin.value()), before)

    def test_without_ae(self):
        self.view.set_data(dict(self.data, connected=False, comp=None, candidates=[]))
        self.assertFalse(self.view.update_btn.isEnabled())
        self.assertIn(u"最後に読んだまま", self.view.comp_label.text())
        self.assertEqual(self.view._combos["k1"].currentText(), u"A_cel（c010）")
        self.assertTrue(self.view.problems.isHidden())

    def test_fits_a_narrow_panel(self):
        self.assertLessEqual(self.view.minimumSizeHint().width(), 316)


if __name__ == "__main__":
    unittest.main()
