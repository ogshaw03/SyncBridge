"""How heavy the characters' timing (D-57) is in a scene as large as a real shot.

    mayapy tools/koma/koma_load.py <scratch folder> [baked] [profile]      times of each operation, without the window
    gui_koma_load_check.py                                         the same in Maya's window, with playback

Set SF_REPO to the folder of another version of SyncBridge to measure that one with this script.
"""
from __future__ import annotations

import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.environ["SF_KOMA_TOOLS"]
REPO = os.environ.get("SF_REPO") or os.path.dirname(os.path.dirname(HERE))
for folder in (os.path.join(REPO, "maya_plugin", "scripts"), os.path.join(REPO, "src"), HERE):
    if folder not in sys.path:
        sys.path.insert(0, folder)

NAMES = ("charaA", "charaB", "charaC")
CONTROLS, JOINTS, NODES, COUNT = 500, 150, 4000, 96
KEYS = range(1, COUNT + 1, 2)
if "baked" in sys.argv:                      # fewer curves with a key on every frame of a long shot
    CONTROLS, KEYS = 200, range(1, 601)
CHANNELS = ("translateX", "translateY", "translateZ", "rotateX", "rotateY", "rotateZ")


def _rig(path):
    from maya import cmds
    cmds.file(new=True, force=True)
    top = cmds.createNode("transform", name="char_rig")
    group = cmds.createNode("transform", name="ctrl_grp", parent=top)
    parent, controls = group, []
    for index in range(CONTROLS):
        offset = cmds.createNode("transform", name="c%03d_off" % index, parent=parent)
        cmds.setAttr(offset + ".translateX", 0.5)
        controls.append(cmds.createNode("transform", name="c%03d_ctrl" % index, parent=offset))
        cmds.createNode("locator", name="c%03d_ctrlShape" % index, parent=controls[-1])
        parent = controls[-1] if (index + 1) % 10 else group                 # chains of ten
    joints = cmds.createNode("transform", name="jnt_grp", parent=top)
    bones = []
    for index in range(JOINTS):
        bones.append(cmds.createNode("joint", name="j%03d_jnt" % index, parent=joints))
        cmds.parentConstraint(controls[index], bones[-1])
    mesh = cmds.polyPlane(name="body_mesh", width=5, height=5, subdivisionsX=60, subdivisionsY=60,
                          constructionHistory=False)[0]
    mesh = cmds.parent(mesh, top)[0]
    cmds.skinCluster(bones, mesh, toSelectedBones=True, maximumInfluences=4)
    for index in range(NODES):                                               # what a rig is full of
        node = cmds.createNode("multDoubleLinear", name="u%04d_mdl" % index, skipSelect=True)
        cmds.connectAttr(controls[index % CONTROLS] + ".translateX", node + ".input1")
    cmds.file(rename=path)
    cmds.file(save=True, type="mayaBinary", force=True)


def build(folder):
    """The scene, open and saved: 3 characters by reference, 3000 curves of the scene each."""
    import maya.api.OpenMaya as om
    import maya.api.OpenMayaAnim as oma
    from maya import cmds
    rig = os.path.join(folder, "koma_load_rig.mb").replace("\\", "/")
    _rig(rig)
    cmds.file(new=True, force=True)
    cmds.currentUnit(time="film")
    cmds.playbackOptions(animationStartTime=1, minTime=1, maxTime=COUNT, animationEndTime=COUNT)
    times = om.MTimeArray([om.MTime(f, om.MTime.uiUnit()) for f in KEYS])
    for number, name in enumerate(NAMES):
        cmds.file(rig, reference=True, namespace=name)
        cmds.setAttr(name + ":char_rig.translateZ", 10 * number)
        for index in range(CONTROLS):
            node = om.MFnDependencyNode(om.MSelectionList().add("%s:c%03d_ctrl" % (name, index)).getDependNode(0))
            for channel, attr in enumerate(CHANNELS):
                fn = oma.MFnAnimCurve()
                fn.create(node.findPlug(attr, False))
                fn.addKeys(times, [0.3 * math.sin(f + channel + index) for f in range(len(times))])
    path = os.path.join(folder, "koma_load.mb").replace("\\", "/")
    cmds.file(rename=path)
    cmds.file(save=True, type="mayaBinary", force=True)
    return path


class Load:
    """The operations one by one, timed: [(name, seconds)]."""

    def __init__(self):
        import koma_scene
        from syncbridge_maya import koma, service
        self.koma, self.times = koma, []
        self.ae = koma_scene.FakeAE()
        service.request_ae_remaps = self.ae.request
        koma.ae_connected = lambda: True

    def timed(self, name, action, *args):
        start = time.perf_counter()
        out = action(*args)
        self.times.append((name, time.perf_counter() - start))
        return out

    def ids(self):
        return [c["id"] for c in self.koma.stored()["characters"]]


def main(folder, profile):
    import maya.standalone
    maya.standalone.initialize()
    from maya import cmds
    scene = os.path.join(folder, "koma_load.mb")
    if os.path.exists(scene):
        cmds.file(scene, open=True, force=True)
    else:
        build(folder)
    cmds.undoInfo(state=True, infinity=True)
    load = Load()
    koma = load.koma
    koma.watch()

    def step(name, action, *args):
        if profile:
            import cProfile
            import pstats
            run = cProfile.Profile()
            run.enable()
        out = load.timed(name, action, *args)
        if profile:
            run.disable()
            print("==== " + name)
            pstats.Stats(run).sort_stats("tottime").print_stats(9)
        load.timed("  first frame after it", cmds.currentTime, 10)
        start = time.perf_counter()
        for frame in range(11, 21):
            cmds.currentTime(frame)
        load.times.append(("  a frame", (time.perf_counter() - start) / 10))
        return out

    step("nothing (a frame)", lambda: None)
    step("add 3", koma.add_characters, [n + ":char_rig" for n in NAMES])
    step("link from AE", koma.ask)
    step("project() again", koma.project)
    layer = load.ae.layers[0]
    layer["numbers"] = [n if at != 20 else n - 1 for at, n in enumerate(layer["numbers"])]
    step("one frame changed in AE", koma.ask)
    layer["numbers"] = [at // 3 * 3 for at in range(len(layer["numbers"]))]
    step("all frames changed in AE", koma.ask)
    cmds.playbackOptions(maxTime=COUNT + 400, animationEndTime=COUNT + 400)
    step("a longer range", koma.refresh)
    step("turn one off", koma.set_enabled, load.ids()[0], False)
    step("turn it on", koma.set_enabled, load.ids()[0], True)
    step("take one out", koma.remove_characters, load.ids()[:1])
    step("take the others out", koma.remove_characters, load.ids())
    step("project() with none", koma.project)
    cmds.setKeyframe("charaA:c001_ctrl")
    step("a key with none", koma.flush)
    step("tick with none", koma.tick)
    koma.unwatch()
    print("## curves %d, nodes %d, Maya %s" % (len(cmds.ls(type="animCurve")), len(cmds.ls()), cmds.about(version=True)))
    for name, seconds in load.times:
        print("## %8.1f ms  %s" % (seconds * 1000, name))
    sys.stdout.flush()
    cmds.file(new=True, force=True)
    maya.standalone.uninitialize()


if __name__ == "__main__" and "SF_KOMA_TOOLS" not in os.environ:
    main(os.path.abspath(sys.argv[1]), "profile" in sys.argv[2:])
