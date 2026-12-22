"""The panel's tab "キャラのコマ割り" (D-57) in a Maya without its window:  mayapy tools/koma/maya_koma_panel_check.py <folder>

Opens the real panel (Qt offscreen) on koma_scene.py's scene, presses its buttons like the user, checks what the list
shows and what the scene does, and that everything fits the narrow panel. Pictures go to <folder>. The AE stand-in
answers; for the look inside Maya itself see gui_koma_check.py.
"""
from __future__ import annotations

import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(REPO, "src"), os.path.join(REPO, "maya_plugin", "scripts")]

try:
    from PySide6 import QtCore, QtGui, QtTest, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtGui, QtTest, QtWidgets

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])      # before Maya, or it crashes

import maya.standalone                                          # noqa: E402

maya.standalone.initialize()

from maya import cmds                                           # noqa: E402

import koma_scene as scene                                      # noqa: E402
from syncbridge_maya import koma, koma_hold, koma_markers, koma_view, service, ui        # noqa: E402

OUT = os.path.abspath(sys.argv[1])
RESULTS = []
START = time.time()
WIDTH = 380                              # the panel's smallest width
Qt = QtCore.Qt


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print("## %s %5.1f %s %s" % ("OK" if ok else "NG", time.time() - START, name, detail))
    sys.stdout.flush()


def dark(application):
    application.setStyle("Fusion")
    palette = QtGui.QPalette()
    for role, color in ((QtGui.QPalette.Window, "#444444"), (QtGui.QPalette.WindowText, "#dddddd"),
                        (QtGui.QPalette.Base, "#2b2b2b"), (QtGui.QPalette.AlternateBase, "#383838"),
                        (QtGui.QPalette.Text, "#dddddd"), (QtGui.QPalette.Button, "#5d5d5d"),
                        (QtGui.QPalette.ButtonText, "#eeeeee"), (QtGui.QPalette.Highlight, "#5285a6"),
                        (QtGui.QPalette.ToolTipBase, "#2b2b2b"), (QtGui.QPalette.ToolTipText, "#dddddd")):
        palette.setColor(role, QtGui.QColor(color))
    for role in (QtGui.QPalette.ButtonText, QtGui.QPalette.WindowText, QtGui.QPalette.Text):
        palette.setColor(QtGui.QPalette.Disabled, role, QtGui.QColor("#7a7a7a"))
    application.setPalette(palette)
    application.setFont(QtGui.QFont("Yu Gothic UI", 9))


def grab(name):
    for _ in range(5):
        app.processEvents()
    panel.grab().save(os.path.join(OUT, name + ".png"))


def rows():
    tree = view.tree
    out = []
    for i in range(tree.topLevelItemCount()):
        item = tree.topLevelItem(i)
        combo = tree.itemWidget(item, koma_view.LAYER)
        out.append((item.text(koma_view.NAME), combo.currentText(), item.text(koma_view.USED)))
    return out


def at(frame):
    cmds.currentTime(frame)
    app.processEvents()
    view._on_time()                      # mayapy sends no timeChanged event to idle


def choose(char_index, text):
    combo = view.tree.itemWidget(view.tree.topLevelItem(char_index), koma_view.LAYER)
    index = combo.findText(text)
    combo.setCurrentIndex(index)
    combo.activated.emit(index)


dark(app)
scene.build(OUT)
ae = scene.FakeAE()
service.request_ae_remaps = ae.request
connected = [True]
koma.ae_connected = lambda: connected[0]
reference = scene.poses(range(1, scene.COUNT + 1))

panel = ui.SyncBridgePanel()
panel.resize(WIDTH, 760)
panel.show()
view = panel.koma
names = [panel.tabs.tabText(i) for i in range(panel.tabs.count())]
panel.tabs.setCurrentIndex(names.index(u"キャラのコマ割り"))
app.processEvents()
check("the panel keeps its smallest width", panel.width() == WIDTH, panel.width())
bar = panel.tabs.tabBar()
check("no tab is hidden", bar.tabRect(bar.count() - 1).right() <= panel.tabs.width(),
      (bar.tabRect(bar.count() - 1).right(), panel.tabs.width(), names))
check("empty: says what to do", view.empty.isVisible() and view.tree.topLevelItemCount() == 0)
grab("panel_1_empty")

cmds.select(clear=True)
view.add_btn.click()
check("nothing selected: told", u"選んで" in view.status.text(), view.status.text())

tops = [scene.TOPS[n] for n in ("charaA", "charaB", "charaC")]
cmds.select(tops)
view.add_btn.click()
check("one row for each selected top node, its layer found by name", [r[:2] for r in rows()] == [
    ("charaA:char_rig", "charaA_cel"), ("charaB:char_rig", "charaB_cel"), ("charaC_rig", "charaC_cel")], rows())
check("the selection stays", sorted(cmds.ls(selection=True)) == sorted(tops))
check("the menu has the open comp's layers", [t for t, _v in view._combos[view._data["characters"][0]["id"]].entries]
      == [u"名前で探す", u"つながない", "charaA_cel", "charaB_cel", "charaC_cel"])
at(3)
shown = [r[2] for r in rows()]
want = [1 + scene.TIMINGS[n][2] for n in ("charaA", "charaB", "charaC")]
check("the used frame at 3", shown == [u"3→%d" % w if w != 3 else "3" for w in want], (shown, want))
grab("panel_2_list")

ids = [r["id"] for r in view._data["characters"]]
view.tree.topLevelItem(1).setExpanded(True)
app.processEvents()
box = view._boxes[ids[1]]
cmds.select("handle_loc", "charaB:body_ctrl")
box.add_btn.click()
app.processEvents()
check("objects added with +", [box.objects.item(i).text() for i in range(box.objects.count())]
      == ["charaB:char_rig", "handle_loc", "charaB:body_ctrl"], [box.objects.item(i).text() for i in range(box.objects.count())])
grab("panel_3_objects")
box.objects.item(2).setSelected(True)
box.remove_btn.click()
app.processEvents()
box = view._boxes[ids[1]]
check("and taken out with -", [box.objects.item(i).text() for i in range(box.objects.count())]
      == ["charaB:char_rig", "handle_loc"], view.status.text())
cmds.select(tops[0])
box.add_btn.click()
check("an object of another character is refused, by name", u"charaA:char_rig" in view.status.text(), view.status.text())

names_now = scene.poses(range(1, scene.COUNT + 1))
check("the scene shows what the list says", all(
    scene.distance(names_now[n][f], reference[n][1 + scene.TIMINGS[n][f - 1]]) < 1e-6
    for n in ("charaA", "charaB", "charaC") for f in range(1, scene.COUNT + 1)))

item = view.tree.topLevelItem(0)
item.setText(koma_view.NAME, u"主人公")
check("renamed by editing", koma.stored()["characters"][0]["name"] == u"主人公")
item.setCheckState(koma_view.NAME, Qt.Unchecked)
at(3)
check("one switched off with its check", not koma.stored()["characters"][0]["enabled"] and rows()[0][2] == u"—", rows()[0])
item = view.tree.topLevelItem(0)
item.setCheckState(koma_view.NAME, Qt.Checked)
choose(0, "charaC_cel")
check("another layer from the menu", koma.stored()["characters"][0]["link"]["layer"] == "charaC_cel"
      and koma.stored()["characters"][0]["link_by"] == "manual")
at(3)
check("its timing is used at once", koma.shown_frame(ids[0], 3) == 1 + scene.TIMINGS["charaC"][2], rows())
choose(0, u"つながない")
check("no layer: its own keys", koma.shown_frame(ids[0], 3) is None and rows()[0][1] == u"つながない")
choose(0, u"名前で探す")
check("by name again: the top node's name counts, not only the row's", rows()[0][:2] == (u"主人公", "charaA_cel"), rows()[0])
cmds.select("BG_town")
view.add_btn.click()
check("nothing like its name: told", rows()[3][1] == u"名前で探す" and u"BG_town" in view.problems.text(),
      view.problems.text())
at(3)
grab("panel_4_not_found")
view.tree.clearSelection()
view.tree.topLevelItem(3).setSelected(True)
view.remove_btn.click()

at(3)
cmds.setKeyframe("charaA:body_ctrl", attribute="rotateZ", value=55)
koma.flush()
check("a moved key is told", u"3F で打ったキーを" in view.status.text(), view.status.text())
grab("panel_5_key")
cmds.select("charaA:arm_ctrl")
koma_markers.on_selection()
shown_before = len(koma_markers.our_bookmarks())
view.markers_check.click()
check("the keys on the Time Slider: off", shown_before > 10 and not koma_markers.our_bookmarks()
      and not koma_markers.enabled(), shown_before)
view.markers_check.click()
check("and on", len(koma_markers.our_bookmarks()) == shown_before and koma_markers.enabled())
cmds.optionVar(remove=koma_markers.VAR_ENABLED)

# only the corrected picture (D-59)
check("keeping the other pictures: off at first", not view.hold_check.isChecked() and not koma_hold.enabled())
cmds.cutKey("charaB:body_ctrl", attribute="rotateZ", time=(2, 40), clear=True)
koma.flush()
view.hold_check.click()
check("turned on and told", koma_hold.enabled() and u"直した絵だけ" in view.status.text(), view.status.text())
at(5)
cmds.setKeyframe("charaB:body_ctrl", attribute="rotateZ", value=20)
koma.flush()
check("the keys that were added are told", u"5F で打ったキーを 4F に入れました（charaB:char_rig、チャンネル 1 個）。" in view.status.text()
      and u"7F にもキーを足しました。" in view.status.text(), view.status.text())
grab("panel_5_hold")
at(9)
cmds.setKeyframe("charaB:body_ctrl", attribute="rotateZ", value=20)
koma.flush()
check("a key at a frame that shows itself", view.status.text().startswith(u"ほかの絵が動かないように 12F にもキーを足しました（"),
      view.status.text())
view.hold_check.click()
check("off again", not koma_hold.enabled() and u"ふつうの Maya" in view.status.text(), view.status.text())
cmds.optionVar(remove=koma_hold.VAR_ENABLED)

# the wheel
combo = view._combos[ids[0]]
box = view._boxes[ids[1]]
before = (combo.currentIndex(), box.first.value())
for widget in (combo, box.first):
    try:
        event = QtGui.QWheelEvent(QtCore.QPointF(5, 5), QtCore.QPointF(5, 5), QtCore.QPoint(0, -120), QtCore.QPoint(0, -120),
                                  Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    except TypeError:
        event = QtGui.QWheelEvent(QtCore.QPointF(5, 5), QtCore.QPointF(5, 5), QtCore.QPoint(0, -120), QtCore.QPoint(0, -120),
                                  -120, Qt.Vertical, Qt.NoButton, Qt.NoModifier)
    app.sendEvent(widget, event)
check("the wheel changes no value", (combo.currentIndex(), box.first.value()) == before)

box.first.setValue(3)
check("the first picture's frame", koma.stored()["characters"][1]["first_frame"] == 3 and not box.first_auto.isHidden())
box.first_auto.click()
check("automatic again", koma.stored()["characters"][1]["first_frame"] is None and box.first.value() == 1)

gone = ae.layers.pop(1)
view.update_btn.click()
check("a layer gone from AE: told, the timing stays", u"レイヤーがありません" in view.problems.text()
      and koma.shown_frame(ids[1], 3) is not None, view.problems.text())
grab("panel_6_gone")
ae.layers.insert(1, gone)
view.update_btn.click()
check("back", not view.problems.isVisible(), view.status.text())

view.enabled_check.click()
at(3)
check("all off with one check", [koma.shown_frame(i, 3) for i in ids] == [None] * 3 and not koma.stored()["enabled"])
view.enabled_check.click()
view.follow_check.click()
check("following off is remembered", not koma.following())
ae.layers[1]["numbers"] = scene._hold([0, 0, 0, 0, 0, 5])
koma.ask()
check("not followed: AE's change waits for the button", koma.shown_frame(ids[1], 3) == 1 + scene.TIMINGS["charaB"][2])
view.update_btn.click()
check("AE から更新 takes it", koma.shown_frame(ids[1], 4) == 1 and koma.shown_frame(ids[1], 6) == 6, view.status.text())
view.follow_check.click()

connected[0] = False
panel.refresh()
check("without AE: the timing stays, the button is off", not view.update_btn.isEnabled()
      and koma.shown_frame(ids[1], 4) == 1 and rows()[1][1].startswith("charaB_cel"), (view.comp_label.text(), rows()))
grab("panel_7_no_ae")
connected[0] = True
panel.refresh()

check("the tab fits %d px" % WIDTH, view.minimumSizeHint().width() <= view.width(),
      (view.minimumSizeHint().width(), view.width()))
last = view.tree.header()
check("the columns fit the list", sum(last.sectionSize(i) for i in range(3)) <= view.tree.viewport().width() + 1,
      [last.sectionSize(i) for i in range(3)])

view.tree.clearSelection()
view.tree.topLevelItem(2).setSelected(True)
view.remove_btn.click()
check("a character taken out", len(rows()) == 2, view.status.text())
cmds.undo()
koma._after_undo()
check("and back with an undo", len(rows()) == 3)

cmds.file(new=True, force=True)
koma._on_scene()
check("a new scene: an empty list", rows() == [])
panel.close()
check("closed: the panel does not listen; the markers go on", koma.listeners == [koma_markers.on_koma])
koma.unwatch()
cmds.optionVar(remove=koma.VAR_FOLLOW)
print("RESULT %s (%d/%d)" % ("PASS" if all(RESULTS) else "FAIL", sum(RESULTS), len(RESULTS)))
sys.stdout.flush()
maya.standalone.uninitialize()
