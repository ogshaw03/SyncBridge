"""The characters' timing (D-57) in a Maya without its window:  mayapy tools/koma/maya_koma_check.py <scratch folder>

Builds koma_scene.py's scene, lets the AE stand-in answer, and measures with numbers: at every frame each character
has exactly the pose it had at the frame AE shows (all transforms, vertices of the skinned and clustered meshes), the
BG and the camera do not change, the rigs are untouched, keys set at a held frame go to the frame shown there, and
turning it off gives everything back.
"""
from __future__ import annotations

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(REPO, "src"), os.path.join(REPO, "maya_plugin", "scripts")]

import maya.standalone                                          # noqa: E402

maya.standalone.initialize()

from maya import cmds, mel                                      # noqa: E402

import koma_scene as scene                                      # noqa: E402
from syncbridge.core import koma as core                        # noqa: E402
from syncbridge_maya import cleanup, koma, koma_markers, maya_markers, service, timing      # noqa: E402

OUT = os.path.abspath(sys.argv[1])
RESULTS = []
START = time.time()
TOL = 1e-6                     # cm / matrix values: the same numbers are evaluated again
FRAMES = list(range(-5, scene.COUNT + 8))
IDS = {}


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print("## %s %5.1f %s %s" % ("OK" if ok else "NG", time.time() - START, name, detail))
    sys.stdout.flush()


def shown(name, frame):
    """What AE shows, from the timing itself (not from the code under test)."""
    return 1 + scene.TIMINGS[name][frame - 1] if 1 <= frame <= scene.COUNT else frame


def compare(label, before, after, names=("charaA", "charaB", "charaC"), held=True, frames=FRAMES):
    for name in names:
        worst, at = 0.0, None
        for f in frames:
            d = scene.distance(after[name][f], before[name][shown(name, f) if held else f])
            if d > worst:
                worst, at = d, f
        moved = sum(1 for f in frames if scene.distance(before[name][shown(name, f)], before[name][f]) > 0.01)
        check("%s: %s" % (label, name), worst < TOL, "max %.2g at %s (%d frames differ without it)" % (worst, at, moved))


def values(curve):
    return dict(zip([round(t, 3) for t in cmds.keyframe(curve, q=True, timeChange=True) or []],
                    cmds.keyframe(curve, q=True, valueChange=True) or []))


def curve_of(plug):
    found = cmds.listConnections(plug, source=True, destination=False, type="animCurve") or []
    return found[0] if found else None


# -- 1. the scene, then the characters --------------------------------------------------------------------------------
path = scene.build(OUT)
ae = scene.FakeAE()
service.request_ae_remaps = ae.request
reference = scene.poses(FRAMES)
rigs, curves = scene.rig_state(), scene.curve_state()
cmds.select("BG_town")
koma.watch()
result = koma.add_characters([scene.TOPS[n] for n in ("charaA", "charaB", "charaC")])
check("one row per selected node, named after it", [c["name"] for c in koma.stored()["characters"]]
      == ["charaA:char_rig", "charaB:char_rig", "charaC_rig"], result)
check("nothing changes before a layer is found", scene.curve_state() == curves)
for item in koma.stored()["characters"]:
    IDS[item["name"].replace(":", "_").split("_")[0]] = item["id"]
koma.add_members(IDS["charaB"], ["handle_loc"])            # its arm follows this prop, which has keys of its own
started = time.time()
koma.ask(manual=True)
links = dict((c["name"], (c["link"] or {}).get("layer")) for c in koma.stored()["characters"])
check("layers found by name", links == {"charaA:char_rig": "charaA_cel", "charaB:char_rig": "charaB_cel",
                                        "charaC_rig": "charaC_cel"}, "%s in %.2f s" % (links, time.time() - started))
info = koma._state()["info"]
check("curves held / left alone", [(info[IDS[n]]["curves"], info[IDS[n]]["reference"], info[IDS[n]]["locked"])
                                   for n in ("charaA", "charaB", "charaC")], dict((n, info[IDS[n]]) for n in IDS))

# -- 2. poses, and what must not change --------------------------------------------------------------------------------
held = scene.poses(FRAMES)
compare("pose of the frame AE shows", reference, held)
check("BG, camera and prop keep their own time", held["others"] == reference["others"])
now = scene.rig_state()
for key in rigs:
    check("rigs untouched: %s" % key, now[key] == rigs[key],
          [x for x in now[key] if x not in rigs[key]][:3] if now[key] != rigs[key] else "%d entries" % len(rigs[key]))
state = scene.curve_state()
check("no key was changed", dict((c, v[1]) for c, v in state.items()) == dict((c, v[1]) for c, v in curves.items()))
check("time and selection stay", cmds.currentTime(q=True) == 5 and cmds.ls(selection=True) == ["BG_town"])
half = [2.5, 3.25, 4.75]
cmds.currentTime(2)
two = scene.pose("charaA", scene.watched("charaA"))
worst = 0.0
for f in (2.25, 2.5, 3.0, 3.5, 3.99):
    cmds.currentTime(f)
    worst = max(worst, scene.distance(two, scene.pose("charaA", scene.watched("charaA"))))
check("held between frames too", worst < TOL, "max %.2g" % worst)

# -- 3. keys set at a held frame (3 shows 2) ---------------------------------------------------------------------------
body = "charaA:body_ctrl"
rot = curve_of(body + ".rotateZ")
before_keys = scene.curve_state()[rot][1]
kept = values(rot)
cmds.currentTime(3)
cmds.setAttr(body + ".rotateZ", 77.0)
cmds.setKeyframe(body, attribute="rotateZ")
moves = koma.flush()
after = values(rot)
check("a key at 3 goes to 2", abs(after[2.0] - 77.0) < 1e-6 and abs(after[3.0] - kept[3.0]) < 1e-9
      and all(abs(after[t] - kept[t]) < 1e-9 for t in kept if t != 2.0), (len(moves), after[2.0], after[3.0]))
cmds.undo()
cmds.undo()                                                 # no Undo event in mayapy: the pair is checked in the GUI
koma.flush()
after_keys = scene.curve_state()[rot][1]
check("undone: keys and tangents as before", after_keys == before_keys,
      [(i, j, x, y) for i, (a, b) in enumerate(zip(before_keys, after_keys)) for j, (x, y) in enumerate(zip(a, b))
       if x != y][:6])

cmds.redo()
cmds.redo()
koma.flush()
check("redone", values(rot) == after)
for f in (2, 3):
    cmds.currentTime(f)
    check("the new pose is shown at %d" % f, abs(cmds.getAttr(body + ".rotateZ") - 77.0) < 1e-6)

cmds.currentTime(3)
check("(frame 3, no key on translateX yet)", curve_of(body + ".translateX") is None)
cmds.setAttr(body + ".translateX", 4.0)
cmds.setKeyframe(body, attribute="translateX")
koma.flush()
new = curve_of(body + ".translateX")
check("the first key of a channel goes to 2 and is held", list(values(new).items()) == [(2.0, 4.0)]
      and koma._input(koma.om.MFnDependencyNode(koma._obj(new)))[0] == "warp", values(new))
cmds.currentTime(6)
cmds.setAttr(body + ".translateX", 9.0)
cmds.setKeyframe(body, attribute="translateX")
koma.flush()
check("a key at a frame that shows itself stays", values(new) == {2.0: 4.0, 6.0: 9.0}, values(new))
cmds.currentTime(5)
cmds.setKeyframe([body, "charaA:arm_ctrl", "charaA:root_ctrl"])          # S on several controls, layers included
koma.flush()
check("S at 5 (shows 4) leaves no new key at 5", 5.0 not in values(curve_of("charaA:root_ctrl.translateX"))
      and 4.0 in values(curve_of("charaA:root_ctrl.translateX")) and 4.0 in values(new))
layered = [c for c in cmds.ls(type="animCurveTA") if "armAdd" in c]
check("a layer's curve too", all(koma._input(koma.om.MFnDependencyNode(koma._obj(c)))[0] == "warp" for c in layered),
      [(c, sorted(values(c))[:6]) for c in layered])
cmds.file(path, open=True, force=True)                     # as saved: without characters
koma._on_scene()
check("the scene file has no records yet", not koma.exists())
curves = scene.curve_state()                               # some tangents are rounded in the file
koma.add_characters([scene.TOPS[n] for n in ("charaA", "charaB", "charaC")])
koma.ask(manual=True)
IDS.clear()
for item in koma.stored()["characters"]:
    IDS[item["name"].replace(":", "_").split("_")[0]] = item["id"]
koma.add_members(IDS["charaB"], ["handle_loc"])

# what must stay where it is: many keys at once, other frames, deletions
rot = curve_of(body + ".rotateZ")
kept = values(rot)
cmds.currentTime(3)
cmds.keyframe(rot, edit=True, relative=True, valueChange=5)
koma.flush()
check("a curve moved as a whole stays", all(abs(v - kept[t] - 5) < 1e-6 for t, v in values(rot).items()))
cmds.undo()
koma.flush()
cmds.cutKey(rot, time=(3, 3), clear=True)
koma.flush()
check("a deleted key stays deleted", 3.0 not in values(rot) and abs(values(rot)[2.0] - kept[2.0]) < 1e-9)
cmds.undo()
koma.flush()
cmds.setKeyframe(rot, time=9, value=1.0)                   # a script keys another frame than the current one
koma.flush()
check("a key at another frame stays", abs(values(rot)[9.0] - 1.0) < 1e-9)
cmds.undo()
koma.flush()
check("(back)", all(abs(values(rot)[t] - kept[t]) < 1e-9 for t in kept) and len(values(rot)) == len(kept))

# -- 4. off, on, undo --------------------------------------------------------------------------------------------------
koma.set_enabled(IDS["charaB"], False)
part = scene.poses(FRAMES)
compare("only charaB off", reference, part, ("charaA", "charaC"))
compare("only charaB off", reference, part, ("charaB",), held=False)
koma.set_all_enabled(False)
compare("all off", reference, scene.poses(FRAMES), held=False)
check("off: inputs and keys exactly as before", scene.curve_state() == curves,
      [c for c, v in scene.curve_state().items() if v != curves.get(c)][:4])
cmds.undo()                                                 # all on again (charaB still off)
koma._after_undo()                                          # the Undo event's job, which mayapy does not run
koma.flush()
compare("undo of all off", reference, scene.poses(FRAMES), ("charaA", "charaC"))
koma.set_enabled(IDS["charaB"], True)

# -- 5. AE changes, the user does not touch Maya -------------------------------------------------------------------------
ae.layers[0]["numbers"] = scene._hold([0, 0, 2, 2, 4, 4])
koma.ask()
check("a change in AE arrives", koma.shown_frame(IDS["charaA"], 2) == 1 and koma.shown_frame(IDS["charaA"], 4) == 3)
check("the others were asked with their prints", all(q["print"] for q in ae.queries[-1]["layers"]))
writes = koma._text(koma.READINGS_ATTR)
koma.ask()
check("nothing new in AE: nothing written", koma._text(koma.READINGS_ATTR) == writes)
ae.layers[0]["numbers"] = list(scene.TIMINGS["charaA"])
koma.ask()
compare("and back", reference, scene.poses(FRAMES))
gone = ae.layers.pop(1)
koma.ask()
check("a layer gone from AE: the timing stays, the row says why", koma.shown_frame(IDS["charaB"], 3) == 1
      and list(koma._state()["errors"].values()) == [u"レイヤーがありません。"])
ae.layers.insert(1, gone)
koma.ask()
check("and it is back", koma._state()["errors"] == {})

# -- 6. ranges, origin, first frame, rates ---------------------------------------------------------------------------------
cmds.playbackOptions(minTime=10, maxTime=20)
koma.refresh()
compare("the playback range does not move the poses", reference, scene.poses(FRAMES))
cmds.playbackOptions(minTime=1, maxTime=scene.COUNT)
timing.set_origin(3)
check("the Origin frame moves them", koma.shown_frame(IDS["charaA"], 5) == 2 and koma.shown_frame(IDS["charaA"], 2) == 2,
      [koma.shown_frame(IDS["charaA"], f) for f in range(1, 9)])
timing.set_origin(1)
koma.set_first_frame(IDS["charaA"], 11)
check("the source's first frame", koma.shown_frame(IDS["charaA"], 3) == 12)
koma.set_first_frame(IDS["charaA"], None)
compare("both back", reference, scene.poses(FRAMES))
koma.rename(IDS["charaA"], u"主人公")
check("a Japanese name", koma.stored()["characters"][0]["name"] == u"主人公")
written = []
watcher = koma.om.MDGMessage.addConnectionCallback(lambda *a: written.append(a[0].name()))
edits = koma.oma.MAnimMessage.addAnimCurveEditedCallback(lambda objs, _d: written.append(len(objs)))
koma.project()
koma.om.MMessage.removeCallback(watcher)
koma.om.MMessage.removeCallback(edits)
check("nothing is written when the scene matches", written == [], written[:4])

# -- 7. a prop of its own, an object taken out, a second row for one object --------------------------------------------------
koma.add_characters(["charaA:arm_ctrl"])
extra = koma.stored()["characters"][-1]
koma.set_link(extra["id"], ae.answer({"list": True, "layers": []})["data"]["candidates"][1])
koma.ask()
arm = curve_of("charaA:arm_ctrl.rotateZ")
body_input = cmds.connectionInfo(rot + ".input", sourceFromDestination=True)
arm_input = cmds.connectionInfo(arm + ".input", sourceFromDestination=True)
check("the nearest object decides: the arm has B's timing", koma._warps()[extra["id"]] == arm_input.split(".")[0]
      and body_input != arm_input, (body_input, arm_input))
check("the same object twice is refused", koma.add_characters(["charaA:arm_ctrl"])["added"] == [])
koma.remove_characters([extra["id"]])
compare("the row removed", reference, scene.poses(FRAMES))

# -- 8. with a Scene Time Warp ------------------------------------------------------------------------------------------------
had = set(cmds.ls())
mel.eval('source "sceneTimeWarp.mel"; AddTimeWarp;')
warp = [n for n in set(cmds.ls(type="animCurveTT")) - had]
check("(Maya's Scene Time Warp made)", len(warp) == 1, warp)
cmds.cutKey(warp[0], time=(2, 1000), clear=True)
cmds.setKeyframe(warp[0], time=1, value=1, inTangentType="linear", outTangentType="step")
for f in range(3, scene.COUNT + 1, 2):
    cmds.setKeyframe(warp[0], time=f, value=1 + f // 2, inTangentType="linear", outTangentType="step")
frames = list(range(1, scene.COUNT + 1))
both = scene.poses(frames)
check("the BG follows the Scene Time Warp", all(
    scene.distance(both["others"][f], reference["others"][1 + f // 2 if f % 2 else f // 2]) < 1e-6 for f in frames[2:]))
compare("the characters do not take it on top", reference, both, frames=frames)
cmds.delete(warp)
compare("the Scene Time Warp deleted", reference, scene.poses(FRAMES))

# -- 9. saved and opened without SyncBridge ---------------------------------------------------------------------------------------
koma.unwatch()
saved = os.path.join(OUT, "koma_test_saved.ma").replace("\\", "/")
cmds.file(rename=saved)
cmds.file(save=True, type="mayaAscii", force=True)
cmds.file(new=True, force=True)
cmds.file(saved, open=True, force=True)
compare("opened without the tool", reference, scene.poses(FRAMES))
now = scene.rig_state()
check("saved: the reference edits are the same", all(now[n + " edits"] == rigs[n + " edits"] for n in scene.REFERENCED))
koma.watch()
check("records after opening", len(koma._state()["plans"]) == 3)
scene_curves = ("animCurveTL", "animCurveTA", "animCurveTU")
held_a = koma._state()["info"][IDS["charaA"]]["curves"]
ref = cmds.referenceQuery("charaA:char_rig", filename=True)
cmds.file(ref, unloadReference=True)
koma.project()
check("reference unloaded: said, not broken", koma._state()["info"][IDS["charaA"]]["missing"] == ["charaA:char_rig"],
      (koma._state()["info"][IDS["charaA"]], koma.stored()["characters"][0]["members"]))
compare("the other rig of the same file is not taken for it", reference, scene.poses(FRAMES, ("charaB",)), ("charaB",))
check("its curves stay held", len([c for c in cmds.ls(type=scene_curves) if cmds.connectionInfo(
    c + ".input", sourceFromDestination=True) == koma._warps()[IDS["charaA"]] + ".output"]) == held_a)
cmds.file(ref, loadReference=True)
koma.flush()                                                # noted by the reference message
compare("reference loaded again", reference, scene.poses(FRAMES))
cmds.group("charaA:char_rig", "charaC_rig", name="CHARACTERS")
cmds.rename("charaC_rig", "charaC_v2")
koma.project()
scene.TOPS["charaC"] = "charaC_v2"
check("under a group, renamed: found again", [i["missing"] for i in koma._state()["info"].values()] == [[], [], []])
compare("under a group, renamed", reference, scene.poses(FRAMES))
cmds.rename("charaC_v2", "charaC_rig")
scene.TOPS["charaC"] = "charaC_rig"
cmds.parent("charaA:char_rig", "charaC_rig", world=True)
cmds.delete("CHARACTERS")
koma.project()

# -- 10. the delivery cleanup, all rows removed ----------------------------------------------------------------------------------------
cmds.select("charaA:arm_ctrl")
koma_markers.on_selection()
check("markers of the selected character", len(koma_markers.our_bookmarks()) > 10)
found = cleanup.inventory()
check("cleanup: found", found["characters"] == 3 and any(u"コマ割り" in x for x in cleanup.summary_lines(found)))
result = cleanup.run()
check("cleanup: nothing of ours is left", not koma._warps() and not koma.exists() and not result["leftovers"]
      and not koma_markers.our_bookmarks(),
      cleanup.result_text(result).split("\n")[0])
compare("cleanup", reference, scene.poses(FRAMES), held=False)
check("cleanup: inputs and keys as before", scene.curve_state() == curves)
cmds.undo()
koma._after_undo()
compare("cleanup undone", reference, scene.poses(FRAMES))
koma.remove_characters([c["id"] for c in koma.stored()["characters"]])
compare("all rows removed", reference, scene.poses(FRAMES), held=False)
check("inputs and keys as before", scene.curve_state() == curves)
check("the time curves stay for the undo queue", len(koma._warps()) >= 3)
check("no conversion nodes are left behind", len(cmds.ls("syncBridgeKomaFrame*")) == len(koma._all_warps("animCurveUT")),
      cmds.ls("syncBridgeKomaFrame*"))
cmds.undo()
koma._after_undo()
compare("undone", reference, scene.poses(FRAMES))
cmds.redo()
koma._after_redo()
cmds.file(rename=saved.replace("saved", "removed"))
cmds.file(save=True, type="mayaAscii", force=True)
cmds.file(saved.replace("saved", "removed"), open=True, force=True)
koma._on_scene()
check("they are gone when the scene is opened again", koma._warps() == {} and not cmds.ls("syncBridgeKomaFrame*"), koma._warps())

# -- 10a. a scene of 0.1.22 / 0.1.23: the time curves were animCurveTT (H-MY-64) ----------------------------------------------
cmds.file(saved, open=True, force=True)
koma._on_scene()


def as_before():
    """The time curves as 0.1.23 made them, in place of ours."""
    old = {}
    for char_id, warp in koma._warps().items():
        old[warp] = cmds.createNode("animCurveTT", name="syncBridgeKomaOld1", skipSelect=True)
        cmds.addAttr(old[warp], longName=koma.WARP_ATTR, dataType="string")
        cmds.setAttr("%s.%s" % (old[warp], koma.WARP_ATTR), char_id, type="string")
        cmds.connectAttr("time1.unwarpedTime", old[warp] + ".input")
        for frame, shown in koma._state()["plans"][char_id]["keys"]:
            cmds.setKeyframe(old[warp], time=frame, value=shown, inTangentType="linear", outTangentType="step")
        for plug in cmds.listConnections(warp + ".output", source=False, destination=True, plugs=True):
            cmds.connectAttr(old[warp] + ".output", plug, force=True)
    cmds.delete(list(old))
    return sorted(old.values())


olds = as_before()
check("(time curves of 0.1.23)", len(olds) == 3 and not koma._warps() and all(cmds.listConnections(n + ".output") for n in olds), olds)
compare("(their poses)", reference, scene.poses(FRAMES))
cmds.file(rename=saved.replace("saved", "of_0123"))
cmds.file(save=True, type="mayaAscii", force=True)
koma.watch()                                                # as after "switch" in an open scene: the undo queue is not empty
compare("switched in the open scene", reference, scene.poses(FRAMES))
check("the old ones are free, and stay for the undo queue", len(koma._warps()) == 3 and all(
    cmds.objExists(n) and not cmds.listConnections(n + ".output") for n in olds), koma._warps())
cmds.file(saved.replace("saved", "of_0123"), open=True, force=True)
koma._on_scene()
compare("opened", reference, scene.poses(FRAMES))
check("the old ones are gone", len(koma._warps()) == 3 and not cmds.ls("syncBridgeKomaOld*"), cmds.ls("syncBridgeKoma*"))
koma.set_all_enabled(False)
compare("turned off", reference, scene.poses(FRAMES), held=False)

# -- 10b. edits between the looks at the scene: a curve's keys are read once and noted from then on ------------------------
cmds.file(saved, open=True, force=True)
koma._on_scene()
rot = curve_of(body + ".rotateZ")
kept, state = values(rot), scene.curve_state()
cmds.currentTime(3)
for turn, value in enumerate((40.0, 55.0)):
    cmds.setKeyframe(body, attribute="rotateZ", value=value)
    koma.flush()
    now = values(rot)
    check("key %d after a look: to 2, the key at 3 stays" % turn, abs(now[2.0] - value) < 1e-9 and now.get(3.0) == kept.get(3.0),
          (now.get(2.0), now.get(3.0), kept.get(3.0)))
    koma.set_enabled(IDS["charaC"], bool(turn))              # another character: the scene is looked at again
cmds.keyframe(rot, edit=True, time=(2, 2), valueChange=61.0)
koma.project()                                               # before the edit was followed
cmds.setKeyframe(body, attribute="rotateZ", value=62.0)
koma.flush()
check("an edit just before a look is not lost", abs(values(rot)[2.0] - 62.0) < 1e-9 and values(rot).get(3.0) == kept.get(3.0),
      (values(rot).get(2.0), values(rot).get(3.0)))
now = scene.curve_state()
check("only that curve changed", [c for c in now if now[c] != state[c]] == [rot], [c for c in now if now[c] != state[c]])

# a curve locked while it is held
cmds.lockNode(rot, lock=True)
koma.project()
check("locked while held: still held", koma._state()["info"][IDS["charaA"]]["locked"] == 0 and cmds.connectionInfo(
    rot + ".input", sourceFromDestination=True).startswith(koma._warps()[IDS["charaA"]]))
koma.remove_characters([IDS["charaA"]])
check("locked, then taken out: free, and locked as before", cmds.connectionInfo(rot + ".input", sourceFromDestination=True) == ""
      and cmds.lockNode(rot, q=True) == [True])
compare("one taken out: the others stay held", reference, scene.poses(FRAMES, ("charaB", "charaC")), ("charaB", "charaC"))

# -- 10c. the Time Remap's keys of the selected character on the Time Slider (D-58) -----------------------------------------
def marks_now(*selection):
    """The bookmarks after this selection: [(frame, name)]."""
    cmds.select(selection) if selection else cmds.select(clear=True)
    koma_markers.on_selection()                              # the SelectionChanged event of Maya's window
    return koma_markers._shown(koma_markers.our_bookmarks())


named = scene.key_marks
cmds.file(saved, open=True, force=True)
koma._on_scene()
ROW_A, ROW_B = [core.character(koma.stored(), IDS[n])["name"] for n in ("charaA", "charaB")]       # one was renamed above
maya_markers.add(10)
maya_markers.update()
check("nothing selected: no markers", marks_now() == [])
got = marks_now("charaA:arm_ctrl")
check("a control of A: the keys of A's Time Remap", got == named("charaA", ROW_A), (len(got), got[:3]))
check("the prop of B: B's", marks_now("handle_loc") == named("charaB", ROW_B))
check("a vertex of A", marks_now("charaA:body_mesh.vtx[3]") == named("charaA", ROW_A))
check("two characters: the one selected last", marks_now("charaA:arm_ctrl", "charaB:arm_ctrl") == named("charaB", ROW_B)
      and marks_now("charaB:arm_ctrl", "charaA:arm_ctrl") == named("charaA", ROW_A))
check("with something of no character", marks_now("charaA:arm_ctrl", "BG_town") == named("charaA", ROW_A))
check("the BG only: none", marks_now("BG_town") == [])
cmds.select("charaA:arm_ctrl")
steps = (cmds.undoInfo(q=True, undoName=True), cmds.undoInfo(q=True, undoQueueEmpty=True))
cmds.file(modified=False)
koma_markers.on_selection()
check("not an undo step, and the scene is not changed by it", len(koma_markers.our_bookmarks()) > 10 and steps == (
    cmds.undoInfo(q=True, undoName=True), cmds.undoInfo(q=True, undoQueueEmpty=True)) and not cmds.file(q=True, modified=True))
check("the markers made in Maya stay", maya_markers._bookmark_frames() == [10.0])
t0 = time.time()
for _ in range(10):
    marks_now("charaB:arm_ctrl")
    marks_now("charaA:arm_ctrl")
print("## one change of the selection: %.1f ms" % ((time.time() - t0) / 20 * 1000))
koma.set_enabled(IDS["charaA"], False)
check("the timing turned off: the keys are still shown", marks_now("charaA:arm_ctrl") == named("charaA", ROW_A))
origin = timing.origin()
timing.set_origin(origin + 10)
check("the Origin frame moves them, also when it is off", [f for f, _n in koma_markers._shown(koma_markers.our_bookmarks())]
      == [f for f, _n in named("charaA", ROW_A, 10)])
timing.set_origin(origin)
koma.set_enabled(IDS["charaA"], True)
ae.layers[0]["numbers"] = scene._hold([0, 0, 0, 0, 0, 5])
koma.ask()
check("changed in AE: they follow", [f for f, _n in koma_markers._shown(koma_markers.our_bookmarks())] == [
    float(6 * i + k) for i in range(8) for k in (1, 6)])
ae.layers[0]["numbers"] = list(scene.TIMINGS["charaA"])
koma.ask()
koma_markers.set_enabled(False)
check("turned off in the panel: none", koma_markers.our_bookmarks() == [] and marks_now("charaA:arm_ctrl") == [])
koma_markers.set_enabled(True)
check("turned on: there at once", koma_markers._shown(koma_markers.our_bookmarks()) == named("charaA", ROW_A))
cmds.file(rename=saved.replace("saved", "marks"))
cmds.file(save=True, type="mayaAscii", force=True)
with open(cmds.file(q=True, sceneName=True), encoding="utf-8", errors="replace") as f:
    text = f.read()
check("not in the saved file; Maya's own marker is", koma_markers.TAG_ATTR not in text and maya_markers.TAG_ATTR in text)
check("after saving they are still there", len(koma_markers.our_bookmarks()) == len(named("charaA", ROW_A)))
koma.remove_characters([IDS["charaA"]])
check("taken out of the list: none", koma_markers.our_bookmarks() == [])
cmds.undo()
koma._after_undo()
check("undone: back", koma_markers._shown(koma_markers.our_bookmarks()) == named("charaA", ROW_A))
# a reading made with 0.1.22 has no keys: where the picture changes, until AE is asked once more
ae.old_panel = True
koma.ask(manual=True)
check("an AE panel without the keys: where the picture changes", "keys" not in koma.stored()["remaps"][("id", 12, 101)]
      and marks_now("charaA:arm_ctrl") == named("charaA", ROW_A))
ae.old_panel, ae.queries = False, []
koma._on_scene()
koma.ask()
koma.ask()
check("asked for the keys once", "keys" in koma.stored()["remaps"][("id", 12, 101)] and [
    [q["print"] is None for q in query["layers"]] for query in ae.queries] == [[True] * 3, [False] * 3], len(ae.queries))
# linked to another layer in AE (D-61): the layer's own keys (1, 8, 15) are not where the pictures change
ae.linked, ae.own_keys = {101: [0, 7, 14]}, True
koma.ask(manual=True)
check("an AE panel of 0.1.24: at the layer's own keys", [f for f, _n in marks_now("charaA:arm_ctrl")] == [1.0, 8.0, 15.0])
ae.own_keys, ae.queries = False, []
koma._on_scene()
koma.ask()
check("a new panel: where the picture changes, without a word from the user", marks_now("charaA:arm_ctrl") == named("charaA", ROW_A),
      marks_now("charaA:arm_ctrl")[:3])
compare("linked in AE", reference, scene.poses(FRAMES), names=("charaA",))
ae.queries = []
koma._on_scene()
koma.ask()
check("the next time the scene is opened: not read again", [q["print"] is None for q in ae.queries[0]["layers"]] == [False] * 3)
ae.layers[0]["numbers"] = scene._hold([0, 0, 0, 0, 0, 5])
koma.ask()
check("the other layer changed in AE: they follow", [f for f, _n in marks_now("charaA:arm_ctrl")] == [
    float(6 * i + k) for i in range(8) for k in (1, 6)])
ae.layers[0]["numbers"], ae.linked = list(scene.TIMINGS["charaA"]), {}
koma.ask()
check("the link taken off: the keys", marks_now("charaA:arm_ctrl") == named("charaA", ROW_A)
      and koma.stored()["remaps"][("id", 12, 101)]["keys"])
cmds.file(new=True, force=True)
koma._on_scene()
check("a new scene: none", koma_markers.our_bookmarks() == [])

# -- 11. frame rates, on the saved scene ----------------------------------------------------------------------------------------------------
cmds.file(saved, open=True, force=True)
koma._on_scene()
for unit in ("23.976fps", "29.97fps", "ntsc", "59.94fps", "ntscf", "film"):
    for keep in (True, False):                             # the keys keep their frame numbers, or their seconds
        cmds.currentUnit(time=unit, updateAnimation=keep)
        koma._on_time_unit()
        bad = []
        keys = koma._state()["plans"][IDS["charaA"]]["keys"]
        for f in range(-5, 60):
            cmds.currentTime(f)
            got = cmds.getAttr("%s.output" % koma._warps()[IDS["charaA"]])
            if abs(got - core.shown_frame(keys, f)) > 1e-6:
                bad.append((f, got))
        check("time curve reads back at %s" % unit, not bad and len(koma._state()["plans"]) == 3, bad[:4])

# -- 12. many curves ---------------------------------------------------------------------------------------------------------------
group = cmds.createNode("transform", name="crowd")
for i in range(250):
    node = cmds.createNode("transform", name="crowd%d" % i, parent=group)
    for attr in ("tx", "ty", "tz", "rx", "ry", "rz", "sx", "sy"):
        cmds.setKeyframe(node, attribute=attr, time=1, value=i)
        cmds.setKeyframe(node, attribute=attr, time=24, value=i + 1)
total = len(cmds.ls(type=("animCurveTL", "animCurveTA", "animCurveTU")))
koma.flush()
t0 = time.time()
koma.project()
t1 = time.time()
cmds.currentTime(3)
cmds.setKeyframe(body, attribute="rotateZ", value=3.0)
t2 = time.time()
koma.flush()
t3 = time.time()
koma.add_members(IDS["charaC"], [group])
t4 = time.time()
check("speed with %d curves" % total, t1 - t0 < 1.0 and t3 - t2 < 0.1,
      "look at all %.3f s, one key %.4f s, hold 2000 more %.3f s" % (t1 - t0, t3 - t2, t4 - t3))

koma.unwatch()
cmds.file(new=True, force=True)
print("RESULT %s (%d/%d)" % ("PASS" if all(RESULTS) else "FAIL", sum(RESULTS), len(RESULTS)))
sys.stdout.flush()
maya.standalone.uninitialize()
