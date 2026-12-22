"""The two halves around ae_koma_check.jsx: numbered pictures for After Effects, and the comparison (D-57, H-AE-38).

    py -3 tools/koma/ae_koma_check.py pictures <folder>
    py -3 tools/koma/ae_koma_check.py compare <folder>

Each picture has its number as a colour. After Effects renders the comps; the number read from every rendered frame is
what AE really shows there, and SyncBridge's own calculation has to say the same.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import zlib

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "src"))

from syncbridge.core import koma                 # noqa: E402
from syncbridge.core.timebase import FrameRate   # noqa: E402
from syncbridge.pixelcheck import png            # noqa: E402
from syncbridge.pixelcheck.png import Image      # noqa: E402

COUNT, WIDTH, HEIGHT = 48, 32, 18
# comps with a hold key per picture; the others have two keys, on the first and the last frame. With an expression the
# layer's own keys are not told: the markers are where the picture changes (D-61)
HELD = ("hold24", "hold23976", "hold2997", "hold30", "moved_layer", "keys_between_frames", "key_just_after", "number1001",
        "precomp")
EXPRESSION = ("expression", "posterize")


def color(number: int):
    return (5 * number + 4, 250 - 5 * number, 90 if number % 2 else 160)


def linear(value: int) -> float:
    v = value / 255.0
    return 255.0 * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)


# saveFrameToPng writes the working space, so the values depend on the project: as they are, linear (a linearized
# working space), or linear in a tenth of the range (the same at 32 bits per channel, measured in AE 27.0)
COLORS = [(n, color(n), 1.0) for n in range(COUNT)]
COLORS += [(n, tuple(linear(v) for v in color(n)), scale) for scale in (1.0, 10.0) for n in range(COUNT)]


def pictures(folder: str) -> None:
    os.makedirs(os.path.join(folder, "pictures"), exist_ok=True)
    os.makedirs(os.path.join(folder, "rendered"), exist_ok=True)
    for number in range(COUNT):
        image = Image(WIDTH, HEIGHT)
        image.fill_rect(0, 0, WIDTH, HEIGHT, color(number))
        for name, first in (("charaA.%04d.png", 1), ("charaN.%04d.png", 1001)):
            png.write(os.path.join(folder, "pictures", name % (first + number)), image)
    with open(os.path.join(tempfile.gettempdir(), "syncbridge_koma_ae.txt"), "w", encoding="utf-8") as f:
        f.write(os.path.abspath(folder).replace("\\", "/"))
    print("pictures in %s" % folder)


def first_pixel(path: str):
    """8 or 16 bits per channel, as the project has it (the pictures are one colour; in the first pixel of the first
    row every PNG filter is the plain value)."""
    with open(path, "rb") as f:
        data = f.read()
    depth, kind = data[24], data[25]
    if data[:8] != png.SIGNATURE or depth not in (8, 16) or kind not in (2, 6):
        raise ValueError("%s: not an RGB / RGBA PNG" % path)
    pos, idat = 8, b""
    while pos < len(data):
        size = int.from_bytes(data[pos:pos + 4], "big")
        if data[pos + 4:pos + 8] == b"IDAT":
            idat += data[pos + 8:pos + 8 + size]
        pos += 12 + size
    raw = zlib.decompress(idat)
    if depth == 8:
        return tuple(float(v) for v in raw[1:4])
    return tuple(int.from_bytes(raw[i:i + 2], "big") / 257.0 for i in (1, 3, 5))


def number_of(path: str):
    """The picture's number (nearest colour), None when it is none of them (e.g. an empty frame)."""
    got = first_pixel(path)
    away, best = min((sum((a - b * scale) ** 2 for a, b in zip(c, got)), n) for n, c, scale in COLORS)
    return best if away < 10 else None


def compare(folder: str) -> int:
    with open(os.path.join(folder, "ae_result.json"), encoding="utf-8") as f:
        result = json.load(f)
    results = []

    def check(name, ok, detail=""):
        results.append(bool(ok))
        print("%s  %s  %s" % ("OK" if ok else "NG", name, detail))

    print("After Effects %s, started %s" % (result.get("ae"), result.get("started")))
    last = [os.path.join(folder, "rendered", c["name"], "%d.png" % (c["frames"] - 1)) for c in result.get("comps") or []]
    end = time.time() + 90
    while time.time() < end and not all(os.path.isfile(p) for p in last):      # AE is still writing
        time.sleep(0.5)
    time.sleep(1.0)
    check("the script finished", result.get("done") and not result.get("error") and not result.get("aborted"),
          result.get("error") or result.get("aborted") or "")
    for comp in result.get("comps") or []:
        if comp["remap"].get("error"):
            check(comp["name"], False, comp["remap"]["error"])
            continue
        remap = koma.reading(comp["remap"])
        wrong, held, seen = [], 0, []
        for i in range(comp["frames"]):
            real = number_of(os.path.join(folder, "rendered", comp["name"], "%d.png" % i))
            seen.append(real)
            ours = koma.source_index(remap, i)
            held += ours != i
            if real != ours:
                wrong.append((i, "AE %s" % real, "ours %s" % ours, comp["remap"]["values"][i]))
        check(comp["name"], not wrong, "%d frames, %d show another one; %d ms%s" % (
            comp["frames"], held, comp["ms"], "; wrong %d: %s" % (len(wrong), wrong[:4]) if wrong else ""))
        # the keys (D-58): each at the frame where the picture AE rendered changes
        rate = FrameRate.from_ae(comp["remap"]["comp"]["frameRate"], comp["remap"]["comp"]["frameDuration"])
        name = comp["name"].replace("VERIFY_KOMA_", "")
        marks = [f for f, _s in koma.key_frames(remap, rate, 1, koma.frame_map(remap, rate, 1, 1))]
        changes = [i + 1 for i in range(1, comp["frames"]) if seen[i] != seen[i - 1]]
        if name in HELD:
            fits = [f for f in marks if f > 1] == changes and (marks[0] == 1 or name == "moved_layer")
        elif name in EXPRESSION:
            fits = comp["remap"]["keys"] is None and len(changes) > 2 and marks == [1] + changes
        else:
            fits = marks == [1, comp["frames"]]
        check("keys of " + name, fits, "%s keys, on %s" % (len(comp["remap"]["keys"] or []) or "no", marks[:6]))
    shot = result.get("shot") or {}
    check("layers with a Time Remap of the open comp", [c["layer"] for c in shot.get("candidates") or []]
          == ["charaA_cel", "charaB_cel", "charaC_cel"] and shot.get("others") == 1, "%s ms" % shot.get("ms"))
    linked = (result.get("linked") or {}).get("remaps") or []
    check("no Time Remap, a missing layer and a missing comp are told", [r.get("code") for r in linked]
          == [None, None, None, "remap_off", "no_layer_named", "no_comp_named"], [r.get("code") for r in linked])
    quiet = result.get("quiet") or {}
    check("nothing changed: a short answer", quiet.get("remaps", [{}])[0].get("unchanged") is True, "%s ms" % quiet.get("ms"))
    same = result.get("unchanged") or {}
    check("After Effects' project is not changed by reading", same.get("same") and same.get("length", 0) > 2000
          and same["revision"][0] == same["revision"][1], same)
    fast = result.get("speed") or {}
    check("speed: 6 layers, 1440 frames, 480 keys each", fast.get("unchanged") and fast.get("unchanged_ms", 9e9) < 400, fast)
    print("RESULT %s (%d/%d)" % ("PASS" if all(results) else "FAIL", sum(results), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("pictures", "compare"):
        sys.exit(__doc__)
    sys.exit(pictures(sys.argv[2]) if sys.argv[1] == "pictures" else compare(sys.argv[2]))
