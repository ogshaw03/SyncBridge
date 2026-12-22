"""Each character's poses held as its AE layer's Time Remap holds its renders (D-57), "キャラのコマ割り" in the panel.

    add_characters(nodes) / add_members(id, nodes) / set_link(id, layer) / set_enabled(id, on) ...   the list
    ask(manual)                    read AE's Time Remaps, now or every few seconds (tick)
    project()                      make the scene match the records
    watch() / unwatch()            follow the user's keys, undo, the scene's range and AE

When AE shows the render of frame 2 at frame 3, the character shows its pose of frame 2 at frame 3, and a key
the user sets at frame 3 goes to frame 2: both frames are the same picture.

How: one time curve per character (stepped, frame -> shown frame) feeds the time input of the character's own anim
curves, like the Scene Time Warp but for these curves only. It is driven by time1.unwarpedTime, so a Scene Time Warp
in the scene is not added on top. Turning it off disconnects it: the keys were never changed.

The curve is an animCurveUT, driven by the frame as a plain number: for a control in an animation layer the Time Slider
also shows the keys of an animCurveTT behind its curves, and "next key" stops at them (H-MY-64). 0.1.22 and 0.1.23 made
an animCurveTT: their scenes get the new one when they are opened.

The user's rule: the rig is never touched. No node, attribute or connection is made on a rig's nodes, and nothing
in a reference is edited: only anim curves of this scene get a connection to their time input. Curves inside a
reference, locked ones and those timed by something else (Time Editor, Trax) are left alone and counted.

What is undoable: the user's choices (an attribute of DATA_NODE) and the keys. The time curves, their connections
and the readings from AE are made from the records outside the undo queue, like the bookmarks of maya_markers, and
made again after an undo. A time curve is never deleted while the undo queue can hold a curve that was connected to
it (deleting a key's curve is undone with its connections): only when a scene is opened, or by the cleanup in one
undoable step.
"""
from __future__ import annotations

import json
import math
import sys
import time
from typing import Callable, Dict, List, Optional, Tuple

import maya.OpenMaya as om1                 # MFileIO is not in the API 2.0
import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
import maya.utils
from maya import cmds

from syncbridge.core import koma as core

from . import key_markers, koma_hold, timing
from .comp_guide import _not_recorded_for_undo

DATA_NODE = "syncBridgeCharacters"
CHOICES_ATTR = "characters"              # core.dump_store: undoable
READINGS_ATTR = "readings"               # core.dump_remaps
TIME_INPUTS_ATTR = "timeInputs"          # UUIDs of curves that had time1 connected: connected again when freed
WARP_ATTR = "syncBridgeCharacter"        # on our time curves: the character id
WARP_NAME = "syncBridgeKoma1"
WARP_TYPE, OLD_WARP_TYPE = "animCurveUT", "animCurveTT"
CONVERTED_PER_SECOND = 6000              # what a timeToUnitConversion counts a second as, in every scene file (H-MY-65)
EARLY = 0.001                            # of a frame: our keys are this much before it, no rounding can miss them
FOLLOW_CHUNK = "SyncBridge koma keys"    # the undo step that moves a key; undone and redone with the user's own
VAR_FOLLOW = "syncBridgeKomaFollow"
STATE_KEY = "_syncbridge_koma"           # in __main__: callbacks survive the SB Dev reload of this module

MANY_CHANGES = 100                       # connections: from here on the playback cache is emptied first
MARGIN = 250                             # frames beyond the scene's range where poses stay where they are
FAR = 1000000                            # a frame no scene uses
FOLLOW_SECONDS = 2.0                     # between two readings; longer when AE is slow to answer
ASK_LIMIT = 35.0                         # give up waiting for an answer (the hub gives up after 30 s)
TICK_MS = 500
TIME_CURVES = ("animCurveTL", "animCurveTA", "animCurveTU")
TIME_CURVE_TYPES = (om.MFn.kAnimCurveTimeToDistance, om.MFn.kAnimCurveTimeToAngular, om.MFn.kAnimCurveTimeToUnitless)
SHOWN_OF_PLAN = ("held", "range", "first", "marks")         # of _plan(): in state["info"]
THROUGH = ("pairBlend", "blendWeighted", "unitConversion", "character")    # and animBlendNode* (animation layers)

listeners: List[Callable[[str, dict], None]] = []      # fn(event, data): "changed" | "keys" | "note"


def _state() -> dict:
    # not "import __main__": while a scene is being opened Maya prints the call stack of every import, and the
    # callbacks run for each of its curves (H-MY-54)
    state = getattr(sys.modules["__main__"], STATE_KEY, None)
    return state if state is not None else _complete_state()


def _complete_state() -> dict:
    """All entries (another version's state may lack some: watch() calls this)."""
    main = sys.modules["__main__"]
    state = getattr(main, STATE_KEY, None) or {}
    setattr(main, STATE_KEY, state)
    for key, value in (("callbacks", []), ("jobs", []), ("timer", None), ("busy", False), ("pending", False),
                       ("touched", {}), ("rescan", False), ("choices", None), ("plans", {}), ("info", {}),
                       ("curves", {}), ("unit", None), ("prints", {}), ("errors", {}), ("asked", 0.0), ("next", 0.0),
                       ("tried", None), ("focused", None), ("comp", None), ("candidates", []), ("others", 0), ("ask_error", None)):
        state.setdefault(key, value)
    return state


def _reading_file() -> bool:
    return om1.MFileIO.isOpeningFile() or om1.MFileIO.isReadingFile()


def _tell(event: str, data: Optional[dict] = None) -> None:
    for fn in list(listeners):
        try:
            fn(event, data or {})
        except Exception as exc:                  # a broken panel must not break the keying
            print("SyncBridge: koma listener error: %s" % exc)


# ---- the records in the scene -----------------------------------------------------------------------
def _text(attr: str) -> str:
    if not cmds.objExists(DATA_NODE) or not cmds.attributeQuery(attr, node=DATA_NODE, exists=True):
        return ""
    return cmds.getAttr("%s.%s" % (DATA_NODE, attr)) or ""


def _ensure_node() -> None:
    if all(cmds.objExists("%s.%s" % (DATA_NODE, a)) for a in (CHOICES_ATTR, READINGS_ATTR, TIME_INPUTS_ATTR)):
        return
    with _not_recorded_for_undo():
        if not cmds.objExists(DATA_NODE):
            cmds.createNode("network", name=DATA_NODE, skipSelect=True)
        for attr in (CHOICES_ATTR, READINGS_ATTR, TIME_INPUTS_ATTR):
            if not cmds.attributeQuery(attr, node=DATA_NODE, exists=True):
                cmds.addAttr(DATA_NODE, longName=attr, dataType="string")


def _write(attr: str, data) -> None:
    cmds.setAttr("%s.%s" % (DATA_NODE, attr), json.dumps(data, ensure_ascii=False), type="string")


def exists() -> bool:
    return cmds.objExists(DATA_NODE)


def stored() -> dict:
    return core.load_store(json.loads(_text(CHOICES_ATTR) or "null"), json.loads(_text(READINGS_ATTR) or "null"))


def records() -> Optional[dict]:
    """Both parts as they are in the scene, for the cleanup's backup."""
    if not exists():
        return None
    store = stored()
    return dict(core.dump_store(store), readings=core.dump_remaps(store))


def _save(store: dict, name: str) -> None:
    """The user's choice as one undo step, then the scene made to match."""
    _ensure_node()
    cmds.undoInfo(openChunk=True, chunkName=name)
    try:
        _write(CHOICES_ATTR, core.dump_store(store))
    finally:
        cmds.undoInfo(closeChunk=True)
    project()


def _save_quietly(store: dict) -> None:
    """What came from AE: its readings, and links found by name or renamed there."""
    _ensure_node()
    with _not_recorded_for_undo():
        if json.loads(_text(CHOICES_ATTR) or "null") != core.dump_store(store):
            _write(CHOICES_ATTR, core.dump_store(store))
        _write(READINGS_ATTR, core.dump_remaps(store))
    project()


# ---- the characters and their objects ------------------------------------------------------------------
def member_path(member: dict) -> Optional[str]:
    """Full path of a registered object. The UUID survives renaming, but a file referenced twice gives both rigs
    the same UUIDs: there the name with its namespace has to agree (with one of them unloaded, the UUID finds
    the other one)."""
    path = member["name"]
    found = cmds.ls(member.get("uuid"), long=True) or [] if member.get("uuid") else []
    if path in found:
        return path
    moved = [p for p in found if p.split("|")[-1] == path.split("|")[-1]]
    if len(moved) == 1:                           # put under a group
        return moved[0]
    own = [p for p in found if not cmds.referenceQuery(p, isNodeReferenced=True)]
    if len(own) == 1:                             # renamed
        return own[0]
    named = cmds.ls(path, long=True) or []        # the reference was replaced: another version of the rig
    if len(named) == 1 and (not found or cmds.referenceQuery(named[0], isNodeReferenced=True)):
        return named[0]
    return None


def _members(nodes: List[str]) -> List[dict]:
    """[{name, uuid}] of DAG objects: a shape stands for its transform."""
    out, seen = [], set()
    for path in cmds.ls(nodes, long=True, dag=False, objectsOnly=True) or []:
        if not path.startswith("|"):
            continue
        if cmds.objectType(path, isAType="shape"):
            path = path.rsplit("|", 1)[0]
        if path not in seen:
            seen.add(path)
            out.append({"name": path, "uuid": cmds.ls(path, uuid=True)[0]})
    return out


def _taken(store: dict) -> Dict[str, dict]:
    """{full path: its character} of all registered objects."""
    return dict((path, item) for item in store["characters"]
                for path in (member_path(m) for m in item["members"]) if path)


def _roots(store: dict) -> List[Tuple[str, str]]:
    return [(path, item["id"]) for path, item in _taken(store).items()]


def _split_taken(store: dict, nodes: List[str]) -> Tuple[List[dict], List[str]]:
    """(objects to register, names of those registered already)."""
    taken = _taken(store)
    new, old = [], []
    for member in _members(nodes):
        if member["name"] in taken:
            old.append(u"%s（%s）" % (member["name"].split("|")[-1], taken[member["name"]]["name"]))
        else:
            new.append(member)
    return new, old


def add_characters(nodes: List[str]) -> dict:
    """One character per node, named after it (one undo). {"added": [id], "taken": [text]}"""
    store = stored()
    new, old = _split_taken(store, nodes)
    added = []
    for member in new:
        name = core.unique_name(member["name"].split("|")[-1], [c["name"] for c in store["characters"]])
        store["characters"].append(core.new_character(name, [member]))
        added.append(store["characters"][-1]["id"])
    if added:
        _save(store, "SyncBridge add characters")
        watch()
    return {"added": added, "taken": old}


def add_members(char_id: str, nodes: List[str]) -> dict:
    """More objects for a character (one undo). {"added": count, "taken": [text]}"""
    store = stored()
    new, old = _split_taken(store, nodes)
    if new:
        core.character(store, char_id)["members"] += new
        _save(store, "SyncBridge add objects")
    return {"added": len(new), "taken": old}


def remove_members(char_id: str, names: List[str]) -> None:
    store = stored()
    item = core.character(store, char_id)
    item["members"] = [m for m in item["members"] if m["name"] not in names]
    _save(store, "SyncBridge remove objects")


def remove_characters(ids: List[str]) -> None:
    store = stored()
    store["characters"] = [c for c in store["characters"] if c["id"] not in ids]
    _save(store, "SyncBridge remove characters")


def _set(char_id: str, chunk: str, **values) -> None:
    store = stored()
    item = core.character(store, char_id)
    if item is None or all(item.get(k) == v for k, v in values.items()):
        return
    item.update(values)
    _save(store, chunk)


def rename(char_id: str, name: str) -> None:
    others = [c["name"] for c in stored()["characters"] if c["id"] != char_id]
    _set(char_id, "SyncBridge rename character", name=core.unique_name(name.strip(), others))


def set_enabled(char_id: str, enabled: bool) -> None:
    _set(char_id, "SyncBridge character timing on/off", enabled=bool(enabled))


def set_first_frame(char_id: str, frame: Optional[int]) -> None:
    """The Maya frame of the source's first picture; None: worked out from the file's number or the Origin frame."""
    _set(char_id, "SyncBridge first frame", first_frame=None if frame is None else int(frame))


def set_link(char_id: str, layer: Optional[dict]) -> None:
    """The user's choice: an AE layer, or None for no layer. It is never replaced by the search by name."""
    link = {k: layer.get(k) for k in ("comp_id", "comp", "layer_id", "layer")} if layer else None
    _set(char_id, "SyncBridge character layer", link=link, link_by="manual", first_frame=None)


def set_auto_link(char_id: str) -> None:
    """Search the layer by name again."""
    _state()["tried"] = None
    _set(char_id, "SyncBridge character layer", link=None, link_by=None, first_frame=None)


def set_all_enabled(enabled: bool) -> None:
    store = stored()
    if store["enabled"] != bool(enabled):
        store["enabled"] = bool(enabled)
        _save(store, "SyncBridge character timing on/off")


# ---- reading the scene's curves -------------------------------------------------------------------------
def _obj(name: str) -> om.MObject:
    return om.MSelectionList().add(name).getDependNode(0)


def _plug(name: str) -> om.MPlug:
    return om.MSelectionList().add(name).getPlug(0)


def _is_warp(fn: om.MFnDependencyNode) -> bool:
    return fn.typeName in (WARP_TYPE, OLD_WARP_TYPE) and fn.hasAttribute(WARP_ATTR)


def _input(fn: om.MFnDependencyNode) -> Tuple[Optional[str], Optional[om.MPlug]]:
    """What drives a curve's time: (None | "warp": ours | "time": time1 | "other", the source plug)."""
    source = fn.findPlug("input", False).source()
    if source.isNull:
        return None, None
    node = om.MFnDependencyNode(source.node())
    if _is_warp(node):
        return "warp", source
    if node.typeName == "time" and source.partialName(useLongNames=True) == "outTime":
        return "time", source
    return "other", source


def _driven_paths(curve: om.MObject) -> List[str]:
    """Full paths of the DAG nodes a curve drives, also through animation layers and constraint blends."""
    out: List[str] = []
    seen = set()
    todo = [curve]
    while todo:
        fn = om.MFnDependencyNode(todo.pop())
        for plug in fn.getConnections():
            if not plug.isSource or plug.partialName() == "msg":
                continue
            for target in plug.destinations():
                node = target.node()
                if node.hasFn(om.MFn.kDagNode):
                    for path in om.MDagPath.getAllPathsTo(node):
                        name = path.fullPathName()
                        if name not in out:
                            out.append(name)
                    continue
                kind = om.MFnDependencyNode(node)
                if kind.typeName in THROUGH or kind.typeName.startswith("animBlendNode"):
                    key = kind.name()
                    if key not in seen:
                        seen.add(key)
                        todo.append(node)
    return out


def _all_time_curves():
    it = om.MItDependencyNodes(om.MFn.kAnimCurve)
    while not it.isDone():
        obj = it.thisNode()
        if obj.apiType() in TIME_CURVE_TYPES:
            yield obj
        it.next()


def _points(curve: om.MObject) -> Tuple[List[Tuple[float, float]], List[bool]]:
    """([(frame, value in Maya's internal unit)], [tangents locked]) of a curve's keys."""
    fn = oma.MFnAnimCurve(curve)
    unit = om.MTime.uiUnit()
    count = fn.numKeys
    return ([(fn.input(i).asUnits(unit), fn.value(i)) for i in range(count)],
            [fn.tangentsLocked(i) for i in range(count)])


def _ui_value(kind: str, value: float) -> float:
    if kind == "animCurveTA":
        return om.MAngle.internalToUI(value)
    if kind == "animCurveTL":
        return om.MDistance.internalToUI(value)
    return value


# ---- records -> scene -------------------------------------------------------------------------------------
def _all_warps(kind: str) -> List[str]:
    """Of this scene (not those of a referenced scene)."""
    return [n for n in cmds.ls("*." + WARP_ATTR, objectsOnly=True, type=kind) or []
            if not cmds.referenceQuery(n, isNodeReferenced=True)]


def _warps() -> Dict[str, str]:
    """{character id: time curve}"""
    out = {}
    for node in _all_warps(WARP_TYPE):
        out.setdefault(cmds.getAttr("%s.%s" % (node, WARP_ATTR)), node)
    return out


def scene_range() -> Tuple[float, float]:
    return (min(cmds.playbackOptions(q=True, minTime=True), cmds.playbackOptions(q=True, animationStartTime=True)),
            max(cmds.playbackOptions(q=True, maxTime=True), cmds.playbackOptions(q=True, animationEndTime=True)))


def _plan(item: dict, remap: dict) -> dict:
    """The character's timing in Maya frames."""
    origin = timing.origin()
    first = item.get("first_frame")
    if first is None:
        first = core.first_frame(remap, origin)
    frames = core.frame_map(remap, key_markers.scene_fps(), origin, first)
    low, high = scene_range()                     # in steps of 100: the same while the range is being dragged
    cover = (100 * math.floor((low - MARGIN) / 100.0), 100 * math.ceil((high + MARGIN) / 100.0))
    if frames:
        cover = (min(cover[0], frames[0][0]), max(cover[1], frames[-1][0]))
    return {"frames": frames, "keys": core.warp_keys(frames, cover), "cover": cover, "first": first,
            "held": core.held_frames(frames), "range": (frames[0][0], frames[-1][0]) if frames else None,
            "marks": core.key_frames(remap, key_markers.scene_fps(), origin, frames), "pictures": core.pictures(frames)}


def _warp_keys(node: str) -> Tuple[List[float], List[float]]:
    """(frames, frames shown) of a time curve. Not by cmds.keyframe: with 9000 curves hanging on it, that took
    0.2 s."""
    fn = oma.MFnAnimCurve(_obj(node))
    ticks = om.MTime(1.0, om.MTime.uiUnit()).asUnits(om.MTime.kSeconds) * om.MTime.ticksPerSecond()    # of a frame (H-MY-57)
    return [fn.input(i) + EARLY for i in range(fn.numKeys)], [fn.value(i) / ticks for i in range(fn.numKeys)]


def _drive_warp(node: str) -> None:
    """The scene's frame, as a number, into a time curve."""
    drivers = cmds.listConnections(node + ".input", source=True, destination=False) or []
    if not drivers or cmds.nodeType(drivers[0]) != "timeToUnitConversion":
        drivers = [cmds.createNode("timeToUnitConversion", name="syncBridgeKomaFrame1", skipSelect=True)]
        cmds.connectAttr(drivers[0] + ".output", node + ".input", force=True)
    if not cmds.isConnected("time1.unwarpedTime", drivers[0] + ".input"):
        cmds.connectAttr("time1.unwarpedTime", drivers[0] + ".input", force=True)
    factor = key_markers.scene_fps().fps / CONVERTED_PER_SECOND
    if cmds.getAttr(drivers[0] + ".conversionFactor") != factor:
        cmds.setAttr(drivers[0] + ".conversionFactor", factor)


def _write_warp(char_id: str, node: Optional[str], keys: List[Tuple[int, int]]) -> str:
    """The character's time curve with exactly these stepped keys (only the differences are written)."""
    if node is None:
        node = cmds.createNode(WARP_TYPE, name=WARP_NAME, skipSelect=True)
        cmds.addAttr(node, longName=WARP_ATTR, dataType="string")
        cmds.setAttr("%s.%s" % (node, WARP_ATTR), char_id, type="string")
    _drive_warp(node)
    times, shows = _warp_keys(node)
    if any(abs(t - round(t)) > 1e-6 for t in times):
        # keys were moved by hand. All again; the far key keeps the curve (Maya deletes one without keys) and is cut
        # below
        cmds.setKeyframe(node, float=FAR - EARLY, value=FAR)
        cmds.cutKey(node, float=(min(times) - 1, max(times) + 1), clear=True)
        times, shows = _warp_keys(node)
    have = dict((int(round(t)), v) for t, v in zip(times, shows))
    wanted = dict(keys)
    for frame, shown in keys:                     # before the cuts
        # exactly: a value just below a frame shows the pose of the frame before on stepped keys
        if abs(have.get(frame, FAR) - shown) > 1e-6:
            cmds.setKeyframe(node, float=frame - EARLY, value=shown, inTangentType="linear", outTangentType="step")
    for frame in have:
        if frame not in wanted:
            cmds.cutKey(node, float=(frame - 0.1, frame + 0.1), clear=True)
    return node


def _change(now: Tuple[Optional[str], Optional[om.MPlug]], warp: Optional[om.MPlug]) -> Optional[tuple]:
    """What gives a curve with this _input() the one it should have: None when it has it, ("other",) when it is
    timed by something else."""
    kind, source = now
    if warp is None:
        return ("free", source) if kind == "warp" else None
    if kind == "warp" and source == warp:
        return None
    if kind == "other":
        return ("other",)
    return ("hold", source, warp, kind == "time")


class _ByCommand:
    """MDGModifier's connect and disconnect as commands: these are on the undo queue."""

    @staticmethod
    def connect(source: om.MPlug, target: om.MPlug) -> None:
        cmds.connectAttr(source.name(), target.name())

    @staticmethod
    def disconnect(source: om.MPlug, target: om.MPlug) -> None:
        cmds.disconnectAttr(source.name(), target.name())

    def doIt(self) -> None:
        pass


def _empty_cache() -> None:
    """Cached playback takes its frames back for every single connection that changes: 1 s for the 9000 curves of a
    short shot. An empty cache has nothing to take back, and is full again sooner than one with holes (H-MY-58)."""
    try:
        if cmds.evaluator(q=True, name="cache", enable=True):
            cmds.cacheEvaluator(flushCache="destroy")
    except RuntimeError:                          # only slower without it
        pass


def _apply_changes(changes: List[Tuple[om.MObject, tuple]], undoable: bool = False) -> None:
    """All at once: a command per curve took 0.06 ms each."""
    had_time = dict.fromkeys(json.loads(_text(TIME_INPUTS_ATTR) or "null") or [])
    before = list(had_time)
    graph = _ByCommand() if undoable else om.MDGModifier()
    locked = []
    for curve, change in changes:
        fn = om.MFnDependencyNode(curve)
        uid, plug = fn.uuid().asString(), fn.findPlug("input", False)
        if fn.isLocked:                           # locked while it was held: only our connection goes
            locked.append(fn.name())
            cmds.lockNode(fn.name(), lock=False)
        if change[1] is not None:
            graph.disconnect(change[1], plug)
        if change[0] == "hold":
            graph.connect(change[2], plug)
            if change[3]:
                had_time[uid] = None
        elif uid in had_time:
            graph.connect(_plug("time1.outTime"), plug)
            del had_time[uid]
    if len(changes) >= MANY_CHANGES and not undoable:
        _empty_cache()
    try:
        graph.doIt()
    finally:
        if locked:
            cmds.lockNode(locked, lock=True)
    if list(had_time) != before:
        _write(TIME_INPUTS_ATTR, list(had_time))


def _usable(fn: om.MFnDependencyNode) -> Optional[str]:
    """Why this curve cannot be held (None when it can)."""
    if fn.isFromReferencedFile:
        return "reference"
    if fn.isLocked:
        return "locked"
    return None


def project() -> Dict[str, dict]:
    """Make the time curves and their connections match the records (not an undo step; does nothing when they do).
    Returns {character id: {curves, reference, locked, other, held, range, first, marks, missing}} for the panel."""
    state = _state()
    store = stored()
    read = _read_already()
    state["choices"], state["rescan"] = _text(CHOICES_ATTR), False
    warps = _warps()
    plans, info = {}, {}
    if any(core.is_active(store, item) for item in store["characters"]) and not timing.is_set():
        _fix_origin()
    for item in store["characters"]:
        remap = core.remap_of(store, item)
        info[item["id"]] = {"curves": 0, "reference": 0, "locked": 0, "other": 0, "active": False,
                            "missing": [m["name"].split("|")[-1] for m in item["members"] if member_path(m) is None]}
        if remap is not None:
            plan = _plan(item, remap)
            info[item["id"]].update((k, plan[k]) for k in SHOWN_OF_PLAN)
            if core.is_active(store, item) and plan["keys"]:
                plans[item["id"]] = plan
                info[item["id"]]["active"] = True
    curves: Dict[str, dict] = {}
    if store["characters"] or warps:
        roots = _roots(store)
        owners: Dict[tuple, Optional[str]] = {}          # a control has many curves
        found = []                                       # [(curve, _input(), character id or None)]
        for obj in _all_time_curves():
            fn = om.MFnDependencyNode(obj)
            now = _input(fn)
            if not roots and now[0] != "warp":
                continue
            paths = tuple(_driven_paths(obj))
            if paths not in owners:
                owners[paths] = core.owner_of(paths, roots)
            owner = owners[paths]
            if owner is not None:
                reason = _usable(fn)
                if reason == "locked" and now[0] == "warp":
                    reason = None                        # locked while it was held: held until it is turned off
                info[owner][reason or "curves"] += 1
                if reason:
                    continue
            elif fn.isFromReferencedFile or now[0] != "warp":
                continue
            elif not paths and om.MFnDependencyNode(now[1].node()).findPlug(WARP_ATTR, False).asString() in plans:
                continue                                 # its rig is unloaded: held again when it is back
            found.append((obj, now, owner if owner in plans else None))
        state["busy"] = True
        try:
            with _not_recorded_for_undo():
                outputs = {}
                for char_id, plan in plans.items():
                    outputs[char_id] = _plug(_write_warp(char_id, warps.get(char_id), plan["keys"]) + ".output")
                changes = []
                for obj, now, owner in found:
                    change = _change(now, outputs.get(owner))
                    if change == ("other",):
                        info[owner]["other"] += 1
                        info[owner]["curves"] -= 1
                        continue
                    if change:
                        changes.append((obj, change))
                    if owner:
                        uid = om.MFnDependencyNode(obj).uuid().asString()
                        if uid in read:
                            curves[uid] = dict(read[uid], char=owner)
                        else:
                            points, locks = _points(obj)
                            curves[uid] = {"char": owner, "points": points, "locks": locks}
                if changes:
                    _ensure_node()
                    _apply_changes(changes)
        finally:
            state["busy"] = False
    state.update(plans=plans, info=info, curves=curves, unit=om.MTime.uiUnit())
    _tell("changed")
    return info


def _read_already() -> Dict[str, dict]:
    """The curves whose keys are known as they are now: every edit is noted (_edited), so only the others are read
    again. A character with a key on every frame has millions of them."""
    state = _state()
    if state["rescan"] or state["unit"] != om.MTime.uiUnit():
        return {}
    known = dict(state["curves"])
    for handles in state["touched"].values():
        for handle in handles:
            if handle.isValid() and handle.isAlive():
                known.pop(om.MFnDependencyNode(handle.object()).uuid().asString(), None)
    return known


def _fix_origin() -> None:
    """The poses depend on the Origin frame: from here on it is the scene's own, not the playback start."""
    from . import service
    kept = list(timing.listeners)
    del timing.listeners[:]                       # project() is running
    try:
        value = timing.origin()
        service.set_time_origin(value)
        service.announce("timing", value)
    finally:
        timing.listeners[:] = kept


def shown_frame(char_id: str, frame: Optional[float] = None) -> Optional[float]:
    """The frame whose pose the character shows now (None: its timing is off or has no layer)."""
    plan = _state()["plans"].get(char_id)
    if plan is None:
        return None
    frame = cmds.currentTime(q=True) if frame is None else frame
    if not plan["cover"][0] <= frame <= plan["cover"][1]:
        return None
    return core.shown_frame(plan["keys"], frame)


# ---- a key set at a held frame goes to the frame shown there --------------------------------------------------
def _edited(objs, _data=None) -> None:
    """Anim curves were edited. Only noted here: changing keys inside this callback broke the undo queue and
    crashed Maya 2023 now and then."""
    state = _state()
    if state["busy"]:
        return
    if _reading_file():
        state["rescan"] = True
        return _later()
    try:
        frame = None
        if not (om.MGlobal.isUndoing() or om.MGlobal.isRedoing()):
            frame = round(oma.MAnimControl.currentTime().asUnits(om.MTime.uiUnit()), 4)
        for obj in objs:
            _touch(state, obj, frame)
        _later()
    except Exception as exc:
        print("SyncBridge: koma: %s" % exc)


def _touch(state: dict, obj: om.MObject, frame: Optional[float]) -> None:
    """Each curve once per frame: a drag in the Graph Editor reports the same ones over and over."""
    handle = om.MObjectHandle(obj)
    same = state["touched"].setdefault((handle.hashCode(), frame), [])
    if not any(handle == h for h in same):
        same.append(handle)


def _added(obj, _data=None) -> None:
    """A new anim curve: a first key, or one brought back by undo."""
    state = _state()
    if state["busy"]:
        return
    if _reading_file():
        state["rescan"] = True                    # an import or a reference: all at once
    else:
        _touch(state, obj, None)
    _later()


def _later() -> None:
    """flush() once Maya is idle, a burst of edits once. (mayapy has no idle: the caller flushes.)"""
    state = _state()
    if state["pending"] or cmds.about(batch=True):
        return
    state["pending"] = True
    maya.utils.executeDeferred(flush)


def _dragging() -> bool:
    if cmds.about(batch=True):
        return False
    qt = _qt()
    return qt[1].QApplication.mouseButtons() != qt[0].Qt.NoButton


def _qt():
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError:
        from PySide2 import QtCore, QtWidgets
    return QtCore, QtWidgets


def flush() -> List[dict]:
    """After edits: new curves of the characters are held too, and keys set at a held frame move to the frame
    whose pose is shown there. Returns the moves (for tests)."""
    state = _state()
    state["pending"] = False
    moves: List[dict] = []
    try:
        if not state["touched"] and not state["rescan"]:
            return moves
        if _dragging():                           # e.g. keys dragged in the Graph Editor: wait for the end
            state["pending"] = True
            _qt()[0].QTimer.singleShot(50, flush)
            return moves
        touched, state["touched"] = state["touched"], {}
        if state["plans"]:
            moves = _follow(touched)
        if state["rescan"] or _text(CHOICES_ATTR) != (state["choices"] or ""):
            project()
    except Exception as exc:                      # never break the user's keying
        state["rescan"] = True                    # what was noted is lost: read everything the next time
        cmds.warning(u"SyncBridge（キャラのコマ割り）: %s" % exc)
    if moves:
        _tell("keys", {"moves": moves})
    return moves


def _follow(touched: dict) -> List[dict]:
    state, hold = _state(), koma_hold.enabled()
    frames: Dict[str, set] = {}
    alive: Dict[str, om.MObject] = {}
    for handle, frame in [(h, key[1]) for key, handles in touched.items() for h in handles]:
        if not handle.isValid() or not handle.isAlive():
            continue
        obj = handle.object()
        fn = om.MFnDependencyNode(obj)
        if fn.typeName not in TIME_CURVES:
            continue
        uid = fn.uuid().asString()
        alive[uid] = obj
        frames.setdefault(uid, set())
        if frame is not None:
            frames[uid].add(frame)
    roots, outputs, changes, moves = None, {}, [], []
    for uid, obj in alive.items():
        fn = om.MFnDependencyNode(obj)
        known = state["curves"].get(uid)
        if known is None:                         # a new curve: a character's?
            if roots is None:
                roots, outputs = _roots(stored()), dict((i, _plug(n + ".output")) for i, n in _warps().items())
            owner = core.owner_of(_driven_paths(obj), roots)
            if owner not in state["plans"] or _usable(fn):
                owner = None
            change = _change(_input(fn), outputs.get(owner))
            if change and change != ("other",):
                changes.append((obj, change))
            if owner is None or change == ("other",):
                continue
            known = state["curves"][uid] = {"char": owner, "points": [], "locks": []}
            state["info"][owner]["curves"] += 1
        points, locks = _points(obj)
        plan = state["plans"][known["char"]]
        looked = []
        for frame in frames[uid]:
            if plan["cover"][0] <= frame <= plan["cover"][1]:
                shown = core.shown_frame(plan["keys"], frame)
                if abs(shown - frame) > core.TIME_TOL or (hold and shown in plan["pictures"]):
                    looked.append(frame)
        for frame, moved in core.moved_keys(known["points"], points, looked):
            shown = core.shown_frame(plan["keys"], frame)
            moves.append({"char": known["char"], "curve": fn.name(), "uid": uid, "frame": frame, "to": shown,
                          "value": _ui_value(fn.typeName, moved["value"]),
                          "had": None if moved["had"] is None else _ui_value(fn.typeName, moved["had"]),
                          "keyed": any(abs(t - shown) <= core.TIME_TOL for t, _v in points),
                          "unlock": _was_unlocked(known, frame),
                          # (nothing is known of the poses of a channel before its first key)
                          "pictures": plan["pictures"] if hold and known["points"] and shown in plan["pictures"] else None})
        known["points"], known["locks"] = points, locks
    state["busy"] = True
    try:
        if changes:
            _ensure_node()
            with _not_recorded_for_undo():
                _apply_changes(changes)
        plain, held = koma_hold.find_work(moves) if hold else (moves, [])
        moves = plain + held
        if moves:
            cmds.undoInfo(openChunk=True, chunkName=FOLLOW_CHUNK)
            try:
                _move_keys(plain)
                koma_hold.move_keys(held)
            finally:
                cmds.undoInfo(closeChunk=True)
            for move in moves:
                known = state["curves"][move["uid"]]
                known["points"], known["locks"] = _points(alive[move["uid"]])
    finally:
        state["busy"] = False
    return moves


def _was_unlocked(known: dict, frame: float) -> bool:
    """The key at `frame` had free tangents before the edit (setKeyframe on a key locks them)."""
    return any(abs(t - frame) <= core.TIME_TOL and not locked
               for (t, _v), locked in zip(known["points"], known["locks"]))


def _move_keys(moves: List[dict]) -> None:
    for m in moves:
        curve, at, to = m["curve"], (m["frame"], m["frame"]), (m["to"], m["to"])
        if m["keyed"]:                            # its tangents stay as they are
            cmds.keyframe(curve, edit=True, time=to, valueChange=m["value"])
        else:
            cmds.setKeyframe(curve, time=m["to"], value=m["value"])
        if m["had"] is None:
            koma_hold.cut_key(curve, m["frame"])
        else:                                     # the key hidden at this frame gets its own pose back
            cmds.keyframe(curve, edit=True, time=at, valueChange=m["had"])
            if m["unlock"]:
                cmds.keyTangent(curve, edit=True, time=at, lock=False)


# ---- undo, scenes, ranges ---------------------------------------------------------------------------------
def _after_undo(redo: bool = False) -> None:
    """The user's key and our move of it are two steps on the queue: the second goes with the first, so that one
    Ctrl+Z undoes what the user did."""
    try:
        if cmds.undoInfo(q=True, redoName=True) == FOLLOW_CHUNK:
            cmds.redo() if redo else cmds.undo()
    except RuntimeError:                          # nothing left on the queue
        pass
    if _text(CHOICES_ATTR) != (_state()["choices"] or ""):
        project()


def _after_redo() -> None:
    _after_undo(redo=True)


def _on_scene(opened: bool = True) -> None:
    """Another scene: its records; time curves nobody uses go (the undo queue is empty when one was just opened)."""
    state = _state()
    state.update(touched={}, rescan=False, choices=None, plans={}, info={}, curves={}, prints={}, errors={},
                 tried=None, next=0.0)
    store = stored()
    for key, remap in store["remaps"].items():
        if "keys" in remap:                       # read by 0.1.22: once more, for the keys (D-58)
            state["prints"][key] = remap.get("print")
    ids = [item["id"] for item in store["characters"]]
    unused = [node for char_id, node in _warps().items() if char_id not in ids] + _all_warps(OLD_WARP_TYPE)
    project()
    if unused and opened:
        with _not_recorded_for_undo():
            cmds.delete(unused)


def _on_reference(*_args) -> None:
    """A reference was loaded or unloaded, or a file imported."""
    _state()["rescan"] = True
    _later()


def _on_time_unit() -> None:
    if exists():
        project()


def refresh() -> None:
    """The range or the Origin frame changed: only the time curves, not a new look at the scene's curves."""
    state = _state()
    if not state["info"]:
        return
    store = stored()
    warps = _warps()
    state["busy"] = True
    try:
        with _not_recorded_for_undo():
            for item in store["characters"]:
                old, remap = state["plans"].get(item["id"]), core.remap_of(store, item)
                if remap is None or item["id"] not in state["info"]:
                    continue
                plan = _plan(item, remap)
                state["info"][item["id"]].update((k, plan[k]) for k in SHOWN_OF_PLAN)
                if old is None:                   # turned off: only its markers and numbers
                    continue
                state["plans"][item["id"]] = plan
                if plan["keys"] != old["keys"]:
                    _write_warp(item["id"], warps.get(item["id"]), plan["keys"])
    finally:
        state["busy"] = False
    _tell("changed")


def unwatch() -> None:
    state = _state()
    for cid in state["callbacks"]:
        try:
            om.MMessage.removeCallback(cid)
        except RuntimeError:
            pass
    for job in state["jobs"]:
        if job is not None and cmds.scriptJob(exists=job):
            cmds.scriptJob(kill=job, force=True)
    if state["timer"] is not None:
        try:
            state["timer"].stop()
            state["timer"].deleteLater()
        except RuntimeError:                      # deleted by Qt
            pass
    state.update(callbacks=[], jobs=[], timer=None, pending=False)
    if refresh in timing.listeners:
        timing.listeners.remove(refresh)
    from . import koma_markers
    if koma_markers.on_koma in listeners:
        listeners.remove(koma_markers.on_koma)


def watch() -> None:
    """Follow the user's edits and AE (again: after a reload of the modules)."""
    state = _complete_state()
    unwatch()
    state["callbacks"] = [oma.MAnimMessage.addAnimCurveEditedCallback(_edited),
                          om.MDGMessage.addNodeAddedCallback(_added, "animCurve")]
    state["callbacks"] += [om.MSceneMessage.addCallback(kind, _on_reference) for kind in (
        om.MSceneMessage.kAfterLoadReference, om.MSceneMessage.kAfterUnloadReference, om.MSceneMessage.kAfterImport)]
    timing.listeners.append(refresh)
    from . import koma_markers
    listeners.append(koma_markers.on_koma)
    if not cmds.about(batch=True):
        for event, fn in (("Undo", _after_undo), ("Redo", _after_redo), ("SceneOpened", _on_scene),
                          ("NewSceneOpened", _on_scene), ("timeUnitChanged", _on_time_unit),
                          ("playbackRangeChanged", refresh), ("playbackRangeSliderChanged", refresh),
                          ("SelectionChanged", koma_markers.on_selection)):
            state["jobs"].append(cmds.scriptJob(event=[event, fn]))
        timer = _qt()[0].QTimer()
        timer.setInterval(TICK_MS)
        timer.timeout.connect(tick)
        timer.start()
        state["timer"] = timer
    _on_scene(opened=False)


# ---- AE ------------------------------------------------------------------------------------------------------
def following() -> bool:
    return bool(cmds.optionVar(q=VAR_FOLLOW)) if cmds.optionVar(exists=VAR_FOLLOW) else True


def set_following(enabled: bool) -> None:
    cmds.optionVar(intValue=(VAR_FOLLOW, int(bool(enabled))))
    _state()["next"] = 0.0


def ae_connected() -> bool:
    from . import service
    return service.is_connected() and any(p["app"] == "ae" for p in service.peers())


def tick() -> None:
    """From the timer: read AE again when it is time (never while playing or dragging)."""
    state = _state()
    try:
        now = time.monotonic()
        if (not following() or now < state["next"] or (state["asked"] and now - state["asked"] < ASK_LIMIT)
                or not exists() or not ae_connected() or oma.MAnimControl.isPlaying() or _dragging()):
            return
        if stored()["characters"]:
            ask()
    except Exception as exc:
        state["next"] = time.monotonic() + ASK_LIMIT
        print("SyncBridge: koma: %s" % exc)


def _waiting(store: dict, candidates: List[dict]) -> Optional[tuple]:
    """The characters without a layer and the layers to choose from; None when no character waits."""
    names = [(c["id"], c["name"], len(c["members"])) for c in store["characters"]
             if not c.get("link") and c.get("link_by") != "manual"]
    return (tuple(names), tuple((c["layer_id"], c["layer"]) for c in candidates)) if names else None


def ask(manual: bool = False, done: Optional[Callable[[dict], None]] = None, focus: bool = False) -> None:
    """Ask AE for the Time Remaps of the linked layers and the layers of its open comp. manual: the user's button
    (everything is read again); otherwise only what changed in AE since the last answer is applied, so an undo
    in Maya is not overridden, and while not following only layers never read before.
    focus: the user is waiting for the comp's layers. While a panel of AE has the focus (ours, after "connect"), AE
    names no comp until its viewer is made active; the timer does this once only, for characters without a layer."""
    from . import service
    state = _state()
    store = stored()
    links = {}
    for item in store["characters"]:
        if item.get("link") and (manual or following() or core.remap_of(store, item) is None):
            links.setdefault(core.link_key(item["link"]), item["link"])
    waiting = _waiting(store, state["candidates"])
    if waiting is not None and state["comp"] is None and waiting != state["focused"]:
        state["focused"], focus = waiting, True
    query = {"list": True, "prints": waiting is not None and (manual or waiting != state["tried"]),
             "focus": manual or focus,
             "layers": [dict(link, print=None if manual else state["prints"].get(key)) for key, link in links.items()]}
    started = time.monotonic()

    def answered(reply: dict) -> None:
        now = time.monotonic()
        state["asked"], state["next"] = 0.0, now + max(FOLLOW_SECONDS, 8 * (now - started))
        result = _answered(reply, list(links), manual, query["prints"])
        if done:
            done(result)
    service.request_ae_remaps(query, answered)
    state["asked"] = started


def _answered(reply: dict, keys: List[tuple], manual: bool, prints: bool) -> dict:
    """Take AE's answer in. {"updated": [names], "linked": [names], "error": text or None}"""
    state = _state()
    result = {"updated": [], "linked": [], "error": None}
    if reply["kind"] == "error":
        result["error"] = state["ask_error"] = reply["data"].get("message")
        _tell("changed")
        return result
    state["ask_error"] = None
    data = reply["data"]
    store = stored()
    changed = False
    before = json.dumps([core.dump_store(store), core.dump_remaps(store)], sort_keys=True)
    if data.get("comp") is not None:              # None: no comp is active in AE; the last list stays
        state.update(comp=data["comp"], candidates=data.get("candidates") or [], others=data.get("others") or 0)
    for key, remap in zip(keys, data["remaps"]):
        if remap.get("error"):
            state["errors"][key] = remap.get("message") or remap["error"]
            continue
        changed = state["errors"].pop(key, None) is not None or changed
        state["prints"][key] = remap.get("print")
        if remap.get("unchanged"):
            continue
        reading = core.reading(remap)
        link = {"comp_id": remap["comp_id"], "comp": remap["comp_name"], "layer_id": remap["layer_id"],
                "layer": remap["layer"]}
        old = store["remaps"].get(key)
        if old and old["source"] == reading["source"] and old.get("first_from"):
            reading["first_from"] = old["first_from"]
        else:
            reading["first_from"] = core.first_from(reading, timing.origin(), scene_range())
        if old and old != reading:                # the first reading of a layer is not news
            result["updated"] += [c["name"] for c in store["characters"] if core.link_key(c.get("link")) == key]
        for item in store["characters"]:          # renamed in AE, or found by its names in another project
            if core.link_key(item.get("link")) == key:
                item["link"] = dict(link)
        store["remaps"][core.link_key(link)] = reading
        state["prints"][core.link_key(link)] = remap.get("print")
    if prints and data.get("comp") is not None:
        for char_id, layer in core.find_links(store["characters"], state["candidates"]).items():
            item = core.character(store, char_id)
            item.update(link={k: layer[k] for k in ("comp_id", "comp", "layer_id", "layer")}, link_by="auto")
            result["linked"].append(item["name"])
        state["tried"] = _waiting(store, state["candidates"])
    if json.dumps([core.dump_store(store), core.dump_remaps(store)], sort_keys=True) != before:
        _save_quietly(store)
    else:
        _tell("changed")
    if result["linked"]:
        state["next"] = 0.0
        ask(manual=manual)                        # read the layers just found
    if result["updated"] or result["linked"]:
        _tell("note", dict(result, manual=manual))
    return result


# ---- the delivery cleanup (D-47) --------------------------------------------------------------------------------
def scene_nodes() -> List[str]:
    """Our nodes: deleted together in one undoable step after release()."""
    return ([DATA_NODE] if exists() else []) + sorted(_all_warps(WARP_TYPE) + _all_warps(OLD_WARP_TYPE))


def release() -> int:
    """Disconnect every time curve, undoable (inside the cleanup's chunk): the curves play their own keys again.
    Returns how many curves were held."""
    changes = []
    for obj in _all_time_curves():
        fn = om.MFnDependencyNode(obj)
        kind, source = _input(fn)
        if kind == "warp" and not fn.isFromReferencedFile:
            changes.append((obj, ("free", source)))
    state = _state()
    state["busy"] = True
    try:
        _apply_changes(changes, undoable=True)
    finally:
        state["busy"] = False
    state.update(plans={}, info={}, curves={}, touched={}, choices=None)     # None: made again after an undo
    maya.utils.executeDeferred(_tell, "changed")
    return len(changes)
