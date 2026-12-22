# -*- coding: utf-8 -*-
"""How heavy the characters' timing (D-57) is in Maya's window: koma_load.py's scene, with cached playback.

Started like gui_koma_check.py (docs/VERIFICATION.md, chapter 3). SF_KOMA_SCENE = koma_load.mb made by koma_load.py,
SF_KOMA_TOOLS = this folder; SF_REPO may be another version of SyncBridge. The numbers go to log.txt.

After each operation: how long Maya does not answer, the first pass over the frames (Maya computes its cache again),
when the cache is full, and playback after that. Measured before the cache is full, playback looks slow for good.
"""
import os
import time

KOMA_OTHER_STEPS = True
exec(open(os.path.join(os.environ["SF_KOMA_TOOLS"], "gui_koma_check.py"), encoding="utf-8").read())

LIMIT_MS = 100 * 1000
STEP_MS = 60
SCENE = os.environ["SF_KOMA_SCENE"].replace("\\", "/")
CONTROL = "charaA:c001_ctrl"


def scrub(count=24):
    start = time.perf_counter()
    for frame in range(1, 1 + count):
        cmds.currentTime(frame)
    return (time.perf_counter() - start) / count * 1000


def measure(name, action=lambda: None, whole=True):
    """A generator: the operation, then everything measured after it."""
    idle = []
    start = time.perf_counter()
    action()
    returned = time.perf_counter() - start
    maya.utils.executeDeferred(lambda: cmds.evalDeferred(lambda: idle.append(time.perf_counter() - start),
                                                         lowestPriority=True))
    while not idle:
        yield
    text = "%-26s returned %5.0f ms, idle %5.0f ms" % (name, returned * 1000, idle[0] * 1000)
    if whole:
        first = scrub()
        start = time.perf_counter()
        full = cmds.cacheEvaluator(waitForCache=12.0)
        filled = time.perf_counter() - start
        yield
        seen = {"count": 0, "last": None}

        def count():
            now = cmds.currentTime(q=True)
            if now != seen["last"]:
                seen.update(last=now, count=seen["count"] + 1)
        timer = QtCore.QTimer()
        timer.timeout.connect(count)
        timer.start(0)
        cmds.playbackOptions(playbackSpeed=0, loop="continuous")
        cmds.play(forward=True)
        start = time.perf_counter()
        while time.perf_counter() - start < 1.0:
            yield
        took = time.perf_counter() - start
        cmds.play(state=False)
        timer.stop()
        cmds.currentTime(1)
        text += ", first pass %5.1f ms a frame, cache full after %4.1f s%s, then %5.1f fps, scrubbing %4.1f ms" % (
            first, filled, "" if full else " (NOT full)", seen["count"] / took, scrub())
    log(text)


def job():
    global koma
    sys.path.insert(0, os.environ["SF_KOMA_TOOLS"])
    import koma_load
    from syncbridge_maya import koma, ui
    load = koma_load.Load()
    cmds.undoInfo(state=True, infinity=True)
    cmds.file(SCENE, open=True, force=True)
    log("Maya %s, %s, evaluation %s, cached playback %s, curves %d, nodes %d" % (
        cmds.about(version=True), koma.__file__, cmds.evaluationManager(q=True, mode=True),
        cmds.evaluator(q=True, name="cache", enable=True), len(cmds.ls(type="animCurve")), len(cmds.ls())))
    yield
    STATE["panel"] = panel = ui.show()
    names = [panel.tabs.tabText(i) for i in range(panel.tabs.count())]
    panel.tabs.setCurrentIndex(names.index(u"キャラのコマ割り"))

    def add():
        cmds.select([n + ":char_rig" for n in koma_load.NAMES])
        panel.koma.add_btn.click()

    def key():
        cmds.setKeyframe(CONTROL, attribute="rotateZ", value=time.perf_counter() % 50)

    def out(count):
        return lambda: panel.koma.remove_requested.emit(load.ids()[:count])
    yield from measure("before")
    yield from measure("key", key, whole=False)
    yield from measure("select a control", lambda: cmds.select(CONTROL), whole=False)
    yield from measure("add 3 and link", add)
    cmds.currentTime(8)                                    # shows another frame
    yield from measure("key while held", key, whole=False)
    yield from measure("key while held again", key, whole=False)
    yield from measure("select a control", lambda: cmds.select(CONTROL), whole=False)
    yield from measure("select another's", lambda: cmds.select("charaB:c001_ctrl"), whole=False)
    layer = load.ae.layers[0]
    layer["numbers"] = [n - 1 if at == 20 else n for at, n in enumerate(layer["numbers"])]
    yield from measure("a frame changed in AE", koma.ask, whole=False)
    layer["numbers"] = [at // 3 * 3 for at in range(len(layer["numbers"]))]
    yield from measure("all frames changed in AE", koma.ask)
    yield from measure("take one out", out(1))
    yield from measure("take the others out", out(9))
    yield from measure("key with none", key, whole=False)


def go():
    STATE.setdefault("job", job())
    try:
        next(STATE["job"])
    except StopIteration:
        return None
    return "again"


STEPS = [go]
maya.utils.executeDeferred(start)
