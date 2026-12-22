"""Correcting one picture changes that picture only (D-59):  mayapy tools/koma/maya_koma_hold_check.py <scratch folder>

Many irregular curves (every tangent type, weighted or not, few keys, one key, a key on every frame) on several
timings; S on all of them at one frame, then the numbers: every other picture of AE's comp has the value it had, the
corrected one the new value, keys were added only on frames the Time Remap uses, and an undo gives everything back.
Then koma_scene.py's rigs with their animation layers and constraints, by their poses.

Plateau tangents are counted apart: Maya itself does not always give them back (key + undo without SyncBridge changes
some, H-MY-63), so what they were cannot be known.
"""
from __future__ import annotations

import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(REPO, "src"), os.path.join(REPO, "maya_plugin", "scripts")]

import maya.standalone                                          # noqa: E402

maya.standalone.initialize()

import maya.api.OpenMaya as om                                  # noqa: E402
import maya.api.OpenMayaAnim as oma                             # noqa: E402
from maya import cmds                                           # noqa: E402

import koma_scene as scene                                      # noqa: E402
from syncbridge_maya import koma, koma_hold, service            # noqa: E402

OUT = os.path.abspath(sys.argv[1])
RESULTS = []
START = time.time()
KINDS = ("auto", "spline", "clamped", "plateau", "linear", "flat", "step", "fixed")
TIMINGS = {"twos": scene._hold([0, 0, 2, 2, 4, 4]),
           "threes and twos": scene._hold([0, 0, 0, 3, 3, 3, 6, 6]),
           "irregular, with a hold": scene._hold([0, 1, 1, 3, 3, 3, 3, 7, 8, 8, 10, 11]),
           "back and forth": [abs((i // 2 * 3) % 40 - 20) for i in range(scene.COUNT)],
           "ones": list(range(scene.COUNT))}
SEED = int(os.environ.get("KOMA_SEED", "0"))      # other curves and frames
CONTROLS = 64
PLATEAU = set()                                  # channels with such a tangent in the present scene
TOL = 1e-9


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print("## %s %5.1f %s %s" % ("OK" if ok else "NG", time.time() - START, name, detail))
    sys.stdout.flush()


def fn_of(curve):
    return oma.MFnAnimCurve(om.MSelectionList().add(curve).getDependNode(0))


def values(curve, frames):
    fn, unit = fn_of(curve), om.MTime.uiUnit()
    return dict((f, fn.evaluate(om.MTime(f, unit))) for f in frames)


def all_of(curve):
    """Everything an undo has to give back. Not the angles of the first and last key: Maya's own undo of a key beyond
    them leaves them turned, with or without SyncBridge (H-MY-62)."""
    fn, unit = fn_of(curve), om.MTime.uiUnit()

    def angle(i, incoming):
        return round(fn.getTangentAngleWeight(i, incoming)[0].asDegrees(), 5) if 0 < i < fn.numKeys - 1 else None
    return [(round(fn.input(i).asUnits(unit), 4), fn.value(i), fn.inTangentType(i), fn.outTangentType(i),
             angle(i, True), angle(i, False), fn.tangentsLocked(i)) for i in range(fn.numKeys)]


def settle(curves):
    """The tangents of the first and last keys as Maya computes them (after an undo: H-MY-62)."""
    for _plug, curve in curves:
        for f in (times(curve)[0], times(curve)[-1]):
            value = cmds.keyframe(curve, q=True, time=(f, f), valueChange=True)[0]
            for v in (value + 1.0, value):
                cmds.keyframe(curve, edit=True, time=(f, f), valueChange=v)


def times(curve):
    return [round(t, 4) for t in cmds.keyframe(curve, q=True, timeChange=True) or []]


def build(numbers, seed):
    """A character of CONTROLS controls, one irregular curve each."""
    rnd = random.Random(seed)
    PLATEAU.clear()
    cmds.file(new=True, force=True)
    cmds.currentUnit(time="film")
    cmds.playbackOptions(min=1, max=scene.COUNT, animationStartTime=1, animationEndTime=scene.COUNT)
    top = cmds.group(empty=True, name="charaA_rig")
    curves = []
    for i in range(CONTROLS):
        node = cmds.createNode("transform", name="ctrl%d" % i, parent=top, skipSelect=True)
        attr = rnd.choice(("translateY", "rotateZ", "scaleX"))
        layout = i % 6
        if layout == 0:
            frames = [rnd.randint(1, scene.COUNT)]                                      # one key
        elif layout == 1:
            frames = list(range(1, scene.COUNT + 1))                                    # a key on every frame
        elif layout == 2:
            frames = sorted(rnd.sample(range(15, 30), 3))                               # nothing at both ends
        else:
            frames = sorted(rnd.sample(range(-12, scene.COUNT + 12), rnd.randint(2, 9)))
        mixed = i % 5 == 0
        kind = KINDS[i % len(KINDS)]
        for f in frames:
            this = rnd.choice(KINDS) if mixed else kind
            cmds.setKeyframe(node, attribute=attr, time=f, value=rnd.uniform(-60, 60),
                             inTangentType="spline" if this in ("fixed", "step") else this,
                             outTangentType="spline" if this == "fixed" else this)
        curve = cmds.listConnections("%s.%s" % (node, attr), type="animCurve")[0]
        if i % 7 == 3:
            cmds.keyTangent(curve, edit=True, weightedTangents=True)
        if kind == "fixed" and not mixed:
            cmds.keyTangent(curve, edit=True, inTangentType="fixed", outTangentType="fixed")
        curves.append(("%s.%s" % (node, attr), curve))
        if "plateau" in cmds.keyTangent(curve, q=True, itt=True) + cmds.keyTangent(curve, q=True, ott=True):
            PLATEAU.add(curves[-1][0])
    settle(curves)
    ae = scene.FakeAE()
    ae.layers = [scene.FakeAE.layer(101, "charaA_cel", numbers, "charaA.0001.png")]
    service.request_ae_remaps = ae.request
    koma._on_scene()
    koma.watch()
    koma.add_characters([top])
    koma.ask(manual=True)
    return curves


# -- 1. curves ---------------------------------------------------------------------------------------------------------
check("off at first", not koma_hold.enabled())
koma_hold.set_enabled(True)
slowest = 0.0
for number, (label, numbers) in enumerate(sorted(TIMINGS.items())):
    curves = build(numbers, 100 + number + 1000 * SEED)
    pictures = sorted(set(1 + n for n in numbers))
    rnd = random.Random(number + 1000 * SEED)
    bad, added, wrong_keys, changed_keys, not_undone, count, without = [], 0, [], [], [], 0, 0
    # held frames, frames that show themselves, both ends
    held = [f for f in range(1, scene.COUNT + 1) if 1 + numbers[f - 1] != f]
    own = [f for f in range(1, scene.COUNT + 1) if 1 + numbers[f - 1] == f]
    chosen = sorted(set([1, scene.COUNT] + rnd.sample(held, min(4, len(held))) + rnd.sample(own, min(4, len(own)))))
    for f in chosen:
        shown = 1 + numbers[f - 1]
        before = [(values(c, pictures), all_of(c), times(c)) for _p, c in curves]
        cmds.currentTime(f)
        new = [rnd.uniform(-90, 90) for _c in curves]
        cmds.undoInfo(openChunk=True)
        for (plug, _c), value in zip(curves, new):
            cmds.setKeyframe(plug, value=value)
        cmds.undoInfo(closeChunk=True)
        t0 = time.time()
        koma.flush()
        slowest = max(slowest, time.time() - t0)
        for (plug, c), value, (old, _all, had) in zip(curves, new, before):
            count += 1
            now = values(c, pictures)
            worst = max([(abs(now[p] - old[p]), p) for p in pictures if p != shown] or [(0.0, None)])
            goal = value if "rotate" not in plug else om.MAngle(value, om.MAngle.kDegrees).asRadians()
            if worst[0] > TOL or abs(now[shown] - goal) > TOL:
                bad.append((plug, "at", f, "shows", shown, worst, now[shown] - goal))
            extra = [t for t in times(c) if t not in had]
            added += len([t for t in extra if t != shown])
            if [t for t in extra if t not in pictures]:
                wrong_keys.append((plug, f, extra))
            if [t for t in had if t not in times(c)]:
                changed_keys.append((plug, f, had, times(c)))
        cmds.undo()
        if [1 for (_p, c), b in zip(curves, before) if all_of(c) != b[1]]:
            cmds.undo()                          # the user's own step (mayapy has no Undo event)
        koma.flush()
        not_undone += [(p, f, [x for x in zip(b[1], all_of(c)) if x[0] != x[1]][:1]) for (p, c), b in zip(curves, before) if all_of(c) != b[1]]
        settle(curves)
        koma.flush()
    of_maya = [b for b in bad if b[0] in PLATEAU]
    bad = [b for b in bad if b[0] not in PLATEAU]
    not_undone = [n for n in not_undone if n[0] not in PLATEAU]
    check("%s: only the corrected picture changes" % label, not bad and len(of_maya) <= 0.02 * count,
          "%d edits at %s, %d wrong %s (and %d with plateau tangents)" % (count, chosen, len(bad), bad[:3], len(of_maya)))
    check("%s: keys are added on the frames the Time Remap uses only" % label, not wrong_keys, "%d added %s" % (added, wrong_keys[:3]))
    check("%s: no key of the user is gone" % label, not changed_keys, changed_keys[:2])
    check("%s: undone" % label, not not_undone, not_undone[:3])
    koma.unwatch()
check("%d curves at once" % CONTROLS, slowest < 0.5, "%.0f ms" % (1000 * slowest))

# -- 2. where nothing has to be done ---------------------------------------------------------------------------------------
curves = build(TIMINGS["twos"], 7)
full = curves[1]                                              # a key on every frame
kept = all_of(full[1])
cmds.currentTime(3)
cmds.setKeyframe(full[0], value=5.0)
moves = koma.flush()
now = all_of(full[1])
check("keys all around: only the value", moves == [] and [i for i, (a, b) in enumerate(zip(kept, now)) if a[1:4] != b[1:4]] == [2]
      and len(kept) == len(now), [(a, b) for a, b in zip(kept, now) if a != b][:3])
cmds.currentTime(1)
cmds.setAttr("ctrl0.visibility", 1)
cmds.setKeyframe("ctrl0", attribute="visibility")
check("a channel's first key", koma.flush() == [] and times(cmds.listConnections("ctrl0.visibility", type="animCurve")[0]) == [1.0])
cmds.currentTime(-5)
sparse = [c for c in curves if len(times(c[1])) == 3][0]
had = times(sparse[1])
cmds.setKeyframe(sparse[0], value=5.0)
check("outside AE's comp: like Maya", koma.flush() == [] and times(sparse[1]) == sorted(had + [-5.0]), times(sparse[1]))
cmds.undo()
koma.flush()
koma_hold.set_enabled(False)
old = values(sparse[1], range(1, scene.COUNT + 1))
had = times(sparse[1])
cmds.currentTime(12)
cmds.setKeyframe(sparse[0], value=50.0)
koma.flush()
check("turned off: no keys but the corrected one", [t for t in times(sparse[1]) if t not in had] in ([11.0], []), times(sparse[1]))
koma_hold.set_enabled(True)

# -- 3. two frames corrected before Maya is idle -----------------------------------------------------------------------------
cmds.undo()
cmds.undo()
settle([sparse])
koma.flush()
old = values(sparse[1], range(1, scene.COUNT + 1))
for f, v in ((4, 11.0), (10, 22.0)):
    cmds.currentTime(f)
    cmds.setKeyframe(sparse[0], value=v)
koma.flush()
now = values(sparse[1], range(1, scene.COUNT + 1))
pictures = sorted(set(1 + n for n in TIMINGS["twos"]))
scale = 1.0 if "rotate" not in sparse[0] else om.MAngle(1.0, om.MAngle.kDegrees).asRadians()
check("two pictures at once", all(abs(now[p] - {3: 11.0 * scale, 9: 22.0 * scale}.get(p, old[p])) < TOL for p in pictures),
      [(p, old[p], now[p]) for p in pictures if abs(now[p] - old[p]) > TOL])

# -- 4. rotations keyed together, by their matrices ----------------------------------------------------------------------------
for kind, there in (("none", [19, 20]), ("euler", [19, 20]), ("quaternion", None)):         # (None: as in Maya)
    build(TIMINGS["twos"], 9)
    node = cmds.createNode("transform", name="turn", parent="charaA_rig", skipSelect=True)
    for f, xyz in ((1, (0, 10, 0)), (13, (70, -40, 25)), (30, (10, 80, -60)), (47, (0, 0, 0))):
        for axis, v in zip("XYZ", xyz):
            cmds.setKeyframe(node, attribute="rotate" + axis, time=f, value=v)
    if kind != "none":
        cmds.rotationInterpolation(node + ".rotateX", node + ".rotateY", node + ".rotateZ", convert=kind)
    koma._state()["rescan"] = True
    koma.flush()

    def turned():
        out = {}
        for f in range(1, scene.COUNT + 1):
            cmds.currentTime(f)
            out[f] = cmds.getAttr(node + ".matrix")
        return out
    old = turned()
    cmds.currentTime(20)
    cmds.setAttr(node + ".rotate", 33, 44, 55)
    cmds.setKeyframe(node, attribute=("rotateX", "rotateY", "rotateZ"))
    moves = koma.flush()
    now = turned()
    off = dict((f, max(abs(a - b) for a, b in zip(old[f], now[f]))) for f in old)
    moved = [f for f in sorted(off) if off[f] > 1e-6]
    keyed = times(cmds.listConnections(node + ".rotateX", type="animCurve")[0])
    if there:
        check("rotation %s" % kind, moved == there and keyed == [1, 13, 17, 19, 21, 30, 47], (moved, keyed))
    else:
        check("rotation %s: only the key moved" % kind, keyed == [1, 13, 19, 30, 47] and not any(m.get("kept") for m in moves), keyed)
koma.unwatch()

# -- 5. the rigs: layers, constraints, a reference -------------------------------------------------------------------------------
path = scene.build(OUT)
service.request_ae_remaps = scene.FakeAE().request
cmds.keyframe("charaB:body_ctrl", edit=True, valueChange=0, relative=True)
for ctrl in ("charaB:body_ctrl", "charaB:arm_ctrl", "charaB:root_ctrl"):       # fewer keys, so that something can move
    for curve in set(cmds.listConnections(ctrl, s=True, d=False, type="animCurve") or []):
        for f in times(curve)[1:-1]:
            if f % 11:
                cmds.cutKey(curve, time=(f, f), clear=True)
koma._on_scene()
koma.watch()
koma.add_characters([scene.TOPS[n] for n in ("charaA", "charaB", "charaC")])
koma.ask(manual=True)
cmds.currentTime(1)
cmds.setKeyframe(["charaB:body_ctrl", "charaB:arm_ctrl", "charaB:root_ctrl"])      # every channel has its first key
koma.flush()
frames = list(range(1, scene.COUNT + 1))
before = scene.poses(frames)
rigs = scene.rig_state()
for at in (4, 6):                                                                # B on threes: 4 shows 4, 6 shows 4
    cmds.currentTime(at)
    cmds.setKeyframe(["charaB:arm_ctrl", "charaB:root_ctrl"])
    cmds.setKeyframe("charaB:body_ctrl.rotateZ", value=cmds.getAttr("charaB:body_ctrl.rotateZ") + 20)
    moves = koma.flush()
    now = scene.poses(frames)
    shown = 1 + scene.TIMINGS["charaB"][at - 1]
    same = [f for f in frames if 1 + scene.TIMINGS["charaB"][f - 1] == shown]
    off = dict((f, scene.distance(before["charaB"][f], now["charaB"][f])) for f in frames)
    check("the rig corrected at %d (shows %d)" % (at, shown), sorted(f for f in off if off[f] > 1e-6) == same,
          ([(f, round(off[f], 4)) for f in off if off[f] > 1e-6 and f not in same][:6], "pictures of it %s" % same, "%d curves" % len(moves)))
    check("the other characters and the BG at %d" % at, all(scene.distance(before[n][f], now[n][f]) < 1e-9 for n in ("charaA", "charaC") for f in frames)
          and before["others"] == now["others"])
    before = now
check("the rigs are untouched", [k for k, v in scene.rig_state().items() if v != rigs[k]] == [])

koma_hold.set_enabled(False)
cmds.optionVar(remove=koma_hold.VAR_ENABLED)
koma.unwatch()
cmds.file(new=True, force=True)
print("RESULT %s (%d/%d) %.0f s" % ("PASS" if all(RESULTS) else "FAIL", sum(RESULTS), len(RESULTS), time.time() - START))
sys.stdout.flush()
maya.standalone.uninitialize()
