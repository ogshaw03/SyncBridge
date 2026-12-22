# -*- coding: utf-8 -*-
"""The characters' timing (D-57) with everything real: Maya's window, the hub, SyncBridge's panel in After Effects.

Before: After Effects runs with the panel open, its project made by ae_koma_check.jsx (comp VERIFY_KOMA_shot in front),
after_effects/.debug gives the panel's debug port, and a hub of its own runs with SYNCBRIDGE_SESSION_DIR set (not the
user's hub). Then like gui_koma_check.py with the same SYNCBRIDGE_SESSION_DIR (docs/VERIFICATION.md, 6).

The edits in AE are made here through the panel (as the user's would be) and undone. Everything else must leave AE
as it is: its revision number and the text of the whole project are compared.
"""
import os
import re
import time

KOMA_OTHER_STEPS = True
exec(open(os.path.join(os.environ["SF_REPO"], "tools", "koma", "gui_koma_check.py"), encoding="utf-8").read())

LIMIT_MS = 120 * 1000
SHOT = "VERIFY_KOMA_shot"
LAYER = ("(function () { var i; for (i = 1; i <= app.project.numItems; i++) { if (app.project.item(i).name === '%s') "
         "{ return app.project.item(i); } } }())" % SHOT) + ".layer('%s')"
UNDO = "app.executeCommand(16)"


def edit_ae(label, script):
    """One undoable edit, like the user's."""
    AE.host("app.beginUndoGroup('%s'); %s; app.endUndoGroup();" % (label, script))
    STATE["edited"] = time.time()


def ae_state():
    return AE.host("app.project.revision"), AE.host("SBKomaDigest()")


def until(test, limit=8.0):
    """A step that waits: "again" until test() or the limit. Sets STATE["took"]."""
    begun = STATE.setdefault("begun", time.time())
    if not test() and time.time() - begun < limit:
        return "again"
    STATE["took"] = time.time() - STATE.pop("edited", begun)
    STATE.pop("begun")
    return None


def ids():
    return [c["id"] for c in koma.stored()["characters"]]


def shows(index, numbers):
    """The character's poses come from these pictures, at every frame."""
    return all(koma.shown_frame(ids()[index], 1 + i) == 1 + n for i, n in enumerate(numbers))


def marked_as(numbers, index=1):
    """The Time Slider shows charaB's keys (D-58): one at every frame from which another picture is used."""
    marks = [(i + 1, n + 1) for i, n in enumerate(numbers) if i == 0 or n != numbers[i - 1]]
    return koma_markers._shown(koma_markers.our_bookmarks()) == [
        (float(f), u"%s キー %d/%d  使い %dF" % (rows()[index][0], i, len(marks), used)) for i, (f, used) in enumerate(marks, 1)]


def compare_with(label, numbers_by_name):
    now = scene.poses(FRAMES)
    for name, numbers in numbers_by_name.items():
        worst = max((scene.distance(now[name][f], STATE["reference"][name][
            1 + numbers[f - 1] if 1 <= f <= scene.COUNT else f]), f) for f in FRAMES)
        check("%s: %s" % (label, name), worst[0] < 1e-6, "max %.2g at %s, %d frames" % (worst + (len(FRAMES),)))


def load_view_plugin():
    """Maya asks before it loads a plug-in from a folder it does not know, and the settings folder of this check is
    new: answer for our own plug-in, as the user did once. (Unanswered, the marker request waits behind it.)"""
    from syncbridge_maya import comp_guide

    def answer():
        box = QtWidgets.QApplication.activeModalWidget()
        if box and any(comp_guide.PLUGIN_FILE in label.text() for label in box.findChildren(QtWidgets.QLabel)):
            [b for b in box.findChildren(QtWidgets.QPushButton) if b.text() == "Allow"][0].click()
    timer = QtCore.QTimer()
    timer.timeout.connect(answer)
    timer.start(200)
    comp_guide.ensure_plugin()
    timer.stop()


# -- steps ----------------------------------------------------------------------------------------------------
def build_real():
    global scene, koma, koma_markers, koma_view, service, ui, AE
    import koma_scene as scene
    from ae_panel import Panel
    from syncbridge_maya import koma, koma_markers, koma_view, service, ui
    cmds.undoInfo(state=True, infinity=True)
    load_view_plugin()
    scene.build(OUT)
    STATE["reference"] = scene.poses(FRAMES)
    STATE["rigs"] = scene.rig_state()
    AE = Panel()
    AE.host("$.evalFile(new File('%s/tools/koma/ae_digest.jsx'))" % REPO.replace("\\", "/"))
    AE.host("$.setenv('SYNCBRIDGE_SESSION_DIR', '%s')" % os.environ["SYNCBRIDGE_SESSION_DIR"].replace("\\", "/"))
    log("After Effects %s, project %s, comp %s" % (AE.host("app.version"), AE.host("app.project.file.name"),
                                                   AE.host("app.project.activeItem.name")))
    STATE["ae"] = ae_state()


def connect():
    service.connect(start_server=False)
    AE.js(u"var b = Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === '接続'); "
          u"if (b) { b.click(); } 1")                                   # (still connected from the run before: no button)


def connected():
    if until(koma.ae_connected):
        return "again"
    check("After Effects and Maya are on the same hub", koma.ae_connected(), service.peers())


def links_found():
    if until(lambda: len(rows()) == 3 and all(koma.shown_frame(i, 60) is not None and koma.stored()["remaps"].get(
            koma.core.link_key(koma.core.character(koma.stored(), i).get("link"))) for i in ids())):
        return "again"
    got = rows()
    check("the layers are found by name in the real comp", [r[:2] for r in got] == [
        ("charaA:char_rig", "charaA_cel"), ("charaB:char_rig", "charaB_cel"), ("charaC_rig", "charaC_cel")],
        "%.1f s after the button, %s" % (STATE["took"], got))
    view = STATE["panel"].koma
    check("the menu: the open comp's layers with a Time Remap", [t for t, _v in view._combos[ids()[0]].entries]
          == [u"名前で探す", u"つながない", "charaA_cel", "charaB_cel", "charaC_cel"], view.comp_label.text())


def first_reading():
    compare_with("read from After Effects", scene.TIMINGS)
    check("rigs untouched", scene.rig_state() == STATE["rigs"])
    cmds.currentTime(3)
    grab("real_1_linked")
    cmds.select("charaB:body_ctrl")


def marked_first():
    check("a control of B selected: its keys from After Effects are on the Time Slider", marked_as(scene.TIMINGS["charaB"]),
          len(koma_markers.our_bookmarks()))


def quiet():
    """Five seconds of following, with keys and buttons in Maya: AE must stay as it is."""
    STATE["quiet"], STATE["asked"] = ae_state(), koma._state()["next"]
    cmds.setKeyframe("charaA:body_ctrl.rotateZ", value=33, time=3)
    STATE["panel"].koma.update_btn.click()
    STATE["begun"] = time.time()


def quiet_still():
    if time.time() - STATE["begun"] < 5.0:
        return "again"
    STATE.pop("begun")
    now = ae_state()
    check("After Effects is as before after 5 s of following, a key in Maya and the button",
          now == STATE["quiet"] and koma._state()["next"] > STATE["asked"] + 3.0 and len(now[1]) > 2000,
          "revision %s -> %s, %d characters compared" % (STATE["quiet"][0], now[0], len(now[1])))
    curve = cmds.listConnections("charaA:body_ctrl.rotateZ", s=True, d=False, type="animCurve")[0]
    check("the key at 3 went to 2", abs(keys(curve)[2.0] - 33) < 1e-9, keys(curve).get(2.0))
    mel.eval('evalDeferred "undo"')


def ae_key():
    STATE["b"] = [0 if i < 6 else n for i, n in enumerate(scene.TIMINGS["charaB"])]
    edit_ae("koma check", "(function () { var p = %s.property('ADBE Time Remapping'); "
                          "p.removeKey(p.nearestKeyIndex(3 / 24)); }())" % (LAYER % "charaB_cel"))


def ae_key_arrived():
    if until(lambda: shows(1, STATE["b"])):
        return "again"
    check("a key removed in After Effects arrives by itself", shows(1, STATE["b"]), "%.1f s" % STATE["took"])
    check("the marker of that key is gone", marked_as(STATE["b"]), len(koma_markers.our_bookmarks()))
    compare_with("after the change", {"charaA": scene.TIMINGS["charaA"], "charaB": STATE["b"], "charaC": scene.TIMINGS["charaC"]})
    check("told in the panel", "charaB" in STATE["panel"].koma.status.text(), STATE["panel"].koma.status.text())


def ae_undo():
    AE.host(UNDO)
    STATE["edited"] = time.time()


def ae_undone():
    if until(lambda: shows(1, scene.TIMINGS["charaB"])):
        return "again"
    check("undone in After Effects: back in Maya", shows(1, scene.TIMINGS["charaB"]), "%.1f s" % STATE["took"])
    check("and its marker", marked_as(scene.TIMINGS["charaB"]), len(koma_markers.our_bookmarks()))


def ae_expression():
    STATE["c"] = [i // 4 * 4 for i in range(scene.COUNT)]
    edit_ae("koma check", "%s.property('ADBE Time Remapping').expression = 'Math.floor(time * 6 + 0.0001) / 6'"
            % (LAYER % "charaC_cel"))


def ae_expression_arrived():
    if until(lambda: shows(2, STATE["c"])):
        return "again"
    check("an expression in After Effects", shows(2, STATE["c"]), "%.1f s" % STATE["took"])
    compare_with("the expression's timing", {"charaC": STATE["c"]})


def ae_expression_undone():
    if until(lambda: shows(2, scene.TIMINGS["charaC"])):
        return "again"
    check("the expression undone", shows(2, scene.TIMINGS["charaC"]), "%.1f s" % STATE["took"])


def link():
    """charaC's Time Remap linked to charaB's (the pick whip): its own keys stay where they are (D-61)."""
    STATE["own"] = AE.host("%s.property('ADBE Time Remapping').numKeys" % (LAYER % "charaC_cel"))
    cmds.select("charaC_rig")
    edit_ae("koma check", "%s.property('ADBE Time Remapping').expression = 'thisComp.layer(\\'charaB_cel\\').timeRemap'"
            % (LAYER % "charaC_cel"))


def link_arrived():
    if until(lambda: shows(2, scene.TIMINGS["charaB"])):
        return "again"
    check("linked to another layer: its timing", shows(2, scene.TIMINGS["charaB"]), "%.1f s" % STATE["took"])
    compare_with("linked", {"charaC": scene.TIMINGS["charaB"]})


def link_marked():
    check("the markers are where the pictures change, not at the layer's own %s keys" % STATE["own"],
          marked_as(scene.TIMINGS["charaB"], 2), len(koma_markers.our_bookmarks()))
    grab("real_1b_linked")
    AE.host("(function () { var c = %s.containingComp, i; for (i = 1; i <= c.numLayers; i++) { c.layer(i).selected = "
            "c.layer(i).name === 'charaC_cel'; } }())" % (LAYER % "charaC_cel"))


def press_markers():
    button = u"Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === 'リマップのキー位置')"
    if until(lambda: AE.js(button + ".disabled") is False):          # the panel sees the selection a moment later
        return "again"
    AE.js(button + ".click(); 1")
    STATE["edited"] = time.time()


def sent_markers():
    from syncbridge_maya import key_markers
    if until(lambda: bool(key_markers.stored())):
        return "again"
    numbers = scene.TIMINGS["charaB"]
    got = [(round(m["frame"], 4), round(m["source_frame"], 4)) for m in (key_markers.stored() or {}).get("markers") or []]
    check("the button in After Effects: the same frames on the Time Slider", got == [
        (i + 1, n) for i, n in enumerate(numbers) if i == 0 or n != numbers[i - 1]], "%.1f s %s" % (STATE["took"], got[:4]))
    key_markers.clear()
    AE.host("(function () { var c = %s.containingComp, i; for (i = 1; i <= c.numLayers; i++) { c.layer(i).selected = false; } }())"
            % (LAYER % "charaC_cel"))


def link_parent():
    STATE["b"] = [0 if i < 6 else n for i, n in enumerate(scene.TIMINGS["charaB"])]
    ae_key()


def link_parent_arrived():
    if until(lambda: shows(2, STATE["b"])):
        return "again"
    check("a key removed on the other layer: poses and markers follow", shows(2, STATE["b"]) and shows(1, STATE["b"])
          and marked_as(STATE["b"], 2), "%.1f s" % STATE["took"])


def link_undone():
    if until(lambda: shows(2, scene.TIMINGS["charaC"])):
        return "again"
    check("the link undone: its own keys again", shows(2, scene.TIMINGS["charaC"]) and marked_as(scene.TIMINGS["charaC"], 2),
          "%.1f s" % STATE["took"])
    cmds.select("charaB:body_ctrl")


def other_comp():
    AE.host("(function () { var i; for (i = 1; i <= app.project.numItems; i++) { if (app.project.item(i).name === "
            "'VERIFY_KOMA_precomp') { app.project.item(i).openInViewer(); } } }())")
    STATE["edited"] = time.time()


def other_comp_listed():
    if until(lambda: (koma._state()["comp"] or {}).get("name") == "VERIFY_KOMA_precomp"):
        return "again"
    entries = [t for t, _v in STATE["panel"].koma._combos[ids()[1]].entries]
    check("another comp in front: its layers in the menu, the link stays", entries[2:] in (
        ["charaA_cel", u"charaB_cel（%s）" % SHOT], [u"charaB_cel（%s）" % SHOT, "charaA_cel"]) and shows(1, scene.TIMINGS["charaB"]),
        "%.1f s %s" % (STATE["took"], entries))
    grab("real_2_other_comp")


def back_and_rename():
    AE.host("(function () { var i; for (i = 1; i <= app.project.numItems; i++) { if (app.project.item(i).name === '%s') "
            "{ app.project.item(i).openInViewer(); } } }())" % SHOT)
    edit_ae("koma check", "%s.name = 'A_cel_v2'" % (LAYER % "charaA_cel"))


def renamed():
    if until(lambda: rows()[0][1] == "A_cel_v2"):
        return "again"
    check("a layer renamed in After Effects keeps its character", rows()[0][1] == "A_cel_v2"
          and shows(0, scene.TIMINGS["charaA"]), "%.1f s %s" % (STATE["took"], rows()[0]))


def name_back():
    if until(lambda: rows()[0][1] == "charaA_cel"):
        return "again"
    edit_ae("koma check", "%s.timeRemapEnabled = false" % (LAYER % "charaB_cel"))


def remap_off():
    view = STATE["panel"].koma
    if until(lambda: bool(koma._state()["errors"])):
        return "again"
    text = view.problems.text()
    check("Time Remap turned off: told, the poses stay", "charaB" in text and shows(1, scene.TIMINGS["charaB"]),
          "%.1f s %s" % (STATE["took"], text))
    grab("real_3_remap_off")


def remap_on():
    if until(lambda: not koma._state()["errors"]):
        return "again"
    check("turned on again: the message goes", not koma._state()["errors"] and shows(1, scene.TIMINGS["charaB"]))
    STATE["panel"].koma.follow_check.click()
    ae_key()
    STATE["begun"] = time.time()


def not_following():
    if time.time() - STATE["begun"] < 4.0:
        return "again"
    STATE.pop("begun")
    check("not following: nothing arrives", shows(1, scene.TIMINGS["charaB"]))
    STATE["panel"].koma.update_btn.click()
    STATE["edited"] = time.time()


def by_button():
    if until(lambda: shows(1, STATE["b"])):
        return "again"
    check("the button brings it", shows(1, STATE["b"]), "%.1f s" % STATE["took"])
    AE.host(UNDO)
    STATE["panel"].koma.follow_check.click()


def closing():
    if until(lambda: shows(1, scene.TIMINGS["charaB"])):
        return "again"
    check("following again", shows(1, scene.TIMINGS["charaB"]), "%.1f s" % STATE["took"])
    check("the whole project in After Effects is as at the start", AE.host("SBKomaDigest()") == STATE["ae"][1])
    service.disconnect()


def disconnected():
    # Maya itself records the value of a referenced control when a key on it is undone, with or without SyncBridge
    own = re.compile(r"^setAttr \S*charaA:body_ctrl\.rotate ")
    check("disconnected: the poses stay", all(shows(i, scene.TIMINGS[n]) for i, n in enumerate(sorted(scene.TIMINGS))))
    compare_with("disconnected", scene.TIMINGS)
    now = scene.rig_state()
    changed = [(k, sorted(line for line in set(map(str, v)) ^ set(map(str, STATE["rigs"][k])) if not own.match(line)))
               for k, v in now.items() if v != STATE["rigs"][k]]
    check("rigs untouched at the end", not [c for c in changed if c[1]], changed)
    grab("real_4_disconnected")
    AE.host("$.setenv('SYNCBRIDGE_SESSION_DIR', '')")
    AE.close()


STEPS = [build_real, open_panel, connect, connected, wait, add_rows, links_found, add_prop, wait, first_reading, wait, marked_first, quiet, quiet_still,
         wait, ae_key, ae_key_arrived, ae_undo, ae_undone, ae_expression, ae_expression_arrived, ae_undo, ae_expression_undone,
         link, link_arrived, link_marked, press_markers, sent_markers, link_parent, link_parent_arrived, ae_undo, ae_undo, link_undone, wait,
         other_comp, other_comp_listed, back_and_rename, renamed, ae_undo, name_back, remap_off, ae_undo, remap_on,
         not_following, by_button, closing, wait, disconnected]
maya.utils.executeDeferred(start)
