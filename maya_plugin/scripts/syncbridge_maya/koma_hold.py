"""Correcting one picture of a character changes that picture only (D-59).

    enabled() / set_enabled(on)      the user's choice, kept in Maya's preferences (off at first)
    cut_key(curve, frame)            take a key away, with the tangents left as Maya computes them
    find_work(moves)                 what each key set by the user needs, for koma._follow
    move_keys(moves)                 instead of koma._move_keys for the curves that need something

A key changes the in-betweens up to the keys around it, as always in Maya: with keys at 1 and 9 on twos, a correction
at 4 (the picture of 3) also changes the pictures of 5 and 7. With this on, the pictures next to the corrected one get
a key on the curve as it was before the correction, and a key that is there already gets fixed tangents when they
would turn and change the pictures behind it. Nothing is added where no other picture would change.

Maya keeps the shape when it inserts a key: the new key and those next to it get fixed tangents (H-MY-61). Beyond the
first and last key it does not, so the tangents there are made flat here. And it leaves the tangents of a key that
becomes the first or last one as they were (H-MY-62).

What stays as in Maya: a channel's first key (nothing is known of its poses before), rotations interpolated as
quaternions (an inserted key changes them in Maya too, H-MY-61), curves that go on with a cycle beyond their keys.

Off at first: while the motion is being blocked, the in-betweens are meant to follow a new key.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from typing import Dict, List, Tuple

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
from maya import cmds

from syncbridge.core import koma as core

VAR_ENABLED = "syncBridgeKomaHoldOthers"
Curve = oma.MFnAnimCurve
# tangents that do not depend on the value of the key on their other side
STILL = (Curve.kTangentFixed, Curve.kTangentLinear, Curve.kTangentFlat, Curve.kTangentStep, Curve.kTangentStepNext)
BEFORE, AFTER = -1, 1


def enabled() -> bool:
    return bool(cmds.optionVar(q=VAR_ENABLED)) if cmds.optionVar(exists=VAR_ENABLED) else False


def set_enabled(on: bool) -> None:
    cmds.optionVar(intValue=(VAR_ENABLED, int(bool(on))))


# -- what is needed ----------------------------------------------------------------------------------------
def find_work(moves: List[dict]) -> Tuple[List[dict], List[dict]]:
    """(moves for koma._move_keys, moves for move_keys). Those of a key that stays where it is ("to" is "frame")
    and changes no other picture are in neither."""
    curves: Dict[str, List[dict]] = {}
    for move in moves:
        curves.setdefault(move["uid"], []).append(move)
    plain, held = [], []
    for of_curve in curves.values():
        new = [m["frame"] for m in of_curve if m["had"] is None]
        for m in of_curve:
            can = m["pictures"] and not _by_quaternion(m["curve"])
            m["work"] = _work(Curve(_obj(m["curve"])), m["to"], m["pictures"], new) if can else []
        if any(m["work"] for m in of_curve):
            held += of_curve
        else:
            plain += [m for m in of_curve if not _same(m["frame"], m["to"])]
    return plain, held


def _by_quaternion(curve: str) -> bool:
    return (cmds.nodeType(curve) == "animCurveTA"
            and (cmds.rotationInterpolation(curve, q=True) or "").startswith("quaternion"))


def _work(fn: Curve, shown: float, pictures: List[int], new: List[float]) -> List[tuple]:
    """[("fix", frame, in too, out too) | ("insert", frame) | ("extend", frame, side, end, corrected end)] that
    keep the other pictures when the pose of `shown` changes; `new`: the user's keys, not there before."""
    unit = om.MTime.uiUnit()
    keys = [(fn.input(i).asUnits(unit), i) for i in range(fn.numKeys)]
    keys = [(t, i) for t, i in keys if not any(_same(t, f) for f in new)]
    if not keys:
        return []
    first, last = keys[0][0], keys[-1][0]                    # of the curve as it was
    keys = [(t, i) for t, i in keys if not _same(t, shown)]
    times = [t for t, _i in keys]
    fixes: List[tuple] = []
    inserted: List[tuple] = []
    beyond: List[tuple] = []

    def step_after(n):                       # the curve is stepped from key n to the next
        return fn.outTangentType(keys[n][1]) == Curve.kTangentStep

    for side, picture in zip((BEFORE, AFTER), core.neighbours(pictures, shown)):
        if picture is None:
            continue
        near = bisect_left(times, shown) - 1 if side == BEFORE else bisect_right(times, shown)
        there = 0 <= near < len(keys)
        if there:
            _t, index = keys[near]
            far = near + side
            if 0 <= far < len(keys) and not step_after(min(near, far)):
                kind = fn.inTangentType(index) if side == BEFORE else fn.outTangentType(index)
                low, high = sorted((times[near], times[far]))
                if kind not in STILL and core.any_between(pictures, low, high):
                    fixes.append(("fix", times[near], fn.inTangentType(index) != Curve.kTangentStep,
                                  fn.outTangentType(index) not in (Curve.kTangentStep, Curve.kTangentStepNext)))
            if (times[near] - picture) * side <= core.TIME_TOL:
                continue                     # a key at the picture or nearer: the new pose does not reach further
        if side == BEFORE and there and step_after(near):
            continue                         # stepped up to the corrected picture
        if first < picture < last:
            inserted.append(("insert", picture))
        elif (fn.preInfinityType if picture < first else fn.postInfinityType) == Curve.kConstant:
            beyond.append(("extend", picture, BEFORE if picture < first else AFTER, first if picture < first else last,
                           _same(shown, first if picture < first else last)))
    return fixes + inserted + beyond         # in this order: a new key turns the tangents that are not fixed yet


# -- doing it ------------------------------------------------------------------------------------------------
def move_keys(moves: List[dict]) -> None:
    """The curves as they were before the user's keys, the other pictures kept, then the new poses."""
    for m in moves:
        _take_back(m)
    for m in moves:
        m["kept"] = [work[1] for work in m["work"] if work[0] != "fix"]
        for work in m["work"]:
            _do(m["curve"], *work)
    for m in moves:
        _set_pose(m)


def cut_key(curve: str, frame: float) -> None:
    cmds.cutKey(curve, time=(frame, frame), clear=True)
    times = cmds.keyframe(curve, q=True, timeChange=True) or []
    if times and not times[0] < frame < times[-1]:           # the first or last key now: H-MY-62
        end = (times[0],) * 2 if frame < times[0] else (times[-1],) * 2
        value = cmds.keyframe(curve, q=True, time=end, valueChange=True)[0]
        for v in (value + 1.0, value):
            cmds.keyframe(curve, edit=True, time=end, valueChange=v)


def _take_back(m: dict) -> None:
    curve, at, stays = m["curve"], (m["frame"], m["frame"]), _same(m["frame"], m["to"])
    if m["had"] is None:
        m["look"] = _look(curve, m["frame"]) if stays else None
        cut_key(curve, m["frame"])
        return
    cmds.keyframe(curve, edit=True, time=at, valueChange=m["had"])
    if m["unlock"] and not stays:
        cmds.keyTangent(curve, edit=True, time=at, lock=False)


def _do(curve: str, what: str, frame: float, *more) -> None:
    at = (frame, frame)
    if what == "fix":
        sides = dict((flag, "fixed") for flag, on in zip(("inTangentType", "outTangentType"), more) if on)
        cmds.keyTangent(curve, edit=True, time=at, **sides)
    elif cmds.keyframe(curve, q=True, time=at, keyframeCount=True):
        pass                                 # kept for another of the user's keys
    elif what == "insert":
        cmds.setKeyframe(curve, time=frame, insert=True)
    else:                                    # beyond the first or last key: the value goes on as it is there
        side, end, corrected = more
        end = (end, end)
        cmds.setKeyframe(curve, time=frame, value=cmds.keyframe(curve, q=True, time=end, valueChange=True)[0])
        cmds.keyTangent(curve, edit=True, time=at, inTangentType="flat", outTangentType="flat")
        flag = "outTangentType" if side == AFTER else "inTangentType"
        if not corrected and cmds.keyTangent(curve, q=True, time=end, **{flag: True})[0] not in ("step", "linear", "flat"):
            cmds.keyTangent(curve, edit=True, time=end, lock=False)              # its other side stays
            cmds.keyTangent(curve, edit=True, time=end, **{flag: "flat"})


def _set_pose(m: dict) -> None:
    curve, at, look = m["curve"], (m["to"], m["to"]), m.get("look")
    if cmds.keyframe(curve, q=True, time=at, keyframeCount=True):
        cmds.keyframe(curve, edit=True, time=at, valueChange=m["value"])
    elif look is None:
        cmds.setKeyframe(curve, time=m["to"], value=m["value"])
    else:                                    # the user's own key, back with its tangents
        cmds.setKeyframe(curve, time=m["to"], value=m["value"], breakdown=look["breakdown"],
                         inTangentType=look["types"][0], outTangentType=look["types"][1])
        if "fixed" in look["types"]:
            cmds.keyTangent(curve, edit=True, time=at, lock=False)
            cmds.keyTangent(curve, edit=True, time=at, inAngle=look["angles"][0], outAngle=look["angles"][1])
            cmds.keyTangent(curve, edit=True, time=at, lock=look["lock"])


def _look(curve: str, frame: float) -> dict:
    def ask(flag):
        return cmds.keyTangent(curve, q=True, time=(frame, frame), **{flag: True})[0]
    return {"types": (ask("inTangentType"), ask("outTangentType")), "angles": (ask("inAngle"), ask("outAngle")),
            "lock": bool(ask("lock")),
            "breakdown": bool(cmds.keyframe(curve, q=True, time=(frame, frame), breakdown=True))}


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= core.TIME_TOL


def _obj(name: str) -> om.MObject:
    return om.MSelectionList().add(name).getDependNode(0)
