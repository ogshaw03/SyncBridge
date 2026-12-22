"""The character list of "キャラのコマ割り" (D-57): each character, the AE layer its timing comes from, and the frame used now.

Qt only (PySide2 / PySide6), Maya is not imported: koma_tab.py connects it.

    view = KomaView()
    view.set_data(data)                 # see set_data
    view.show_frames({id: (frame, shown or None)})      # while the time moves: only the last column
    view.add_requested.connect(...)     # and the other signals: what the user asks for; the view changes nothing itself

Made for the panel's narrow width (about 330 px): no fixed widths, the names are cut, the tooltips have them whole.
"""
from __future__ import annotations

from typing import Dict, List, Optional

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets

Qt = QtCore.Qt
ID_ROLE = Qt.ItemDataRole.UserRole
NAME, LAYER, USED = range(3)
COLUMNS = (u"キャラクター", u"タイムリマップレイヤー", u"使い")
AUTO, NONE = "auto", "none"                       # entries of the layer menu besides the layers
NOTE_STYLE = "color: #a8a8a8;"
PROBLEM_STYLE = "color: #e0b050;"
MIN_OBJECT_ROWS, MAX_OBJECT_ROWS = 2, 8


def frame_text(value: float) -> str:
    return "%d" % value if float(value).is_integer() else "%.2f" % value


class _NoWheel(QtCore.QObject):
    """The wheel scrolls the panel; it never changes a value under the pointer."""

    def eventFilter(self, _obj, event):
        if event.type() == QtCore.QEvent.Type.Wheel:
            event.ignore()                         # goes on to the parent
            return True
        return False


def _short(path: str) -> str:
    return path.split("|")[-1]


def layer_entries(row: dict, candidates: List[dict], comp: Optional[dict]) -> List[tuple]:
    """[(text, value)] of a character's layer menu: the layers of the comp open in AE. value: AUTO, NONE, a layer, or
    "current" (the linked layer when it is not among them; it can only stay)."""
    link = row.get("link")
    out = [(u"名前で探す", AUTO), (u"つながない", NONE)]
    names = [c["layer"] for c in candidates]
    for c in candidates:
        twice = names.count(c["layer"]) > 1
        out.append((u"%s（#%d）" % (c["layer"], c["index"]) if twice and c.get("index") else c["layer"], c))
    if link and _index_of(link, candidates) is None:
        other = not comp or comp.get("id") != link.get("comp_id")
        out.append((u"%s（%s）" % (link["layer"], link["comp"]) if other else link["layer"], "current"))
    return out


def _index_of(link: dict, candidates: List[dict]) -> Optional[int]:
    for i, c in enumerate(candidates):
        if (c["comp_id"], c["layer_id"]) == (link.get("comp_id"), link.get("layer_id")):
            return i
    return None


def current_entry(row: dict, candidates: List[dict]) -> int:
    """The entry of layer_entries that is chosen now."""
    link = row.get("link")
    if link:
        index = _index_of(link, candidates)
        return 2 + (len(candidates) if index is None else index)
    return 1 if row.get("link_by") == "manual" else 0


def curves_text(info: dict) -> str:
    """What was held and what was left alone, in the opened row."""
    parts = []
    if info.get("active"):
        parts.append(u"キーのカーブ %d 本に効いています。" % info.get("curves", 0))
    left = [u"%s %d 本" % (label, info[key]) for key, label in (
        ("reference", u"リファレンスの中"), ("locked", u"ロック中"), ("other", u"別のツールが時間を変えている")) if info.get(key)]
    if left:
        parts.append(u"触らないカーブ: %s（元の動きのまま）。" % u"、".join(left))
    return u"".join(parts)


class LayerCombo(QtWidgets.QComboBox):
    """The layer menu. It opens as wide as its longest name; closed, it takes the column's width."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(6)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.entries: List[tuple] = []

    def showPopup(self):
        metrics = self.fontMetrics()
        widest = max([metrics.boundingRect(text).width() for text, _v in self.entries] or [0])
        self.view().setMinimumWidth(max(self.width(), widest + 30))
        super().showPopup()

    def is_open(self) -> bool:
        return self.view().isVisible()


class ObjectBox(QtWidgets.QWidget):
    """The opened row of a character: its objects, + / -, and which Maya frame the first picture is."""
    add_requested = QtCore.Signal()
    remove_requested = QtCore.Signal(list)         # member names (full paths as registered)
    first_changed = QtCore.Signal(object)          # Maya frame, or None: worked out again
    resized = QtCore.Signal()

    def __init__(self, no_wheel: QtCore.QObject, parent=None):
        super().__init__(parent)
        self.objects = QtWidgets.QListWidget()
        self.objects.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.objects.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.objects.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.objects.itemSelectionChanged.connect(self._update_buttons)
        self.add_btn = QtWidgets.QPushButton(u"＋ 追加")
        self.add_btn.setToolTip(u"Maya で選んでいるオブジェクトを、このキャラクターに足します（いくつでも）。\n"
                                u"トップノードを選べば、その中のコントローラーが全部入ります。\n"
                                u"キャラクターが追いかけている小物があれば、それも足してください")
        self.add_btn.clicked.connect(self.add_requested)
        self.remove_btn = QtWidgets.QPushButton(u"－ 除外")
        self.remove_btn.setToolTip(u"このリストで選んだオブジェクトを、キャラクターから外します（シーンのオブジェクトは消えません）")
        self.remove_btn.clicked.connect(lambda: self.remove_requested.emit(self.selected()))
        self.first = QtWidgets.QSpinBox()
        self.first.setRange(-100000, 1000000)
        self.first.setKeyboardTracking(False)
        self.first.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.first.setMaximumWidth(56)
        self.first.installEventFilter(no_wheel)
        self.first.setToolTip(u"AE の素材の 1 枚目が、Maya の何フレーム目をレンダーしたものか。\n"
                              u"連番のファイル名の番号か Origin frame から自動で決まります。ずれているときだけ直してください")
        self.first.valueChanged.connect(lambda value: self.first_changed.emit(int(value)))
        self.first_auto = QtWidgets.QPushButton(u"自動に戻す")
        self.first_auto.setToolTip(u"素材の 1 枚目のフレームを、また自動で決めます")
        self.first_auto.clicked.connect(lambda: self.first_changed.emit(None))
        self.first_label = QtWidgets.QLabel(u"素材の 1 枚目 = Maya の")
        self.first_unit = QtWidgets.QLabel(u"F")
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet(NOTE_STYLE)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 3, 4, 6)
        layout.setSpacing(4)
        layout.addWidget(self.objects)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addWidget(self.add_btn)
        buttons.addWidget(self.remove_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        first = QtWidgets.QHBoxLayout()
        for widget in (self.first_label, self.first, self.first_unit, self.first_auto):
            first.addWidget(widget)
        first.addStretch(1)
        layout.addLayout(first)
        layout.addWidget(self.note)
        self._update_buttons()

    def selected(self) -> List[str]:
        return [i.data(ID_ROLE) for i in self.objects.selectedItems()]

    def _update_buttons(self) -> None:
        self.remove_btn.setEnabled(bool(self.objects.selectedItems()))

    def set_row(self, row: dict) -> None:
        info = row.get("info") or {}
        names = [m["name"] for m in row["members"]]
        if [self.objects.item(i).data(ID_ROLE) for i in range(self.objects.count())] != names:
            chosen = self.selected()
            self.objects.clear()
            for name in names:
                item = QtWidgets.QListWidgetItem(_short(name))
                item.setData(ID_ROLE, name)
                self.objects.addItem(item)
                item.setSelected(name in chosen)
            self._update_buttons()
        for i, name in enumerate(names):
            missing = _short(name) in (info.get("missing") or [])
            item = self.objects.item(i)
            item.setText(_short(name) + (u"（見つかりません）" if missing else u""))
            item.setToolTip(name)
            item.setForeground(QtGui.QBrush(QtGui.QColor("#e0b050")) if missing else QtGui.QBrush())
        rows = min(max(len(names), MIN_OBJECT_ROWS), MAX_OBJECT_ROWS)
        self.objects.setFixedHeight(rows * max(self.objects.sizeHintForRow(0), self.fontMetrics().height() + 2) + 6)
        known = info.get("first") is not None
        for widget in (self.first_label, self.first, self.first_unit):
            widget.setVisible(known)
        self.first_auto.setVisible(known and row.get("first_frame") is not None)
        if known and not self.first.hasFocus():
            self.first.blockSignals(True)
            self.first.setValue(int(info["first"]))
            self.first.blockSignals(False)
        self.note.setText(curves_text(info))
        self.note.setVisible(bool(self.note.text()))
        self.resized.emit()


class KomaView(QtWidgets.QWidget):
    add_requested = QtCore.Signal()                # characters from Maya's selection
    remove_requested = QtCore.Signal(list)         # character ids
    renamed = QtCore.Signal(str, str)
    enabled_changed = QtCore.Signal(str, bool)
    layer_chosen = QtCore.Signal(str, object)      # id, AUTO | NONE | the layer
    objects_add_requested = QtCore.Signal(str)
    objects_remove_requested = QtCore.Signal(str, list)
    first_changed = QtCore.Signal(str, object)
    all_enabled_changed = QtCore.Signal(bool)
    follow_changed = QtCore.Signal(bool)
    markers_changed = QtCore.Signal(bool)          # the selected character's keys on the Time Slider (D-58)
    hold_changed = QtCore.Signal(bool)             # correcting a picture changes that picture only (D-59)
    update_requested = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data: dict = {"characters": [], "candidates": [], "comp": None}
        self._items: Dict[str, QtWidgets.QTreeWidgetItem] = {}
        self._combos: Dict[str, LayerCombo] = {}
        self._boxes: Dict[str, ObjectBox] = {}
        self._filling = False
        self._no_wheel = _NoWheel(self)

        self.enabled_check = QtWidgets.QCheckBox(u"コマ割りを効かせる")
        self.enabled_check.setToolTip(u"オフ: 全員が割る前の動きに戻ります（キーはどちらでも変わりません）。\n"
                                      u"AE に渡すレンダーの前と、ベイクする前はオフにしてください（二重に割られます）")
        self.enabled_check.clicked.connect(lambda on: self.all_enabled_changed.emit(bool(on)))
        self.follow_check = QtWidgets.QCheckBox(u"自動で追う")
        self.follow_check.setToolTip(u"オン: AE のタイムリマップを変えると、数秒でこのシーンにも入ります。\n"
                                     u"オフ: 「AE から更新」を押したときだけ入ります。\nどちらも AE は読むだけで、何も変えません")
        self.follow_check.clicked.connect(lambda on: self.follow_changed.emit(bool(on)))
        self.markers_check = QtWidgets.QCheckBox(u"選択中のキャラのリマップのキー位置を出す")
        self.markers_check.setToolTip(u"オン: Maya で選んだコントローラーのキャラクターの、AE のタイムリマップのキーの位置を、\n"
                                      u"タイムスライダーに緑のマーカーで出します。別のキャラクターを選ぶと切り替わり、\n"
                                      u"キャラクターのものを何も選んでいないときは消えます。\n"
                                      u"別のレイヤーにリンクしているなど、式があるときは、絵が変わるフレームに出します。\n"
                                      u"表示だけです（シーンに保存されず、Ctrl+Z にも入りません）")
        self.markers_check.clicked.connect(lambda on: self.markers_changed.emit(bool(on)))
        self.hold_check = QtWidgets.QCheckBox(u"直した絵だけを変える（前後の絵を留める）")
        self.hold_check.setToolTip(u"オン: ポーズを直してキーを打つと、ほかの絵が動かないように、前後の絵にも元のポーズのキーを足します。\n"
                                   u"例: 1F・3F・5F を使っていて 4F で直すと、変わるのは 3F の絵だけです（5F にキーがなくても動きません）。\n"
                                   u"キーを足すのは、AE のタイムリマップで使っているフレームだけです。\n"
                                   u"オフ: ふつうの Maya と同じで、次のキーまでの間の絵も補間で変わります。\n"
                                   u"動きを作っている間はオフ、仕上げで 1 枚だけ直すときにオンが向いています。\n"
                                   u"はじめてキーを打つチャンネルは留められません（Maya と同じで、全体が変わります）")
        self.hold_check.clicked.connect(lambda on: self.hold_changed.emit(bool(on)))
        self.update_btn = QtWidgets.QPushButton(u"AE から更新")
        self.update_btn.setToolTip(u"つないだレイヤーのタイムリマップを、今 AE から読み直します。\n"
                                   u"AE で開いているコンポのレイヤーも、プルダウンに読み直します")
        self.update_btn.clicked.connect(self.update_requested)
        self.comp_label = QtWidgets.QLabel()
        self.comp_label.setWordWrap(True)

        self.tree = QtWidgets.QTreeWidget()
        self.tree.setColumnCount(len(COLUMNS))
        self.tree.setHeaderLabels(list(COLUMNS))
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setIndentation(14)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree.setMinimumHeight(150)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(40)
        header.setSectionsMovable(False)
        for column, mode in ((NAME, QtWidgets.QHeaderView.ResizeMode.Stretch),
                             (LAYER, QtWidgets.QHeaderView.ResizeMode.Stretch),
                             (USED, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)):
            header.setSectionResizeMode(column, mode)
        head = self.tree.headerItem()
        head.setToolTip(NAME, u"チェックを外すと、そのキャラクターだけ割る前の動きに戻ります。\n"
                              u"ダブルクリックで名前を変えられます。▸ で開くとオブジェクトの一覧が出ます")
        head.setToolTip(LAYER, u"どのレイヤーのタイムリマップで割っているか。名前の近いレイヤーに自動でつなぎます。\n"
                               u"違うときは、AE で今開いているコンポのレイヤーから選んでください")
        head.setToolTip(USED, u"今のフレームで、何フレーム目のポーズを使っているか")
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.itemDoubleClicked.connect(self._double_clicked)
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        self.empty = QtWidgets.QLabel(u"Maya でキャラクターのトップノードを選んで（いくつでも）、"
                                      u"下の「＋ キャラクター」を押してください", self.tree.viewport())
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet(NOTE_STYLE)
        self.tree.viewport().installEventFilter(self)

        self.add_btn = QtWidgets.QPushButton(u"＋ キャラクター")
        self.add_btn.setToolTip(u"Maya で選んでいるトップノードを、1 つずつキャラクターにします。\n"
                                u"名前はトップノードの名前になり、名前の近い AE のレイヤーを自動で探します")
        self.add_btn.clicked.connect(self.add_requested)
        self.remove_btn = QtWidgets.QPushButton(u"－ 外す")
        self.remove_btn.setToolTip(u"選んだキャラクターをこのリストから外します（割る前の動きに戻ります。オブジェクトは消えません）")
        self.remove_btn.clicked.connect(lambda: self.remove_requested.emit(self.selected()))
        self.problems = QtWidgets.QLabel()
        self.problems.setWordWrap(True)
        self.problems.setStyleSheet(PROBLEM_STYLE)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet(NOTE_STYLE)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        layout.addLayout(self._row(self.enabled_check, self.follow_check, None))
        layout.addLayout(self._row(self.comp_label, self.update_btn))
        layout.addWidget(self.tree, 1)
        layout.addLayout(self._row(self.add_btn, self.remove_btn, None))
        layout.addWidget(self.markers_check)
        layout.addWidget(self.hold_check)
        layout.addWidget(self.problems)
        layout.addWidget(self.status)
        self.set_data({})

    @staticmethod
    def _row(*widgets) -> QtWidgets.QHBoxLayout:
        row = QtWidgets.QHBoxLayout()
        for widget in widgets:
            if widget is None:
                row.addStretch(1)
            else:
                row.addWidget(widget, 1 if isinstance(widget, QtWidgets.QLabel) else 0)
        return row

    # -- data in ----------------------------------------------------------------------------------
    def set_data(self, data: dict) -> None:
        """{"enabled", "following", "markers", "hold", "connected": AE is there, "comp": {id, name} or None, "candidates": [layer],
        "others": layers without a Time Remap, "problem": text about AE or None,
        "characters": [{"id", "name", "enabled", "link", "link_by", "members", "first_frame", "read": it has a
        reading, "info": koma.project()'s, "error": text or None}]}"""
        self._data = data = dict({"enabled": True, "following": True, "markers": True, "hold": False, "connected": False, "comp": None,
                                  "candidates": [],
                                  "others": 0, "problem": None, "characters": []}, **data)
        self._filling = True
        try:
            for check, value in ((self.enabled_check, data["enabled"]), (self.follow_check, data["following"]),
                                 (self.markers_check, data["markers"]), (self.hold_check, data["hold"])):
                check.blockSignals(True)
                check.setChecked(bool(value))
                check.blockSignals(False)
            self.update_btn.setEnabled(bool(data["connected"]))
            self._show_comp()
            ids = [row["id"] for row in data["characters"]]
            if ids != [self.tree.topLevelItem(i).data(NAME, ID_ROLE) for i in range(self.tree.topLevelItemCount())]:
                self._rebuild(data["characters"])
            for row in data["characters"]:
                self._fill(row)
        finally:
            self._filling = False
        self.empty.setVisible(not data["characters"])
        self._show_problems()
        self._update_buttons()

    def _show_comp(self) -> None:
        data = self._data
        if not data["connected"]:
            text = u"AE は未接続です（割り方は最後に読んだまま）" if data["characters"] else u"AE は未接続です"
        elif data["comp"]:
            text = u"AE のコンポ: %s" % data["comp"]["name"]
            if not data["candidates"]:
                text += u"（タイムリマップのレイヤーなし）"
        else:
            text = u"AE でコンポを開いてください"
        self.comp_label.setText(text)

    def _rebuild(self, rows: List[dict]) -> None:
        opened = [i for i, item in self._items.items() if item.isExpanded()]
        chosen = self.selected()
        self.tree.clear()
        self._items, self._combos, self._boxes = {}, {}, {}
        for row in rows:
            char_id = row["id"]
            item = QtWidgets.QTreeWidgetItem(self.tree)
            item.setData(NAME, ID_ROLE, char_id)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable
                          | Qt.ItemFlag.ItemIsUserCheckable)
            combo = LayerCombo()
            combo.installEventFilter(self._no_wheel)
            combo.activated.connect(lambda index, i=char_id: self._combo_chosen(i, index))
            self.tree.setItemWidget(item, LAYER, combo)
            child = QtWidgets.QTreeWidgetItem(item)
            child.setFlags(Qt.ItemFlag.ItemIsEnabled)
            box = ObjectBox(self._no_wheel)
            box.add_requested.connect(lambda i=char_id: self.objects_add_requested.emit(i))
            box.remove_requested.connect(lambda names, i=char_id: self.objects_remove_requested.emit(i, names))
            box.first_changed.connect(lambda frame, i=char_id: self.first_changed.emit(i, frame))
            box.resized.connect(lambda c=child, b=box: self._fit(c, b))
            child.setFirstColumnSpanned(True)
            self.tree.setItemWidget(child, NAME, box)
            self._items[char_id], self._combos[char_id], self._boxes[char_id] = item, combo, box
            item.setExpanded(char_id in opened)
            item.setSelected(char_id in chosen)

    def _fit(self, child: QtWidgets.QTreeWidgetItem, box: ObjectBox) -> None:
        width = max(self.tree.viewport().width() - 2 * self.tree.indentation(), 120)
        height = box.layout().heightForWidth(width) if box.layout().hasHeightForWidth() else box.sizeHint().height()
        if child.sizeHint(NAME).height() != height:
            child.setSizeHint(NAME, QtCore.QSize(0, height))
            self.tree.scheduleDelayedItemsLayout()

    def _fill(self, row: dict) -> None:
        item, combo = self._items[row["id"]], self._combos[row["id"]]
        if item.text(NAME) != row["name"]:
            item.setText(NAME, row["name"])
        item.setToolTip(NAME, u"%s\nオブジェクト %d 個（▸ で開きます。ダブルクリックで名前を変えます）" % (
            row["name"], len(row["members"])))
        state = Qt.CheckState.Checked if row["enabled"] else Qt.CheckState.Unchecked
        if item.checkState(NAME) != state:
            item.setCheckState(NAME, state)
        if not combo.is_open():                          # not under the user's pointer
            entries = layer_entries(row, self._data["candidates"], self._data["comp"])
            if entries != combo.entries:
                combo.clear()
                combo.addItems([text for text, _value in entries])
                combo.insertSeparator(2)
                combo.entries = entries
            index = current_entry(row, self._data["candidates"])
            combo.setCurrentIndex(index + (1 if index >= 2 else 0))
            missing = self._unlinked(row)
            combo.setStyleSheet("QComboBox { color: #e0b050; }" if missing or row.get("error") else "")
            if row.get("link"):
                tip = u"%s / %s\n%s" % (row["link"]["comp"], row["link"]["layer"],
                                       u"名前で自動でつなぎました" if row.get("link_by") == "auto" else u"手で選びました")
            else:
                tip = u"名前の近いレイヤーが見つかっていません。ここから選んでください" if missing else u"どのレイヤーにもつないでいません"
            combo.setToolTip(tip)
        self._boxes[row["id"]].set_row(row)

    @staticmethod
    def _unlinked(row: dict) -> bool:
        return not row.get("link") and row.get("link_by") != "manual"

    def _show_problems(self) -> None:
        lines = [self._data["problem"]] if self._data["problem"] else []
        waiting = [r["name"] for r in self._data["characters"] if self._unlinked(r)]
        if waiting and self._data["connected"] and self._data["comp"]:
            lines.append(u"%s: 名前の近いレイヤーがありません。プルダウンで選んでください。" % u"、".join(waiting))
        for row in self._data["characters"]:
            if row.get("error"):
                lines.append(u"%s: %s（最後に読んだ割り方のままです）" % (row["name"], row["error"]))
            if (row.get("info") or {}).get("missing"):
                lines.append(u"%s: オブジェクトが見つかりません（%s）。" % (row["name"], u"、".join(row["info"]["missing"][:3])))
        self.problems.setText(u"\n".join(lines))
        self.problems.setVisible(bool(lines))

    def say(self, text: str) -> None:
        self.status.setText(text)

    def show_frames(self, frames: Dict[str, tuple]) -> None:
        """{id: (current frame, frame whose pose is shown, None: nothing is held here)}"""
        self._filling = True
        try:
            for row in self._data["characters"]:
                item = self._items.get(row["id"])
                now, shown = frames.get(row["id"], (None, None))
                if item is None:
                    continue
                held = shown is not None and abs(shown - now) > 1e-3
                if shown is None:
                    text = u"—"
                    tip = u"割っていません（元のキーの動きのまま）" if row.get("read") or not row.get("link") \
                        else u"AE から読んでいます"
                elif held:
                    text = u"%s→%s" % (frame_text(now), frame_text(shown))
                    tip = u"%sF では %sF のポーズを使っています。\nここでキーを打つと %sF に入ります" % (
                        frame_text(now), frame_text(shown), frame_text(shown))
                else:
                    text, tip = frame_text(shown), u"このフレームのポーズを使っています"
                if item.text(USED) != text:
                    item.setText(USED, text)
                    item.setTextAlignment(USED, Qt.AlignmentFlag.AlignCenter)
                    font = item.font(USED)
                    font.setBold(held)
                    item.setFont(USED, font)
                    item.setForeground(USED, QtGui.QBrush(QtGui.QColor("#ffd27a" if held else "#a8a8a8")))
                item.setToolTip(USED, tip)
        finally:
            self._filling = False

    # -- what the user does -------------------------------------------------------------------------
    def selected(self) -> List[str]:
        return [i.data(NAME, ID_ROLE) for i in self.tree.selectedItems() if i.parent() is None]

    def _update_buttons(self) -> None:
        self.remove_btn.setEnabled(bool(self.selected()))

    def _double_clicked(self, item, column) -> None:
        if item.parent() is None and column == NAME:
            self.tree.editItem(item, NAME)

    def _item_changed(self, item, column) -> None:
        if self._filling or column != NAME or item.parent() is not None:
            return
        char_id = item.data(NAME, ID_ROLE)
        row = next((r for r in self._data["characters"] if r["id"] == char_id), None)
        if row is None:
            return
        enabled = item.checkState(NAME) == Qt.CheckState.Checked
        if enabled != bool(row["enabled"]):
            row["enabled"] = enabled
            self.enabled_changed.emit(char_id, enabled)
            return
        name = item.text(NAME).strip()
        if name and name != row["name"]:
            self.renamed.emit(char_id, name)
        else:                                            # empty: the old name stays
            self._filling = True
            item.setText(NAME, row["name"])
            self._filling = False

    def _combo_chosen(self, char_id: str, index: int) -> None:
        combo = self._combos[char_id]
        entries = combo.entries
        value = entries[index - 1 if index > 2 else index][1]
        if value != "current":
            self.layer_chosen.emit(char_id, value)

    def eventFilter(self, obj, event):
        if obj is self.tree.viewport() and event.type() == QtCore.QEvent.Type.Resize:
            self.empty.setGeometry(self.tree.viewport().rect().adjusted(12, 8, -12, -8))
            for char_id, box in self._boxes.items():
                self._fit(self._items[char_id].child(0), box)
        return False
