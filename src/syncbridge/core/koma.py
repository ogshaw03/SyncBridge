"""Which frame's pose each character shows, from the Time Remap of its AE layer (D-57).

The UI calls it "キャラのコマ割り". AE holds a render on twos or threes with Time Remap; in Maya each
character gets the same timing: when AE shows the render of frame 2 at frame 3, Maya shows the pose of
frame 2 at frame 3, and a key set at frame 3 goes to frame 2.

The store kept in the Maya scene (syncbridge_maya.koma), in two parts: what the user chose (undoable) ...

    {"schema_version": 1, "enabled": true,
     "characters": [{
        "id": "kc-1a2b...", "name": "charaA", "enabled": true,
        "members": [{"name": "|charaA_rig", "uuid": "..."}],        each one with everything under it
        "link": {"comp_id": 12, "comp": "c010", "layer_id": 345, "layer": "charaA_cel"} or null,
        "link_by": "auto" | "manual" | null,                        a manual choice (also "none") is never replaced
        "first_frame": 1 or null}]}        Maya frame of the source's first picture (null = first_frame())

... and the last reading of each linked AE layer, so that the scene needs no AE (AE's state: not undoable):

    [{"link": {...}, "remap": reading}]    in memory: store["remaps"] = {link_key(link): reading}

A reading:

    {"comp_fps": 24.0, "comp_frame_duration": 0.0416, "duration": 5.0,
     "runs": [[0, 0.0], [2, 0.0833]],      comp frame -> source seconds (Time Remap value), from there on
     "count": 120,                         comp frames
     "keys": [0.0, 0.0833],                comp seconds of the Time Remap's keys (None: it has an expression, D-61;
                                           missing: read by 0.1.22 or before)
     "source": {"name", "kind", "fps", "first_number", "duration", "loop"},
     "first_from": "file" | "origin",      what the first picture's Maya frame is taken from
     "print": "..."}                       changes when the Time Remap changes in AE

Pure functions, standard library only.
"""
from __future__ import annotations

import math
import re
import unicodedata
import uuid
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .timebase import FrameRate

SCHEMA_VERSION = 1
# A picture is on screen from its own time on; float noise just below it still counts (H-AE-38).
FRAME_EPS = 1e-3
AFTER_FRAME = 1e-6                       # seconds: the JSX reads a frame's value this much after its time (H-AE-38)
TIME_TOL = 1e-3            # frames: two key times are the same
VALUE_TOL = 1e-6


# -- the store ------------------------------------------------------------------------------------------
def empty_store() -> dict:
    return {"enabled": True, "characters": [], "remaps": {}}


def load_store(data: Optional[dict], remaps: Optional[list] = None) -> dict:
    """The store from the scene's JSON; unknown keys are kept, missing ones get their defaults."""
    data = dict(data or {})
    if int(data.get("schema_version", SCHEMA_VERSION)) > SCHEMA_VERSION:
        raise ValueError(u"このシーンのコマ割りは、新しい版の SyncBridge で作られています。SyncBridge を更新してください。")
    store = {"enabled": bool(data.get("enabled", True)), "characters": [],
             "remaps": dict((link_key(r["link"]), r["remap"]) for r in remaps or [])}
    for item in data.get("characters") or []:
        base = new_character(item.get("name") or "", [])
        base.update(item)
        base["members"] = [dict(m) for m in item.get("members") or []]
        store["characters"].append(base)
    return store


def dump_store(store: dict) -> dict:
    """What the user chose."""
    return {"schema_version": SCHEMA_VERSION, "enabled": bool(store["enabled"]),
            "characters": list(store["characters"])}


def dump_remaps(store: dict) -> list:
    """The readings of the layers in use."""
    out, seen = [], set()
    for item in store["characters"]:
        key = link_key(item.get("link"))
        if key in store["remaps"] and key not in seen:
            seen.add(key)
            out.append({"link": dict(item["link"]), "remap": store["remaps"][key]})
    return out


def new_character(name: str, members: List[dict]) -> dict:
    return {"id": "kc-" + uuid.uuid4().hex[:12], "name": name, "enabled": True, "members": list(members),
            "link": None, "link_by": None, "first_frame": None}


def character(store: dict, char_id: Optional[str]) -> Optional[dict]:
    for item in store["characters"]:
        if item["id"] == char_id:
            return item
    return None


def unique_name(name: str, taken: Iterable[str]) -> str:
    taken = set(taken)
    if name not in taken:
        return name
    number = 2
    while "%s (%d)" % (name, number) in taken:
        number += 1
    return "%s (%d)" % (name, number)


def link_key(link: Optional[dict]) -> Optional[tuple]:
    """Identifies the AE layer of a link: by ids, else by names (a comp made again in AE)."""
    if not link:
        return None
    if link.get("layer_id") is not None and link.get("comp_id") is not None:
        return ("id", int(link["comp_id"]), int(link["layer_id"]))
    return ("name", link.get("comp"), link.get("layer"))


def remap_of(store: dict, item: dict) -> Optional[dict]:
    """The last reading of the character's AE layer."""
    return store["remaps"].get(link_key(item.get("link")))


def is_active(store: dict, item: dict) -> bool:
    """The character's poses are held now."""
    return bool(store["enabled"] and item["enabled"] and remap_of(store, item))


# -- members --------------------------------------------------------------------------------------------
def owner_of(paths: Sequence[str], roots: Sequence[Tuple[str, str]]) -> Optional[str]:
    """The character that a node belongs to: roots = [(member full path, character id)]; the member nearest
    to the node wins, so a prop under a character's top node can have its own row."""
    best, found = -1, None
    for path in paths:
        for root, char_id in roots:
            if (path == root or path.startswith(root + "|")) and len(root) > best:
                best, found = len(root), char_id
    return found


# -- the reading of an AE layer ---------------------------------------------------------------------------
def first_number(file_name: Optional[str]) -> Optional[int]:
    """The frame number in a sequence's file name: "charaA.0001.png" -> 1 (None without a number)."""
    if not file_name:
        return None
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", file_name)
    found = re.findall(r"\d+", stem)
    if not found or not re.search(r"\d+$", stem):
        return None
    return int(found[-1])


def reading(data: dict) -> dict:
    """The stored reading from the AE panel's answer for one layer
    ({comp: {frameRate, frameDuration, duration}, source: {...}, values: [source seconds per comp frame],
    keys: [comp seconds] or None with an expression, print})."""
    comp, source = data["comp"], dict(data.get("source") or {})
    values = [float(v) for v in data["values"]]
    if not values:
        raise ValueError(u"レイヤー「%s」のタイムリマップを読めませんでした。" % (data.get("layer") or ""))
    runs: List[list] = []
    for index, value in enumerate(values):
        if not runs or abs(value - runs[-1][1]) > 1e-9:
            runs.append([index, value])
    kind = source.get("kind")
    out = {"comp_fps": float(comp["frameRate"]), "comp_frame_duration": comp.get("frameDuration"),
           "duration": float(comp["duration"]), "runs": runs, "count": len(values),
           "source": {"name": source.get("name"), "kind": kind, "fps": source.get("frameRate"),
                      "first_number": first_number(source.get("file")) if kind == "sequence" else None,
                      "duration": source.get("duration"), "loop": source.get("loop")},
           "print": data.get("print")}
    if "keys" in data:                        # an AE panel of 0.1.22 does not tell them
        out["keys"] = None if data["keys"] is None else [float(t) for t in data["keys"]]
    return out


def _value_at(runs: List[list], index: int) -> float:
    low, high = 0, len(runs) - 1
    while low < high:
        middle = (low + high + 1) // 2
        if runs[middle][0] <= index:
            low = middle
        else:
            high = middle - 1
    return runs[low][1]


def source_index(remap: dict, comp_frame: int) -> int:
    """The number (from 0) of the source picture AE shows at this comp frame."""
    source = remap["source"]
    rate = float(FrameRate.from_ae(source["fps"]).fraction) if source.get("fps") else remap["comp_fps"]
    index = int(math.floor(_value_at(remap["runs"], comp_frame) * rate + FRAME_EPS))
    loop, duration = source.get("loop") or 1, source.get("duration")
    if loop > 1 and duration:
        pictures = int(round(duration * rate / loop))
        if pictures > 0:
            index %= pictures
    return index


def first_from(remap: dict, origin: float, scene_range: Tuple[float, float]) -> str:
    """Where the Maya frame of the source's first picture comes from: "file" | "origin".

    A sequence's own numbers are Maya's frames as long as they fit the scene; renumbered renders, movies and
    precomps start at the Origin frame (AE's comp time 0). Decided when a source is read first and kept in the
    reading: the poses must not move because the scene's range was changed later."""
    number = remap["source"].get("first_number")
    if number is not None and (number == int(round(origin)) or scene_range[0] <= number <= scene_range[1]):
        return "file"
    return "origin"


def first_frame(remap: dict, origin: float) -> int:
    """The Maya frame of the source's first picture, unless the user set one."""
    if remap.get("first_from") == "file":
        return int(remap["source"]["first_number"])
    return int(round(origin))


def _rates(remap: dict, maya_fps) -> Tuple[float, float]:
    """(Maya's frame rate, the comp's)"""
    return (float(FrameRate(maya_fps).fraction),
            float(FrameRate.from_ae(remap["comp_fps"], remap.get("comp_frame_duration")).fraction))


def frame_map(remap: dict, maya_fps, origin: float, first_frame: int) -> List[Tuple[int, int]]:
    """[(Maya frame, Maya frame whose pose is shown)] over the AE comp."""
    maya, comp = _rates(remap, maya_fps)
    source = remap["source"]
    pictures = source.get("kind") == "sequence"        # its pictures are Maya frames one by one, at any rate
    rate = float(FrameRate.from_ae(source["fps"]).fraction) if source.get("fps") else comp
    out = []
    frame = int(math.ceil(origin - 1e-6))
    while True:
        index = int(math.floor((frame - origin) / maya * comp + FRAME_EPS))
        if index >= remap["count"]:
            break
        shown = source_index(remap, max(index, 0))
        if not pictures:
            shown = int(math.floor(shown / rate * maya + FRAME_EPS))
        out.append((frame, first_frame + shown))
        frame += 1
    return out


def warp_keys(frames: List[Tuple[int, int]], cover: Tuple[float, float]) -> List[Tuple[int, int]]:
    """The step keys [(frame, shown frame)] of the character's curve. Outside AE's comp the poses stay where they
    are, one key per frame over `cover` (a sloped key would be off by a tick, and stepped keys would show the
    frame before)."""
    if not frames:
        return []
    first, last = frames[0][0], frames[-1][0]
    full = [(f, f) for f in range(int(math.floor(cover[0])), first)]
    full += frames
    full += [(f, f) for f in range(last + 1, int(math.ceil(cover[1])) + 1)]
    out: List[Tuple[int, int]] = []
    for frame, shown in full:
        if not out or out[-1][1] != shown:
            out.append((frame, shown))
    return out


def shown_frame(keys: Sequence[Tuple[float, float]], frame: float) -> float:
    """The frame whose pose is shown at `frame` (step keys)."""
    if not keys:
        return frame
    found = keys[0][1]
    for at, shown in keys:
        if at > frame + 1e-6:
            break
        found = shown
    return found


def key_frames(remap: dict, maya_fps, origin: float, frames: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    """[(Maya frame, Maya frame whose pose is shown)] of the Time Remap's keys; frames = frame_map()'s.

    A key between two frames counts from the next one, the first that shows its picture; keys outside the comp are
    never seen. Without the keys (an expression moves the pictures away from them, D-61, or an older reading): where
    the picture changes."""
    if remap.get("keys") is None:
        return [pair for index, pair in enumerate(frames) if not index or pair[1] != frames[index - 1][1]]
    maya, comp = _rates(remap, maya_fps)
    at = [int(math.ceil((seconds - AFTER_FRAME) * comp)) for seconds in remap["keys"]]
    shown = dict(frames)
    found = set(int(math.ceil(origin + (index - FRAME_EPS) * maya / comp)) for index in at)
    return [(frame, shown[frame]) for frame in sorted(found) if frame in shown]


def key_label(name: str, index: int, count: int, shown: float) -> str:
    """The name of a key's bookmark on the Time Slider: 'charaA キー 3/8  使い 2F'."""
    return u"%s キー %d/%d  使い %dF" % (name, index, count, shown)


def pictures(frames: List[Tuple[int, int]]) -> List[int]:
    """The frames whose poses are seen in AE's comp."""
    return sorted(set(shown for _frame, shown in frames))


def neighbours(numbers: Sequence[int], shown: float) -> Tuple[Optional[int], Optional[int]]:
    """The pictures next to this one: (before, after), None at the ends."""
    before = [n for n in numbers if n < shown - TIME_TOL]
    after = [n for n in numbers if n > shown + TIME_TOL]
    return (before[-1] if before else None, after[0] if after else None)


def any_between(numbers: Sequence[int], low: float, high: float) -> bool:
    return any(low + TIME_TOL < n < high - TIME_TOL for n in numbers)


def held_frames(frames: List[Tuple[int, int]]) -> int:
    """On how many frames another frame's pose is shown."""
    return sum(1 for frame, shown in frames if frame != shown)


# -- a key set at a held frame ------------------------------------------------------------------------------
def moved_key(before: Sequence[Tuple[float, float]], after: Sequence[Tuple[float, float]],
              frame: float, tolerance: float = VALUE_TOL) -> Optional[dict]:
    """Was this curve's change "the pose was keyed at `frame`"? {"value", "had": the value the key had before,
    None when there was no key} or None: a deletion, several keys at once (a bake, keys moved or scaled in
    the Graph Editor) or no change stays as it is."""
    def split(points):
        here, rest = None, []
        for at, value in points:
            if abs(at - frame) <= TIME_TOL:
                here = value
            else:
                rest.append((at, value))
        return here, rest
    old, old_rest = split(before)
    new, new_rest = split(after)
    if new is None or len(old_rest) != len(new_rest):
        return None
    for (t0, v0), (t1, v1) in zip(old_rest, new_rest):
        if abs(t0 - t1) > TIME_TOL or abs(v0 - v1) > tolerance:
            return None
    if old is not None and abs(new - old) <= tolerance:
        return None
    return {"value": new, "had": old}


def moved_keys(before: Sequence[Tuple[float, float]], after: Sequence[Tuple[float, float]],
               frames: Iterable[float], tolerance: float = VALUE_TOL) -> List[Tuple[float, dict]]:
    """[(frame, moved_key)] when poses were keyed at several frames before Maya was idle."""
    frames = sorted(set(frames))

    def at(points, chosen):
        return [p for p in points if any(abs(p[0] - f) <= TIME_TOL for f in chosen)]
    out = []
    for frame in frames:
        others = [f for f in frames if abs(f - frame) > TIME_TOL]
        only = sorted([p for p in after if p not in at(after, others)] + at(before, others))
        found = moved_key(before, only, frame, tolerance)
        if found is not None:
            out.append((frame, found))
    return out


# -- finding the AE layer of a character by name --------------------------------------------------------------
_NOISE = set(u"""
rig rigs rigrn rn grp group all top root geo geom model mdl char chr ch character characters ctrl ctl controls
main master world global null loc ref high hi low lo proxy anim set node offset
cel cell layer lyr comp precomp cmp beauty bty rgb rgba col color line sen paint shadow sdw kage mask matte alpha
ao spec spc diff diffuse nml normal depth z id crypto render masterlayer defaultrenderlayer body
png jpg jpeg tif tiff exr dpx tga psd mov mp4 avi
キャラ キャラクター セル レイヤー 影 線 色 塗り 合成 マスク
""".split())
_NUMBERED = re.compile(r"^(c|cut|s|sc|scene|sh|shot|v|ver|t|take|ep|p|part)\d+[a-z]?$")
_SEQUENCE = re.compile(r"[\[{(]\s*[\d#]+\s*(-\s*[\d#]+)?\s*[\]})]")
_EXTENSION = re.compile(r"\.(png|jpe?g|tiff?|exr|dpx|tga|psd|bmp|cin|hdr|sgi|iff|webp|mov|mp4|avi|mxf)$")


def _tokens(name: str) -> List[str]:
    text = unicodedata.normalize("NFKC", name or "").lower().strip()
    text = _SEQUENCE.sub(" ", text)
    text = _EXTENSION.sub("", text)
    text = re.sub(r"[._\- ]+[\d#]{3,}\s*$", "", text)                   # charaA.0001
    out: List[str] = []
    for part in re.split(r"[^\w]+|_+", text, flags=re.UNICODE):
        if part and part not in out:
            out.append(part)
    return out


def _is_noise(token: str) -> bool:
    return token in _NOISE or bool(_NUMBERED.match(token))


def _covers(small: List[str], large: List[str]) -> bool:
    return bool(small) and all(t in large for t in small)


def name_score(maya_name: str, ae_name: str) -> float:
    """How well an AE layer name fits a character (0: not at all, 1: the same name without rig, cel, cut numbers...).

    Every word of the name must be there: charaA_rig fits c010_charaA_cel, chara_A does not fit chara_B."""
    maya_all, ae_all = _tokens(maya_name), _tokens(ae_name)
    if not maya_all or not ae_all:
        return 0.0
    maya = [t for t in maya_all if not _is_noise(t)]
    ae = [t for t in ae_all if not _is_noise(t)]
    if not maya or not ae:                    # only general words ("char"): the bare names have to agree
        if set(maya_all) == set(ae_all):
            return 0.9
        return 0.4 if not ae and _covers(ae_all, maya_all) else 0.0
    if set(maya) == set(ae):
        return 1.0
    if "".join(maya) == "".join(ae):          # chara_A / charaA
        return 0.95
    numbers = [set(t for t in side if t.isdigit()) for side in (maya, ae)]
    if numbers[0] and numbers[1] and set(map(int, numbers[0])) != set(map(int, numbers[1])):
        return 0.0                              # taro_01 / taro_02
    strong = [t for t in maya if not t.isdigit() and len(t) > 1]
    if strong and _covers(maya, ae):          # the whole character name is in the layer name
        return 0.8 + 0.1 * len(maya) / len(ae)
    if any(len(t) > 1 and not t.isdigit() for t in ae) and _covers(ae, maya):
        return 0.6 + 0.1 * len(ae) / len(maya)
    joined = "".join(maya)
    if len(joined) >= 3 and strong:           # charaAcel: the rest is a general word
        for token in ae:
            if token.startswith(joined) and _is_noise(token[len(joined):]):
                return 0.55
    return 0.0


def find_links(characters: List[dict], layers: List[dict]) -> Dict[str, dict]:
    """{character id: AE layer} for the characters without a choice yet, where the names leave one answer.

    layers = [{comp_id, comp, layer_id, layer, print}] from the top of the comp down, those with a Time Remap.
    Passes of one character (charaA_line, charaA_col) with the same Time Remap are one answer: the top one."""
    wanted: Dict[str, Tuple[float, dict]] = {}
    for item in characters:
        if item.get("link") or item.get("link_by") == "manual":
            continue
        names = [item["name"]] + [m["name"].split("|")[-1] for m in item.get("members") or []]
        scored = []
        for layer in layers:
            score = max(name_score(n, layer["layer"]) for n in names)
            if score > 0:
                scored.append((score, layer))
        if not scored:
            continue
        best = max(s for s, _l in scored)
        top = [layer for s, layer in scored if s > best - 0.15]
        if len(set(layer.get("print") for layer in top)) == 1:
            wanted[item["id"]] = (best, top[0])
    out: Dict[str, dict] = {}
    for char_id, (score, layer) in wanted.items():
        rivals = [s for other, (s, l) in wanted.items() if other != char_id and link_key(l) == link_key(layer)]
        if all(score > s for s in rivals):    # two characters that fit one layer equally: the user decides
            out[char_id] = layer
    return out
