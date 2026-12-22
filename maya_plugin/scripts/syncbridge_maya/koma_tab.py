"""The panel's tab "キャラのコマ割り" (D-57): koma_view.KomaView connected to koma.py.

    tab = KomaTab(write)        # write(text): the panel's log
    tab.start() / tab.stop()    # with the panel
    tab.refresh()               # the connection changed
"""
from __future__ import annotations

from typing import Callable, List, Optional

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
from maya import cmds

from syncbridge.core import koma as core

from . import koma, koma_hold, koma_markers, koma_view
from .koma_view import frame_text

NOTE = (u"コマを割ったフレームでポーズを直すと、使いのフレームのキーが変わります（3F で 2F を使っていれば 2F）。\n"
        u"AE に渡すレンダーの前と、ベイクする前は「コマ割りを効かせる」をオフに（二重に割られます）。")


def view_data() -> dict:
    """The records, the state and AE's last answer as koma_view.KomaView.set_data takes them."""
    state, store = koma._state(), koma.stored()
    connected = koma.ae_connected()
    rows = []
    for item in store["characters"]:
        key = core.link_key(item.get("link"))
        rows.append(dict({k: item.get(k) for k in ("id", "name", "enabled", "link", "link_by", "members", "first_frame")},
                         read=core.remap_of(store, item) is not None, info=state["info"].get(item["id"]) or {},
                         error=state["errors"].get(key) if key else None))
    return {"enabled": store["enabled"], "following": koma.following(), "markers": koma_markers.enabled(),
            "hold": koma_hold.enabled(), "connected": connected,
            "comp": state["comp"] if connected else None, "candidates": state["candidates"] if connected else [],
            "others": state["others"], "problem": state["ask_error"] if connected else None, "characters": rows}


class KomaTab(koma_view.KomaView):
    def __init__(self, write: Callable[[str], None], parent=None):
        super().__init__(parent)
        self._write = write
        self._callback = None
        self.add_requested.connect(self.add_characters)
        self.remove_requested.connect(self.remove_characters)
        self.renamed.connect(lambda i, name: self._do(koma.rename, i, name))
        self.enabled_changed.connect(lambda i, on: self._do(koma.set_enabled, i, on))
        self.layer_chosen.connect(self.choose_layer)
        self.objects_add_requested.connect(self.add_objects)
        self.objects_remove_requested.connect(self.remove_objects)
        self.first_changed.connect(lambda i, frame: self._do(koma.set_first_frame, i, frame))
        self.all_enabled_changed.connect(self.set_all_enabled)
        self.follow_changed.connect(self.set_following)
        self.markers_changed.connect(lambda on: self._do(koma_markers.set_enabled, on))
        self.hold_changed.connect(self.set_hold)
        self.update_requested.connect(self.update_from_ae)
        note = koma_view.QtWidgets.QLabel(NOTE)
        note.setWordWrap(True)
        note.setStyleSheet(koma_view.NOTE_STYLE)
        self.layout().addWidget(note)

    # -- with the panel -------------------------------------------------------------------------------
    def start(self) -> None:
        koma.listeners.append(self._on_koma)
        self._callback = om.MEventMessage.addEventCallback("timeChanged", self._on_time)
        koma.watch()                                 # also shows the list ("changed")
        if koma.ae_connected():
            self._do(koma.ask)

    def stop(self) -> None:
        if self._on_koma in koma.listeners:
            koma.listeners.remove(self._on_koma)
        if self._callback is not None:
            om.MMessage.removeCallback(self._callback)
            self._callback = None

    def refresh(self) -> None:
        try:
            self.set_data(view_data())
            self._show_time()
        except RuntimeError:                         # the panel was closed (Qt object deleted)
            self.stop()

    def _on_koma(self, event: str, data: dict) -> None:
        if event == "changed":
            self.refresh()
        elif event == "keys":
            self.say(keys_text(data["moves"], self._names()))
        elif event == "note":
            text = note_text(data)
            self.say(text)
            self._write(u"コマ割り: " + text)

    def _on_time(self, *_args) -> None:
        if self.isVisible() and not oma.MAnimControl.isPlaying():
            try:
                self._show_time()
            except RuntimeError:
                self.stop()

    def _show_time(self) -> None:
        now = cmds.currentTime(q=True)
        self.show_frames(dict((row["id"], (now, koma.shown_frame(row["id"], now)))
                              for row in self._data["characters"]))

    def _names(self) -> dict:
        return dict((row["id"], row["name"]) for row in self._data["characters"])

    # -- what the user asks for ----------------------------------------------------------------------------
    def _do(self, action, *args):
        """Call koma; a failure is told, never a stack trace only."""
        try:
            return action(*args)
        except Exception as exc:
            self.say(u"できませんでした: %s" % exc)
            self._write(u"コマ割り: できませんでした: %s" % exc)
            self.refresh()
            return None

    def _ask(self, manual: bool = False, done=None) -> None:
        if koma.ae_connected():
            self._do(koma.ask, manual, done, True)

    @staticmethod
    def _selection() -> List[str]:
        return cmds.ls(selection=True, long=True) or []

    def add_characters(self) -> None:
        nodes = self._selection()
        if not nodes:
            self.say(u"Maya でキャラクターのトップノードを選んでから押してください。")
            return
        result = self._do(koma.add_characters, nodes)
        if result is None:
            return
        texts = []
        if result["added"]:
            names = self._names()
            texts.append(u"%s を追加しました。" % u"、".join(names.get(i, "") for i in result["added"]))
            if not koma.ae_connected():
                texts.append(u"AE につなぐと、名前の近いレイヤーを自動で探します。")
        if result["taken"]:
            texts.append(u"もう登録されています: %s" % u"、".join(result["taken"]))
        self.say(u"".join(texts) or u"追加できるオブジェクトが選ばれていません（トップノードを選んでください）。")
        if result["added"]:
            self._ask()

    def remove_characters(self, ids: List[str]) -> None:
        names = self._names()
        self._do(koma.remove_characters, ids)
        self.say(u"%s を外しました（割る前の動きに戻りました。Ctrl+Z で戻せます）。" % u"、".join(names.get(i, "") for i in ids))

    def add_objects(self, char_id: str) -> None:
        nodes = self._selection()
        if not nodes:
            self.say(u"Maya で足したいオブジェクトを選んでから押してください。")
            return
        result = self._do(koma.add_members, char_id, nodes)
        if result is None:
            return
        texts = [u"オブジェクトを %d 個足しました。" % result["added"]] if result["added"] else []
        if result["taken"]:
            texts.append(u"もう登録されています: %s" % u"、".join(result["taken"]))
        self.say(u"".join(texts) or u"足せるオブジェクトが選ばれていません。")

    def remove_objects(self, char_id: str, names: List[str]) -> None:
        self._do(koma.remove_members, char_id, names)
        self.say(u"オブジェクトを %d 個外しました（Ctrl+Z で戻せます）。" % len(names))

    def choose_layer(self, char_id: str, value) -> None:
        if value == koma_view.AUTO:
            self._do(koma.set_auto_link, char_id)
        else:
            self._do(koma.set_link, char_id, None if value == koma_view.NONE else value)
        self._ask()

    def set_all_enabled(self, enabled: bool) -> None:
        self._do(koma.set_all_enabled, enabled)
        self.say(u"コマ割りを効かせています。" if enabled else u"コマ割りを切りました（全員が割る前の動きです。キーは同じです）。")

    def set_following(self, enabled: bool) -> None:
        self._do(koma.set_following, enabled)
        if enabled:
            self._ask()

    def set_hold(self, enabled: bool) -> None:
        self._do(koma_hold.set_enabled, enabled)
        self.say(u"これからキーを打つと、直した絵だけが変わります（前後の絵にもキーを足します）。" if enabled
                 else u"これからキーを打つと、ふつうの Maya と同じように間の絵も補間で変わります。")

    def update_from_ae(self) -> None:
        def done(result: dict) -> None:
            if not result["error"] and not result["updated"] and not result["linked"]:
                self.say(u"AE から読み直しました（変わったところはありません）。")
        self.say(u"AE から読んでいます…")
        self._ask(True, done)


def keys_text(moves: List[dict], names: dict) -> str:
    """The keys that were set at held frames, and those that keep the other pictures (D-59), in one line."""
    frames: List[tuple] = []
    who: List[str] = []
    for move in moves:
        if move["frame"] != move["to"] and (move["frame"], move["to"]) not in frames:
            frames.append((move["frame"], move["to"]))
        name = names.get(move["char"], "")
        if name not in who:
            who.append(name)
    of = u"（%s、チャンネル %d 個）" % (u"、".join(who), len(moves))
    text = u""
    if frames:
        where = u"、".join(u"%sF で打ったキーを %sF" % (frame_text(a), frame_text(b)) for a, b in frames[:2])
        text = u"%s%s に入れました%s。" % (where, u" など" if len(frames) > 2 else u"", of)
    kept = sorted(set(frame for move in moves for frame in move.get("kept") or []))
    if kept:
        where = u"・".join(u"%sF" % frame_text(f) for f in kept[:4]) + (u" など" if len(kept) > 4 else u"")
        text += u"ほかの絵が動かないように %s にもキーを足しました%s。" % (where, u"" if frames else of)
    elif any(move.get("work") for move in moves):
        text += u"ほかの絵が動かないように、前後のキーの接線を固定しました%s。" % (u"" if frames else of)
    return text


def note_text(data: dict) -> str:
    parts = []
    if data.get("linked"):
        parts.append(u"名前の近いレイヤーにつなぎました: %s。" % u"、".join(data["linked"]))
    if data.get("updated"):
        parts.append(u"AE のタイムリマップを入れました: %s。" % u"、".join(data["updated"]))
    return u"".join(parts)
