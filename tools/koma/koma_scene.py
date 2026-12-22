"""Test scene and AE stand-in for the characters' timing (D-57), used by maya_koma_check.py and the GUI check.

    build(folder) -> the scene is open (and saved as <folder>/koma_test.ma)

Three characters with different timings in AE, made the way real rigs are:
  charaA, charaB   the same rig file referenced twice: controls in offset groups, joints (orient, rotate order)
                   driven by constraints, a skinned mesh, a cluster, locked channels, a driven key, a curve
                   inside the reference that plays with time
  charaC_rig       a rig in the scene itself, moved by clusters
and what makes it hard: a key on every frame, a jump in one frame, a hold, keys outside the range, channels without
keys, weighted tangents, animation layers (additive on A, override on B), a constraint blended with keys (B), a locked
curve and one with time1 connected (C), a BG and a camera with keys that must not change.
"""
from __future__ import annotations

import contextlib
import math
import os

from maya import cmds

FPS, COUNT = 24.0, 48
CONTROLS = ("root_ctrl", "body_ctrl", "arm_ctrl")
REFERENCED = ("charaA", "charaB")


def _hold(numbers):
    """A picture number per comp frame, repeated to COUNT frames: [0, 1, 1, 3, 3, 3] -> + 6 each time."""
    size = len(numbers)
    return [(i // size) * size + numbers[i % size] for i in range(COUNT)]


# pictures shown at each comp frame (0 = the first picture of the sequence)
TIMINGS = {"charaA": _hold([0, 1, 1, 3, 3, 5]),                       # frame 3 shows frame 2: the user's example
           "charaB": _hold([0, 0, 0, 3, 3, 3, 6, 6]),                 # threes, then twos
           "charaC": _hold([0, 1, 2, 2, 2, 2])}                       # ones, then a hold


# ---- AE stand-in: answers like layerRemaps of syncbridge_cep_host.jsx ------------------------------------------
class FakeAE:
    def __init__(self):
        self.comp = {"id": 12, "name": "c010", "frameRate": FPS, "duration": COUNT / FPS}
        self.layers = [self.layer(101 + i, name + "_cel", TIMINGS[name], name + ".0001.png")
                       for i, name in enumerate(sorted(TIMINGS))]
        self.layers.append(self.layer(110, "BG", list(range(COUNT)), None, kind="still"))
        self.queries = []
        self.old_panel = False                    # True: a panel of 0.1.22, which does not tell the keys
        self.linked = {}                          # {layer id: comp frames of its own keys}: an expression makes its timing
        self.own_keys = False                     # True: a panel of 0.1.23 / 0.1.24, which tells those keys all the same

    @staticmethod
    def layer(layer_id, name, numbers, file_name, kind="sequence", fps=FPS):
        return {"id": layer_id, "name": name, "numbers": list(numbers), "file": file_name, "kind": kind, "fps": fps}

    def keys_of(self, layer):
        """Comp seconds of the Time Remap's keys: a hold key per picture, and AE's own one at the end."""
        rate, numbers = self.comp["frameRate"], layer["numbers"]
        if layer["id"] in self.linked:
            return [i / rate for i in self.linked[layer["id"]]] if self.own_keys else None
        return [i / rate for i, n in enumerate(numbers) if i == 0 or n != numbers[i - 1]] + [self.comp["duration"]]

    def print_of(self, layer):
        text = "%s|%s|%s" % (layer["id"], layer["fps"], layer["numbers"])
        return text + "|shown" if layer["id"] in self.linked and not self.own_keys else text

    def answer(self, query):
        self.queries.append(query)
        remaps = []
        for q in query["layers"]:
            layer = [x for x in self.layers if x["id"] == q["layer_id"]]
            if not layer:
                remaps.append({"error": "gone", "message": u"レイヤーがありません。", "code": "no_layer_named"})
                continue
            layer = layer[0]
            out = {"comp_id": self.comp["id"], "comp_name": self.comp["name"], "layer_id": layer["id"],
                   "layer": layer["name"], "print": self.print_of(layer)}
            if q.get("print") == out["print"]:
                out["unchanged"] = True
            else:
                out.update(comp={"frameRate": self.comp["frameRate"], "frameDuration": 1.0 / self.comp["frameRate"],
                                 "duration": self.comp["duration"]},
                           source={"id": 1, "name": layer["name"], "kind": layer["kind"], "frameRate": layer["fps"],
                                   "duration": COUNT / layer["fps"], "loop": 1, "file": layer["file"]},
                           values=[n / layer["fps"] for n in layer["numbers"]])
                if not self.old_panel:
                    out["keys"] = self.keys_of(layer)
            remaps.append(out)
        data = {"remaps": remaps}
        if query.get("list"):
            data.update(comp=dict(self.comp), others=0, candidates=[
                {"comp_id": self.comp["id"], "comp": self.comp["name"], "layer_id": x["id"], "layer": x["name"],
                 "index": i + 1, "source": x["name"], "print": self.print_of(x) if query.get("prints") else None}
                for i, x in enumerate(self.layers) if x["name"] != "BG"])
        return {"kind": "remaps.result", "data": data}

    def request(self, query, callback):
        """In place of service.request_ae_remaps."""
        callback(self.answer(query))
        return "fake"


# ---- the rigs ------------------------------------------------------------------------------------------------------
def _control(name, parent, radius, at=(0, 0, 0)):
    ctrl = cmds.circle(name=name, radius=radius, normal=(0, 1, 0), constructionHistory=False)[0]
    ctrl = cmds.parent(ctrl, parent, relative=True)[0]
    cmds.setAttr(ctrl + ".translate", *at)
    for axis in "XYZ":
        cmds.setAttr("%s.scale%s" % (ctrl, axis), lock=True, keyable=False)
    return ctrl


def build_rig(path):
    cmds.file(new=True, force=True)
    top = cmds.createNode("transform", name="char_rig")
    ctrls = cmds.createNode("transform", name="ctrl_grp", parent=top)
    root = _control("root_ctrl", ctrls, 4.0)
    body = _control("body_ctrl", root, 2.5, (0, 5, 0))
    offset = cmds.createNode("transform", name="arm_off", parent=body)
    cmds.setAttr(offset + ".translate", 1.5, 3, 0)
    cmds.setAttr(offset + ".rotate", 20, -35, 50)
    arm = _control("arm_ctrl", offset, 1.0)
    cmds.setAttr(arm + ".rotateOrder", 2)
    cmds.addAttr(arm, longName="fist", attributeType="double", minValue=0, maxValue=10, keyable=True)
    cmds.addAttr(arm, longName="space", attributeType="enum", enumName="world:body", keyable=True)

    cmds.select(clear=True)
    joints = cmds.createNode("transform", name="jnt_grp", parent=top)
    root_jnt = cmds.createNode("joint", name="root_jnt", parent=joints)
    body_jnt = cmds.createNode("joint", name="body_jnt", parent=root_jnt)
    arm_jnt = cmds.createNode("joint", name="arm_jnt", parent=body_jnt)
    cmds.setAttr(body_jnt + ".translate", 0, 5, 0)
    cmds.setAttr(body_jnt + ".jointOrient", 10, 20, 30)
    cmds.setAttr(arm_jnt + ".translate", 2, 3, 0)
    cmds.setAttr(arm_jnt + ".rotateOrder", 1)
    for ctrl, jnt in ((root, root_jnt), (body, body_jnt), (arm, arm_jnt)):
        cmds.parentConstraint(ctrl, jnt, maintainOffset=True)

    meshes = cmds.createNode("transform", name="mesh_grp", parent=top)
    skin = cmds.polyCylinder(name="body_mesh", radius=1.2, height=10, subdivisionsY=8, constructionHistory=False)[0]
    skin = cmds.parent(skin, meshes)[0]
    cmds.setAttr(skin + ".translateY", 5)
    cmds.skinCluster(root_jnt, body_jnt, arm_jnt, skin, toSelectedBones=True)
    head = cmds.polySphere(name="head_mesh", radius=1.0, subdivisionsX=8, subdivisionsY=8, constructionHistory=False)[0]
    head = cmds.parent(head, meshes)[0]
    cmds.setAttr(head + ".translateY", 11)
    handle = cmds.cluster(head, name="head_cluster")[1]
    cmds.parent(handle, body)
    cmds.setAttr(handle + ".visibility", False)
    # a driven key: its input is a control, not time
    for value, scale in ((0, 1.0), (10, 1.6)):
        cmds.setDrivenKeyframe(head + ".scaleY", currentDriver=arm + ".fist", driverValue=value, value=scale)
    # an idle motion inside the rig: a curve of the reference, which plays with time
    fan = cmds.createNode("transform", name="fan", parent=body)
    for frame, angle in ((1, 0), (49, 360)):
        cmds.setKeyframe(fan, attribute="rotateY", time=frame, value=angle)
    cmds.file(rename=path)
    cmds.file(save=True, type="mayaAscii", force=True)


def build_cluster_rig():
    """A rig of the scene itself, moved by clusters without joints."""
    top = cmds.createNode("transform", name="charaC_rig")
    mesh = cmds.polyCube(name="charaC_mesh", width=2, height=8, depth=2, subdivisionsY=6, constructionHistory=False)[0]
    mesh = cmds.parent(mesh, top)[0]
    for index, (name, first, last) in enumerate((("charaC_hip", 0, 13), ("charaC_chest", 14, 31))):
        offset = cmds.createNode("transform", name=name + "_off", parent=top)
        cmds.setAttr(offset + ".rotate", 0, 25 * (index + 1), 10)
        ctrl = _control(name + "_ctrl", offset, 2.0)
        handle = cmds.cluster("%s.vtx[%d:%d]" % (mesh, first, last), name=name + "_cl")[1]
        cmds.parent(handle, ctrl)
        cmds.setAttr(handle + ".visibility", False)
    cmds.setAttr(top + ".translateX", 14)
    return top


# ---- the animation ---------------------------------------------------------------------------------------------------
def _key(node, attr, frames, fn, **tangents):
    for frame in frames:
        cmds.setKeyframe(node, attribute=attr, time=frame, value=fn(frame), **tangents)


def _curve(plug):
    return cmds.listConnections(plug, source=True, destination=False, type="animCurve")[0]


def animate(controls, phase):
    """controls = (root, body, arm). Values from formulas; outside the range too."""
    root, body, arm = controls
    ones = range(1, COUNT + 1)
    _key(root, "translateX", [-10, 1, 11, 12, 24, 30, COUNT, 70],          # a jump of 40 in one frame, a hold
         lambda f: phase + (0 if f < 12 else 40) + (3 * math.sin(f) if f < 24 else 2))
    _key(root, "rotateY", [1, 7, 13, 25, COUNT], lambda f: phase * 5 + 170 * math.sin(f * 0.7))
    _key(body, "translateY", ones, lambda f: 5 + math.sin(f * 1.3 + phase))
    _key(body, "rotateZ", ones, lambda f: 25 * math.sin(f * 0.9 + phase))
    _key(arm, "rotateX", ones, lambda f: 60 * math.sin(f * 0.5 + phase))
    _key(arm, "rotateZ", [1, 5, 6, 20, 40], lambda f: 80 * math.cos(f + phase))
    curve = _curve(body + ".rotateZ")
    cmds.keyTangent(curve, edit=True, weightedTangents=True)
    cmds.keyTangent(curve, edit=True, time=(4, 4), lock=False)
    cmds.keyTangent(curve, edit=True, time=(4, 4), inAngle=40, outAngle=-15, inWeight=2.0)


def build(folder):
    rig = os.path.join(folder, "koma_test_rig.ma").replace("\\", "/")
    build_rig(rig)
    cmds.file(new=True, force=True)
    cmds.currentUnit(time="film")
    cmds.playbackOptions(animationStartTime=1, minTime=1, maxTime=COUNT, animationEndTime=COUNT)
    for name in REFERENCED:
        cmds.file(rig, reference=True, namespace=name)
    cmds.setAttr("charaB:char_rig.translateX", -14)
    build_cluster_rig()
    for index, name in enumerate(REFERENCED):
        animate(["%s:%s" % (name, c) for c in CONTROLS], index * 2.0)
        _key("%s:arm_ctrl" % name, "fist", [1, 9, 10, 33], lambda f: (f * 7) % 10)
        _key("%s:arm_ctrl" % name, "space", [1, 15, 28], lambda f: f % 2, outTangentType="step")
    hip, chest = "charaC_hip_ctrl", "charaC_chest_ctrl"
    animate((hip, chest, chest), 5.0)

    # animation layers: additive on A's arm, override on B's body
    for layer, node, attr, override, fn in (
            ("armAdd", "charaA:arm_ctrl", "rotateX", False, lambda f: 15 * math.sin(f * 2.1)),
            ("bodyOver", "charaB:body_ctrl", "translateY", True, lambda f: 6 + math.cos(f * 1.7))):
        cmds.animLayer(layer, override=override)
        cmds.animLayer(layer, edit=True, attribute="%s.%s" % (node, attr))
        for frame in range(1, COUNT + 1, 2):
            cmds.setKeyframe(node, attribute=attr, animLayer=layer, time=frame, value=fn(frame))
    # B's arm follows a prop of the scene, blended with its own keys (pairBlend)
    prop = cmds.spaceLocator(name="handle_loc")[0]
    _key(prop, "translateX", range(1, COUNT + 1, 3), lambda f: math.sin(f) * 5)
    _key("charaB:arm_ctrl", "translateY", range(1, COUNT + 1), lambda f: math.sin(f * 0.8))
    cmds.parentConstraint(prop, "charaB:arm_ctrl", maintainOffset=True)
    _key("charaB:arm_ctrl", "blendParent1", [1, 10, 22, 40], lambda f: 0.0 if f in (1, 22) else 1.0)

    time_connected = _curve(hip + ".rotateY")
    cmds.connectAttr("time1.outTime", time_connected + ".input", force=True)
    _key(chest, "translateZ", range(1, COUNT + 1), lambda f: math.cos(f))
    cmds.lockNode(_curve(chest + ".translateZ"), lock=True)

    town = cmds.polyCube(name="BG_town", width=60, height=1, depth=20)[0]
    cmds.setAttr(town + ".translateY", -3)
    _key(town, "translateZ", range(1, COUNT + 1), lambda f: math.sin(f * 0.4) * 3)
    camera = cmds.rename(cmds.camera(focalLength=35)[0], "SHOT_CAM")
    _key(camera, "translateX", range(1, COUNT + 1), lambda f: f * 0.2)
    cmds.setAttr(camera + ".translate", 0, 8, 60)
    cmds.select(clear=True)
    cmds.currentTime(5)
    path = os.path.join(folder, "koma_test.ma").replace("\\", "/")
    cmds.file(rename=path)
    cmds.file(save=True, type="mayaAscii", force=True)
    return path


TOPS = {"charaA": "charaA:char_rig", "charaB": "charaB:char_rig", "charaC": "charaC_rig"}


# ---- measuring -----------------------------------------------------------------------------------------------------------
def watched(name):
    """What is compared for one character: every transform, and vertices of its meshes. Not the parts whose keys
    cannot be held: the rig's own idle motion and the locked curve."""
    top = cmds.ls(TOPS[name], long=True)[0]
    nodes = [top] + (cmds.listRelatives(top, allDescendents=True, fullPath=True, type="transform") or [])
    nodes = [n for n in nodes if not n.endswith(":fan") and n != cmds.ls("charaC_chest_ctrl", long=True)[0]
             and "|charaC_chest_ctrl|" not in n and "charaC_mesh" not in n]
    points = []
    for mesh in cmds.listRelatives(top, allDescendents=True, fullPath=True, type="mesh") or []:
        if not cmds.getAttr(mesh + ".intermediateObject") and "charaC" not in mesh:
            points += ["%s.vtx[%d]" % (mesh, i) for i in (0, 17, 40)]
    if name == "charaC":
        points += ["charaC_mesh.vtx[%d]" % i for i in (0, 5, 11)]             # the hip's part
    return nodes, points


def pose(name, watch):
    nodes, points = watch
    out = []
    for node in nodes:
        out += cmds.xform(node, q=True, worldSpace=True, matrix=True)
    for point in points:
        out += cmds.pointPosition(point, world=True)
    if name in REFERENCED:
        out += [cmds.getAttr("%s:arm_ctrl.fist" % name), cmds.getAttr("%s:arm_ctrl.space" % name)]
    return out


@contextlib.contextmanager
def moving_time():
    """The time can be moved in here: it goes back, and is not a step to undo."""
    now = cmds.currentTime(q=True)
    cmds.undoInfo(stateWithoutFlush=False)
    try:
        yield
    finally:
        cmds.currentTime(now)
        cmds.undoInfo(stateWithoutFlush=True)


def poses(frames, names=("charaA", "charaB", "charaC")):
    """{name: {frame: numbers}} at the scene's current state, by moving the time like the user does."""
    watch = dict((n, watched(n)) for n in names)
    out = dict((n, {}) for n in names)
    with moving_time():
        for frame in frames:
            cmds.currentTime(frame)
            for n in names:
                out[n][frame] = pose(n, watch[n])
            out.setdefault("others", {})[frame] = [cmds.getAttr("BG_town.translateZ"), cmds.getAttr("SHOT_CAM.translateX")]
    return out


def key_marks(name, row, offset=0):
    """The Time Slider markers of a character called `row` (D-58), from the timing itself: [(frame, text)]."""
    numbers = TIMINGS[name]
    marks = [(i + 1 + offset, n + 1) for i, n in enumerate(numbers) if i == 0 or n != numbers[i - 1]]
    return [(float(f), u"%s キー %d/%d  使い %dF" % (row, i, len(marks), used)) for i, (f, used) in enumerate(marks, 1)]


def distance(a, b):
    return max(abs(x - y) for x, y in zip(a, b))


def rig_state():
    """Everything about the rigs' nodes that a tool could change: reference edits, attributes, connections, locks.
    Read at frame 1, which every character shows as it is: Maya writes the present value of blended channels into
    the reference's setAttr edits."""
    with moving_time():
        cmds.currentTime(1)
        return _rig_state()


def _rig_state():
    out = {}
    for name in REFERENCED:
        node = cmds.referenceQuery("%s:char_rig" % name, referenceNode=True)
        out[name + " edits"] = sorted(cmds.referenceQuery(node, editStrings=True) or [])
        nodes = sorted(cmds.referenceQuery(node, nodes=True, dagPath=True))
        out[name + " nodes"] = nodes
    nodes = [n for name in REFERENCED for n in out[name + " nodes"]]
    nodes += sorted(cmds.listRelatives("charaC_rig", allDescendents=True, fullPath=True) or []) + ["|charaC_rig"]
    out["attributes"] = [(n, sorted(cmds.listAttr(n, userDefined=True) or []), cmds.lockNode(n, q=True)) for n in nodes]
    out["connections"] = [(n, sorted(cmds.listConnections(n, plugs=True, connections=True, source=True, destination=True)
                                     or [])) for n in nodes]
    return out


def curve_state():
    """{time curve: (its time input, its keys with their tangents)}."""
    out = {}
    for curve in cmds.ls(type=("animCurveTL", "animCurveTA", "animCurveTU")):
        keys = [cmds.keyframe(curve, q=True, timeChange=True), cmds.keyframe(curve, q=True, valueChange=True)]
        for flag in ("inTangentType", "outTangentType", "inAngle", "outAngle", "inWeight", "outWeight", "lock"):
            keys.append(cmds.keyTangent(curve, q=True, **{flag: True}))
        out[curve] = (cmds.connectionInfo(curve + ".input", sourceFromDestination=True), keys)
    return out
