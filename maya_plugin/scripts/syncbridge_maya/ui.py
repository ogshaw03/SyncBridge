"""SyncBridge panel for Maya: state on top, then tabs (time warp / sync and settings / layers / characters / other).

    import syncbridge_maya.ui as sbui
    sbui.show()

PySide2 (Maya 2023/2024) or PySide6 (Maya 2025+), R-6.
"""
from __future__ import annotations

from maya import OpenMayaUI as omui
from maya import cmds

import os

try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance

from syncbridge import __version__, protocol
from syncbridge.core import layer_mapping as core_layer_mapping
from syncbridge.core import scene_sync
from . import comp_guide, hot_reload, key_markers, layer_mapping, maya_markers, pixel_mapping, service, snapshots, timing

WINDOW_NAME = "SyncBridgePanel"
UPDATE_CHECK_MS = 3000           # how often the panel looks for a newly installed version (install.json)
# <maya folder>/icons next to scripts/ (repository: maya_plugin/icons; release: <install>/maya/icons)
ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "icons")
LOGO_FILE = os.path.join(ICON_DIR, "syncbridge_logo.png")
LOGO_SIZE = 32
_window = None


def _logo_label():
    """The SyncBridge icon for the top left corner (empty when the file is missing)."""
    label = QtWidgets.QLabel()
    pixmap = QtGui.QPixmap(LOGO_FILE)
    if not pixmap.isNull():
        label.setPixmap(pixmap.scaled(LOGO_SIZE, LOGO_SIZE, QtCore.Qt.KeepAspectRatio,
                                      QtCore.Qt.SmoothTransformation))
        label.setToolTip("SyncBridge %s" % __version__)
    return label


def _maya_main_window():
    ptr = omui.MQtUtil.mainWindow()
    return wrapInstance(int(ptr), QtWidgets.QWidget) if ptr is not None else None


GREEN, GREY = "#5cc85c", "#7a7a7a"
PRIMARY_STYLE = ("QPushButton { background: #3f6d8f; font-weight: bold; } "
                 "QPushButton:disabled { background: #4a4a4a; }")
TAB_VAR = "syncBridgePanelTab"


def _note(text: str) -> QtWidgets.QLabel:
    """A grey explanation under the controls."""
    label = QtWidgets.QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: #a8a8a8;")
    return label


def _row(*widgets) -> QtWidgets.QHBoxLayout:
    """Widgets side by side; None is a stretch."""
    row = QtWidgets.QHBoxLayout()
    for widget in widgets:
        if widget is None:
            row.addStretch(1)
        elif isinstance(widget, QtWidgets.QLayout):
            row.addLayout(widget)
        else:
            row.addWidget(widget)
    return row


def _group(title: str, *items) -> QtWidgets.QGroupBox:
    box = QtWidgets.QGroupBox(title)
    layout = QtWidgets.QVBoxLayout(box)
    layout.setSpacing(6)
    for item in items:
        if isinstance(item, QtWidgets.QLayout):
            layout.addLayout(item)
        else:
            layout.addWidget(item)
    return box


def _tab(*items) -> QtWidgets.QWidget:
    page = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(page)
    for item in items:
        if isinstance(item, QtWidgets.QLayout):
            layout.addLayout(item)
        else:
            layout.addWidget(item)
    layout.addStretch(1)
    return page


def _dot(label: QtWidgets.QLabel, text: str, on: bool) -> None:
    label.setText(u"<span style='color:%s'>●</span> %s" % (GREEN if on else GREY, text))


class SyncBridgePanel(QtWidgets.QDialog):
    """Connection and state on top, the Origin frame, then the tabs (UI/UX proposal, 2026-10-27)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName(WINDOW_NAME)
        self.setWindowTitle("SyncBridge %s" % __version__)
        self.setWindowFlags(self.windowFlags() | QtCore.Qt.Tool)
        if os.path.isfile(LOGO_FILE):
            self.setWindowIcon(QtGui.QIcon(LOGO_FILE))
        self.setMinimumWidth(380)            # what the contents need in Maya: five tab names, the rows of the last tab
        self.busy = False
        self._had_ae = False

        # -- connection and state: one look tells what is connected and what is on
        self.connect_btn = QtWidgets.QPushButton(u"接続")
        self.connect_btn.clicked.connect(self.toggle_connection)
        self.server_state, self.ae_state = QtWidgets.QLabel(), QtWidgets.QLabel()
        self.time_state, self.live_state = QtWidgets.QLabel(), QtWidgets.QLabel()
        for label in (self.server_state, self.ae_state, self.time_state, self.live_state):
            label.setTextFormat(QtCore.Qt.RichText)

        self.origin = QtWidgets.QDoubleSpinBox()
        self.origin.setRange(-1e6, 1e6)
        self.origin.setDecimals(2)
        self.origin.setValue(timing.origin())          # one Origin frame, kept in the scene (D-38)
        self.origin.setToolTip(u"AE のコンポの 0 秒にあたる Maya のフレーム（ふつうはレンダーの開始フレーム）。\n"
                               u"シーンに保存され、AE のパネル・時間の同期・転送・レイヤーマップのすべてで共通です")
        self.align_origin_btn = QtWidgets.QPushButton(u"今の位置で合わせる")
        self.align_origin_btn.setToolTip(u"Maya の今のフレームと AE の今の時間が同じ瞬間になるように、Origin frame を計算して入れます\n"
                                         u"（AE で開いているコンプを使います。タイムスライダーの同期を切ってから、"
                                         u"それぞれ合わせたい位置に置いて押してください）")
        self.align_origin_btn.clicked.connect(self.align_origin)

        # -- time warp: Mode and Tolerance are rarely changed, folded under "詳細" (the user, 2026-10-27)
        self.mode = QtWidgets.QComboBox()
        self.mode.addItems(["editable", "precision"])
        self.tolerance = QtWidgets.QDoubleSpinBox()
        self.tolerance.setRange(0.001, 10.0)
        self.tolerance.setDecimals(3)
        self.tolerance.setSingleStep(0.05)
        self.tolerance.setValue(0.1)
        self.to_ae = QtWidgets.QPushButton(u"タイムワープを AE へ  →")
        self.to_ae.setToolTip(u"この Scene Time Warp を、AE で選んでいるレイヤーのタイムリマップにします（AE で確認してから適用）")
        self.from_ae = QtWidgets.QPushButton(u"←  AE から読み込む")
        self.from_ae.setToolTip(u"AE で選んでいるレイヤーのタイムリマップを、この Scene Time Warp にします（確認してから適用）")
        for button in (self.to_ae, self.from_ae):
            button.setMinimumHeight(30)
            button.setStyleSheet(PRIMARY_STYLE)
        self.to_ae.clicked.connect(lambda: self.transfer("maya2ae"))
        self.from_ae.clicked.connect(lambda: self.transfer("ae2maya"))
        self.detail_btn = QtWidgets.QToolButton()
        self.detail_btn.setCheckable(True)
        self.detail_btn.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)   # "▸" was a box in mayapy
        self.detail_btn.setStyleSheet("QToolButton { border: none; color: #9a9a9a; }")
        self.detail_box = QtWidgets.QWidget()
        detail_form = QtWidgets.QFormLayout(self.detail_box)
        detail_form.setContentsMargins(12, 0, 0, 0)
        detail_form.addRow(u"モード", self.mode)
        detail_form.addRow(u"許容誤差（フレーム）", self.tolerance)
        self.detail_box.setVisible(False)
        self.detail_btn.toggled.connect(self.show_detail)
        self.mode.currentIndexChanged.connect(self.show_detail)
        self.tolerance.valueChanged.connect(self.show_detail)

        self.save_btn = QtWidgets.QPushButton(u"保存")
        self.save_btn.setToolTip(u"今の Scene Time Warp を名前を付けて保存します")
        self.restore_btn = QtWidgets.QPushButton(u"復元…")
        self.restore_btn.setToolTip(u"保存したタイムワープか、転送前の自動バックアップを書き戻します")
        self.retime_btn = QtWidgets.QPushButton(u"範囲変更…")
        self.retime_btn.setToolTip(u"形を保ったまま、キーを指定したフレーム範囲に伸縮します")
        self.save_btn.clicked.connect(self.save_warp)
        self.restore_btn.clicked.connect(self.restore_warp)
        self.retime_btn.clicked.connect(self.retime_warp)

        # -- time slider sync (D-22) and scene settings (D-21)
        self.time_sync_check = QtWidgets.QCheckBox(u"同期する")
        self.time_sync_check.setToolTip(u"Maya と AE のどちらで時間を動かしても、もう片方が同じ時間に移ります\n"
                                        u"（Origin frame = AE のコンポの 0 秒。AE のパネルと共通のスイッチ）")
        self.follow_check = QtWidgets.QCheckBox(u"再生中も追従")
        self.follow_check.setToolTip(u"オフ: 再生中は送らず、止めた位置だけを AE に送ります")
        self.time_sync_check.clicked.connect(self.toggle_time_sync)
        self.follow_check.clicked.connect(self.toggle_follow)
        self.origin.valueChanged.connect(service.set_time_origin)
        chosen = _saved_setting_items()
        self.setting_checks = {}
        for item in scene_sync.ITEMS:
            check = QtWidgets.QCheckBox(scene_sync.ITEM_LABELS[item])
            check.setChecked(item in chosen)
            check.toggled.connect(self.save_setting_items)
            self.setting_checks[item] = check
        self.settings_to_ae = QtWidgets.QPushButton(u"Maya の設定を AE へ  →")
        self.settings_to_ae.setToolTip(u"チェックした設定を、AE のアクティブなコンポに送ります（AE で確認してから適用）")
        self.settings_from_ae = QtWidgets.QPushButton(u"←  AE の設定を Maya へ")
        self.settings_from_ae.setToolTip(u"AE のアクティブなコンポのチェックした設定を、このシーンに適用します（確認してから適用）")
        self.settings_to_ae.clicked.connect(lambda: self.send_settings("maya2ae"))
        self.settings_from_ae.clicked.connect(lambda: self.send_settings("ae2maya"))

        # -- layers (D-24, D-28): set in the layer map window; the panel opens it and the viewer
        from .layer_map_view import make_live_check
        from .motion_transfer import MotionTransfer
        self.pm_summary = QtWidgets.QLabel()
        self.pm_summary.setWordWrap(True)
        self.pm_layer_map = QtWidgets.QPushButton(u"レイヤーマップ")
        self.pm_layer_map.setToolTip(u"AE のレイヤーと SyncBridge の Maya レイヤー（カメラと表示するオブジェクト）を、"
                                     u"ノードをつなぐ形で対応付けます")
        self.pm_layer_map.clicked.connect(self.open_layer_map)
        self.pm_viewer = QtWidgets.QPushButton(u"ビューアー")
        self.pm_viewer.setToolTip(u"Maya レイヤーをそれぞれのカメラで描いて AE のように重ねて見ます（D-33）")
        self.pm_viewer.clicked.connect(self.open_viewer)
        for button in (self.pm_layer_map, self.pm_viewer):
            button.setMinimumHeight(30)
            button.setStyleSheet(PRIMARY_STYLE)
        self.live_check = make_live_check()               # D-41, shared with the layer map, the viewer and AE
        self.live_check.toggled.connect(self.toggle_live)
        self.motion = MotionTransfer(self, lambda text, error=False: self.write(text))
        self.motion_btn = QtWidgets.QPushButton(u"すべてのアニメーションを転送…")
        self.motion_btn.setToolTip(u"つないだ AE のレイヤーの動きを、各 Maya レイヤーの専用カメラのキーにします（確認してから適用）")
        self.motion_btn.clicked.connect(self.motion.all)

        # -- other tools: the resolution frame (D-16) and the AE key markers (D-18)
        width, height = comp_guide.last_size()
        self.guide_width, self.guide_height = QtWidgets.QSpinBox(), QtWidgets.QSpinBox()
        for box, value in ((self.guide_width, width), (self.guide_height, height)):
            box.setRange(1, 32768)
            box.setValue(value)
        self.guide_preset = QtWidgets.QComboBox()
        self.guide_preset.addItem(u"プリセット…")
        for name, w, h in comp_guide.PRESETS:
            self.guide_preset.addItem(u"%s  %d x %d" % (name, w, h), (w, h))
        self.guide_preset.activated.connect(self.apply_guide_preset)
        self.show_guide_btn = QtWidgets.QPushButton(u"枠を表示")
        self.show_guide_btn.setToolTip(u"この大きさの枠を、最後にクリックしたビューのカメラに表示します\n"
                                       u"（Maya のレンダー解像度の中央に等倍）")
        self.show_guide_btn.clicked.connect(self.show_guide)
        self.clear_guide_btn = QtWidgets.QPushButton(u"枠を消す")
        self.clear_guide_btn.setToolTip(u"表示中の解像度の枠をビューから消します")
        self.clear_guide_btn.clicked.connect(self.clear_guide)
        self.markers_label = QtWidgets.QLabel()
        self.markers_label.setWordWrap(True)
        self.clear_markers_btn = QtWidgets.QPushButton(u"マーカーを消す")
        self.clear_markers_btn.setToolTip(u"AE から送ったリマップのキー位置（ブックマークとビューの表示）を、このシーンから消します")
        self.clear_markers_btn.clicked.connect(self.clear_markers)
        # D-55: markers made in Maya alone, from the keys of SB_MARKERS
        self.maya_markers_label = QtWidgets.QLabel()
        self.maya_markers_label.setWordWrap(True)
        self.add_marker_btn = QtWidgets.QPushButton(u"今のフレームに打つ")
        self.add_marker_btn.setToolTip(u"今のフレームにマーカーを打ちます（SB_MARKERS のキー。Ctrl+Z で戻せます）")
        self.add_marker_btn.clicked.connect(self.add_marker)
        self.remove_marker_btn = QtWidgets.QPushButton(u"今のフレームのを消す")
        self.remove_marker_btn.setToolTip(u"今のフレームから半フレーム以内のマーカーを消します（Ctrl+Z で戻せます）")
        self.remove_marker_btn.clicked.connect(self.remove_marker)
        self.select_markers_btn = QtWidgets.QPushButton(u"ノードを選ぶ")
        self.select_markers_btn.setToolTip(u"SB_MARKERS を選びます。タイムスライダーにキーが出るので、ドラッグで動かしたり、"
                                           u"S キーで打ったり、消したりできます")
        self.select_markers_btn.clicked.connect(self.select_markers)
        self.cleanup_btn = QtWidgets.QPushButton(u"納品用のクリーンアップ…")
        self.cleanup_btn.setToolTip(u"SyncBridge がこのシーンに作ったノード（専用カメラ・レイヤーマップ・マーカーなど）を消します"
                                    u"（確認してから。Scene Time Warp は残します）")
        self.cleanup_btn.clicked.connect(self.cleanup_scene)

        # -- the characters' timing (D-57)
        from .koma_tab import KomaTab
        self.koma = KomaTab(self.write)

        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(500)
        self.log.setMinimumHeight(70)

        # -- layout
        title = QtWidgets.QLabel(u"<b>SyncBridge</b> <span style='color:#9a9a9a'>%s</span>" % __version__)
        head = _row(_logo_label(), title, None, self.connect_btn)
        state = QtWidgets.QFrame()
        state.setObjectName("syncBridgeState")
        state.setStyleSheet("QFrame#syncBridgeState { background: #3a3a3a; border-radius: 4px; }")
        grid = QtWidgets.QGridLayout(state)
        grid.setContentsMargins(8, 6, 8, 6)
        grid.addWidget(self.server_state, 0, 0)
        grid.addWidget(self.ae_state, 0, 1)
        grid.addWidget(self.time_state, 1, 0)
        grid.addWidget(self.live_state, 1, 1)
        grid.setColumnStretch(1, 1)
        origin_note = QtWidgets.QLabel(u"＝ AE のコンポの 0 秒（AE と共通）")
        origin_note.setStyleSheet("color: #a8a8a8;")

        checks = QtWidgets.QGridLayout()
        for index, item in enumerate(scene_sync.ITEMS):
            checks.addWidget(self.setting_checks[item], index // 2, index % 2)
        # Maya's own tab look: a QTabBar::tab style sheet drew black borders in Maya (the user, 2026-10-27)
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setUsesScrollButtons(False)            # five tabs: with a larger font the names are cut, none is hidden
        self.tabs.setElideMode(QtCore.Qt.TextElideMode.ElideRight)
        self.tabs.addTab(_tab(
            _note(u"Maya の Scene Time Warp ⇔ AE で選んでいるレイヤーのタイムリマップ"),
            _group(u"転送", _row(self.to_ae, self.from_ae)),
            _group(u"Scene Time Warp", _row(self.save_btn, self.restore_btn, self.retime_btn)),
            self.detail_btn, self.detail_box), u"タイムワープ")
        self.tabs.addTab(_tab(
            _group(u"タイムスライダー", _row(self.time_sync_check, self.follow_check, None),
                   _note(u"Maya と AE のどちらで時間を動かしても、もう片方が合わせます（AE のパネルと共通）")),
            _group(u"シーン設定", checks, _row(self.settings_to_ae, self.settings_from_ae),
                   _note(u"受け取る側で確認してから適用します"))), u"同期・設定")
        self.tabs.addTab(_tab(
            _group(u"レイヤー（BG スライド・カメラワーク）", self.pm_summary, _row(self.pm_layer_map, self.pm_viewer),
                   _note(u"つなぐのはレイヤーマップで。AE のパネルの「レイヤーの初期位置を Maya へ」で基準を記録します")),
            _group(u"AE の動きを Maya へ", self.live_check, self.motion_btn,
                   _note(u"つないだレイヤーの動きを、各 Maya レイヤーの専用カメラのキーにします"))), u"レイヤー")
        page = QtWidgets.QWidget()
        inner = QtWidgets.QVBoxLayout(page)
        inner.addWidget(self.koma)
        self.tabs.addTab(page, u"キャラのコマ割り")
        self.tabs.setTabToolTip(self.tabs.count() - 1, u"キャラクターごとに、AE のタイムリマップで使っているフレームのポーズを出します")
        self.tabs.addTab(_tab(
            _group(u"解像度の枠",
                   _row(QtWidgets.QLabel(u"幅"), self.guide_width, QtWidgets.QLabel(u"高さ"), self.guide_height,
                        self.guide_preset),
                   _row(None, self.show_guide_btn, self.clear_guide_btn),
                   _note(u"AE のパネルの「解像度の枠」でも出せます")),
            _group(u"Maya のマーカー", self.maya_markers_label,
                   _row(self.add_marker_btn, self.remove_marker_btn, self.select_markers_btn, None),
                   _note(u"SB_MARKERS のキーが、タイムスライダーの水色のマーカーになり、そのフレームではビューの左上にも出ます。"
                         u"AE がなくても使えます")),
            _group(u"リマップのキー位置", _row(self.markers_label, self.clear_markers_btn)),
            _group(u"納品", _row(self.cleanup_btn, None),
                   _note(u"SyncBridge のノードを消して、ツールなしで開けるシーンにします"))), u"その他")
        if cmds.optionVar(exists=TAB_VAR):
            self.tabs.setCurrentIndex(int(cmds.optionVar(q=TAB_VAR)))
        self.tabs.currentChanged.connect(lambda index: cmds.optionVar(intValue=(TAB_VAR, index)))

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(6)
        # the menu bar (D-46): About and update, also from AE's panel
        menubar = QtWidgets.QMenuBar(self)
        help_menu = menubar.addMenu(u"ヘルプ")
        about_action = help_menu.addAction(u"SyncBridge について / 更新…")
        about_action.triggered.connect(self.open_about)
        layout.setMenuBar(menubar)
        # a newly installed version: switch to it without restarting Maya (D-56)
        self.update_bar = QtWidgets.QFrame()
        self.update_bar.setObjectName("syncBridgeUpdate")
        self.update_bar.setStyleSheet("QFrame#syncBridgeUpdate { background: #3f5f4a; border-radius: 4px; }")
        self.update_label = QtWidgets.QLabel()
        self.update_label.setWordWrap(True)
        self.switch_btn = QtWidgets.QPushButton(u"切り替える")
        self.switch_btn.setToolTip(u"Maya を開き直さずに、インストールした版に切り替えます。\n"
                                   u"SyncBridge の画面を閉じて開き直し、接続していたらつなぎ直します")
        self.switch_btn.clicked.connect(self.switch_version)
        bar = QtWidgets.QHBoxLayout(self.update_bar)
        bar.setContentsMargins(8, 4, 6, 4)
        bar.addWidget(self.update_label, 1)
        bar.addWidget(self.switch_btn)
        self.update_bar.hide()
        layout.addWidget(self.update_bar)
        self._update_timer = QtCore.QTimer(self)
        self._update_timer.setInterval(UPDATE_CHECK_MS)
        self._update_timer.timeout.connect(self.check_installed)
        self._update_timer.start()
        self.check_installed()
        layout.addLayout(head)
        layout.addWidget(state)
        layout.addLayout(_row(QtWidgets.QLabel("Origin frame"), self.origin, self.align_origin_btn, None))
        layout.addWidget(origin_note)
        layout.addWidget(self.tabs, 3)
        layout.addWidget(self.log, 1)
        self.resize(440, 600)

        service.add_listener(self.on_event)
        self.show_detail()
        self.refresh()
        self.show_stored_markers()
        self.refresh_pixel_mapping()
        maya_markers.listeners.append(self.show_maya_markers)
        self.show_maya_markers(maya_markers.frames())
        try:
            maya_markers.watch()
        except Exception as exc:
            self.write(u"Maya のマーカーを追えませんでした: %s" % exc)
        try:
            self.koma.start()
        except Exception as exc:
            self.write(u"キャラのコマ割りを始められませんでした: %s" % exc)

    def open_about(self):
        from . import about
        about.show(self, logo=LOGO_FILE)

    # -- a newly installed version (D-56) ----------------------------------------------------------
    def check_installed(self):
        version = hot_reload.pending()
        if version:
            self.update_label.setText(u"SyncBridge %s がインストールされました（使用中は %s）。" % (version, __version__))
        self.update_bar.setVisible(bool(version))
        return version

    def switch_version(self):
        self.switch_btn.setEnabled(False)
        self._update_timer.stop()
        self.write(u"新しい版に切り替えています…")
        import maya.utils
        maya.utils.executeDeferred(hot_reload.switch)      # not inside this panel's slot: it is closed there

    def show_detail(self, *_args):
        opened = self.detail_btn.isChecked()
        self.detail_box.setVisible(opened)
        self.detail_btn.setArrowType(QtCore.Qt.DownArrow if opened else QtCore.Qt.RightArrow)
        self.detail_btn.setText(u"詳細（モード: %s、許容誤差: %g フレーム）" % (
            self.mode.currentText(), self.tolerance.value()))

    def toggle_live(self, enabled: bool):
        try:
            service.set_live_sync(enabled)
        except Exception as exc:
            self.write(u"リアルタイム同期を切り替えられませんでした: %s（先に接続してください）" % exc)
        self.refresh()

    # -- actions -----------------------------------------------------------------
    def toggle_connection(self):
        if service.is_connected():
            service.disconnect()
            return
        self.write(u"接続しています（必要ならサーバーを起動します）...")
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            welcome = service.connect(start_server=True)
            if welcome.get("note"):
                self.write(welcome["note"])
        except Exception as exc:
            self.write(u"接続できませんでした: %s" % exc)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.refresh()

    def options(self) -> dict:
        return {"mode": self.mode.currentText(), "origin": self.origin.value(),
                "tolerance_frames": self.tolerance.value()}

    def transfer(self, direction: str):
        try:
            if direction == "maya2ae":
                service.send_to_ae(self.options())
                self.write(u"タイムワープを AE へ: After Effects で確認してください...")
            else:
                service.receive_from_ae(self.options())
                self.write(u"AE から読み込み: After Effects の応答を待っています...")
        except Exception as exc:
            self.write(u"転送を始められませんでした: %s" % exc)
            return
        self.busy = True
        self.refresh()

    # -- scene settings and time slider sync (D-21, D-22) ---------------------------------------
    def setting_items(self):
        return [item for item in scene_sync.ITEMS if self.setting_checks[item].isChecked()]

    def save_setting_items(self, *_args):
        cmds.optionVar(stringValue=(SETTINGS_ITEMS_VAR, ",".join(self.setting_items())))

    def send_settings(self, direction: str):
        items = self.setting_items()
        if not items:
            self.write(u"送る設定を 1 つ以上チェックしてください。")
            return
        try:
            service.send_settings(direction, items, self.origin.value())
        except Exception as exc:
            self.write(u"設定を送れませんでした: %s" % exc)
            return
        self.write(u"設定 Maya → AE: After Effects で確認してください..." if direction == "maya2ae"
                   else u"設定 AE → Maya: 確認ダイアログを待っています...")
        self.busy = True
        self.refresh()

    def align_origin(self):
        try:
            service.align_origin()
        except Exception as exc:
            self.write(u"AE の時間を読めませんでした: %s" % exc)

    def show_origin_aligned(self, data):
        if data["status"] == "no_comp":
            self.write(u"Origin frame を合わせられませんでした: AE でコンポジションを開いてください。")
            return
        place = u"Maya のフレーム %g と AE のコンポ %s の %.3f 秒" % (data["frame"], data.get("comp") or u"", data["t"])
        if abs(data["origin"] - data["before"]) < 1e-9:
            self.write(u"%s は、すでに合っています（Origin frame %g）。" % (place, data["origin"]))
            if service.time_sync_state()["enabled"]:
                self.write(u"別の位置で合わせるときは、タイムスライダーの同期を切ってから動かしてください。")
            return
        self.origin.blockSignals(True)
        self.origin.setValue(data["origin"])
        self.origin.blockSignals(False)
        self.write(u"%s を合わせました: Origin frame %g → %g。転送済みのタイムワープや動きのキーはそのままなので、"
                   u"必要なら転送し直してください。" % (place, data["before"], data["origin"]))

    def toggle_time_sync(self, checked):
        try:
            service.set_time_sync(checked, self.follow_check.isChecked())
        except Exception as exc:
            self.write(u"タイムスライダーの同期を切り替えられませんでした: %s" % exc)
        self.refresh()

    def toggle_follow(self, checked):
        if service.time_sync_state()["enabled"]:
            try:
                service.set_time_sync(True, checked, lead=False)
            except Exception as exc:
                self.write(u"切り替えられませんでした: %s" % exc)

    def _settings_result(self, reply):
        self.busy = False
        if reply["kind"] == "error":
            self.write(u"設定を送れませんでした: %s" % reply["data"].get("message"))
            return
        data = reply["data"]
        arrow = u"Maya → AE" if data.get("direction") == "maya2ae" else u"AE → Maya"
        status = data.get("status")
        if status == "applied":
            self.write(u"設定 %s を適用しました: %s" % (arrow, _changes_text(data.get("changes"))))
        elif status == "unchanged":
            self.write(u"設定 %s: %s" % (arrow, data.get("message") or u"変更はありません。"))
        elif status == "cancelled":
            self.write(u"設定 %s はキャンセルされました（何も変更していません）。" % arrow)
        else:
            self.write(u"設定 %s: %s" % (arrow, status))
        if status == "applied" and data.get("message"):
            self.write(data["message"])
        for w in data.get("warnings") or []:
            self.write(u"注意: %s" % w)

    # -- Pixel Mapping (D-24, D-28): set in the layer map window ---------------------------------
    def refresh_pixel_mapping(self, *_args):
        try:
            data = layer_mapping.store()
        except Exception as exc:
            self.pm_summary.setText(u"レイヤーマップを読めませんでした: %s" % exc)
            return
        links = data["mappings"]
        if not links:
            self.pm_summary.setText(u"このシーンにはまだ接続がありません。")
            return
        no_ref = sum(1 for m in links if core_layer_mapping.mode_of(m) == "relative" and not m.get("reference"))
        self.pm_summary.setText(u"接続 %d 本（Maya レイヤー %d）%s" % (
            len(links), len(data["maya_layers"]), u"・基準なし %d 本" % no_ref if no_ref else u""))

    def open_layer_map(self):
        from . import layer_map_window
        layer_map_window.show()

    def open_viewer(self):
        from . import viewer_window
        try:
            viewer_window.show()
        except Exception as exc:
            self.write(u"ビューアーを開けませんでした: %s" % exc)

    # -- Scene Time Warp: save / restore / change range ---------------------------------
    def save_warp(self):
        name, ok = QtWidgets.QInputDialog.getText(self, "SyncBridge", u"保存する名前",
                                                  text=snapshots.default_name())
        if not ok:
            return
        try:
            path = snapshots.save(name)
        except Exception as exc:
            self.write(u"保存できませんでした: %s" % exc)
            return
        self.write(u"保存しました: %s" % path)

    def restore_warp(self):
        try:
            items = snapshots.entries()
        except Exception as exc:
            self.write(u"一覧を読めませんでした: %s" % exc)
            return
        if not items:
            self.write(u"保存したタイムワープもバックアップもありません。先に「保存」してください。")
            return
        dialog = RestoreDialog(items, _playback_range(), self)
        if not _exec(dialog):
            return
        path, new_range = dialog.selection()
        self._run_apply(lambda: snapshots.restore(path, new_range), u"復元")

    def retime_warp(self):
        try:
            current = snapshots.current_key_range()
        except Exception as exc:
            self.write(u"Scene Time Warp を読めませんでした: %s" % exc)
            return
        if current is None:
            self.write(u"このシーンには Scene Time Warp がありません。")
            return
        dialog = RangeDialog(u"範囲変更", u"今のキーの範囲: %g〜%g フレーム\n形を保ったまま、次の範囲に伸縮します。" % current,
                             _playback_range(), self)
        if not _exec(dialog):
            return
        start, end = dialog.values()
        self._run_apply(lambda: snapshots.retime_current(start, end), u"範囲変更")

    def _run_apply(self, action, label):
        try:
            result = action()
        except Exception as exc:
            self.write(u"%sできませんでした: %s" % (label, exc))
            return
        if result.get("status") == "applied":
            rb = result.get("app_readback") or {}
            self.write(u"%sしました（読み戻し %s、最大 %.4f f）。元に戻すときは Ctrl+Z を 1 回。"
                       % (label, "PASS" if rb.get("passed") else "FAIL", rb.get("max_error_frames", float("nan"))))
        else:
            self.write(u"%sをキャンセルしました（何も変更していません）" % label)

    def apply_guide_preset(self, index):
        size = self.guide_preset.itemData(index)
        if size:
            self.guide_width.setValue(size[0])
            self.guide_height.setValue(size[1])
        self.guide_preset.setCurrentIndex(0)

    def show_guide(self):
        width, height = self.guide_width.value(), self.guide_height.value()
        try:
            result = comp_guide.show_size(width, height)
        except Exception as exc:
            self.write(u"枠を表示できませんでした: %s" % exc)
            return
        self.write(u"%dx%d の枠を、カメラ %s のビューに表示しました（Maya のレンダー %dx%d）。"
                   % (width, height, result["camera"], result["render"][0], result["render"][1]))
        for w in result.get("warnings") or []:
            self.write(u"注意: %s" % w)

    # -- AE key markers (D-18) ---------------------------------------------------------------
    def show_stored_markers(self):
        """Show the markers stored in this scene (also in the view, where the plug-in draws them)."""
        data = key_markers.stored()
        if not data:
            self.markers_label.setText(u"このシーンにはありません。AE のパネルの「リマップのキー位置」で送れます。")
            self.clear_markers_btn.setEnabled(False)
            return
        frames = [m["frame"] for m in data.get("markers") or []]
        self.markers_label.setText(u"%s / %s のキー %d 個（フレーム %s〜%s、Origin %s）" % (
            data.get("comp", ""), data.get("layer", ""), len(frames),
            key_markers._frame_text(min(frames)) if frames else "-",
            key_markers._frame_text(max(frames)) if frames else "-", key_markers._frame_text(data.get("origin", 0))))
        self.clear_markers_btn.setEnabled(True)
        try:
            key_markers.restore_overlay()
        except Exception as exc:
            self.write(u"マーカーをビューに表示できませんでした: %s" % exc)

    # -- markers made in Maya (D-55) -----------------------------------------------------------
    def show_maya_markers(self, frames):
        try:
            if frames:
                self.maya_markers_label.setText(u"%d 個（フレーム %s）" % (
                    len(frames), u", ".join(key_markers._frame_text(f) for f in frames[:12])
                    + (u" ほか" if len(frames) > 12 else u"")))
            else:
                self.maya_markers_label.setText(u"まだありません。打ちたいフレームで「今のフレームに打つ」を押してください。")
            self.remove_marker_btn.setEnabled(bool(frames))
        except RuntimeError:                                  # the panel was closed (Qt object deleted)
            if self.show_maya_markers in maya_markers.listeners:
                maya_markers.listeners.remove(self.show_maya_markers)

    def add_marker(self):
        try:
            frame = maya_markers.add()
        except Exception as exc:
            self.write(u"マーカーを打てませんでした: %s" % exc)
            return
        self.write(u"フレーム %s にマーカーを打ちました。" % key_markers._frame_text(frame))

    def remove_marker(self):
        try:
            frame = maya_markers.remove()
        except Exception as exc:
            self.write(u"マーカーを消せませんでした: %s" % exc)
            return
        if frame is None:
            self.write(u"今のフレームにはマーカーがありません。")
        else:
            self.write(u"フレーム %s のマーカーを消しました（Ctrl+Z で戻せます）。" % key_markers._frame_text(frame))

    def select_markers(self):
        try:
            maya_markers.select_node()
        except Exception as exc:
            self.write(u"SB_MARKERS を選べませんでした: %s" % exc)
            return
        self.write(u"SB_MARKERS を選びました。タイムスライダーのキーをドラッグで動かせます（S キーで打てます）。")

    def clear_markers(self):
        try:
            count = key_markers.clear()
        except Exception as exc:
            self.write(u"マーカーを消せませんでした: %s" % exc)
            return
        self.write(u"リマップのキー位置 %d 個を消しました（Ctrl+Z で戻せます）。" % count)
        self.show_stored_markers()

    def cleanup_scene(self):
        from . import cleanup, cleanup_dialog
        try:
            found = cleanup.inventory()
            if not found["any"]:
                self.write(u"このシーンには SyncBridge のノードはありません。")
                return
            keep = cleanup_dialog.ask(found, self)
            if keep is None:
                return
            live_stopped = cleanup.close_tools()
        except Exception as exc:
            self.write(u"クリーンアップできませんでした: %s" % exc)
            return
        # after the commands Maya defers when the viewer's panel goes (H-MY-46): one undo restores the scene.
        # A method, not a lambda: Maya names the undo step after the callable.
        self._cleanup_args = (keep, live_stopped)
        cmds.evalDeferred(self.syncbridge_delivery_cleanup, lowestPriority=True)

    def syncbridge_delivery_cleanup(self):
        from . import cleanup
        keep, live_stopped = self._cleanup_args
        try:
            result = cleanup.run(keep_cameras=keep, live_stopped=live_stopped)
        except Exception as exc:
            self.write(u"クリーンアップできませんでした: %s" % exc)
            return
        self.write(cleanup.result_text(result))
        self.show_stored_markers()
        self.refresh_pixel_mapping()

    def clear_guide(self):
        try:
            count = comp_guide.clear()
        except Exception as exc:
            self.write(u"枠を消せませんでした: %s" % exc)
            return
        self.write(u"枠を消しました。" if count else u"表示中の枠はありません。")

    # -- events (main thread) ----------------------------------------------------------
    def on_event(self, event, payload):
        if event == "transfer_result":
            self.busy = False
            if payload["kind"] == "error":
                self.write(u"転送できませんでした: %s" % payload["data"].get("message"))
            else:
                data = payload["data"]
                self.write(protocol.describe_result(data))
                if data.get("message"):
                    self.write(data["message"])
                for w in (data.get("report") or {}).get("warnings", []):
                    self.write(u"注意: %s" % w)
        elif event == "disconnected":
            self.busy = False
            self._had_ae = False
            self.write(u"切断しました: %s" % payload)
        elif event == "connected":
            self.write(u"サーバーに接続しました（ID %s）" % payload.get("client_id"))
        elif event == "request":
            if payload == "apply.request":
                self.write(u"AE から読み込み: Maya の確認ダイアログで適用してください...")
        elif event == "applied":
            status = payload.get("status")
            if status == "applied":
                rb = payload.get("readback") or {}
                self.write(u"AE から読み込みました: キー %s 個、読み戻し %s（最大 %.4f フレーム）。元に戻すときは Ctrl+Z を 1 回。"
                           % (payload.get("keys"), "PASS" if rb.get("passed") else "FAIL",
                              rb.get("max_error_frames", float("nan"))))
            elif status == "cancelled":
                self.write(u"AE からの読み込みはキャンセルしました（何も変更していません）。")
            else:
                self.write(u"AE から読み込めませんでした: %s" % payload.get("message"))
        elif event == "live_applied":
            self.write(payload["text"])
        elif event == "markers":
            if payload.get("status") == "applied":
                self.write(u"AE「%s / %s」のリマップのキー位置を %d 個受け取りました（フレーム %s〜%s）。"
                           u"タイムスライダーのブックマークとビューに表示し、シーンに保存されます。取り消しは Ctrl+Z を 1 回。"
                           % (payload.get("comp", ""), payload.get("layer", ""), payload["count"],
                              payload["first"], payload["last"]))
            else:
                self.write(u"リマップのキー位置を受け取れませんでした: %s" % payload.get("message"))
            self.show_stored_markers()
        elif event == "guide":
            if payload.get("status") == "applied":
                self.write(u"AE のコンポ「%s」（%dx%d）の枠を、カメラ %s のビューに表示しました（Maya のレンダー %dx%d）。"
                           % (payload.get("name") or "", payload["comp"][0], payload["comp"][1], payload["camera"],
                              payload["render"][0], payload["render"][1]))
                for w in payload.get("warnings") or []:
                    self.write(u"注意: %s" % w)
            else:
                self.write(u"枠を表示できませんでした: %s" % payload.get("message"))
        elif event == "settings_result":
            self._settings_result(payload)
        elif event == "settings_applied":
            status = payload.get("status")
            if status == "applied":
                self.write(u"AE の設定をこのシーンに適用しました: %s。元に戻すときは Ctrl+Z を 1 回。"
                           % _changes_text(payload.get("changes")))
            elif status == "cancelled":
                self.write(u"AE → Maya の設定はキャンセルしました（何も変更していません）。")
            else:
                self.write(u"AE の設定を適用できませんでした: %s" % payload.get("message"))
        elif event == "pixelmap":
            if payload.get("reference_recorded"):
                self.write(u"今の見え方を基準として記録しました（カメラは変えていません）: %s。次から AE の BG の動きを足します。"
                           % payload["mapping"]["text"])
                for w in payload.get("warnings") or []:
                    self.write(u"注意: %s" % w)
            elif payload.get("status") == "applied":
                values = u"、".join(u"%s %.6g" % (k, v) for k, v in payload["values"].items()
                                   if not isinstance(v, bool))
                self.write(u"AE のレイヤーの位置をカメラに設定しました: %s（%s、ずれ %.3f, %.3f px、計算上の誤差 %.1e px）。"
                           u"元に戻すときは Ctrl+Z を 1 回。" % (
                               payload["mapping"]["text"], values, payload["shift_px"][0], payload["shift_px"][1],
                               payload["max_error_px"]))
                for w in payload.get("warnings") or []:
                    self.write(u"注意: %s" % w)
            else:
                self.write(u"AE のレイヤーの位置を設定できませんでした: %s" % payload.get("message"))
            self.refresh_pixel_mapping()
        elif event == "layer_map":                       # changed in the layer map window
            self.refresh_pixel_mapping()
        elif event == "timing":                          # the Origin frame (D-38): AE, or another scene
            if abs(self.origin.value() - float(payload)) > 1e-9:
                self.origin.blockSignals(True)
                self.origin.setValue(float(payload))
                self.origin.blockSignals(False)
                self.write(u"Origin frame を %g にしました（AE のパネル・シーンと共通）。" % float(payload))
        elif event == "origin_aligned":                  # D-50
            self.show_origin_aligned(payload)
        elif event == "time_sync_stats":
            self.write(u"同期の計測（Maya が受け取った分）: %s" % payload)
        elif event == "time_sync":
            self.write(u"タイムスライダーの同期: %s" % (
                (u"オン" + (u"（再生中も追従）" if payload.get("follow_playback") else u""))
                if payload.get("enabled") else u"オフ"))
        elif event == "peers":
            ae_now = [p for p in payload if p["app"] == "ae"]
            if bool(ae_now) != self._had_ae:
                self.write(u"After Effects がつながりました" if ae_now else u"After Effects が切断しました")
            self._had_ae = bool(ae_now)
        elif event == "error":
            self.write(u"エラー: %s" % payload.get("message"))
        self.refresh()

    def refresh(self):
        from .layer_map_view import show_live
        connected = service.is_connected()
        _dot(self.server_state, u"サーバー: 接続中" if connected else u"サーバー: 未接続", connected)
        self.server_state.setToolTip(u"ID %s" % service.client().client_id if connected else u"")
        self.connect_btn.setText(u"切断" if connected else u"接続")
        ae = [p for p in service.peers() if p["app"] == "ae"] if connected else []
        _dot(self.ae_state, u"After Effects: 接続中（%s）" % (ae[-1].get("document") or ae[-1]["client_id"]) if ae
             else u"After Effects: 未接続", bool(ae))
        enabled = connected and bool(ae) and not self.busy
        self.to_ae.setEnabled(enabled)
        self.from_ae.setEnabled(enabled)
        self.settings_to_ae.setEnabled(enabled)
        self.settings_from_ae.setEnabled(enabled)
        self.align_origin_btn.setEnabled(connected and bool(ae))
        state = service.time_sync_state()
        for check, value in ((self.time_sync_check, state["enabled"]), (self.follow_check, state["follow_playback"])):
            check.blockSignals(True)
            check.setChecked(bool(value))
            check.blockSignals(False)
        self.time_sync_check.setEnabled(connected)
        self.follow_check.setEnabled(connected)
        self.time_sync_check.setStyleSheet("QCheckBox { color: %s; font-weight: bold; }" % GREEN
                                           if state["enabled"] else "")
        time_on = connected and bool(state["enabled"])
        _dot(self.time_state, u"タイムスライダー同期: %s" % (u"オン" if time_on else u"オフ"), time_on)
        live = service.live_sync_state()
        live_on = connected and bool(live["enabled"])
        show_live(self.live_check, live["enabled"], connected, len(live.get("layers") or []))
        _dot(self.live_state, u"リアルタイム同期: %s" % (u"オン" if live_on else u"オフ"), live_on)
        self.koma.refresh()

    def write(self, text: str):
        self.log.appendPlainText(str(text))

    def closeEvent(self, event):
        self._update_timer.stop()
        self.koma.stop()                                  # koma.watch() goes on: the keys follow without the panel
        service.remove_listener(self.on_event)
        if self.show_maya_markers in maya_markers.listeners:
            maya_markers.listeners.remove(self.show_maya_markers)
        super().closeEvent(event)


def _playback_range():
    return (cmds.playbackOptions(q=True, minTime=True), cmds.playbackOptions(q=True, maxTime=True))


SETTINGS_ITEMS_VAR = "syncBridgeSettingsItems"


def _saved_setting_items():
    """The settings checked last time (all of them the first time)."""
    if cmds.optionVar(exists=SETTINGS_ITEMS_VAR):
        return [i for i in str(cmds.optionVar(q=SETTINGS_ITEMS_VAR)).split(",") if i]
    return list(scene_sync.ITEMS)


def _changes_text(changes) -> str:
    return u"、".join(u"%s %s → %s" % (c["label"], c["before"], c["after"]) for c in changes or []) or u"変更なし"


def _exec(dialog) -> bool:
    run = getattr(dialog, "exec", None) or dialog.exec_      # PySide6 / PySide2
    return bool(run())


def _range_inputs(default):
    start, end = QtWidgets.QDoubleSpinBox(), QtWidgets.QDoubleSpinBox()
    for box, value in ((start, default[0]), (end, default[1])):
        box.setRange(-1e6, 1e6)
        box.setDecimals(2)
        box.setValue(value)
    return start, end


class RangeDialog(QtWidgets.QDialog):
    """Start / end frames, defaulting to the playback range."""

    def __init__(self, title, text, default, parent=None):
        super().__init__(parent)
        self.setWindowTitle("SyncBridge - %s" % title)
        self.start, self.end = _range_inputs(default)
        form = QtWidgets.QFormLayout()
        form.addRow(u"開始フレーム", self.start)
        form.addRow(u"終了フレーム", self.end)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel(text))
        layout.addLayout(form)
        layout.addWidget(buttons)

    def values(self):
        return self.start.value(), self.end.value()

    def _accept(self):
        if self.end.value() <= self.start.value():
            QtWidgets.QMessageBox.warning(self, "SyncBridge", u"終了フレームは開始フレームより後にしてください。")
            return
        self.accept()


class RestoreDialog(QtWidgets.QDialog):
    """Pick a saved warp or an automatic backup; optionally stretch it to a frame range."""

    def __init__(self, items, default_range, parent=None):
        super().__init__(parent)
        self.setWindowTitle(u"SyncBridge - 復元")
        self.setMinimumWidth(560)
        self.items = items
        self.list = QtWidgets.QListWidget()
        for item in items:
            tag = u"保存" if item["kind"] == "snapshot" else u"バックアップ"
            text = u"[%s] %s   %g〜%g f → %g〜%g   %d キー   %s   %s" % (
                tag, item["name"], item["frames"][0], item["frames"][1], item["values"][0], item["values"][1],
                item["keys"], item["modified"].strftime("%Y-%m-%d %H:%M"), item["scene"])
            self.list.addItem(text)
        self.list.setCurrentRow(0)
        self.stretch = QtWidgets.QCheckBox(u"範囲を変更して復元する（形を保ったまま伸縮）")
        self.start, self.end = _range_inputs(default_range)
        self.start.setEnabled(False)
        self.end.setEnabled(False)
        self.stretch.toggled.connect(self.start.setEnabled)
        self.stretch.toggled.connect(self.end.setEnabled)
        form = QtWidgets.QFormLayout()
        form.addRow(u"開始フレーム", self.start)
        form.addRow(u"終了フレーム", self.end)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel(u"書き戻すタイムワープを選んでください（新しい順）。\n"
                                          u"表示: キーの範囲（シーンのフレーム）→ 値の範囲（ワープ後のフレーム）"))
        layout.addWidget(self.list, 1)
        layout.addWidget(self.stretch)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def selection(self):
        path = self.items[self.list.currentRow()]["path"]
        new_range = (self.start.value(), self.end.value()) if self.stretch.isChecked() else None
        return path, new_range

    def _accept(self):
        if self.list.currentRow() < 0:
            return
        if self.stretch.isChecked() and self.end.value() <= self.start.value():
            QtWidgets.QMessageBox.warning(self, "SyncBridge", u"終了フレームは開始フレームより後にしてください。")
            return
        self.accept()


def show() -> SyncBridgePanel:
    global _window
    if _window is not None:
        try:
            _window.close()
            _window.deleteLater()
        except RuntimeError:   # already deleted by Qt
            pass
    _window = SyncBridgePanel(_maya_main_window())
    _window.show()
    return _window
