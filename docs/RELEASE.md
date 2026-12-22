# 配布（リリース）

最終更新: 2026-12-22 / 現在の配布: **0.1.25（先行配布。Phase 1〜3 の一部: タイムワープ、シーン設定と時間の同期、Pixel Mapping・レイヤーマップ・ビューアー。インストーラーの EXE とパネルからの更新）**

## 1. 先行配布 0.1.0 の範囲（D-14）

タイムワープ転送（Maya の Scene Time Warp ⇔ AE のタイムリマップ、手動・両方向）だけを、ターミナルを使わない利用者向けに配布する。
仕様の Phase 6（UI の作り込み、自動起動、アップデーター、GitHub Releases）を待たずに、必要な部分だけ先に作った。

含まない: 設定の同期（Phase 2）、自動同期（Phase 5）、アップデーター（更新は新しい zip で上書きインストール）。

## 2. 利用者の手順（README_SyncBridge.txt と同じ）

1. `SyncBridge-Setup-<version>.exe` を実行して「インストール」（0.1.15 から。D-45）、または zip を解凍して `Install.bat` を
   ダブルクリック。どちらも管理者権限不要で、中身と入れ方（`install.ps1`）は同じ
2. Maya を起動 → シェルフの「SyncBridge」タブ（0.1.5 から。インストーラーが置く。予備として
   `drag_to_maya_SyncBridge.py` のドラッグ＆ドロップも使える）
3. AE を再起動し「ウィンドウ → エクステンション → SyncBridge」

## 3. インストール先

| もの | 場所 |
|---|---|
| サーバー `SyncServer.exe`（PyInstaller onedir） | `%LOCALAPPDATA%\Programs\SyncBridge\server\` |
| モニター `SyncBridge.exe`（PySide6、PyInstaller onedir、0.1.3 から） | `%LOCALAPPDATA%\Programs\SyncBridge\app\`。スタートメニュー（利用者ごと）に「SyncBridge Monitor」（0.1.5 までは「SyncBridge モニター」。0.1.6 のインストーラーが古い名前の項目を消す） |
| Maya のスクリプト、アイコン、ドラッグ用ファイル | `%LOCALAPPDATA%\Programs\SyncBridge\maya\` |
| AE パネル（署名済み ZXP を展開） | `%APPDATA%\Adobe\CEP\extensions\com.syncbridge.panel\` |
| アンインストーラー、`install.json` | `%LOCALAPPDATA%\Programs\SyncBridge\`（zip: `Uninstall.bat`。インストーラー: `uninstall\unins000.exe`、「設定 → アプリ」に「SyncBridge」として登録、HKCU） |
| セッション、サーバーのログ（利用者のデータ） | `%LOCALAPPDATA%\SyncBridge\` |
| Maya のシェルフ（0.1.5 から） | `<MAYA_APP_DIR またはドキュメント\maya>\<バージョン>[\ja_JP]\prefs\shelves\shelf_SyncBridge.mel` と `prefs\icons\syncbridge_shelf.png`（Maya 2023 以降で一度起動したバージョンすべて。D-17） |
| Maya のシェルフボタン（予備） | ドラッグ＆ドロップしたときの今のシェルフ（再ドラッグで置き換え） |

- サーバーは Maya の Connect で `launcher` が起動する。探す順: 環境変数 `SYNCBRIDGE_SERVER_EXE` → インストール先 → 開発用 `.venv`。
- インストーラーは古いサーバーを止めてから上書きする。ダウンロードの印（Zone.Identifier）を外す。
- AE の拡張機能フォルダに開発用のジャンクションがあれば、**リンクだけ**を消して置き換える（リンク先は消さない。テストで確認済み）。
- アンインストールはプログラムと AE パネルを消し、バックアップとログは残す。Maya のシェルフボタンは利用者が右クリック → 削除。

## 4. ビルド（開発者）

```powershell
.\.venv\Scripts\python -m pip install -r requirements-build.txt     # 初回のみ（PyInstaller）
# 初回のみ: ZXPSignCmd 4.1.3 x64 を packaging\tools\ZXPSignCmd.exe に置く（requirements-build.txt の URL）
# 初回のみ: Inno Setup 6（インストーラーの EXE 用）。利用者ごとに入る（%LOCALAPPDATA%\Programs\Inno Setup 6）
winget install --id JRSoftware.InnoSetup -e --scope user
.\.venv\Scripts\python packaging\build_release.py                   # テスト → ビルド → 署名 → zip → EXE
```

出力: `dist\SyncBridge-<version>\`、`dist\SyncBridge-<version>.zip`、`dist\SyncBridge-Setup-<version>.exe`（どれも Git 管理外）。
Inno Setup が見つからないときは、EXE を作らずにそう表示する（zip はできる）。

### GitHub Releases への公開とパネルからの更新（D-46、0.1.16 から。一時的な形）

- Maya / AE のパネルの「ヘルプ → SyncBridge について / 更新…」は、GitHub Releases（`ogshaw03/SyncBridge`）の一覧を読み、選んだ版を入れる。
- 公開するときは、リリース（タグ `v<version>`）に次の 2 つを添付する。
  - `SyncBridge-Setup-<version>.exe`: About はこちらを優先する。
  - `SyncBridge-<version>.zip`: 予備。
- 下書き（draft）は一覧に出ない。プレリリースは出る。添付ファイルの SHA-256 は GitHub が付ける（`digest`）ので、About はそれと照合する。
- 公開は Claude が GitHub CLI で行う（0.1.16 から。この PC の gh は PATH にないので、次のように場所を指定する）。
  ```powershell
  $gh = "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\GitHub.cli_Microsoft.Winget.Source_8wekyb3d8bbwe\bin\gh.exe"
  & $gh release create v<version> dist\SyncBridge-Setup-<version>.exe dist\SyncBridge-<version>.zip --repo ogshaw03/SyncBridge `
      --title "SyncBridge <version>" --notes-file docs\release_notes\<version>.md --prerelease --verify-tag
  ```
- About（利用者の PC）は認証情報を使わない（公開の API。1 時間に 60 回まで）。リポジトリを非公開にすると、この更新は使えなくなる（PROGRESS の「配布先の検討」）。

### インストーラーの EXE（D-45、0.1.15 から）

- `packaging\installer\SyncBridge.iss`（Inno Setup 6）。ビルドが BOM 付きで写してから `ISCC` に版・中身の場所を渡す。
- 中身（payload）は zip と同じで、一時フォルダに展開して `install.ps1 -Setup` を動かす。
  - `-Setup` ではダイアログを出さず、メッセージを完了のページに出す。
  - `Uninstall.bat` は置かない（zip で入れた後なら消す）。
- アンインストーラーは「設定 → アプリ」に登録され、`uninstall.ps1 -Setup` を動かす。
  - 先に Maya が起動中かを確かめて、終了を求める。
  - `uninstall\` は Inno Setup 自身が消す。
- 利用者ごと（`PrivilegesRequired=lowest`）、インストール先は固定（`%LOCALAPPDATA%\Programs\SyncBridge`）。AppId は `{37BA4B31-BD87-4A70-AE30-F53FA9756084}`（変えない）。
- 自動テスト（`tests/integration/test_installer.py` の `SetupExeTest`）は、テスト用の中身で EXE を作り、黙ってインストールし、アンインストールする。
  - `/SBTest=1` で「アプリ」に登録しない（レジストリに書かない）。
  - `/DIR=`・`/CepRoot=`・`/ProgramsDir=`・`/MayaAppDir=` で、すべて一時フォルダに向ける。
- **署名していない**ので、ダウンロードした EXE を開くと SmartScreen の「Windows によって PC が保護されました」が出る（「詳細情報」→「実行」）。
  出さないには有料のコード署名証明書が要る（H-PKG-3）。
バージョンは `version.json`、`src/syncbridge/__init__.py`、`pyproject.toml`、`after_effects/CSXS/manifest.xml` の 4 か所を揃える。

### 署名用の証明書

- 初回のビルドで自己署名証明書（10 年）とパスワードを `packaging\local\` に作る。**Git 管理外。消さずに保管する**
  （別の PC でビルドするときはこの 2 ファイルを安全な方法でコピーする。ログにはパスワードを出さない）。
- 署名にはタイムスタンプ（digicert）を付ける。オフラインならタイムスタンプなしで署名する。
- 2024 年 11 月の Adobe の既知の問題（KnownIssue2024: 拡張機能内のシンボリックリンクと UPIA）を避けるため、
  リンクを含めない（ビルドで確認）・Windows で署名・UPIA ではなく自前で展開してインストールする。

### 開発用の状態（zip を作らずにリポジトリのまま試す）

インストールし直さずに、リポジトリのコードをそのまま Maya と AE で使う。準備は PC ごとに 1 回だけ。

1. リポジトリを置き、`.venv` を作る（CLAUDE.md の「新しい PC では」。サーバーとモニターはここから動く）。
2. インストール版が入っていれば、`%LOCALAPPDATA%\Programs\SyncBridge\Uninstall.bat` で外す
   （AE のパネルの置き場が同じ名前のため）。
3. AE: Maya と AE を終了して、開発者が自分で実行する（レジストリの PlayerDebugMode を変えるため）。
   AE のパネルの置き場がリポジトリの `after_effects` へのリンクになる。
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File tools\dev_env_on.ps1
   ```
4. Maya: `tools\dev_maya_shelf.py` をビューポートへドラッグする。今のシェルフに「SB Dev」ボタンができる。

その後の使い方:

- **Maya:** 「SB Dev」を押すたびに、リポジトリの最新のコードを読み直してパネルを開き直す（Maya の再起動は不要）。
  例外は `maya_plugin/plug-ins` のプラグイン（解像度の枠など）で、これを変えたときは Maya を開き直す。
- **AE:** パネルの HTML / JS を変えたら、パネルを閉じて開き直す（ウィンドウ > エクステンション）。
  `jsx` を変えたときは AE を開き直すのが確実。
- **サーバー（ハブ）:** リポジトリから動かすときは、インストール版があっても `.venv` のサーバーを起動する（`client/launcher.py`）。
  すでに動いているハブはそのまま使われるので、サーバー側のコードを変えたら、モニターでハブを止めてから Connect し直す。

### 開発用 PC でインストーラーを試すとき

開発中の設定（AE パネルの開発用リンク、PlayerDebugMode、開発用サーバー）が残っていると、インストール版を正しく確認できない。
切り替えはスクリプトで行う（レジストリを変えるので開発者が自分で実行する。Maya と AE は終了しておく）。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\dev_env_off.ps1   # 未インストールの利用者と同じ状態へ
# ... dist の zip を解凍して Install.bat → 確認 → %LOCALAPPDATA%\Programs\SyncBridge\Uninstall.bat ...
powershell -NoProfile -ExecutionPolicy Bypass -File tools\dev_env_on.ps1    # 開発用の状態へ戻す
```

Python と `.venv` はこの PC から消せないので、Python のない PC での動作（H-PKG-2）は別の PC で確認する。
この PC ではタスクマネージャーに `SyncServer.exe` が出ていれば、インストール版のサーバーが動いている。

## 5. 未確認（実機で確認する）

| ID | 内容 | 確認方法 |
|---|---|---|
| H-MY-17 | Maya 2023/2024/2025 で、ビューポートにドロップした `.py` の `onMayaDroppedPythonFile` が呼ばれる | ドラッグしてシェルフにボタンが出るか（出ない場合は `.mel` を使う） |
| H-AE-18 | 自己署名した ZXP を展開したパネルが、PlayerDebugMode なしで AE 26.5 に読み込まれる | PlayerDebugMode を 0 に戻した PC（または未設定の PC）でパネルが開くか |
| H-AE-19 | マニフェストの `<CEFCommandLine><Parameter>--enable-nodejs</Parameter>` で、パネルの JS から `window.cep_node.require('child_process')` が使え、`SyncServer.exe update list` を起動して結果を読める（D-46） | AE のパネルの「ヘルプ → SyncBridge について / 更新…」で一覧が出るか |
| H-AE-35 | `--enable-nodejs` を付けたパネルで、CEP の版によってはページに Node の `module` ができ、UMD の書き出しが画面向けのグローバルを作らない（0.1.16 / 0.1.17 が会社の PC で動かなかった原因の推定。家の AE 26.5 では起きない）。0.1.18 で `sbclient.js` を直した | ✅ 2026-10-29、会社の PC で 0.1.18 に更新すると AE が接続できた（利用者の報告）。AE の版は未記録 |
| H-UPD-1 | Maya と AE を開いたまま、About から起動したインストーラー（EXE の「インストール」/ zip の Install.bat）で更新でき、再起動すると新しい版になる（AE のパネルのフォルダ・Maya のスクリプトが使用中で置き換えられない、ということがない）。0.1.21 からは再起動の代わりにパネルの「切り替える」（D-56） | Maya と AE を開いたまま、About から別の版に更新して再起動する。2026-11-11: **Maya 側は ✅**（`install.ps1` が、そこから動いている mayapy 2023 / 2024 と GUI の Maya 2023 / 2024 のスクリプト・プラグインを置き換えられた、`tools/hot_reload_check.py`）。**2026-12-22: AE 側も ✅**（AE 27.0。パネルを開いたまま置き換えて「切り替える」、0.1.21 → 0.1.22 の配布物、`tools/ae_hot_reload_check.py`）。以下は 2026-11-11 の記録: AE 側は（パネルを開いたままのフォルダの置き換えは、AE 2027 のパネルが立ち上がらず確かめられなかった） |
| H-PKG-1 | PyInstaller で作った `SyncServer.exe` が、ウイルス対策ソフトや SmartScreen に止められない | 利用者の PC で Connect できるか |
| H-PKG-2 | Python の入っていない PC で動く | 別の PC でインストールして転送する |
| H-PKG-3 | 署名していないインストーラーの EXE（Inno Setup）が、会社の PC で SmartScreen の「詳細情報 → 実行」で動き、ウイルス対策ソフトや規定に止められない | 会社の PC で EXE をダウンロード（またはコピー）して実行し、「アプリ」からアンインストールする |

## 6. リリースの記録

| バージョン | 日付 | 内容 |
|---|---|---|
| 0.1.0 | 2026-10-16 | 先行配布。手動の両方向転送（Editable / Precision）、Maya のシェルフボタン、AE パネル（署名済み）。zip 10.7MB。GitHub Releases（pre-release）、タグ v0.1.0 = a7df2ac |
| 0.1.1 | 2026-10-16 | 素材の長さの事前確認（R-16）、タイムワープの保存・復元・範囲変更、Maya の日本語化。zip 10.7MB、SHA-256 60f1eeed…。タグ v0.1.1 = 7a092e9（0.1.0 と同じ署名用証明書） |
| 0.1.2 | 2026-10-16 | ハブの管理 API（モニター用、P-A）、ハブのログファイル、停止・切断の通知（P-B）。転送の機能は 0.1.1 と同じ。zip 10.7MB、SHA-256 b9f26450…。ビルドした SyncServer.exe で発見・管理 API・停止・ログファイルを確認。タグ v0.1.2 |
| 0.1.3 | 2026-10-16 | SyncBridge モニター（`SyncBridge.exe`、スタートメニュー）。zip 45.1MB（PySide6 を含むため）、SHA-256 1097c9a7…。一時フォルダへのインストール・モニターの起動（ハブの `/admin/events` に接続）・アンインストール（ショートカットも削除）を確認。タグ v0.1.3 |
| 0.1.4 | 2026-10-17 | AE の解像度の枠を Maya のビューに表示（AE から送る、Maya のパネルで大きさを入力）、Maya のプラグイン `syncbridge_guide.py` を追加（D-16）。zip 45.2MB、SHA-256 3e1390ff…。利用者の PC（Maya 2023 + AE 26.5）でインストール版を確認。タグ v0.1.4 |
| 0.1.5 | 2026-10-19 | Install.bat が Maya の専用タブ「SyncBridge」を置く（ドラッグ＆ドロップ不要、D-17）、アンインストールで削除。zip 45.2MB、SHA-256 c57b5130…。利用者の PC（Maya 2023）でインストール版を確認。タグ v0.1.5 |
| 0.1.6 | 2026-10-20 | AE のタイムリマップのキーを Maya のマーカーに（D-18）、ポート 8765 が使われていても空きポートで接続（D-19）、Maya の確認ダイアログがパネルの裏に隠れる問題の修正、新しいアイコン（シェルフ、パネル、Monitor、EXE、スタートメニュー）、SyncBridge Monitor（名前を英語に）のダークテーマ、停止済みのハブの記録の自動の片付け。zip 45.7MB、SHA-256 3a4d3c20…。テスト 252 件と mayapy 2023 / 2024 で確認。**GUI の Maya / AE での確認の一部（マーカーの表示、確認ダイアログ、スタートメニューとタスクバーのアイコン）は未確認のまま、利用者の判断でリリース**。タグ v0.1.6 |
| 0.1.7 | 2026-10-20 | 解像度の枠とキーのマーカーを、ビューの「表示」メニューの専用の項目で出し入れ（ロケーターを隠しても消えない、D-20）。2 つのノードをプラグインのシェイプに変更。zip 45.7MB、SHA-256 153f9d68…。テスト 252 件と mayapy 2023 / 2024 で確認、同じ方法のテスト用プラグインを利用者の Maya 2025 の GUI で確認。**本番のプラグインの GUI での確認は未実施** |
| 0.1.8 | 2026-10-25 | シーン設定の転送とタイムスライダーの同期（D-21, D-22）、Pixel Mapping（AE のレイヤーの動きを Maya の専用カメラへ、D-23〜D-30）、レイヤーマップ、SyncBridge ビューアー（D-32〜D-35）、ヌル・プリコンポの PAN、余白、Origin frame の統一、素材カメラモード（D-36〜D-39）。Maya のプラグイン `syncbridge_layer_stack.py` を追加。zip 45.8MB、SHA-256 5f50720f…。テスト 370 件、mayapy 2023 / 2024、利用者の PC でレイヤーマップ・転送・ビューアー・素材カメラモードを開発用の状態で確認。**インストール版での確認、ヌル・プリコンポの PAN と余白の GUI での確認は未実施** |
| 0.1.9 | 2026-10-26 | レイヤーマップに出す AE のレイヤーを AE の選択で決める・メインのコンポを記録してプリコンポの中のレイヤーを経路ごと扱う（D-40）、ビューアーで一番上のレイヤーを非表示にしても枠が消えない修正。zip 45.8MB、SHA-256 da410562…。テスト 379 件、利用者の PC でAE の選択での追加と PAN 込みの転送を開発用の状態で確認。**インストール版での確認は未実施** |
| 0.1.16 | 2026-10-28 | 0.1.10〜0.1.15 は公開していない（ローカルのビルドのみ）。パネルの作り直し・AE レイヤーごとの Maya レイヤー（D-42, D-43）、リアルタイム同期（D-41）、ビューアーの 2D パン・ズーム・編集中レイヤー・選択の修正（D-44）、解像度の枠・任意の枠・ゲートの阻止、インストーラーの EXE（D-45）、パネルからの更新（D-46、一時的）。EXE 34.4MB、SHA-256 56ec8ad4…、zip 45.9MB、SHA-256 e42af820…。テスト 408 件、mayapy 2023 / 2024、Maya 2023 / 2024 の GUI を自動で操作、EXE を一時フォルダで確認。**会社の PC でのインストーラーと AE のパネルの更新の画面（H-PKG-3、H-AE-19、H-UPD-1）は未確認**。リリースノート `docs/release_notes/0.1.16.md`。タグ v0.1.16 |
| 0.1.17 | 2026-10-29 | 納品用のクリーンアップ（D-47、Maya のパネルの「その他」）。EXE 34.4MB、SHA-256 247cbbb6…、zip 45.9MB、SHA-256 10f17d7d…。テスト 408 件、mayapy 2023 / 2024（`tools/maya_cleanup_check.py`）、Maya 2023 / 2024 の GUI を自動で操作。0.1.16 からパネルで更新できる最初の版。**接続中・リアルタイム同期中のクリーンアップ、会社の PC でのパネルからの更新（H-UPD-1）は未確認**。リリースノート `docs/release_notes/0.1.17.md`。タグ v0.1.17 |
| 0.1.18 | 2026-10-29 | 会社の PC で 0.1.16 / 0.1.17 の AE パネルが動かなかった問題の修正（`sbclient.js`、H-AE-35）。EXE 34.4MB、SHA-256 5875fb34…、zip 45.9MB、SHA-256 e4bda1d7…。テスト 409 件、ブラウザで症状の再現と修正を確認。0.1.16 / 0.1.17 からは Maya のパネルか EXE で更新（AE のパネルの更新の画面は動かないため）。会社の PC で AE が接続できることを利用者が確認（H-AE-35 ✅）。リリースノート `docs/release_notes/0.1.18.md`。タグ v0.1.18 |
| 0.1.20 | 2026-11-11 | DirectX 11 でビューアーのクリックが効かない問題の修正（D-51、H-MY-48）、専用カメラの解像度ゲートを消す（D-53）、単独で素材の全体を見る（D-52）と原図の枠（D-54）、Maya だけのマーカー（D-55）、Origin frame を今の位置で合わせる（D-50）。プラグイン `syncbridge_layer_stack` r18、`syncbridge_guide` 変更。EXE 34.4MB、SHA-256 89bd0eb4…、zip 45.9MB、SHA-256 dd2f4593…。テスト 427 件、mayapy 2023 / 2024、Maya 2023 / 2024 の GUI を自動で操作（OpenGL / DirectX 11）。利用者の PC で OpenGL での修正を確認。**利用者の PC の DirectX 11、単独・原図の枠・Maya のマーカーの手での操作は未確認**。リリースノート `docs/release_notes/0.1.20.md`。タグ v0.1.20 |
| 0.1.21 | 2026-11-18 | AE → Maya が停止キーで「conversion 2.0000 f」と止まる問題の修正（確認の計算の丸め、`core/validation.py`）、Maya のマーカーをビューの左上にも表示（D-55 の追加）、Maya / AE を開いたままの更新（D-56、パネルの「切り替える」）。プラグイン `syncbridge_guide` 変更。EXE 34.4MB、SHA-256 faee4522…、zip 45.9MB、SHA-256 dff47549…。テスト 440 件、mayapy 2023 / 2024（`tools/hot_reload_check.py` 4 通り）、Maya 2023 / 2024 の GUI を自動で操作（DirectX 11）。0.1.20 からは開き直しが要る。**利用者のシーンでの停止キーの転送、AE 本体での切り替え（H-AE-36、H-AE-37、H-UPD-1 の AE 側）は未確認**。リリースノート `docs/release_notes/0.1.21.md`。タグ v0.1.21 |
| 0.1.22 | 2026-12-22 | キャラのコマ割り（D-57。AE のタイムリマップの使いのフレームのポーズを、Maya でキャラクターごとに出す）、「キーのマーカー」を「リマップのキー位置」に改名、Maya のパネルの最小幅 380。プラグイン `syncbridge_guide` 変更（Show メニューの名前）。EXE 34.5MB、SHA-256 7dcd8284…、zip 46.0MB、SHA-256 4f1dfec5…。テスト 486 件、mayapy と GUI の Maya 2023 / 2024、AE 27.0（描いた絵との比較 924 フレーム、本物の通し）。**配布物そのもので、0.1.21 からの「切り替える」を Maya と AE で確認**（AE では初めて）、EXE のインストール・ハブ・アンインストールも確認。**利用者の作業シーンと実際のリグ、AE 27.0 以外は未確認**。リリースノート `docs/release_notes/0.1.22.md`。タグ v0.1.22 |
| 0.1.23 | 2026-12-22 | キャラのコマ割りの重さの修正（一覧から外すと固まる）、選択中のキャラのリマップのキー位置をタイムスライダーに（D-58）、「直した絵だけを変える（前後の絵を留める）」設定（D-59、既定オフ）。プラグインの変更なし。**印には Maya と AE の両方の更新が要る**。EXE 34.5MB、SHA-256 9b75226c…、zip 46.0MB、SHA-256 e601aaaf…。テスト 498 件、mayapy と GUI の Maya 2023 / 2024、AE 27.0（本物の通し 35 項目）。配布物そのもので、0.1.22 からの「切り替える」（Maya・AE）と EXE のインストール・ハブ・アンインストールを確認。**利用者の作業シーンと実際のリグ、AE 27.0 以外、タイムストレッチは未確認**。リリースノート `docs/release_notes/0.1.23.md`。タグ v0.1.23 |
| 0.1.24 | 2026-12-22 | キャラのコマ割りの時間のカーブのキーが、タイムスライダーの目盛りとキー移動に混ざる問題の修正（D-60。`animCurveTT` → `animCurveUT`）。プラグインの変更なし、AE のパネルは版番号だけ。**0.1.24 で保存したシーンは、0.1.22 / 0.1.23 ではコマ割りを操作できない**（ポーズは正しい）。EXE 34.5MB、SHA-256 e45e962b…、zip 46.0MB、SHA-256 fe3bd113…。テスト 498 件、mayapy と GUI の Maya 2023 / 2024、AE 27.0（本物の通し 35 項目）。配布物そのもので、0.1.23 からの「切り替える」（Maya・AE、コマ割りを使っている最中を含む）と EXE のインストール・ハブ・アンインストールを確認。**利用者の作業シーンと実際のリグ、AE 27.0 以外は未確認**。リリースノート `docs/release_notes/0.1.24.md`。タグ v0.1.24 |
| 0.1.25 | 2026-12-22 | 式のある（別のレイヤーにリンクした）タイムリマップの印を、レイヤー自身のキーではなく絵が変わるフレームに出す（D-61。緑の印とリマップのキー位置）。プラグインの変更なし。**Maya と AE の両方の更新が要る**。EXE 34.5MB、SHA-256 ee054993…、zip 46.0MB、SHA-256 5b2de0eb…。テスト 502 件、mayapy と GUI の Maya 2023 / 2024、AE 27.0（リンク 6 通り、描いた絵との比較 44 項目、本物の通し 41 項目）。配布物そのもので、0.1.24 からの「切り替える」（Maya・AE、コマ割りを使っている最中を含む）と EXE のインストール・ハブ・アンインストールを確認。**利用者の作業シーンと実際のリグ、AE 27.0 以外は未確認**。リリースノート `docs/release_notes/0.1.25.md`。タグ v0.1.25 |
| 0.1.19 | 2026-10-29 | ビューアーで、レイヤーの動き（Film Translate・Post Scale・Roll のキー）につれて枠ごと画面が動く問題の修正（D-48）、プラグイン r15（Film Roll の単位）。EXE 34.4MB、SHA-256 19e79748…、zip 45.9MB、SHA-256 ee063000…。テスト 412 件、mayapy 2023 / 2024（`tools/maya_viewer_steady_check.py`）、Maya 2023 / 2024 の GUI を自動で操作。利用者の作業シーンで直ったことを確認（利用者の報告）。リリースノート `docs/release_notes/0.1.19.md`。タグ v0.1.19 |

### 公開の前に、配布物そのもので確かめること（0.1.22 から）

```powershell
# 公開中の版 → 新しい版の「切り替える」（Maya を開いたまま。2023 / 2024、free / shown は同時に流せる）
py -3 tools\hot_reload_check.py --maya 2024 --scenario shown --from dist\SyncBridge-<公開中>\payload --to dist\SyncBridge-<新しい版>\payload
# AE を開いたまま（docs/VERIFICATION.md 6 章。--probe-js / --probe-host は、新しい版だけで真になる式）
py -3 tools\ae_hot_reload_check.py --from dist\SyncBridge-<公開中>\payload --to dist\SyncBridge-<新しい版>\payload --probe-js "..." --probe-host "..."
```

### 0.1.0 の利用者テストで見つかった問題（次の版で修正）

- インストール版の AE パネルは PlayerDebugMode なしで読み込まれ、Maya と接続できた（H-AE-18 は動作から確認）。
- Maya → AE で、素材より長い時間が必要なタイムワープを送ると、AE の `setValueAtTime` が「値 7.26 は 0 から 2 の範囲外」で失敗した
  （R-16）。書き込みの途中で止まるので、レイヤーが一部だけ変わり得る（取り消し 1 回で戻る）。
  → 送る前にサーバーと AE の両方で素材の長さを確認し、日本語で理由を出すよう修正（未リリース）。
- Scene Time Warp の値の範囲は作成時に決まり、範囲を変えるには作り直しが必要（H-MY-18）。作り直すと調整したワープが消える
  → 利用者の要望で、Maya のパネルに **保存・復元・範囲変更** を追加（未リリース。復元は自動バックアップからも可能、
  範囲変更は時間方向の伸縮で形と値を保つ）。Maya の確認ダイアログとエラーを日本語に。
