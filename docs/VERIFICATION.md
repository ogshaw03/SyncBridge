# 検証の方法（Claude が実機で確かめるとき）

Claude が利用者の PC の Maya・AE・Qt を使って変更を確かめる方法と注意をまとめる。どのセッションでもこの手順で行う。
開発ルール 5（未確認の仕様を確認済みとして扱わない）と 6（結果を `PROGRESS.md` に記録）は、ここでも同じ。

| 確かめたいもの | 方法 | 章 |
|---|---|---|
| 変換・計算（core） | unittest | 1 |
| Maya の中の処理・数値・レンダー | mayapy（画面なし） | 2 |
| ビューポートの描画、ウィンドウ、操作の流れ | Maya の GUI を自動で操作して撮る | 3 |
| 画面の見た目（変更前の相談） | Qt / ブラウザのモック | 4 |
| Maya と AE の通信 | AE の代役（`tools/fake_ae.py`） | 5 |
| AE 本体の挙動 | スクリプトとパネルのデバッグ用ポートで自動（画面は操作しない） | 6 |

## 0. 守ること

- **利用者の Maya を止めない・触らない。** 起動中の Maya（プロセス）を終了しない。確認用の Maya は別のプロセスとして起動し、
  スクリプトの最後に自分で `cmds.quit(force=True)` する。
- **利用者の設定を変えない。** GUI でも mayapy でも、環境変数 `MAYA_APP_DIR` をスクラッチのフォルダ（例: `maya_app_dir2023`、
  `maya_app_dir2024`）に向ける。利用者の設定・シェルフ・ウィンドウの位置はそのまま。
- **作業シーンを使わない。** シーンは確認スクリプトが `cmds.file(new=True, force=True)` から作る。`.mb` / `.aep` をコミットしない。
- 結果の画像やログはスクラッチに置く（リポジトリに入れない）。見せたい画像は SendUserFile で利用者に送る。
- GUI の確認中は Maya のウィンドウが画面の前面に出る（`WindowStaysOnTopHint`）。利用者が作業中なら、先に一言断る。

## 1. 単体テスト

```powershell
py -3 -m unittest discover -s tests -t .                       # 標準ライブラリだけ（サーバー・Qt はスキップ）
.\.venv\Scripts\python -m unittest discover -s tests -t .      # サーバー・Qt（offscreen）を含む全部
```

- Qt の部品（`layer_stack_view.py` など Maya を import しないもの）は、`.venv` の PySide6 と `QT_QPA_PLATFORM=offscreen` で
  テストできる（`tests/integration/test_layer_stack_view.py`）。
- JSX は Node で構文と ASCII だけかを確かめる（`tests/integration/test_cli_and_jsx.py`）。
- 結果は件数だけ見るとき: `... 2>&1 | Select-String -Pattern "^Ran |^OK|^FAILED"`

## 2. mayapy（画面なしの Maya）

`tools/maya_*_check.py` と `tools/pixel_mapping/maya_*_check.py` が例。形はどれも同じ:

1. `maya.standalone.initialize()`、`sys.path` に `src` と `maya_plugin/scripts` を足す
2. シーンを一から作り、SyncBridge の処理を呼ぶ
3. Maya が評価した値（`getAttr`、`getAttr -time`）やレンダーを、core の計算や期待値と比べる
4. 項目ごとに `OK` / `NG`、最後に `RESULT PASS` / `RESULT FAIL` を出す

```powershell
$s = '<スクラッチ>'
$env:MAYA_APP_DIR = "$s\maya_app_dir2024"
& 'C:\Program Files\Autodesk\Maya2024\bin\mayapy.exe' tools\maya_viewer_steady_check.py "$s\out"
```

- Maya 2023 と 2024 の両方で流す（Python 3.9 と 3.10）。
- 単精度の属性（Film Translate など）は 4e-8 ほどの誤差が出る。許容は 1e-6 程度にする。
- レンダーの比較は Hardware 2.0（`tools/pixel_mapping/maya_render_check.py`、`src/syncbridge/pixelcheck/` で PNG を読む）。
- mayapy では Viewport 2.0 がないので、**レンダーオーバーライド（ビューアー）と HUD は確かめられない** → 3 章。
- mayapy で `QMessageBox` を出すと落ちる。Qt を使うなら `QApplication` を `maya.standalone.initialize` より先に作る。
- 終わりは `maya.standalone.uninitialize()`。`os._exit(0)` だと、Maya のコールバックが残っているとき終了時に「Fatal Error」と
  クラッシュの記録（`%TEMP%` の `MayaCrashLog*`）が残る（2026-12-22、`tools/koma`）。
- 2023 と 2024 は別の `MAYA_APP_DIR` で同時に流せる。

## 3. Maya の GUI を自動で操作して撮る

ビューアーの描画、ボタンを押したときの流れ、undo などは、GUI の Maya で確かめる。

### 手順

1. `tools/maya_gui_check_template.py` をスクラッチに写し、SETUP（シーンの作り方）と STEPS（1 手ずつの操作と撮影）を書く。
   - 1 手 = 1 つの関数（ボタンを押す、フレームを変える、`grab("名前")`、`log(...)`）。間は 1.5 秒（Maya が描き、Qt が動く）。
   - ボタンは利用者と同じ経路で押す（例: `tree.itemWidget(item, SOLO).click()`）。内部の関数を直接呼ぶと、配線の誤りを見逃す。
   - 判定に使う値（状態、ステータスの文、プラグインに渡したデータ）は `log` に書く。
2. スクリプトを読む `.mel` を ASCII で作り、Maya を起動して終わるまで待つ:

```powershell
$s = '<スクラッチ>'; $out = "$s\gui_xxx2024"
New-Item -ItemType Directory -Force $out | Out-Null
$py = ($s -replace '\\','/') + '/gui_xxx_check.py'
Set-Content -Encoding ascii "$s\gui_xxx.mel" ("python(""exec(open(r'" + $py + "', encoding='utf-8').read())"");")
$env:MAYA_APP_DIR = "$s\maya_app_dir2024"; $env:SB_GUI_OUT = $out; $env:SB_REPO = 'E:\OG_Tools\SyncBridge'
$p = Start-Process -FilePath 'C:\Program Files\Autodesk\Maya2024\bin\maya.exe' -ArgumentList '-script', "$s\gui_xxx.mel" -PassThru
$p.WaitForExit(300000) | Out-Null
Get-Content "$out\log.txt" -Encoding utf8
Select-String -Path "$out\script_editor.txt" -Pattern "SyncBridge"      # プラグインの警告など
```

3. 撮った PNG を Read で見る。細かいところは `.venv` の PySide6 で切り出して拡大する:

```powershell
.\.venv\Scripts\python -c "from PySide6 import QtGui, QtWidgets; import sys; app=QtWidgets.QApplication([]); im=QtGui.QImage(sys.argv[1]); im.copy(1100,80,160,120).scaled(640,480).save(sys.argv[2])" in.png zoom.png
```

4. 2023 と 2024 の両方で撮る（出力のフォルダを分ける）。

### よくあるつまずき

- **答え合わせになる物をシーンに置く。** 例（D-49）: 素材カメラの枠にぴったり合う板ポリを置き、描いた範囲の線が板ポリの縁に
  重なるかを見る。Maya が実際に描いたものと、SyncBridge の計算を比べられる。
- **ログは UTF-8。** PowerShell の `Get-Content` に `-Encoding utf8` を付けないと文字化けする。
- **`script_editor.txt` も必ず見る。** プラグインの描画の例外は `displayWarning` だけで、画面は前の状態のまま残ることがある
  （D-49: `None not in (MDagPath, ...)` が例外になり、単独表示の描き直しごと止まっていた）。
- スクラッチの出力フォルダの中身は消せないことがある（保護される）。撮り直しは新しいフォルダに出す。
- HUD（`MUIDrawManager.text2d`）の文字は ASCII にしておく。`kDashed` の線は細かい点になって見えにくい。
- `maya_plugin/plug-ins` のプラグインは、新しい Maya のプロセスで読み込まれるので、毎回最新になる。
- **描画エンジンでも試す。** 新しい設定の Maya は OpenGL。ビューの表示やクリックの確認は `MAYA_VP2_DEVICE_OVERRIDE=VirtualDeviceDx11` でも行う
  （H-MY-48: DirectX 11 だけで起きる問題を、OpenGL の確認では見つけられなかった）。
- **「Untrusted Plugin Loading - Security Warning」で止まる。** 新しい `MAYA_APP_DIR` で `syncbridge_layer_stack.py` を読むと出る。
  QTimer で `QApplication.activeModalWidget()` を見て `accept()` すると進む。**確認用の Maya（別の `MAYA_APP_DIR`）で、このリポジトリのプラグインに限る。**
- **利用者の設定で起きる問題は、設定のコピーで調べる。** `Documents\maya\<版>\prefs` だけをスクラッチの `MAYA_APP_DIR\<版>\prefs` へコピーする。
  `Documents\maya\scripts`（`userSetup.py` や他のツール）は持ち込まない。
- **利用者の Maya で調べるときは `tools/viewer_click_probe.py`。** ビューアーで 6 回クリックすると、状態とクリックの行き先を
  `probe_results/viewer_click_probe.txt` に書く。シーンは変更しない。
- **実際のマウスで試す。** `QCursor.setPos` と `user32.mouse_event` で動かす。`WindowFromPoint` の窓が自分のプロセスのものか確かめてからクリックする。

- **再生中の値は、フレームの間に測る。** `timeChanged` の中では 1 つ前のフレームの評価結果が返る。間隔 0 の QTimer で測る（`tools/koma/gui_koma_check.py`）。
- **undo の確認の間に、取り消しに残る処理を挟まない。** `currentTime` と `cmds.autoKeyframe()` も取り消しの列に入る。利用者の Ctrl+Z は
  `mel.eval('evalDeferred "undo"')` で送る（`Undo` の scriptJob がアイドルで動くため）。

- **再生の速さは、キャッシュが溜まってから測る。** つなぎ替えの直後は Maya がキャッシュを作り直していて、どの版でも遅い。
  溜まる前の数字だけで「ずっと重い」と判断した（2026-12-22、測り直して訂正）。`cmds.cacheEvaluator(waitForCache=8.0)` で待つ。
- **重さは 1 つずつ測る。** 2 つの Maya を同時に動かすと数字が狂う。

### 例: キャラのコマ割り（D-57〜D-60、`tools/koma/`）

| 道具 | 内容 |
|---|---|
| `koma_scene.py` | 検証用シーン（同じリグのリファレンス 2 つ、シーンのリグ、コンストレイン・スキン・クラスター・アニメーションレイヤー・ロック）と AE の代役 |
| `maya_koma_check.py <出力先>` | mayapy の通し（170 項目。D-58 のマーカー、0.1.23 で保存したシーンからの切り替え、AE でリンクしたレイヤーを含む） |
| `maya_koma_panel_check.py <出力先>` | mayapy + Qt offscreen で本物のパネルを操作して撮る（43 項目）。出力をファイルに流すときは `PYTHONIOENCODING=utf-8` |
| `maya_koma_hold_check.py <出力先>` | mayapy: 前後の絵を留める設定（D-59、35 項目）。不規則な 64 本のカーブを 5 種のコマ割りで直し、直した絵だけが変わるか・足したキーが使いのフレームだけか・取り消しを見る。`KOMA_SEED` で別の乱数 |
| `koma_load.py <スクラッチ>` | 重さの計測: 3 体 × 3000 カーブのシーンを作り、操作ごとの時間を測る（mayapy）。`SF_REPO` で別の版も測れる |
| `gui_koma_load_check.py` | 重さの計測: 同じシーンで、GUI の Maya が固まる時間・再生の 1 周目・キャッシュが溜まる時間・その後の再生を測る（`-name komaload`、`SF_KOMA_SCENE`、`SF_KOMA_TOOLS`） |
| `gui_koma_check.py` | GUI の Maya で自動操作（56 項目。タイムスライダーの目盛りに SyncBridge のキーが出ないことを含む）。maya-verify スキルの `run_gui.ps1` で `-name koma`（スクラッチに写して流す） |
| `ae_koma_check.jsx` / `.py` | AE 本体での実測（44 項目、924 フレームの絵との比較。キーの位置を含む）。6 章 |
| `gui_koma_real_ae_check.py` | 本物の AE のパネル → 本物のハブ → GUI の Maya（41 項目）。6 章 |

## 4. 画面のモック（見た目を変える前に利用者に見せる）

CLAUDE.md の決まり: UI の見た目を変えるときは、モックを撮って利用者に見せてから進める。

- **Maya のウィンドウ・ダイアログ:** `.venv` の PySide6 で、Maya のパネルに近い暗い配色の `QPalette` と `Yu Gothic UI` を使って
  組み、`widget.grab().save(...)`。Maya を import しない部品（`layer_stack_view.py` など）はそのまま使える。
  環境変数は `QT_QPA_PLATFORM=offscreen` と `QT_QPA_FONTDIR=C:/Windows/Fonts`（ないと日本語が □ になる）。
- **Maya の実物に近い見た目が要るとき:** mayapy で（`QApplication` を先に作る）。ダイアログは落ちるので `.venv` で。
- **AE のパネル:** `.claude/launch.json` の `ae-panel-mock`（ポート 8790、`after_effects/` を配る）をブラウザのプレビューで開き、
  幅 320 にして撮る。
- **モニター:** `.venv` の PySide6 で。

## 5. AE の代役

- `tools/fake_ae.py`: AE のふりをしてハブに接続する（`--export` に AE の書き出しファイルを渡す）。Maya 側の通信と適用を、
  AE なしで確かめられる。AE には何もしない。
- サーバーと CEP の通信は Node のテスト（`tests/integration/cep_driver.js`）でも確かめている。
- **代役で確かめたことは、AE 本体での確認ではない。** AE の挙動の仮説（H-AE-*）は ❓ のまま残す。

## 6. AE 本体（画面を操作せずに自動で確かめる）

2026-12-22 に AE 2027（27.0）で、起動 → スクリプトの実行 → パネルの操作 → GUI の Maya との通しまで動いた（ae-tool-verify スキルの `ae.ps1`）。

1. 利用者の AE が起動していないことを確かめる（起動中なら、利用者のプロジェクトに触らないよう中止して相談する）。
2. スクラッチに `.ae-verify.json` を置く（リポジトリに入れない）:
   `{ "extensionId": "com.syncbridge.panel", "extensionDir": "<リポジトリ>/after_effects", "menuName": "SyncBridge", "debugPort": 8097, "aePath": "" }`。
   `ae.ps1 -Setup` は使わない（レジストリを書く。必要なら利用者に頼む。`tools/dev_env_on.ps1` で開発用の状態になっていれば要らない）。
3. パネルを動かすなら `after_effects/.debug` を置く（Git の管理外。終わったら消す）:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<ExtensionList><Extension Id="com.syncbridge.panel"><HostList><Host Name="AEFT" Port="8097"/></HostList></Extension></ExtensionList>
```

4. `ae.ps1 -Start` → ダイアログで止まったら `-Dialogs -Out <png>` で中身を見てから `-Key Enter`。
   この PC では「クラッシュ修復オプション」（既定が「続行」）と「ディスクキャッシュの空き容量」の警告が続けて出る。
5. JSX は `ae.ps1 -Run <file.jsx>`。結果はファイルに書く。パネルは `tools/koma/ae_panel.py`（`Panel().js(...)` / `.host(...)`）。
   **`-Start` は、`.debug` がないとパネルが開いているか分からず、メニューの開閉の切り替えで閉じてしまう**（2026-12-22）。パネルを使わない確認では
   `-Start` をダイアログを閉じるまでに留め、`-Run` で進める。閉じてしまったら `app.executeCommand(app.findMenuCommandId('SyncBridge'))` で開き直し、
   終了後に `ModifiedWorkspaces-J/UserWorkspace.xml` が開始前と同じか比べる。
6. 終わったら、自分で起動した AE を普通に閉じ（`app.quit()`。強制終了すると次の起動で修復のダイアログが出る）、`.debug` と `%TEMP%` のファイルを消す。

キャラのコマ割りの流し方:

```powershell
py -3 tools\koma\ae_koma_check.py pictures "$s\ae_koma"        # 番号ごとに色の違う連番
# ae.ps1 -Run tools\koma\ae_koma_check.jsx
py -3 tools\koma\ae_koma_check.py compare "$s\ae_koma"         # AE が描いた絵の番号と、SyncBridge の計算を比べる
# 本物の通し: 専用のハブ（別のポートと SYNCBRIDGE_SESSION_DIR）を立て、同じ環境変数で run_gui.ps1 -name komaae
```

分かったこと:
- **2026-11-11 にパネルが立ち上がらなかった理由は、起動時の「クラッシュ修復オプション」のダイアログ**だったと考えられる（閉じるとすぐパネルが開いた）。
- `CompItem.saveFrameToPng` は後から書き出される（スクリプトが終わってもファイルは増えていく）。最後のフレームができるまで待つ。
- 書き出す PNG の値はプロジェクトの作業色空間と色深度による（リニア化した作業色空間ではリニアの値、32bpc ではその 1/10 で 16bit）。
- **プロジェクトの設定を変えない。** 新規プロジェクトは直前の設定を引き継ぐ（H-AE-40）。変えたら元に戻してから閉じる。
- **確認用の Maya は設定が空なので、`syncbridge_guide.py` を初めて読むときに「Untrusted Plugin Loading」（Allow / Deny）が出る。** 答えないと、
  印を送る処理がそこで待ち、AE には「did not answer ... within 30 s」と出る（2026-12-22）。通しの確認は、始めに自分のプラグインだけ Allow を押す。
- AE のパネルのボタンは、パネルが選択を読み直すまで無効のまま。レイヤーを選んだら、ボタンが有効になるのを待って押す。
- `app.quit()` で AE が終わらないことがあった（2026-12-22、原因不明。プロジェクトは空でダイアログもない）。起動し直した AE では、
  `app.scheduleTask('app.quit()', 300, false)` で終わった。
- 同時につなぐ Maya は 1 つ（ハブは最後につないだ Maya へ送る）。2023 と 2024 は順に流す。

最初に考えた案（2026-10）:

| 案 | 内容 | できそうなこと |
|---|---|---|
| `AfterFX.exe -r <file.jsx>` | ✅ 使っている。起動中の AE で JSX を実行する | テスト用のプロジェクトを作り、`SBCep.*` を呼んで結果をファイルに書く |
| CEP のリモートデバッグ | ✅ 使っている。拡張機能のフォルダに `.debug` を置くと、パネルが Chrome の開発者ツールのポートを開く | 本物の AE の中でパネルのボタンを押し、ログを読む |
| `aerender.exe` | 未検証。コマンドラインのレンダー | レンダー結果の比較（P0-6） |

試した記録:
- **2026-11-11、CEP のリモートデバッグ（`tools/ae_hot_reload_check.py`、D-56）:** 開発用のリンクを一時的に本物のフォルダ（`.debug` 入り）に
  置き換え、AE 2027 を起動したが、4 分たってもパネル（CEPHtmlEngine）が立ち上がらず、ポート 8099 に届かなかった。
  その前に、確認のために起動した AE をプロセスごと終了しており、次の起動で復旧のダイアログが出て止まっていた可能性がある（画面を見る許可がなく未確認）。
  道具はリンクを必ず元に戻す。**次に試すときは、AE の画面を見られる状態で（または利用者に起動時のダイアログを閉じてもらって）行う。**
- この PC の AE は 2027 だけ（`Adobe After Effects 2026` のフォルダに実行ファイルがない）。
- リポジトリの `after_effects` フォルダは、AE がいなくても名前を変えられない（別のプロセスが掴んでいる）。フォルダを掴んでいるかの調べ方には使えない。

注意（AE は Maya と違う）:
- 起動中の AE は 1 つで、`-r` はそこで実行される。**利用者の作業中のプロジェクトに当たりうる**ので、AE を閉じているとき、
  または新しいプロジェクトでだけ行う。利用者に確かめてから。
- 設定フォルダを分けて別の AE を起動する方法は分かっていない。
- `.debug` は開発用の状態（`tools/dev_env_on.ps1`）だけに置き、配布物に入れない。

## 7. 記録

- 結果は `PROGRESS.md` の「テスト結果」に書く: 何で確かめたか（テスト件数、mayapy 2023 / 2024、GUI 2023 / 2024）、途中で見つけて直したこと、
  **未確認のもの**（AE 本体、利用者の作業シーンなど）。
- 実機で確かめた API・挙動は `PHASE0_RESEARCH.md` の仮説の状態を更新する（✅ / 📘 / ❓）。
- 確認用のスクリプトで残す価値のあるもの（mayapy の自動判定）は `tools/` に置き、GUI の一回きりのものはスクラッチに置く。
