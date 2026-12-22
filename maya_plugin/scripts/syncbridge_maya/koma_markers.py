"""The Time Remap keys of the character being worked on, as Time Slider bookmarks (D-58).

    enabled() / set_enabled(on)      the user's choice, kept in Maya's preferences
    update()                         the selection or the characters' timing changed (called by koma.watch)
    clear()                          take the bookmarks away

The character is the one the selected control belongs to (the last selected one, when there are several); nothing
of a character selected: no bookmarks. A bookmark is at the frame from which the key's picture is seen.

Display only: not in the undo queue, not saved, and the scene does not count as changed because something was
selected. The markers sent from AE (key_markers, D-18) and those made in Maya (maya_markers, D-55) are left alone.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from maya import cmds
from maya.api import OpenMaya as om

from syncbridge.core import koma as core

from . import comp_guide

TAG_ATTR = "syncBridgeCharacterKey"      # on our bookmarks
BOOKMARK_PLUGIN = "timeSliderBookmark"
BOOKMARK_COLOR = (0.45, 0.9, 0.4)        # green: AE's markers are orange, Maya's cyan
VAR_ENABLED = "syncBridgeKomaMarkers"


def enabled() -> bool:
    return bool(cmds.optionVar(q=VAR_ENABLED)) if cmds.optionVar(exists=VAR_ENABLED) else True


def set_enabled(on: bool) -> None:
    cmds.optionVar(intValue=(VAR_ENABLED, int(bool(on))))
    update()


def our_bookmarks() -> List[str]:
    return cmds.ls("*." + TAG_ATTR, objectsOnly=True) or []


def selected_character() -> Optional[str]:
    """The id of the character that the last selected of its objects belongs to."""
    from . import koma
    if not koma.exists():
        return None
    selected = cmds.ls(selection=True, long=True, objectsOnly=True) or []
    if not selected:
        return None
    roots = koma._roots(koma.stored())
    for path in reversed(selected):
        owner = core.owner_of([path], roots)
        if owner is not None:
            return owner
    return None


def wanted() -> List[Tuple[float, str]]:
    """[(frame, name)] of the bookmarks for the present selection."""
    from . import koma
    char_id = selected_character() if enabled() else None
    if char_id is None:
        return []
    marks = (koma._state()["info"].get(char_id) or {}).get("marks") or []
    name = core.character(koma.stored(), char_id)["name"]
    return [(float(frame), core.key_label(name, index, len(marks), shown))
            for index, (frame, shown) in enumerate(marks, 1)]


def _shown(nodes: List[str]) -> List[Tuple[float, str]]:
    return sorted((cmds.getAttr(n + ".timeRangeStart"), cmds.getAttr(n + ".name")) for n in nodes)


def _make(marks: List[Tuple[float, str]]) -> None:
    """Maya's bookmark plug-in goes through all bookmarks each time one is added, deleted or has one attribute
    changed: 240 of them took a second with setAttr. So each is complete before the graph hears of it (H-MY-60)."""
    graph, unit = om.MDGModifier(), om.MTime.uiUnit()
    for frame, name in marks:
        fn = om.MFnDependencyNode(graph.createNode("timeSliderBookmark"))
        fn.setName("syncBridgeCharacterKey1")
        fn.setDoNotWrite(True)
        fn.addAttribute(om.MFnNumericAttribute().create(TAG_ATTR, TAG_ATTR, om.MFnNumericData.kBoolean, True))
        fn.findPlug("name", False).setString(name)
        color = fn.findPlug("color", False)
        for index, value in enumerate(BOOKMARK_COLOR):
            color.child(index).setFloat(value)
        for attr in ("timeRangeStart", "timeRangeStop"):
            fn.findPlug(attr, False).setMTime(om.MTime(frame, unit))
    graph.doIt()


def update() -> None:
    marks, stale = wanted(), []
    for node in our_bookmarks():
        shown = _shown([node])[0]
        if shown in marks:
            marks.remove(shown)
        else:
            stale.append(node)
    if not marks and not stale:
        return
    if marks and not cmds.pluginInfo(BOOKMARK_PLUGIN, q=True, loaded=True):
        cmds.loadPlugin(BOOKMARK_PLUGIN, quiet=True)
    unchanged = not cmds.file(q=True, modified=True)
    with comp_guide._not_recorded_for_undo():
        if stale:
            cmds.delete(stale)
        if marks:
            _make(marks)
    if unchanged:
        cmds.file(modified=False)


def clear() -> None:
    nodes = our_bookmarks()
    if nodes:
        with comp_guide._not_recorded_for_undo():
            cmds.delete(nodes)


def on_selection() -> None:
    try:
        update()
    except Exception as exc:                      # a selection must never end in an error dialog
        cmds.warning(u"SyncBridge（リマップのキー位置）: %s" % exc)


def on_koma(event: str, _data: dict) -> None:
    """From koma's listeners: the list or a timing changed."""
    if event == "changed":
        on_selection()
