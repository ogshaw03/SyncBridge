# -*- coding: utf-8 -*-
"""The characters' timing (D-57) in the real Maya window, driven by itself (docs/VERIFICATION.md, chapter 3).

Started minimized by the maya-verify skill's run_gui.ps1 (SF_GUI_OUT = output folder, SF_REPO = this repository).
What mayapy cannot show: parallel evaluation and cached playback, values while playing, auto key, the user's own
Ctrl+Z / redo, the panel as Maya draws it, the viewport. The AE stand-in answers a little later, like AE.
"""
import os
import sys
import time
import traceback

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
import maya.cmds as cmds
import maya.mel as mel
import maya.OpenMayaUI as omui
import maya.utils

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance

OUT = os.environ["SF_GUI_OUT"]
REPO = os.environ["SF_REPO"]
sys.path[:0] = [os.path.join(REPO, "tools", "koma"), os.path.join(REPO, "src"),
                os.path.join(REPO, "maya_plugin", "scripts")]
STATE = {"finished": False, "results": []}
FRAMES = list(range(-3, 56))
WIDTH = 380                                # the panel's smallest width
LIMIT_MS = 90 * 1000
STEP_MS = 350


def log(msg):
    with open(os.path.join(OUT, "log.txt"), "a", encoding="utf-8") as f:
        f.write("%s\n" % msg)


def check(name, ok, detail=""):
    STATE["results"].append(bool(ok))
    log("%s  %s  %s" % ("OK" if ok else "NG", name, detail))


def shown(name, frame):
    return 1 + scene.TIMINGS[name][frame - 1] if 1 <= frame <= scene.COUNT else frame


def compare(label, now, names=("charaA", "charaB", "charaC"), held=True):
    for name in names:
        worst = max((scene.distance(now[name][f], STATE["reference"][name][shown(name, f) if held else f]), f)
                    for f in now[name])
        check("%s: %s" % (label, name), worst[0] < 1e-6, "max %.2g at %s, %d frames" % (worst + (len(now[name]),)))


def rows():
    view = STATE["panel"].koma
    return [(i.text(0), view.tree.itemWidget(i, 1).currentText(), i.text(2))
            for i in (view.tree.topLevelItem(n) for n in range(view.tree.topLevelItemCount()))]


def grab(name):
    STATE["panel"].grab().save(os.path.join(OUT, name + ".png"))


def keys(curve):
    return dict(zip(cmds.keyframe(curve, q=True, tc=True) or [], cmds.keyframe(curve, q=True, vc=True) or []))


# -- steps ---------------------------------------------------------------------------------------------------------------
def build():
    global scene, koma, koma_hold, koma_markers, service, ui
    import koma_scene as scene
    from syncbridge_maya import koma, koma_hold, koma_markers, service, ui
    log("evaluation %s, cached playback %s, autoKey %s" % (
        cmds.evaluationManager(q=True, mode=True), cmds.optionVar(q="cachedPlaybackEnable")
        if cmds.optionVar(exists="cachedPlaybackEnable") else "?", cmds.autoKeyframe(q=True, state=True)))
    cmds.undoInfo(state=True, infinity=True)
    scene.build(OUT)
    STATE["ae"] = ae = scene.FakeAE()
    service.request_ae_remaps = lambda query, cb: QtCore.QTimer.singleShot(60, lambda: cb(ae.answer(query)))
    koma.ae_connected = lambda: True
    STATE["reference"] = scene.poses(FRAMES)
    STATE["rigs"] = scene.rig_state()
    cmds.setAttr("SHOT_CAM.translateY", 8)
    for panel in cmds.getPanel(type="modelPanel"):
        cmds.modelEditor(panel, e=True, displayAppearance="smoothShaded")


def open_panel():
    STATE["panel"] = panel = ui.show()
    names = [panel.tabs.tabText(i) for i in range(panel.tabs.count())]
    panel.tabs.setCurrentIndex(names.index(u"キャラのコマ割り"))
    check("the panel follows the scene (all events exist)", u"始められません" not in panel.log.toPlainText()
          and len([j for j in koma._state()["jobs"] if j and cmds.scriptJob(exists=j)]) == 8, panel.log.toPlainText())
    bar = panel.tabs.tabBar()
    log("widths: tab bar wants %d, dialog minimum %d, now %d; per tab %s" % (
        sum(bar.tabSizeHint(i).width() for i in range(bar.count())) if hasattr(bar, "tabSizeHint_") else bar.sizeHint().width(),
        panel.minimumSizeHint().width(), panel.width(),
        [(names[i], panel.tabs.widget(i).minimumSizeHint().width()) for i in range(panel.tabs.count())]))
    panel.resize(WIDTH, 760)


def add_rows():
    cmds.select([scene.TOPS[n] for n in ("charaA", "charaB", "charaC")])
    STATE["panel"].koma.add_btn.click()
    cmds.select("handle_loc")


def wait():
    pass


def add_prop():
    view = STATE["panel"].koma
    view.tree.topLevelItem(1).setExpanded(True)
    view._boxes[view._data["characters"][1]["id"]].add_btn.click()


def linked():
    got = rows()
    check("rows and layers", [r[:2] for r in got] == [("charaA:char_rig", "charaA_cel"), ("charaB:char_rig", "charaB_cel"),
                                                      ("charaC_rig", "charaC_cel")], got)
    compare("%s evaluation" % cmds.evaluationManager(q=True, mode=True)[0], scene.poses(FRAMES))
    now = scene.rig_state()
    check("rigs untouched", now == STATE["rigs"], [k for k in now if now[k] != STATE["rigs"][k]])
    cmds.currentTime(3)


def picture():
    panel = STATE["panel"]
    check("the used frame at 3 is shown", [r[2] for r in rows()] == [
        u"3→%d" % shown(n, 3) if shown(n, 3) != 3 else "3" for n in ("charaA", "charaB", "charaC")], rows())
    grab("panel_%d" % WIDTH)
    bar = panel.tabs.tabBar()
    check("the tab names and every page fit the smallest width", bar.tabRect(bar.count() - 1).right() <= panel.tabs.width() + 1
          and bar.sizeHint().width() <= panel.tabs.width() and panel.minimumSizeHint().width() <= panel.width() == WIDTH,
          (bar.sizeHint().width(), panel.tabs.width(), panel.minimumSizeHint().width(), panel.width()))
    check("the list fits", panel.koma.minimumSizeHint().width() <= panel.koma.width(),
          (panel.koma.minimumSizeHint().width(), panel.koma.width()))
    panel.resize(440, 760)


def picture_wide():
    grab("panel_440")


def slider(name):
    """The Time Slider as Maya draws it."""
    control = omui.MQtUtil.findControl(mel.eval("$sbTmp = $gPlayBackSlider"))
    wrapInstance(int(control), QtWidgets.QWidget).grab().save(os.path.join(OUT, name + ".png"))


def marked(label, name):
    """The markers on the Time Slider are those of this character (None: there are none)."""
    got = koma_markers._shown(koma_markers.our_bookmarks())
    row = dict((n, r[0]) for n, r in zip(("charaA", "charaB", "charaC"), rows()))
    check("markers: " + label, got == (scene.key_marks(name, row[name]) if name else []), (len(got), got[:2]))


def select_a():
    cmds.select("charaA:arm_ctrl")


def selected_a():
    marked("a control of A", "charaA")
    slider("slider_a")
    cmds.select("charaB:body_ctrl")


def selected_b():
    marked("a control of B", "charaB")
    slider("slider_b")
    mel.eval('evalDeferred "undo"')


def selection_undone():
    marked("Ctrl+Z of the selection: A's again", "charaA")
    mel.eval('evalDeferred "redo"')


def selection_redone():
    marked("redo is still there: B's", "charaB")
    cmds.select("BG_town")


def selected_bg():
    marked("the BG", None)
    slider("slider_none")
    cmds.select("charaA:arm_ctrl")


SLIDER_ASKS = [(node, option) for node in ("charaA:arm_ctrl", "charaB:body_ctrl")          # both in an animation layer
               for option in ("active", "activeAndSelected", "allAffecting", "animLayerEditor")]


def slider_ask(node, option):
    """The Time Slider shows the user's own keys: ours are behind the curves of a control in an animation layer (H-MY-64).
    It looks at the selection when Maya is idle: read in the next step."""
    def step():
        cmds.timeControl(mel.eval("$sbTmp = $gPlayBackSlider"), e=True, animLayerFilterOptions=option)
        cmds.select(node)
    return step


def slider_answer(node, option):
    def step():
        control = mel.eval("$sbTmp = $gPlayBackSlider")
        names = cmds.timeControl(control, q=True, animCurveNames=True) or []
        ours = set(cmds.ls("*." + koma.WARP_ATTR, objectsOnly=True))
        check("no key of ours on the Time Slider: %s, %s" % (node, option), len(ours) == 3 and len(names) >= 2 and not ours & set(names),
              (len(names), sorted(ours & set(names))))
        cmds.timeControl(control, e=True, animLayerFilterOptions="activeAndSelected")
        cmds.select("charaA:arm_ctrl")
    return step


SLIDER_STEPS = [make(*ask) for ask in SLIDER_ASKS for make in (slider_ask, slider_answer)]


def markers_off():
    STATE["panel"].koma.markers_check.click()
    marked("turned off", None)
    STATE["panel"].koma.markers_check.click()
    marked("turned on", "charaA")
    grab("panel_markers")


def playing():
    """Values while Maya plays, taken between two frames (inside the time callback the pose of the frame before is
    still there: the evaluation comes after it)."""
    STATE["played"] = played = {}
    watched = scene.watched("charaA")
    warps = koma._warps()
    ids = [c["id"] for c in koma.stored()["characters"]]
    STATE["played_for"] = ids

    def sample(*_args):
        if oma.MAnimControl.isPlaying():
            f = int(round(cmds.currentTime(q=True)))
            pose = scene.pose("charaA", watched)
            if int(round(cmds.currentTime(q=True))) == f:
                played.setdefault(f, []).append((pose, cmds.getAttr(warps[ids[1]] + ".output")))
    STATE["sampler"] = timer = QtCore.QTimer()
    timer.setInterval(0)
    timer.timeout.connect(sample)
    timer.start()
    cmds.playbackOptions(playbackSpeed=0, loop="continuous", minTime=1, maxTime=scene.COUNT)
    cmds.play(forward=True)


def played():
    cmds.play(state=False)
    STATE["sampler"].stop()
    count, wrong, bad = 0, [], []
    for f, samples in STATE["played"].items():
        for pose, warp in samples:
            count += 1
            if scene.distance(pose, STATE["reference"]["charaA"][shown("charaA", f)]) > 1e-6:
                wrong.append((f, [g for g in FRAMES if scene.distance(pose, STATE["reference"]["charaA"][g]) < 1e-6]))
            if abs(warp - shown("charaB", f)) > 1e-6:
                bad.append((f, warp))
    check("while playing", not wrong and not bad and len(STATE["played"]) > 20,
          "%d frames, %d samples, wrong %d %s %s" % (len(STATE["played"]), count, len(wrong), wrong[:6], bad[:3]))


def autokey():
    cmds.autoKeyframe(state=True)
    cmds.currentTime(3)
    STATE["rot"] = curve = [c for c in cmds.listConnections("charaA:body_ctrl.rotateZ", s=True, d=False, type="animCurve")][0]
    STATE["before"] = keys(curve)
    mel.eval('select -r "charaA:body_ctrl"')
    mel.eval('evalDeferred "rotate -relative -objectSpace 0 0 25"')


def keyed():
    now, before = keys(STATE["rot"]), STATE["before"]
    changed = dict((t, round(now.get(t, 1e9) - before.get(t, 1e9), 3)) for t in set(now) | set(before)
                   if abs(now.get(t, 1e9) - before.get(t, 1e9)) > 1e-6)
    check("auto key at 3 (shows 2) changes the key at 2 only", list(changed) == [2.0], changed)
    value = cmds.getAttr("charaA:body_ctrl.rotateZ")
    check("the pose the user made stays on the screen", abs(value - now[2.0]) < 1e-5, (value, now.get(2.0)))
    check("told in the panel", u"3F で打ったキーを 2F" in STATE["panel"].koma.status.text(), STATE["panel"].koma.status.text())
    grab("panel_key")
    STATE["after"] = now                     # (cmds.autoKeyframe here would be an undo step of its own)
    mel.eval('evalDeferred "undo"')


def undone():
    check("one Ctrl+Z takes both back", keys(STATE["rot"]) == STATE["before"],
          (cmds.undoInfo(q=True, undoName=True), cmds.undoInfo(q=True, redoName=True)))
    mel.eval('evalDeferred "redo"')


def redone():
    check("one redo brings both", keys(STATE["rot"]) == STATE["after"], cmds.undoInfo(q=True, redoName=True))
    mel.eval('evalDeferred "undo"')


def skey():
    check("undone again", keys(STATE["rot"]) == STATE["before"])
    cmds.autoKeyframe(state=False)
    cmds.currentTime(5)
    STATE["ty"] = keys("charaA:arm_ctrl_rotateX") if cmds.objExists("charaA:arm_ctrl_rotateX") else None
    mel.eval('select -r "charaA:arm_ctrl"')
    STATE["all"] = scene.curve_state()
    mel.eval('evalDeferred "setKeyframe"')                       # S


def skeyed():
    at5 = []
    for curve in set(cmds.listConnections("charaA:arm_ctrl", s=True, d=False, type="animCurve") or []):
        if 5.0 in keys(curve) and 5.0 not in STATE["had5"].get(curve, {}):
            at5.append(curve)
    check("S at 5 (shows 4): no key left at 5", at5 == [], at5)
    mel.eval('evalDeferred "undo"')


def before_skey():
    STATE["had5"] = dict((c, keys(c)) for c in set(cmds.listConnections("charaA:arm_ctrl", s=True, d=False,
                                                                        type="animCurve") or []))


def skey_undone():
    check("one Ctrl+Z after S", dict((c, keys(c)) for c in STATE["had5"]) == STATE["had5"])


HELD = "charaB:body_ctrl.rotateZ"


def seen():
    """The values at the pictures of B (D-59)."""
    return dict((1 + n, cmds.getAttr(HELD, time=1 + n)) for n in set(scene.TIMINGS["charaB"]))


def go_to(frame):
    """Not a step to undo."""
    cmds.undoInfo(stateWithoutFlush=False)
    cmds.currentTime(frame)
    cmds.undoInfo(stateWithoutFlush=True)


def hold_on():
    cmds.cutKey(HELD, time=(2, 40), clear=True)                   # few keys: the in-betweens are interpolated


def hold_key():
    STATE["panel"].koma.hold_check.click()
    STATE["held"] = cmds.listConnections(HELD, s=True, d=False, type="animCurve")[0]
    STATE["held_keys"], STATE["seen"] = keys(STATE["held"]), seen()
    go_to(5)
    mel.eval('evalDeferred "setKeyframe -v 40 %s"' % HELD)


def hold_keyed():
    now, before, kept = seen(), STATE["seen"], keys(STATE["held"])
    check("only the corrected picture changes", [p for p in sorted(now) if abs(now[p] - before[p]) > 1e-6] == [4] and abs(now[4] - 40) < 1e-6,
          [(p, round(before[p], 3), round(now[p], 3)) for p in sorted(now) if abs(now[p] - before[p]) > 1e-6])
    check("a key on the next picture, none on a frame that is not used", sorted(set(kept) - set(STATE["held_keys"])) == [4.0, 7.0], sorted(kept)[:8])
    check("told in the panel: the kept picture", u"7F にもキーを足しました" in STATE["panel"].koma.status.text(), STATE["panel"].koma.status.text())
    grab("panel_hold")
    STATE["held_after"] = kept
    mel.eval('evalDeferred "undo"')


def hold_undone():
    check("one Ctrl+Z takes the correction and the kept keys back", keys(STATE["held"]) == STATE["held_keys"], sorted(keys(STATE["held"]))[:8])
    mel.eval('evalDeferred "redo"')


def hold_redone():
    check("one redo brings them", keys(STATE["held"]) == STATE["held_after"], sorted(keys(STATE["held"]))[:8])
    mel.eval('evalDeferred "undo"')


def hold_own():
    """A key on a frame that shows itself: Maya's own key and ours are one step too."""
    go_to(4)
    mel.eval('evalDeferred "setKeyframe -v -40 %s"' % HELD)


def hold_own_keyed():
    now, before = seen(), STATE["seen"]
    check("keyed at its own frame", [p for p in sorted(now) if abs(now[p] - before[p]) > 1e-6] == [4], sorted(keys(STATE["held"]))[:8])
    mel.eval('evalDeferred "undo"')


def hold_own_undone():
    check("one Ctrl+Z again", keys(STATE["held"]) == STATE["held_keys"], sorted(keys(STATE["held"]))[:8])
    STATE["panel"].koma.hold_check.click()
    mel.eval('evalDeferred "undo"')                               # the cut of hold_on


def hold_over():
    check("back to all keys", len(keys(STATE["held"])) > 20 and not koma_hold.enabled(), len(keys(STATE["held"])))


def ae_changes():
    STATE["ae"].layers[1]["numbers"] = scene._hold([0, 0, 0, 0, 4, 4])
    STATE["changed_at"] = time.time()


def wait_for_ae():
    if koma.shown_frame(STATE["played_for"][1], 4) != 1 and time.time() - STATE["changed_at"] < 6.0:
        return "again"
    check("a change in AE arrives by itself", koma.shown_frame(STATE["played_for"][1], 4) == 1
          and koma.shown_frame(STATE["played_for"][1], 6) == 5, "%.1f s" % (time.time() - STATE["changed_at"]))
    STATE["ae"].layers[1]["numbers"] = list(scene.TIMINGS["charaB"])
    STATE["panel"].koma.update_btn.click()


def switch_off():
    STATE["panel"].koma.enabled_check.click()
    compare("off", scene.poses(FRAMES), held=False)
    mel.eval('evalDeferred "undo"')


def undo_off():
    compare("Ctrl+Z of off", scene.poses(FRAMES))
    check("the check shows it", STATE["panel"].koma.enabled_check.isChecked())


def pictures():
    """The viewport at 2, 3 and 4: charaA shows 2, 2, 4."""
    panel = [p for p in cmds.getPanel(type="modelPanel")][-1]
    cmds.lookThru(panel, "SHOT_CAM")
    cmds.setFocus(panel)
    for f in (1, 2, 3, 4, 5, 6):
        cmds.playblast(frame=[f], format="image", compression="png", completeFilename=os.path.join(OUT, "view_%d.png" % f),
                       widthHeight=(480, 270), percent=100, viewer=False, offScreen=True, showOrnaments=False)


def save_open():
    path = os.path.join(OUT, "saved.ma").replace("\\", "/")
    cmds.file(rename=path)
    cmds.file(save=True, type="mayaAscii", force=True)
    cmds.file(new=True, force=True)


def new_scene():
    check("a new scene: empty list", rows() == [])
    cmds.file(os.path.join(OUT, "saved.ma").replace("\\", "/"), open=True, force=True)


def opened():
    check("opened again: the list is back", [r[:2] for r in rows()] == [
        ("charaA:char_rig", "charaA_cel"), ("charaB:char_rig", "charaB_cel"), ("charaC_rig", "charaC_cel")], rows())
    compare("opened again", scene.poses(FRAMES))


def close_panel():
    STATE["panel"].close()
    cmds.currentTime(3)
    STATE["before"] = keys(STATE["rot"])
    mel.eval('evalDeferred "setKeyframe -v 12 charaA:body_ctrl.rotateZ"')


def without_panel():
    now = keys(STATE["rot"])
    check("keys follow with the panel closed", abs(now[2.0] - 12.0) < 1e-9 and now.get(3.0) == STATE["before"].get(3.0),
          (now.get(2.0), now.get(3.0)))
    jobs = len(cmds.scriptJob(listJobs=True))
    koma.watch()
    koma.watch()
    check("watching again adds nothing", len(cmds.scriptJob(listJobs=True)) == jobs)


STEPS = [build, open_panel, wait, add_rows, wait, wait, add_prop, wait, linked, wait, picture, wait, picture_wide,
         select_a, wait, selected_a, wait, selected_b, wait, selection_undone, wait, selection_redone, wait, selected_bg, wait] + SLIDER_STEPS + [
         markers_off, playing, wait, wait, wait, wait, wait, wait, played, autokey, wait, keyed, wait, undone, wait, redone, wait,
         before_skey, skey, wait, skeyed, wait, skey_undone,
         hold_on, wait, hold_key, wait, hold_keyed, wait, hold_undone, wait, hold_redone, wait, hold_own, wait, hold_own_keyed,
         wait, hold_own_undone, wait, hold_over, ae_changes, wait_for_ae, wait, switch_off, wait, undo_off,
         pictures, save_open, wait, new_scene, wait, opened, close_panel, wait, without_panel]


def finish():
    if not STATE["finished"]:
        STATE["finished"] = True
        good = STATE["results"]
        log("RESULT %s (%d/%d)" % ("PASS" if all(good) and STATE.get("complete") else "FAIL", sum(good), len(good)))
        cmds.scriptEditorInfo(writeHistory=False)
        cmds.quit(force=True)


def run(i=0):
    if STATE["finished"]:
        return
    if i >= len(STEPS):
        STATE["complete"] = True
        QtCore.QTimer.singleShot(300, finish)
        return
    again = None
    try:
        again = STEPS[i]()
    except Exception:
        check("step %s" % STEPS[i].__name__, False, traceback.format_exc().replace("\n", " | "))
    QtCore.QTimer.singleShot(STEP_MS, lambda: run(i if again == "again" else i + 1))


def start():
    cmds.scriptEditorInfo(historyFilename=os.path.join(OUT, "script_editor.txt"), writeHistory=True)
    window = wrapInstance(int(omui.MQtUtil.mainWindow()), QtWidgets.QWidget)
    window.setWindowState(QtCore.Qt.WindowMaximized | QtCore.Qt.WindowMinimized)
    QtCore.QTimer.singleShot(LIMIT_MS, finish)
    settle(2)


def settle(left):
    """Start when Maya's idle queue has been empty for a while (plug-ins loading at startup clear the undo queue)."""
    if left <= 0:
        run()
        return
    maya.utils.executeDeferred(lambda: cmds.evalDeferred(
        lambda: QtCore.QTimer.singleShot(1200, lambda: settle(left - 1)), lowestPriority=True))


if not globals().get("KOMA_OTHER_STEPS"):            # gui_koma_real_ae_check.py runs its own steps with this file's tools
    maya.utils.executeDeferred(start)
