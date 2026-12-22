# Phase 0 技術検証レポート

最終更新: 2026-10-16 / 対象: Maya 2023+, After Effects 2024+, Windows 10/11

実機プローブの実行記録は 8 章。現在までに実行したのは **Maya 2024 のプローブ 4 回、AE 26.5 での Export 1 回とプローブ 2 回**
（Maya 2023 は未実施）。

> **重要:** この文書の「仮説（H-*）」は、状態欄が ✅ のもの以外は実機で確認していない。
> 公式ドキュメントや一般的な知識を根拠にした作業仮説であり、**動作確認済みとして扱ってはいけない**。
> 各仮説は下記のプローブ（V-*）を実機で実行して判定し、結果をこの文書と `PROGRESS.md` に記録する。

検証状態の表記:

| 表記 | 意味 |
|---|---|
| ✅ 検証済 | このリポジトリのテストまたは実機プローブで確認した |
| 📘 文書 | 公式ドキュメントに記載がある（このプロジェクトの実機では未実行） |
| ❓ 仮説 | 推測。プローブで判定が必要 |

---

## 1. 実現可能性の結論

**実現可能と判断する。** 根拠と条件は次のとおり。

1. **時間変換コアは検証済み（✅）。** Maya・AE の双方に依存しない純 Python 実装で、8 種類の
   参照カーブ（通常再生、スロー、速度ランプ、非対称イーズ、フリーズ、ジャンプ、逆再生、非単調）について、
   Editable／Precision の両モードと両方向で誤差 0.1 フレーム以下を確認した（`selftest`、単体テスト 52 件）。
2. **Precision モードは未検証の接線の数式に依存しない。** 出力を LINEAR／HOLD キーだけで構成するため
   （設計判断 D-4）、Maya と AE の Bezier の解釈が仮説と違っても精度は保証される。
   残るリスクは時間単位とオフセット（H-MY-3, H-AE-1/2）だけで、これはプローブで機械的に判定できる。
3. **Editable モードは、接線の変換式（H-MY-4/5, H-AE-3/6）の実機確認が前提。** 外れていた場合でも、
   読み取り時の自己キャリブレーション（D-6）と適用後のリードバック検証（D-5）で必ず検出し、利用者に通知する。
4. **最大の不確定要素は Maya Scene Time Warp の内部構造（H-MY-1/2）とレンダリングへの適用（H-MY-8）。**
   コードは名前を決め打ちせず、`time1` への接続を探索する方式にしている。

---

## 2. 時間モデルの差異（優先検証項目）

| 観点 | Maya Scene Time Warp | AE Time Remap |
|---|---|---|
| 適用範囲 | シーン全体（全アニメーションの評価時間） | レイヤー単位 |
| 入力軸 | シーン時間（タイムスライダー） | コンポジション時間 |
| 出力軸 | ワープ後の評価時間 | レイヤーのソース時間 |
| 単位 | フレーム（現在の時間単位）。内部は tick（❓H-MY-3） | 秒（❓H-AE-2） |
| カーブ | animCurveTT。Hermite／weighted Bezier、多数の接線タイプ | 時間的イーズ（速度・影響度）、LINEAR／BEZIER／HOLD、auto-bezier／continuous |
| 範囲外 | pre/post infinity（constant, linear, cycle…） | 最初／最後のキー値を保持 |
| オフセット要素 | なし（シーン時間そのもの） | layer.startTime、stretch、プリコンポジション、ソースのフレームレート解釈 |
| 逆再生・非単調 | 可能 | 可能 |
| 評価値の取得 | `keyframe -q -eval` / `getAttr -time`（📘） | `Property.valueAtTime(t, false)`（📘） |

### 「同じ対象を参照しているか」

両者の時間変換が同じ結果になるのは、次の対応が成り立つときだけである。

- AE レイヤーのソース = Maya で **ワープを無効にして** レンダリングしたフレーム列
- ソース時間 0 秒 = Maya のあるフレーム（例: レンダー開始 1001）
- コンプ時間のある時点 = Maya シーンのあるフレーム

この対応は `MappingContext`（`src/syncbridge/core/mapping.py`）で明示的に持つ。

```
comp_time   = (maya_in_frame  - maya_input_origin_frame)  / maya_fps + ae_comp_time_offset
source_time = (maya_out_frame - maya_output_origin_frame) / maya_fps * source_time_scale + ae_source_time_offset
```

**二重適用に注意（R-5）:** Maya でワープを有効にしたままレンダリングした素材に、AE で同じ Time Remap を
かけると、ワープが 2 回かかる。UI と手順書で明示する必要がある。

---

## 3. API 制約の整理

### 3.1 Maya

| 項目 | 内容 | 状態 |
|---|---|---|
| Python | 2023 = 3.9 系、2024 = 3.10 系、2025 = 3.11 系 | 📘 |
| Qt バインディング | 2023/2024 = PySide2、2025 = PySide6 | 📘 → Qt.py などの互換層を推奨（R-6） |
| スレッド | maya.cmds／OpenMaya はメインスレッド専用。別スレッドからは `maya.utils.executeDeferred` / `executeInMainThreadWithResult` | 📘 |
| 外部ライブラリ | numpy は同梱が保証されない → コアは標準ライブラリのみ | 方針 |
| 変更検出 | `scriptJob`、`OpenMaya.MMessage`（例: `MDGMessage`, `MNodeMessage`） | 📘（Phase 5） |
| animCurve 評価 | `keyframe -q -eval -time t` | 📘 |
| 接線 | `keyTangent` の inAngle/outAngle/inWeight/outWeight、`-weightedTangents`、タイプ fixed/linear/step/spline… | 📘 |

### 3.2 After Effects

| 項目 | 内容 | 状態 |
|---|---|---|
| ExtendScript | ES3 相当。`JSON`・`Array.prototype.forEach/map/indexOf` が使えない | 📘 → 独自の `SBJSON` を同梱（Node で動作確認済 ✅） |
| スレッド | ExtendScript は単一スレッドでブロッキング | 📘 |
| 通信 | ExtendScript から直接 WebSocket は使わない。CEP（Chromium + Node.js）側で通信し、`CSInterface.evalScript()` で JSX を呼ぶ | 📘（仕様 3.B） |
| Time Remap | `layer.timeRemapEnabled`, `layer.canSetTimeRemapEnabled`, `property("ADBE Time Remapping")` | 📘 |
| キー操作 | `setValueAtTime`, `keyTime`, `keyValue`, `removeKey`, `nearestKeyIndex`, `setInterpolationTypeAtKey`, `setTemporalEaseAtKey`, `KeyframeEase(speed, influence)` | 📘 |
| 変更通知 | キーフレーム変更のイベント API はない → ポーリング＋ハッシュ差分（Phase 5） | 📘 |
| 拡張方式 | CEP は将来 UXP へ移行の見込み → 通信層と JSX 操作層を分離 | 方針（R-7） |
| CEP の開発時読み込み | 未署名拡張には PlayerDebugMode のレジストリ設定が必要 | 📘（利用者が設定） |

---

## 4. 仮説一覧（実機で判定する）

### Maya

| ID | 仮説 | 判定方法 | 状態 |
|---|---|---|---|
| H-MY-1 | UI で作った Scene Time Warp は、`time1` の名前に "timewarp" を含む入力属性へ接続された animCurveTT である | probe: `time_node.connections`, `animCurveTT_nodes` | ✅ Maya 2024: `timewarp`（animCurveTT）の **`.apply`** → `time1.timewarpIn_Raw`（`.output` ではない） |
| H-MY-2 | `time1.enableTimewarp` で有効／無効が切り替わり、`time1.outTime` がワープ後の時間を出す | probe: `warp_attributes`, `unit_checks.getAttr_time1_outTime` | ✅ Maya 2024: `enableTimewarp`（bool）は存在し、`EnableTimeWarp` ランタイムコマンドもこの属性を反転する。`getAttr time1.outTime -time t` はワープ後の時間を返した（フレーム 10 → 15.685）。有効/無効を切り替えたときの挙動は未確認 |
| H-MY-3 | `keyframe -q -vc` と `keyframe -q -eval` は TT カーブで現在の時間単位（フレーム）の値を返す | probe: `unit_checks` | ✅ Maya 2024（film）: `-vc`、`-eval`、`getAttr curve.output` が全て同じフレームの値 |
| H-MY-4 | TT カーブでは tan(接線角度) が無次元の傾き d(出力)/d(入力) | probe: `write_roundtrip`（非 weighted カーブ） | ✅ Maya 2024: 非 weighted の 8 カーブを書き込み、Maya の評価が誤差 0 |
| H-MY-5 | weighted 接線の時間方向の長さ = weight × cos(角度) × c。c は未確定 | probe: `write_roundtrip` の `asymmetric_ease`。PASS した候補が c | ✅ Maya 2024（film / 24fps）: **c = 1（"w (frames)"）**。weighted の 3 カーブ全てで、この候補だけが誤差 0（他の候補は 5.9〜54 フレームずれ）。`DEFAULT_WEIGHT_SCALE` を変更済み。24fps 以外の時間単位では未確認 |
| H-MY-6 | `setKeyframe` は animCurve ノード名を直接受け付ける | probe: `write_roundtrip` がエラーなく動くか | ✅ Maya 2024: 書き込んだ値で Maya の評価が誤差 0 |
| H-MY-7 | 非 weighted 区間は Hermite（= 1/3 ハンドルの Bezier）で評価される（devkit の animEngine に基づく） | probe: `write_roundtrip`（`speed_ramp_bezier`） | ✅ Maya 2024: 誤差 0。シーンの Scene Time Warp（fixed 接線 3 キー）も誤差 0 で再現 |
| H-MY-8 | Scene Time Warp はバッチレンダリングにも適用される | V-MY-3（レンダー比較） | ❓ |
| H-MY-9 | animCurve ノードの `preInfinity` / `postInfinity` 属性（enum、`getAttr -asString`）で範囲外の扱いを読める | probe: `scene_warp.node.*_infinity` | ✅ Maya 2024: シーンの `timewarp` で `setInfinity -q` は `None`、`getAttr -asString` は `Linear` |
| H-MY-10 | Scene Time Warp は MEL の `sceneTimeWarp "add"` で作成でき、`"delete"` で削除できる | ランタイムコマンド `AddTimeWarp` の中身から推定。作成の実行は未確認 | ❓（D-7） |
| H-MY-11 | Linear 外挿は、最初の区間の出の傾き・最後の区間の入りの傾きで延びる（中立カーブの仮定） | probe: `scene_warp.extrapolation`、`write_roundtrip` の範囲外のサンプル | ❌ **偽**（Maya 2024、3 回目）。Maya は **最初のキーの入りの接線・最後のキーの出の接線** で延ばす（シーンのカーブの範囲外 24 点で誤差 0）。中立カーブの外側ハンドルとして扱うよう修正済み。UI で作った Scene Time Warp は外側の接線が 0° なので、Linear 外挿でも実際は水平 |
| H-MY-12 | `setInfinity <カーブノード> -preInfinite linear` で外挿の種類を設定できる | probe: `write_roundtrip` の `linear_infinity` の読み戻し | ❌ **偽**（Maya 2024、3 回目）。linear を設定しても Constant のまま。`anim_curve.set_infinity()` でノードの enum 属性に直接書くよう修正し、4 回目で linear が保存され範囲外も誤差 0 になることを確認 |
| H-MY-13 | 区間より長い weighted ハンドルを、Maya は「区間内に縮める」と同等に評価する | probe: 誤った weight の単位で書いたカーブの読み戻し | ❌ **偽・未解決**（Maya 2024、3 回目）。1 本のハンドルが区間より長い 2 カーブで 15〜20 フレームずれた。4 つの候補モデルも合わない。2 本の合計が区間を超えるだけなら一致する。デコード時に警告を出す。SyncBridge のエンコーダはこの形を出力しない |
| H-MY-19 | Python API 2.0 の `MPxLocatorNode` + `MPxDrawOverride`（`MUIDrawManager` の line / text）で、Viewport 2.0 にレンダーされない枠を描ける。`MFrameContext.getCurrentCameraPath()` で描画中のビューのカメラがわかる（解像度の枠、D-16） | `plug-ins/syncbridge_guide.py` を読み込み、AE から枠を送る。別のカメラのビューでは描かれないこと | 一部 ✅ Maya 2024（mayapy）: プラグインの読み込みとノードの登録・作成・属性は確認。**描画は GUI の Maya で未確認**。判明: Maya はプラグインのファイルを `__file__` なしで実行する（NameError で読み込みに失敗した）→ `MFnPlugin.loadPath()` で場所を取る。`loadPlugin` はプラグインのコードが失敗しても例外を出さず、そのあとの `createNode` は不明なノードを作る → ノードの種類が登録されたか確かめてから作る。**Maya 2023（利用者の PC、GUI）: 今見ているカメラの子に置いた描画ノードは、描画用のオブジェクトが作られるだけで `isBounded` / `prepareForDraw` が一度も呼ばれない**（普通のロケーターはカメラの子でも描かれ、同じ描画ノードをワールドに置くと呼ばれる）→ ワールドに置き、カメラとは `worldMatrix` の接続で結ぶ。描画のコールバックは作例どおり渡す。**ワールドに置いて画面に描かれた（Maya 2023、2026-10-17）** が、バウンディングボックスありではカメラを動かすと消えた → バウンディングボックスなし（`isBounded` = False）に変更し、カメラを動かしても消えないことを確認（Maya 2023、2026-10-17）。**Maya 2023 で ✅**（2024 / 2025 の GUI は未確認） |
| H-MY-20 | Maya の解像度ゲートは、Film Fit（Fill / Horizontal / Vertical / Overscan）に従ってフィルムゲートに合わせた、デバイスアスペクト比の矩形である（`core/comp_guide.resolution_gate`）。フィルムオフセットはそのまま平行移動 | **レンダー解像度と同じ大きさのコンプを送ると、枠が Maya の Resolution Gate と重なる**。Film Fit を 4 種類とも、正射影カメラでも | 一部 ✅ Maya 2024（mayapy）: 透視カメラで、Film Fit 4 種類 × 縦横比 3 種類（2112x1188、1000x1000、1440x1080）すべてで `MFnCamera.getRenderingFrustum()` と一致（誤差 1e-6 未満）。正射影カメラとフィルムオフセット、画面上で重なるかは未確認 |
| H-MY-21 | `playblast -activeEditor` が、最後に操作したモデルパネルを返す（AE から送ったとき、Maya にフォーカスがなくても） | ビューを 4 分割して、別々のカメラのビューを選んでから送る | 一部 ✅ Maya 2023（利用者の PC、1 分割で top ビュー）: `playblast -activeEditor` = `modelPanel1`、`getPanel -withFocus` = `modelPanel1`、`M3dView.active3dView()` = `top` で一致。4 分割では未確認 |
| H-MY-24 | プラグインの 2D 描画（`MUIDrawManager.text2d` / `circle2d`、`MFrameContext.getViewportDimensions()`）で、ビューの左上に文字と丸を描ける（キーのマーカー、D-18） | AE からマーカーを送り、キーのフレームでビューの左上に「AE キー 3/8　素材 36f」が出るか | ❓ 📘。mayapy 2023 / 2024 で、描画の直前までの処理（今のフレームの取得、表示する文字の決定）は確認。`MAnimControl` は `OpenMaya` ではなく `OpenMayaAnim` にあった |
| H-MY-26 | `timeChanged` の通知（`MEventMessage`）で `M3dView.scheduleRefreshAllViews()` を呼ぶと、「Update View: Active」でもほかのビューが描き直される（キーのマーカーを全ビューに、D-18） | 4 分割のビューで時間を動かし、キーのフレームで全ビューに表示が出るか | ❓ 📘。mayapy 2023 / 2024: どちらの API もあり、`playbackOptions -view` の既定は `active`。表示が変わるフレームでだけ呼ばれることを確認 |
| H-MY-27 | `MPxSurfaceShape.excludeAsPluginShape()` が True のプラグインのシェイプは「表示 → ロケーター」「プラグインのシェイプ」に左右されず、`pluginDisplayFilter`（`-classification` に描画の分類 `drawdb/geometry/...`）で登録した項目が「表示」メニューに出て、そのノードだけを出し入れできる（D-20） | GUI の Maya で、ロケーターを切っても枠とマーカーが出るか、「表示」メニューの 2 つの項目で消えるか | ✅（テスト用プラグイン）Maya 2025 の GUI（利用者の PC、2026-10-20）: シェイプはロケーターを切っても残り、専用の項目で消えた。**ロケーター（`MPxLocatorNode.excludeAsLocator()`）では効かず、「ロケーター」を切ると消えた。** 本番のプラグインの GUI での確認は未実施。mayapy 2023 / 2024: 登録・解除・読み込み直し、シェイプにした枠とマーカーの表示・保存・開き直し |
| H-MY-28 | プラグインの取り消しできるコマンド（`MPxCommand`、`isUndoable`）で `currentUnit`・`playbackOptions`・`defaultResolution` をまとめて変えると、1 回の取り消しで全部戻る（シーン設定、D-21） | GUI の Maya で AE → Maya の設定を適用し、Ctrl+Z を 1 回 | ✅ mayapy 2023 / 2024: 1 回の取り消しで FPS・両方の範囲・ピクセル縦横比・現在のフレームが戻り、キーはフレーム番号のまま。取り消しの記録は 1 つだけ。普通の取り消しのまとまりでは、2023 で `playbackOptions` が戻らなかった。GUI は未確認 |
| H-MY-38 | ビューアーのパネルが SB ビューカメラ（専用カメラの子。2D Pan/Zoom を Film Offset と Pre Scale に折り込み、自分の Pan/Zoom はビュー用、D-44）を通して見ているとき、Maya のクリック選択・移動のマニピュレーターは、そのレイヤーの描画と一致する。Maya の 2D Pan/Zoom ツール（\ キー）がビューカメラの Pan/Zoom を変え、ほかのレイヤーと枠も同じだけ動く。`camera -lockTransform` でタンブル・ドリーはビューカメラを動かさない | GUI のビューアーで、編集中のレイヤーのオブジェクトをクリックして選び、移動ツールで動かす。\ キー＋ドラッグでズーム・パンし、ほかのレイヤーと枠が一緒に動くか。Alt＋ドラッグでカメラが動かないか | ❓ mayapy 2023: ビューカメラの描き方（式）が専用カメラと一致（キーのある Pan・Film Translate、3 フレームで最大 6e-9）、保存されない（doNotWrite）ことは確認 |
| H-MY-39 | `MFnMesh.closestIntersection`（API 2.0）は当たらないとき None を返す。レイヤーのカメラとビューのアフィンから出した光線で、ビューアーでクリックした位置のメッシュが分かる | mayapy | ✅ mayapy 2023: 上のレイヤー（CHAR）、下のレイヤー（ビューカメラ経由の BG）、何もない所の判定 |
| H-MY-41 | レンダーオーバーライドのパス（`MCameraOverride` に投影を渡さない）は、カメラ自身の投影で描き、2D Pan/Zoom は Render Pan Zoom がオンのときだけ入る。ビュー（枠・選択・HUD）は Pan Zoom Enabled だけで入る | GUI: SB ビューカメラ（Zoom 1.3）を Render Pan Zoom オンにして、編集中のレイヤーが枠・ほかのレイヤーと同じだけ縮むか | ✅ 利用者の GUI（2026-10-27）: Render Pan Zoom オフでは、編集中のレイヤーだけ Zoom 1.3 が入らず大きく見えた（ビューの値は正しかった）。オンにして直った |
| H-MY-42 | `MSceneRender.objectTypeExclusions()` に `kExcludeManipulators` を返したパスはマニピュレーターを描かず、それ以外をすべて除いたパスはマニピュレーターだけを描く。`objectSetOverride` はマニピュレーターを絞らない。Python の戻り値は C long（Windows では 32 ビット）に変換される | GUI: ビューアーで移動ツールを使い、マニピュレーターが 1 つだけ、編集中のレイヤーの見え方の位置に、ほかのレイヤーより手前に出て、ドラッグで動かせるか | ✅ Maya 2023 / 2024 の GUI を自動で起動して確認（2026-10-27、別の設定フォルダ、Qt のマウスイベントでドラッグ・クリック）。マニピュレーターは 1 つ、ドラッグで X だけ動き、クリックで編集中のレイヤーが替わる。r12 の `renderFilterOverride(kRenderShadedItems | kRenderNonShadedItems)` は効かなかった（`kRenderNonShadedItems` = `kRenderUIItems` = 9 で、すべてと同じ）。32 ビットを超えるフラグ（`kExcludePluginShapes` など）を返すと「Python int too large to convert to C long」でビュー全体が描かれなかった |
| H-MY-43 | `panZoom`（コマンド）は Pan/Zoom の値を変えるが `panZoomEnabled` を ON にしない。scriptJob の attributeChange でビューカメラの Pan/Zoom・`displayResolution`・`displayFilmGate` の変化を受け取り、その中で setAttr できる（ゲートを戻す、Pan/Zoom を ON にする） | GUI の Maya で `panZoom` とゲートの ON を実行し、アイドルの後の値を見る。\ キーの 2D Pan/Zoom ツールとパネルのゲートのボタンでも同じか | ⚠ GUI の Maya 2023 / 2024 を自動で操作（2026-10-27）: `panZoom` のコマンドと `camera -e -displayResolution` では確認。\ キーのツールとパネルのボタンそのものは未確認 |
| H-MY-44 | レンダーオーバーライドのパスの `objectSetOverride` は描画だけを絞り、Maya のクリック選択・囲み選択はパネルのカメラから見たシーンのすべてのオブジェクトを対象にする（描かれていないものも選ばれる）。また、`cmds.parent`・`cmds.createNode`・`cmds.camera` は、作った / 付け替えたノードを選択する | GUI のビューアーで、描かれていない位置をクリック・囲み選択する。mayapy で parent・createNode・camera の後の選択を見る | ✅ GUI の Maya 2024（クリック・囲み）/ 2023（囲み。クリックでは選ばれないことがあった）を自動で操作（2026-10-28、`docs/VIEWER_CAMERA_SELECTION_AUDIT.md` 8 章）。mayapy 2024 で parent・createNode・camera の選択の変化を確認 |
| H-MY-45 | ビューアーのモデルパネルだけで Isolate Select（`isolateSelect -state 1`）を使えば、Maya のクリック・囲み選択を編集中のレイヤーのオブジェクトに絞れ、レンダーオーバーライドの各パス（`objectSetOverride`）はほかのレイヤーも描き続ける | GUI のビューアーで Isolate Select に CHAR だけを入れ、ほかのレイヤーの色と、見えない位置のクリック・囲みの結果を見る | ❌ 偽（GUI の Maya 2024 を自動で操作、2026-10-28）。選択は絞れた（見えない BOOK・UNREG・囲みは選ばれず、編集中のレイヤーのカーブは選べた）が、**オーバーライドの各パスも絞られ、ほかのレイヤーが描かれなくなった**（空で ON にするとすべて消えた）。シーンに `modelPanelNViewSelectedSet`（objectSet）ができ、OFF で消える。→ 採らず、選択の後で外す方式にした（D-44） |
| H-MY-46 | ビューアー（モデルパネルを持つ Qt のウィンドウ）を閉じると、Maya は少し後に `selectionMaskResetAll` を取り消しの記録に積む。`cmds.evalDeferred(..., lowestPriority=True)` で後から実行した処理は、その後ろに積まれる | GUI の Maya でビューアーを閉じ、2.5 秒後に `undoInfo -q -undoName` を見る。クリーンアップをパネルのボタンから実行し、取り消し 1 回で戻るか | ✅ GUI の Maya 2023 / 2024 を自動で操作（2026-10-29）。閉じた直後は記録が空で、2.5 秒後に `selectionMaskResetAll`。ウィンドウを閉じてすぐクリーンアップすると、1 回目の取り消しはこちらに使われ、シーンは戻らなかった。`evalDeferred` の lowestPriority で後に回すと、1 回で戻った（D-47） |
| H-MY-47 | `expression -unitConversion "none"` のエクスプレッションは、doubleAngle の属性（Film Roll をつないだもの）を内部の単位（ラジアン）で読み、入力のキーに従って毎フレーム出力を更新する。doNotWrite にすれば保存されず、`requires` も増えない（D-48） | mayapy でビューアーのカメラの Film Translate を、core の `steady_translate` と各フレームで比べる。GUI のビューアーで枠を撮る | ✅ mayapy 2023 / 2024（`tools/maya_viewer_steady_check.py`、Roll 25° と両方の順番、Film Fit 4 種類で core と 4e-8 以内）。GUI の Maya 2023 / 2024 で 1・5・10 フレームの枠が動かないことを確認（2026-10-29） |
| H-MY-48 | Viewport 2.0 が DirectX 11 のとき、`modelPanel` を作った直後の `M3dView.widget()` は仮のウィジェットで、少し後に Maya が別のウィジェットへ差し替える。OpenGL では差し替えない。古いウィジェットに付けた `installEventFilter` にはマウスが届かず、大きさも更新されない（D-51） | 別の `MAYA_APP_DIR` の Maya で `MAYA_VP2_DEVICE_OVERRIDE` を変え、`M3dView.widget()` を時間をおいて比べる | ✅ GUI の Maya 2023: 新しい設定の OpenGL は差し替えなし、DirectX 11（`VirtualDeviceDx11`）はあり。利用者の設定のコピー（DirectX11）はあり、それを `VirtualDeviceGLCore` にするとなし（2026-11-02） |
| H-UPD-2 | Maya を開いたまま、`syncbridge*` のモジュールを `sys.modules` から外して import し直すと新しい版が動く（コールバック・scriptJob・接続・時間の同期を前の版が外し、パネル・ビューアー・レイヤーマップを開き直す。D-56） | `tools/hot_reload_check.py`（mayapy、インストール先を一時フォルダに）と、GUI の Maya で帯の「切り替える」を押す | ✅ mayapy 2023 / 2024、GUI の Maya 2023 / 2024（2026-11-11、確認用の設定。ビューアーとパネルが同じ位置で新しい版に、モデルパネルは増えない）。**利用者の PC での実際の更新は未確認** |
| H-UPD-3 | `unloadPlugin` は、そのプラグインのノードがシーンにあるとき、また消したノードが取り消しの履歴にあるときは失敗する（強制しなければノードも取り消しの履歴も残る）。ノードがなければ外して読み込み直せる（D-56） | `tools/hot_reload_check.py --scenario free / shown / undo / used` | ✅ mayapy 2023 / 2024（2026-11-11）。予想どおり。追加で分かったこと: シーンのノード（`createNode` で作り、取り消しの履歴にも作成が入っているもの）は、取り消しの記録の外で消せば外せた（used）。消したことが取り消しの履歴にあるとき（undo）だけ外せない。入れ替えのあとに取り消しても落ちなかった（mayapy で 1 手のみ確認） |
| H-MY-51 | `time1.unwarpedTime` → `animCurveTT`（ステップ）→ シーンの `animCurveTL/TA/TU` の `.input` とつなぐと、そのカーブだけがステップの値のフレームで評価される。並列評価・キャッシュ再生・再生中・アニメーションレイヤー・ウェイト付きの接線でも同じ。Scene Time Warp と二重にならない（D-57） | `tools/koma/maya_koma_check.py`（mayapy）、`tools/koma/gui_koma_check.py`（GUI）で、全フレームのポーズ（骨・頂点・ワールド行列）を、割る前の「使いのフレーム」のポーズと比べる | ✅ mayapy と GUI の Maya 2023 / 2024（2026-12-22）: 差 0。再生中も約 1000 サンプルで誤り 0 |
| H-MY-52 | ステップのカーブは、出力がフレームのわずか下（2 − 1e-9 など）だと、先のステップキーのカーブで 1 つ前のキーの値になる。fps を変えると、整数だったキーの時間が整数でなくなる（-0.999 など） | 同上（23.976 / 29.97 / 59.94 / film / ntsc） | ✅ 同上。値は 1e-6 以内で書き、fps が変わったらキーを打ち直す（D-57） |
| H-MY-53 | 同じファイルを 2 回リファレンスすると、2 つのリグのノードの UUID は同じになる（名前だけが違う） | 同上（リファレンスの解除・読み込み・グループ化・改名） | ✅ 同上。リファレンスのノードは名前を優先して探す（D-57） |
| H-MY-54 | シーンを開いている間のコールバックで `import` すると、Maya がそのたびに呼び出し履歴をスクリプトエディタに出し、開くのが終わらないほど遅くなる | 同上（保存して開き直す） | ✅ mayapy 2023 / 2024（2026-12-22）。`sys.modules["__main__"]` を使い、読み込み中は印を付けるだけにする |
| H-MY-55 | `MAnimMessage.addAnimCurveEditedCallback` は、S キー・オートキー・グラフエディター・undo のどれでも呼ばれる。その中でキーを変えると取り消しの列が壊れ、Maya 2023 がときどき落ちる。`Undo` / `Redo` の scriptJob の中で `cmds.undo()` / `cmds.redo()` を呼べる | GUI でオートキー・S・Ctrl+Z・redo を自動で操作する | ✅ GUI の Maya 2023 / 2024（2026-12-22）: アイドルでキーを移し、Ctrl+Z 1 回・redo 1 回で両方戻る |
| H-MY-56 | リファレンスのコントローラーに打ったキーを undo すると、Maya 自身がその属性の値を `setAttr` のリファレンス編集として残す（SyncBridge と関係ない） | SyncBridge を読み込まない mayapy で `setKeyframe` → `undo` し、`referenceQuery -editStrings` を比べる | ✅ mayapy 2024（2026-12-22）。検証でリグの不変を比べるときは、キーを打った属性のこの 1 行を除く |
| H-MY-57 | `animCurveTT` の `MFnAnimCurve.value()` は、時間を ticks（`MTime.ticksPerSecond()`）で返す。`cmds.keyframe` での読み取りは、カーブの先に数千本つながっていると約 0.2 秒かかり、API なら 1 ms 未満（D-57） | `tools/koma/maya_koma_check.py`（fps を変えた確認を含む）、`tools/koma/koma_load.py` | ✅ mayapy 2023 / 2024（2026-12-22） |
| H-MY-58 | キャッシュ再生がオンでフレームが溜まっているとき、`MDGModifier` で時間の入力をつなぎ替えると、1 本ごとにキャッシュを取り消すので遅い。先に `cacheEvaluator -flushCache destroy` で空にすると速く、溜まり直すのも遅くならない（D-57） | `tools/koma/gui_koma_load_check.py` の計測用シーンで、つなぎ替えの前に何もしない・空にする・無効化を止める・キャッシュを切る、の 4 通りを比べる | ✅ GUI の Maya 2023（2026-12-22）: 9000 本で 1043 → 269 ms（空にする 83 ms を含む） |
| H-MY-59 | `SelectionChanged` の中で、取り消しの記録を止めて `timeSliderBookmark` を作る・消すと、選択の Ctrl+Z と redo はそのまま効く。`setDoNotWrite` のブックマークは保存されない（D-58） | GUI で選択・`undo`・`redo` を自動で操作し、マーカーと選択を見る。mayapy で保存した `.ma` を読む | ✅ GUI の Maya 2023 / 2024、mayapy 2023 / 2024（2026-12-22） |
| H-MY-60 | Maya 付属の `timeSliderBookmark` のプラグインは、ブックマークを 1 つ加える・消す・属性を 1 つ変えるたびに、全部のブックマークを処理し直す（数の 2 乗で遅くなる）。`refresh -suspend` やスライダーの描画の停止では速くならない。シーンに加える前の `MObject` に値を入れておけば、1 個につき 1 回で済む（D-58） | GUI で 240 個の切り替えを 12 通りの方法で測る | ✅ GUI の Maya 2023 / 2024（2026-12-22）: 切り替えは `setAttr` 約 1050 ms → 250〜370 ms。80 個なら 40〜50 ms |
| H-MY-61 | `setKeyframe -insert` は、どの接線の種類・重み付きでも、キーの間のカーブの形を変えない。足したキーと隣のキーの接線は固定（fixed）になる（ステップの区間は除く）。最初と最後のキーの外では、端の値のキーが足されるだけで、端の接線は変わりうる。四元数で補間する回転では形が変わる（D-59） | mayapy で、不規則なキーのカーブに差し込む前後の値を 0.25 フレームおきに比べる。回転は 3 通りの補間で比べる | ✅ mayapy 2023 / 2024（2026-12-22）: 差 1e-14。オイラーは 0（3 軸にキーが入る）、四元数は最大 0.086 |
| H-MY-62 | カーブの端のキーを消す（`cutKey`、undo）と、次に端になるキーの自動接線が計算し直されず、消す前の角度が残ることがある。そのキーの値をいったん変えて戻すと直る。接線の種類の入れ直しや、同じ値の入れ直しでは直らない（D-59） | mayapy で、キーのあるカーブの外側にキーを打ち、`cutKey` / `undo` の後の接線と値を元と比べる | ✅ mayapy 2023 / 2024（2026-12-22）: 281 回中 108 回。内側のキーでは 0 |
| H-MY-63 | 台地（plateau）接線のカーブは、キーを打って undo しただけで、打つ前と形が変わることがある（SyncBridge と関係ない） | SyncBridge を読み込まない mayapy で、キーの上に打って `undo` し、値を比べる | ✅ mayapy 2023 / 2024（2026-12-22）: 150 回中 4 回、最大 6.1。自動・スプライン・クランプ・リニア・フラットは 0 |
| H-MY-64 | アニメーションレイヤーに入っているチャンネルを選ぶと、タイムスライダーの目盛りとキー移動に、そのカーブの `.input` の先の `animCurveTT` のキーも出る（スライダーのレイヤーの設定によらない）。`animCurveUT` なら出ない。グラフエディターにはどちらも出て、`showUpstreamCurves` をオフにすると出ない（D-60） | GUI で選択し、次の手順で `timeControl -q -animCurveNames` と `animCurveEditor -q -curvesShown` を読む（選択の直後では、まだ前の答えが返る） | ✅ GUI の Maya 2023 / 2024（2026-12-22）: `gui_koma_check.py` の 8 項目が、0.1.23 では全部 NG、変更後は全部 OK。`showUpstreamCurves` は 2024 だけ |
| H-MY-65 | `timeToUnitConversion` は、fps によらず 1 秒を 6000 と数える。`conversionFactor` = fps / 6000 で、出力がフレーム番号になる（D-60） | `maya_koma_check.py`: 6 通りの fps × キーの保ち方 2 通りで、-5〜59F の値を比べる | ✅ mayapy 2023 / 2024（2026-12-22） |
| H-MY-50 | 属性のキーの追加・移動・削除・undo では、そのアニメカーブの `MNodeMessage.addNodeDirtyCallback` が呼ばれる（時間を動かしただけでも呼ばれる）。最初のキー（カーブがつながる）と全部のキーの削除では、ノードの `addAttributeChangedCallback` が呼ばれる。すべて消して undo すると、カーブは新しいノードになる（D-55） | mayapy で `setKeyframe`・`keyframe -edit`・`cutKey`・`undo` の前後に、どのコールバックが呼ばれたかを記録する | ✅ mayapy 2023（2026-11-10）。GUI の Maya 2023 / 2024 で、ボタン・`keyframe -edit`・保存と開き直しのあとにブックマークが追いつくことを確認 |
| H-MY-49 | `MSceneRender` のパスは、`cameraOverride` のカメラの解像度ゲートが `displayResolution` オンなら、`objectSetOverride` があってもゲートを描く。位置はそのカメラのもので、ビューアーの 2D パン・ズームに従わない。`objectTypeExclusions` の `kExcludeCameras` では消えない | ビューアーで編集中でないレイヤーの専用カメラのゲートをオンにして撮る | ✅ GUI の Maya 2023 DirectX 11: 「1920 x 1080」の文字とマスクが出る。`kExcludeCameras` を足しても同じ。そのレイヤーを編集中にする（ビューアーのカメラで描く）と消える（2026-11-02） |
| H-MY-40 | `M3dView.getM3dViewFromModelPanel(panel).widget()`（API 2.0）の Qt ウィジェットに `installEventFilter` すると、Maya より先にマウスの押す・離すを受け取れる。離したときに `QTimer.singleShot(0)` で予約した処理は、Maya のクリック選択の後で動く | GUI のビューアーで、編集中でないレイヤーのメッシュをクリック → そのレイヤーが編集中になり、そのオブジェクトだけが選ばれるか。マニピュレーターのドラッグで選択が外れないか | ✅ GUI の Maya 2023 / 2024 を自動で操作（Qt のマウスイベント、2026-10-27）: クリックで切り替えと選択、矢印の先のドラッグ・クリックでは切り替わらない |
| H-MY-37 | `MCameraOverride.mProjectionMatrix`（`mUseProjectionMatrix`）に渡した投影で、そのパスが描かれる。奥行きと w の列を `MFrameContext` の `kProjectionMtx` から写せば、OpenGL / DirectX のどちらでも正しく描ける。Film Translate・Roll などを入れた専用カメラでも、余白ありで枠に対する位置が余白なしと同じ（D-35） | GUI の Maya のビューアーで余白 なし ↔ 20% を切り替え、レイヤーと枠の関係が変わらないか（Pixel Mapping のずらし入りのレイヤーで） | ❓ mayapy 2023 / 2024: Maya の視野（Film Offset・Pan・Zoom）との一致は確認 |
| H-MY-36 | レンダーオーバーライドの `objectSetOverride` で絞った描画では、枠のノード（`MPxDrawOverride` の `addUIDrawables`）が呼ばれない → 枠は `MHUDRender.addUIDrawables` で、`core.comp_guide.guide_rect` を `MFrameContext` の表示行列で画面に投影して描く（D-33） | GUI の Maya のビューアーで「解像度の枠」→ 枠が見え、普通のビューの枠（D-16）と同じ位置か | 一部 ✅ 利用者の GUI: 枠のノードで描く形では枠が出ず、スクリプトエディタにも何も出なかった（2026-10-25）。HUD で描く形は mayapy 2023 / 2024（`tools/pixel_mapping/maya_stack_frame_check.py`）: 192 通りでレンダーの範囲と最大 0.0027 px。GUI でも利用者が「枠出ました」（2026-10-25、プラグイン r3） |
| H-MY-35 | レンダーオーバーライドの各パスはビューポート 2.0 の普通のシーンの描画なので、アルファ（テクスチャ・マテリアルの透明度）・Transparency Algorithm・アンチエイリアスなどの設定はそのまま効き、上のレイヤーの半透明の部分から下のレイヤーが透けて見える。後処理（SSAO・DOF など）のレイヤーごとの効き方は不明（D-32） | ビューアーで、上のレイヤーに透過 PNG の板ポリや半透明のマテリアルを入れる | ❓ |
| H-MY-34 | 自分の Qt のレイアウト（`MQtUtil.fullName` で得た名前）に `setParent` して `paneLayout` と `modelPanel` を作り、`findControl` で Qt に包めば、ウィンドウの中に Maya のビューを置ける。そのパネルにもレンダーオーバーライドが効く（D-33） | GUI の Maya で「ビューアー…」を開く → ビューが出て、重ねて表示され、閉じて開き直しても問題ない | ✅ 利用者が GUI の Maya で開いて使用（2026-10-25。最初は objectName のない部品があり `setParent` に失敗 → 名前を付けて解決） |
| H-MY-33 | Python API 2.0 のレンダーオーバーライドで、`MSceneRender.cameraOverride()` のカメラ（Film Offset / Pan・Zoom も含む）で描け、`objectSetOverride()` のオブジェクト（トランスフォームの子も）だけを描き、`clearOperation()` を `kClearDepth` にすると前のパスの色が残る。Playblast にも写る（D-32） | GUI の Maya で「重ねて表示（試作）」→ 2 レイヤーが別々のカメラで重なるか、スクラブ・再生・Playblast | ✅ 利用者が GUI の Maya で試して「動作OK」（2026-10-25）。mayapy 2023 / 2024: 必要なクラスとメソッドは Python API 2.0 にある。プラグインは読めるが、mayapy ではオーバーライドが登録されない |
| H-MY-32 | `isolateSelect(panel, state=1)` を空の選択で入れると何も表示されず、`addDagObject` でトランスフォームを足すとその子も表示される。Playblast はビューの Isolate Select のとおりに描く（D-31） | GUI の Maya で「このレイヤーで見る」→ ビューと Playblast で、そのレイヤーのオブジェクトだけが写るか | ✅ 利用者が GUI の Maya で、切り替え・ダブルクリック・グループの中身・表示を戻す・Playblast を試して「動作OK」（2026-10-25） |
| H-MY-31 | `cmds.getAttr(plug, time=f)` は、キーのあるトランスフォームの親を持つカメラの `worldInverseMatrix` や焦点距離も、そのフレームの値を返す（Phase 3、D-30） | `tools/pixel_mapping/maya_motion_check.py` | ✅ mayapy 2023 / 2024（2026-10-25）: 4 フレームで `currentTime` で移って読んだ値との差 0 |
| H-MY-30 | 元のカメラの子（移動・回転 0、拡大縮小 1）に置き、焦点距離・フィルムバックなどを元のシェイプからつないだカメラは、元のカメラと同じ見え方になる（専用カメラ、D-29） | `tools/pixel_mapping/maya_layer_camera_check.py` | ✅ mayapy 2023 / 2024（2026-10-25）: 移動・回転・焦点距離にキーのあるカメラで、4 フレームのワールド行列とレンズの差 0、Hardware 2.0 のレンダーの差 0。GUI の Maya でも利用者が確認（動作OK、2026-10-25） |
| H-MY-29 | `MEventMessage` の `timeChanged` と `MConditionMessage` の `playingBack` で、スクラブ・コマ送り・再生の開始と停止がわかる。`cmds.play(q=True, state=True)` で再生中かがわかる（時間の同期、D-22） | GUI の Maya でスクラブ・再生・停止し、AE が追従するか | ❓ 📘。mayapy 2023 / 2024: `currentTime` で `timeChanged` が呼ばれ、送る・受け取った時間を送り返さない・間引きを確認。再生（mayapy では `play` が None）は未確認 |
| H-PM-1 | Maya の透視カメラで、フィルム面と平行な板ポリの元画像の画素は `film = (X/−Z, Y/−Z) × focal / 25.4` から、横合わせなら `x_px = W/2 + film.x / (hfa/2) × W/2`、`y_px = H/2 − film.y / (hfa/2) × W/2` に写る（D-23） | mayapy で 6000 × 4000 のテスト用 BG をレンダーし、目印を測る | ✅ mayapy 2023 / 2024（Hardware 2.0 / Maya Software）: 0.15 px 以内。3:2 のフィルムの Fill、カメラと BG の移動・回転も |
| H-PM-2 | Film Offset と 2D Pan（renderPanZoom オン）は film から inch で引かれる。Film Translate は NDC（幅の半分 = 1、縦も同じ単位）で引かれる。Zoom は画像の中心で割る | 同上 | ✅ 同上。Hardware 2.0（テクスチャの最大解像度オフ）で 0.010 px 以下、Maya Software（Mipmap）で 0.40 px 以下 |
| H-PM-3 | 平行投影のカメラでは、Film Offset と 2D Pan はレンダーに効かない（Film Translate と Zoom は効く） | 同上 | ✅ 同上（両方のレンダー） |
| H-PM-4 | Hardware 2.0 は既定でテクスチャを 2048 px に縮める（`hardwareRenderingGlobals.enableTextureMaxRes`）。6000 px の BG で最大 1.4 px ずれる | 同上 | ✅ mayapy 2024 の既定値と実測 |
| H-PM-5 | Film Offset（カメラワーク）と 2D Pan / Film Translate を同時に使ったとき、今の式の順で効く。どの深さの物も同じだけ動く（相対モード、D-25） | `tools/pixel_mapping/maya_relative_check.py` | ✅ mayapy 2024（Hardware 2.0、2026-10-25）: 3 つの深さで 0.007 px 以下、拡大 110 % で 0.094 px 以下 |
| H-PM-8 | フィルム面の 2D 変換の順序: Film Offset → 2D Pan → NDC → ÷Zoom → ×Pre Scale → Film Roll（Pivot は NDC、Order）と Film Translate → ×Post Scale。Roll は正で時計回り（D-26） | mayapy で各属性をレンダーし、目印からアフィン変換を当てはめる | ✅ mayapy 2024（Hardware 2.0。Maya Software は 0.3 px 以内で同じ、2026-10-25）。`docs/PIXEL_MAPPING.md` 3 章の表 |
| H-PM-9 | Overscan はレンダーに効かず、Playblast とビューポートでは画像全体を 1 ÷ Overscan に縮める（余白が写る） | mayapy でレンダー / GUI で Overscan 1.3 の Playblast を撮り、AE で 100 px 動かして送ったあとの Playblast で町並みが 100 px 動くか | 一部 ✅ mayapy 2024（2026-10-25）: レンダー（Hardware 2.0 / Maya Software）では効かない。Playblast は ❓ |
| H-PM-10 | 解像度ゲートの表示中（Overscan 1.3）のビューポートは、Film Translate などをレンダーと違う基準で描き、ゲートの枠に対する BG の位置もずれる | 利用者の GUI | ✅ 利用者の確認（2026-10-25）: ゲートの枠に対して BG の位置がずれた。式は未測定。**方針: 確認は Overscan 1.0 で**（D-27） |
| H-PM-6〜7 | 縦合わせの Film Fit、GUI の Playblast（`docs/PIXEL_MAPPING.md` 6 章） | | ❓ |
| H-MY-25 | タイムスライダーのブックマークは `timeSliderBookmark` ノード（属性 `name`、`color`、`timeRangeStart`、`timeRangeStop`、`priority`）で、Autodesk の `timeSliderBookmark` プラグインが読み込まれていれば作れる。保存・開き直しで残る（D-18） | mayapy で作成・保存・開き直し | ✅ mayapy 2023 / 2024: mayapy ではプラグインが読み込まれていないので `loadPlugin` が必要。ファイルには `requires -nodeType "timeSliderBookmark" "timeSliderBookmark"`。日本語の名前も残る。GUI のタイムスライダーでの見え方は未確認 |
| H-MY-23 | Maya 2023 以降は起動時に `<ユーザー設定>\prefs\shelves\shelf_*.mel` を読み込み、シェルフのタブとして表示する（インストーラーが置いたものも）。`prefs\icons` はアイコンの検索先（D-17） | 0.1.5 をインストールしてから Maya を起動し、「SyncBridge」タブとアイコンが出るか | ✅ Maya 2023（利用者の PC、2026-10-19、インストール版 0.1.5）: タブが出てパネルが開いた。2024 / 2025 の GUI と日本語版は未確認（mayapy 2023 / 2024 で MEL として読めることは確認） |
| H-MY-22 | `MFnDependencyNode.setDoNotWrite(True)` にしたノードはシーンに保存されず、`requires "syncbridge_guide.py"` も書かれない | 枠を表示したまま .ma で保存し、ファイルに `syncBridgeCompGuide` と `requires` がないことを確認 | ❌ 一部偽（Maya 2024、mayapy）: ノードは保存されないが、`requires -nodeType "syncBridgeCompGuide" "syncbridge_guide.py"` は書かれる（`pluginInfo -writeRequires false` でも同じ）。枠がなければ書かれない → プラグインが保存の直前に枠を外し、直後に戻す（D-16）。3 回保存してファイルに記述がないことを確認。**この処理を undo に記録すると、保存のあとの undo で Maya がクラッシュした** → 枠の作成・削除は undo に記録しない |

**実機で確認した事実（Maya 2024）:**
- `setInfinity <animCurveノード> -q -preInfinite` は `None` を返す（一時 animCurveTT とシーンの `timewarp` の両方）。→ `anim_curve.query_infinity()` でノード属性から読む。
- UI で作った Scene Time Warp は **前後とも Linear 外挿** だった（このシーンの場合）。AE の Time Remap は範囲外で値を保持するだけなので、キーの範囲外は一致しない（R-20）。
- （利用者の観察、2026-10-16）Scene Time Warp の値の範囲は **作成した時点で決まる**。キーのタイミング（横方向）をずらしても値は変わらず、
  再生範囲を変えた場合は作り直しが必要だった。例: キー (1→0)、(16→174.1)、(48→220) で再生範囲 1〜47 のシーン。
  作成時に再生範囲の両端へ「値 = 時刻」のキーが作られる、という推定（H-MY-18 ❓、作成時の範囲を変えて確認する）。
  グラフエディタでキーの値（縦方向）を直接変えて済むかは未確認。
  影響: タイムワープの値の範囲 = AE で必要な素材の範囲。素材（ワープなしのレンダー）より広いと AE に適用できない（R-16）。

### After Effects

| ID | 仮説 | 判定方法 | 状態 |
|---|---|---|---|
| H-AE-1 | Time Remap の `keyTime`／`setValueAtTime`／`valueAtTime` はコンプ時間で扱われる（layer.startTime ≠ 0 でも） | probe: `@startTime0.5` の結果 | ✅ AE 26.5: `speed_ramp_bezier@startTime0.5` が誤差 0 |
| H-AE-2 | Time Remap の値はレイヤーソース時間（秒） | probe: `slowmo_linear`, `identity` | 一部 ✅ AE 26.5: プロパティ値は秒で、こちらの計算と一致。実際に表示されるソースのフレームとの対応はレンダー比較（V-MY-3）で確認する |
| H-AE-3 | イーズ → ハンドル: dx = 影響度/100 × 区間長、dy = 速度 × dx | probe: `speed_ramp_bezier`, `asymmetric_ease` | ✅ AE 26.5: Bezier の 3 ベクトルが誤差 0（許容 0.01 フレーム） |
| H-AE-4 | Time Remap のキー削除やイーズ設定は他の 1D プロパティと同様に動く | probe 全体がエラーなく動くか | ✅ AE 26.5: 10 回の実行でエラーなし。ただし設定の順序に注意（H-AE-11） |
| H-AE-5 | `setValueAtTime` でサブフレーム時刻にキーを置ける（フレームに丸められない） | probe: `subframe_keys` の時刻の変化（`verify-ae-probe` の右端の列） | ✅ AE 26.5: フレーム 24.5 と 48.25 のキーが時刻を変えずに保持され、評価も誤差 0 |
| H-AE-6 | 片側 LINEAR・片側 BEZIER の区間は「LINEAR 側のハンドル = 弦の 1/3」で評価される | probe: `ae_mixed_linear_bezier`（AE 形式で直接送る） | ❌ **偽**（AE 26.5）。1/3 では 2.85 フレームずれた。AE は LINEAR 側を **弦の方向に区間の 1/6** のハンドルとして評価する（誤差 0）。`ae_codec.LINEAR_SIDE_FRACTION` = 1/6 に修正済み。ただし、このモデルは同じ 1 ベクトル（向きの違う区間 2 つ）に合わせて決めたもの。エンコーダはこの形を出力しないので、AE 側で作られたキーを読むときにだけ影響する |
| H-AE-7 | 影響度の合計が 100% を超えても、AE はハンドルを縮めずにそのまま評価する | probe: `asymmetric_ease`（区間 2→3 秒） | ✅ AE 26.5: 影響度 30% + 90% の区間が誤差 0 |
| H-AE-8 | CEP パネルから `ws://127.0.0.1` に接続できる | V-AE-3 | ❓ |
| H-AE-9 | AE の「29.97」は 30000/1001 ではなく 2997/100（`frameDuration` = 1/29.97） | Export の `comp.frameDuration` と `duration` | ✅ AE 26.5（1 コンプで確認）: `frameDuration` = 0.03336670003337 = 1/29.97、`duration` 11.011011… = 1/29.97 でちょうど 330 フレーム（30000/1001 では 330.00033）。23.976 など他のレートは未確認 |
| H-AE-11 | `setTemporalEaseAtKey` を呼ぶと、そのキーの補間が BEZIER になる（イーズの値はそのまま） | probe の `interp` の変化 | ✅ AE 26.5: 補間の種類 → イーズの順に設定したら、全キーが BEZIER/BEZIER になった。`applyKeys` をイーズ → 補間の種類の順に修正し、2 回目のプローブで LINEAR/HOLD が保たれることを確認 |
| H-AE-12 | 補間を LINEAR にすると、AE はその側のイーズを（直線の傾き、影響度 16.667%）に書き換える | probe 2 回目の `readKeys` | ✅ AE 26.5: 全ベクトルの LINEAR 側で確認（例: `slowmo_linear` の 1 秒のキーは入り 1、出 0.5）。最初のキーの入りと最後のキーの出は速度 0 |
| H-AE-20 | `CompItem.width` / `height` / `pixelAspect` でコンプの解像度とピクセル縦横比を読める（解像度の枠、D-16） | AE のパネルで「解像度の枠を Maya へ」を押し、ログの大きさがコンプ設定と一致すること | ✅ AE 26.5（利用者の PC、2026-10-17、インストール版 0.1.4）: 枠が Maya に表示された |
| H-AE-21 | `comp.frameRate` / `duration` / `displayStartTime` / `workAreaStart` / `workAreaDuration` / `pixelAspect` をスクリプトで変えられ、1 つの取り消しのまとまりで 1 回の取り消しで戻る（D-21） | AE のパネルのシーン設定の「← Maya から」（以前の「設定 Maya → AE」）を適用し、コンポジション設定を見る。取り消しを 1 回 | ❓ 📘 |
| H-AE-22 | `displayStartTime` は AE が表示するフレーム番号だけを変え、`comp.time`、レイヤーの時間、タイムリマップのキーの時間は、コンプの始まり（0 秒）からのまま（D-21） | 開始フレームを Origin にしたあと、タイムワープの転送とキーのマーカーが前と同じ位置になるか | ❓（転送とマーカーの時間の対応がこれに頼る） |
| H-AE-23 | パネルから `comp.time` を書くと、現在の時間インジケーターとビューアが動く。0.05 秒ごとに `comp.time` を読んでも AE の操作が重くならない（D-22） | 同期をオンにして Maya でスクラブ、AE でスクラブ | 一部 ✅ 利用者の PC（2026-10-23、テスト版 0.1.8、0.15 秒ごと）: 両方向に追従した。少しラグあり → 0.05 秒に短縮（重さは未確認） |
| H-AE-24 | AE は 2D レイヤーの元画像の座標を `Position + (source − Anchor Point)` のコンプの座標に描く（画素の中心の扱いも同じ。半端な位置は補間）。Pixel Mapping（D-23） | `after_effects/jsx/pixel_mapping_reference.jsx` → `tools/pixel_mapping/check_reference.py` | ✅ AE 26.5（利用者の PC、2026-10-25）: 8 フレームで最大 0.042 px（整数の位置は 0.000）。Maya のレンダーと直接比べて最大 0.045 px。Position のみ（Scale・Rotation は未確認） |
| H-AE-26 | `Layer.id`（AE 22 以降）と `CompItem.id` は、プロジェクトを開き直しても変わらない ID（Pixel Mapping の対応付け、D-24） | AE で同じレイヤーを 2 回送り、Maya の対応付けが 1 つのままか（レイヤー名を変えても） | ❓ 📘（無ければ名前で探す） |
| H-AE-27 | Position の次元を分割したレイヤーでは、`ADBE Position_0` / `ADBE Position_1` の値が X / Y になる | 次元を分割した BG で送る | ❓ |
| H-AE-38 | タイムリマップで AE がフレームに描く素材の絵は「そのフレームの時刻の値 × 素材の fps を切り捨てた番号」。フレームの時刻の直後（1e-6 秒）の `valueAtTime` が、そのフレームの停止キーの値になる。キーの値は単精度で返る（5/24 が 0.20833332836628）ので、切り捨てには 1e-3 フレームの余裕を持たせる（D-57） | `tools/koma/ae_koma_check.py` + `.jsx`: 番号ごとに色の違う 48 枚の連番を 19 通りにタイムリマップし、`saveFrameToPng` で描いた絵の番号と `core.koma.source_index` を比べる | ✅ AE 27.0（2026-12-22）: 924 フレームすべて一致。停止・リニア・逆再生・イーズ・エクスプレッション・`posterizeTime`・動かしたレイヤー・フレームの間のキー・23.976 / 29.97 / 30 / fps 違い・ループ・プリコンポ |
| H-AE-39 | `layerRemaps`（読むだけ）は、プロジェクトの中身・選択・`app.project.revision` を変えない。`viewer.setActive()` も同じ（D-57） | 読む前後の全項目（コンプ・レイヤー・トランスフォームとタイムリマップのキー・選択）と revision を比べる。GUI の Maya とつないで 5 秒追従・キー操作・ボタンのあとも比べる | ✅ AE 27.0（2026-12-22）。コンプが前面でないとき（パネルに焦点があるとき `activeItem` が null）の `setActive()` で読む道は、焦点を外す状態を作れず未確認 |
| H-AE-41 | タイムリマップの `keyTime()` はコンプの秒（レイヤーの開始位置を動かしても）。キーの絵が見えるのは、キーの時刻以降の最初のフレームから（フレームの 0.0005 フレーム後のキーでも、次のフレームから）（D-58） | `tools/koma/ae_koma_check.py`: 19 通りのタイムリマップで、AE が描いた絵の変わるフレームと `core.koma.key_frames` を比べる | ✅ AE 27.0（2026-12-22）: 全部一致。レイヤーのタイムストレッチは未確認 |
| H-AE-42 | タイムリマップを「親とリンク」（ピックウイップの式）で別のレイヤー・別のコンポ・スライダーにつなぐと、`valueAtTime(t, false)` はリンク先の値を返すが、`numKeys` / `keyTime` はそのレイヤー自身のキーのまま。値は 32bit の精度（13.9999995 など）。キーを全部消すとタイムリマップ自体が切れるので、キー 0 個のリンクはない | 空のプロジェクトにリンクしたレイヤー 6 通りを作り、`SBCep.layerRemaps` / `exportSelected` の答えを SyncBridge の計算と mayapy に通す | ✅ AE 27.0、mayapy 2024（2026-12-22） |
| H-AE-40 | 新規プロジェクトは、直前に開いていたプロジェクトの設定（色深度など）を引き継ぐ | スクリプトで 8bpc にしたプロジェクトを閉じて `app.newProject()` | ✅ AE 27.0（2026-12-22）。検証のスクリプトでプロジェクトの設定を変えない（変えたら戻してから閉じる） |
| H-AE-36 | パネルから `evalScript('$.evalFile(<ホストの .jsx>)')` で、置き換えたホストのスクリプト（`#include` を含む）を AE を開いたまま評価し直せる（D-56） | `tools/ae_hot_reload_check.py`（CEP のリモートデバッグで帯のボタンを押し、新しいスクリプトの目印を読む） | ✅ AE 27.0（2026-12-22）: 配布物の 0.1.21 のパネルを開いたまま 0.1.22 に置き換え、「切り替える」のあとに 0.1.22 だけにある `SBCep.layerRemaps` が使えた。2026-11-11 に立ち上がらなかったのは、起動時のダイアログ（クラッシュ修復）で止まっていたためと考えられる |
| H-AE-37 | CEP のパネルで `location.reload()` すると、置き換えた `index.html` と JS を読み込む（古いファイルのキャッシュを使わない）。マニフェストは AE の起動時にしか読まない（D-56） | 同上 | ✅ 同上: 0.1.22 の画面（新しい名前のボタン）になり、帯が消えた。マニフェストを読む時期（AE の起動時だけ）はこの確認では見ていない |
| H-AE-34 | `Property.keyInTemporalEase` / `keyOutTemporalEase`（KeyframeEase の speed・influence）、`keyInSpatialTangent` / `keyOutSpatialTangent`、`keyIn/OutInterpolationType`、`expressionEnabled` / `expression` で、変換のプロパティの変化を漏れなく検出できる。0.4 秒ごとに数レイヤーを読んでも AE の操作は重くならない（D-41） | リアルタイム同期をオンにして、AE で BG の位置のキー・イーズ・空間の接線・親のヌル・プリコンポの位置を変え、Maya に反映されるか。ドラッグ中に AE が重くならないか | ❓ |
| H-AE-33 | `CompItem.usedIn` はそのコンポをプリコンポとして使っているコンポの配列（D-40） | プリコンポを開いたまま「AE のレイヤーを読み込む」を押し、外側のコンポを選ぶ確認が出るか | ❓ |
| H-AE-32 | `Layer.selected` はそのレイヤーのコンプの中での選択で、ほかのコンプを開いていても読める。`app.project.activeItem` はタイムラインで開いているコンプ（D-40） | プリコンポを開いて BG を選び、レイヤーマップの「AE の選択を追加」でメインのコンプからの経路つきで出るか。ほかのコンプに選択を残したまま押しても、それが出ないか | ✅ 利用者の AE 26.5（2026-10-26）: `camera` をメインにして `コンポ 1` の中の BG・CHA を選んで追加 → 経路つきで出て、PAN 込みの転送が合った（ほかのコンプに残った選択の確認は未実施） |
| H-AE-31 | プリコンポのレイヤーの中の時間は、タイムリマップが有効ならその値、それ以外は（外の時間 − `startTime`）× 100 ÷ `stretch`。プリコンポのレイヤーの変換は普通のレイヤーと同じ形で中のコンポに掛かる（トランスフォームの折りたたみなし）（D-37） | プリコンポのレイヤーを動かし、中の BG を Maya で「基準を記録」→「アニメーションを転送」して見比べる。開始時間をずらしたプリコンポ、伸縮・タイムリマップしたプリコンポでも | ❓ 最初に使った `AVLayer.sourceTime` は AE 26.5 になかった（「関数 sourceTime は未定義」、利用者、2026-10-25）→ 上の計算に変えた |
| H-AE-30 | 親のあるレイヤーの位置・アンカー・スケール・回転の値は親のレイヤー空間のもので、コンポ上の行列は「親の変換 × 子の変換」（各変換 = 位置 × 回転 × スケール × −アンカー）。親を `Layer.parent` で順にたどれる（D-36） | ヌルを親にした BG を AE でヌルだけ動かし、Maya に送ってビューアーで見比べる | ❓ |
| H-AE-29 | `app.project.itemByID(id)` でコンポを id から引ける。`Property.valueAtTime(t, false)` はコンポの任意の時間の値（エクスプレッション適用後）を返す（Phase 3、`SBCep.layerMotion`） | アニメーションのある BG で「アニメーションを転送」し、AE の数値と Maya のキーを数フレーム見比べる | ✅ 利用者が AE と Maya の GUI で転送して「動作OK」（2026-10-25） |
| H-AE-28 | レイヤーの種類は `instanceof CameraLayer / LightLayer / TextLayer / ShapeLayer`、`nullLayer`、ソースの `CompItem` / `mainSource` の `SolidSource` / `FileSource.isStill` で見分けられる（連番と動画はファイルの拡張子で区別） | `SBCep.layersInfo()` を静止画・連番・動画・プリコンプ・平面・ヌル・カメラのあるコンプで実行 | ❓ |
| H-AE-25 | `CompItem.saveFrameToPng(time, file)` でコンプの 1 フレームを PNG に保存できる | 同じスクリプト | ✅ AE 26.5（2026-10-25） |
| H-AE-10 | Time Remap を有効にした直後は、レイヤーのイン点とアウト点に LINEAR のキーが 2 つでき、最後のキーの値はソースの長さ | Export の `keys` | ✅ AE 26.5（1 コンプで確認）: 0 秒 → 0、11.011 秒 → 11.011（ソース長）。「ソース長 − 1 フレーム」ではなかった |

---

## 5. 実装上のリスク

| ID | リスク | 影響 | 対策 |
|---|---|---|---|
| R-1 | Scene Time Warp の構造が H-MY-1/2 と違う | 中（Maya 2024 で H-MY-1 を確認） | 接続の探索で特定、プローブで構造を記録、Phase 0 ではカーブを新規作成しない（D-7）。Maya 2023 でも確認する |
| R-2 | Maya の weight の単位が不明（H-MY-5） | 中 | 読み取り時の自己キャリブレーション（D-6）、Precision モードは影響なし（D-4） |
| R-3 | AE のイーズの式が仮説と違う（H-AE-3/6/7） | 中 | プローブで判定、リードバック検証（D-5）で必ず検出 |
| R-4 | AE がサブフレームのキーをフレームに丸める（H-AE-5 が偽） | 中 | Precision は既定でフレーム位置にキーを置く。サブフレームの補助キーは `allow_subframe=False` で無効化できる |
| R-5 | ワープの二重適用（ワープありでレンダリングした素材に Time Remap） | 高（見た目が壊れる） | 手順書と UI で明示。将来は MappingContext に「レンダーにワープ適用済み」フラグを追加 |
| R-6 | Maya 2025 以降は PySide6 | 中 | UI は Qt.py などの互換層経由で書く（Phase 6） |
| R-7 | CEP の廃止・UXP への移行 | 中 | 通信層（CEP）と JSX 操作層を分離。変換は Python 側に集約（D-2） |
| R-8 | Maya はメインスレッド専用、AE は単一スレッド | 中 | サーバーは別プロセス。Maya は `executeDeferred`、AE は CEP 側でキューイング |
| R-9 | AE にキーフレーム変更イベントがない | 中 | ポーリング＋内容ハッシュで差分検出（Phase 5） |
| R-10 | 自動同期のループ・競合 | 高 | イベント ID、送信元 ID、リビジョン、重複の無視、競合時は自動上書きしない |
| R-11 | アップデートの真正性（ハッシュとパッケージが同じ場所にある） | 高 | 署名鍵（Ed25519 など）で署名し、公開鍵をアプリに同梱して検証 |
| R-12 | Private リポジトリの認証情報 | 高 | EXE に埋め込まない。配布経路は Phase 6 で別途設計 |
| R-13 | 会社 PC・リポジトリの利用規程 | 要確認 | 社内規程を確認してから会社 PC で clone・push する |
| R-14 | NTSC・ドロップフレーム。AE の 29.97 は 2997/100 で、Maya や 30000/1001 と一致しない（H-AE-9） | 中（1 時間でおよそ 0.1 フレームのずれ） | 時間は有理数の fps と秒で扱う。AE の fps は `FrameRate.from_ae()` で `frameDuration` に最も合う値を選ぶ（実装済み）。Maya の 29.97fps の内部値は未確認。29.97df は表示上の問題 |
| R-15 | stretch ≠ 100%、ネストしたプリコンポジション | 中 | Phase 0 は stretch = 100% を前提とし、違えば確認を出す。ネストは 1 段のみ |
| R-16 | Time Remap の値がソースの長さでクランプされる可能性、最終フレームの扱い（既定の最後のキーはソース長そのもの、H-AE-10） | 高（**実際に発生**） | 2026-10-16、0.1.0 の利用者テストで発生: AE は 0〜素材の長さの外の値で `setValueAtTime` が例外（「値 7.26 は 0 から 2 の範囲外」、H-AE-19 ✅）。書き込みの途中で失敗し得る。→ サーバーが変換後のカーブ全体（Bezier の行き過ぎを含む）を素材の長さと比べ、超えていれば AE に送らず日本語で理由を返す（`jobs.check_source_range`）。AE 側も書き込み前に全キーを確認（`SB.checkSourceRange`）。0.1.1 で修正 |
| R-17 | Maya の pre/post infinity が cycle などの場合 | 低 | 警告を出して constant として扱う（実装済み） |
| R-20 | Scene Time Warp が Linear 外挿で、キーの範囲外にコンプやレンダー範囲がある | 中 | 対応済み（2026-10-16）: 転送に評価範囲（`t_range`）を追加。Precision は範囲外の外挿をキーに焼き込み、Editable は警告して不合格にする。CLI は既定で Maya の再生範囲／AE のコンプ範囲を使う（`--range`、`--no-range`）。外挿の傾きは外側の接線（H-MY-11 で確認） |
| R-19 | 文書化されたクエリが実機では期待した値を返さない（例: `setInfinity -q` が `None`） | 中 | クエリ結果が空なら明確なエラーにする（`_query_list`）。代替手段を用意し、ダミーの cmds で回帰テストする |
| R-18 | Maya 2023 の `stepnext` 接線 | 低 | Editable では警告、Precision を推奨（実装済み） |

---

## 6. 検証手順

すべての結果ファイルは `probe_results/`（Git 管理外）に置き、要約をこの文書の 4 章と `PROGRESS.md` に転記する。

### V-MY-1: Maya プローブ（H-MY-1〜7, 9）

1. Maya 2023 で新規シーンを開き、UI から Scene Time Warp を作成する（例: 1001 → 1001、1100 → 1050 のスロー）。
2. Script Editor（Python）で次を実行する。
   ```python
   import sys
   sys.path.insert(0, r"E:/OG_Tools/SyncBridge/maya_plugin/scripts")
   import syncbridge_maya.probe as probe
   probe.run(r"E:/OG_Tools/SyncBridge/probe_results/maya_probe.json")
   ```
3. 表示された要約と JSON を確認する。プローブはシーンの Scene Time Warp を変更せず、一時 animCurveTT を作成して削除する。
4. 判定:
   - `Scene Time Warp:` の行にカーブ名と接続先プラグが出れば H-MY-1 は真。
   - `time1 warp attributes` に `enableTimewarp` があれば H-MY-2 の前半は真。
   - `write <curve>` の行がすべて PASS（最大 0.01 フレーム以下）なら H-MY-4/6/7 は真。
     `asymmetric_ease` で PASS した `weight_scale` が H-MY-5 の c。
     → `anim_curve.DEFAULT_WEIGHT_SCALE` をその値に変更する。

### V-MY-2: Maya → AE のエンドツーエンド

準備: Maya は **テスト用に保存したシーン**（Scene Time Warp あり）。AE は **テスト用プロジェクト** に、Maya と同じ fps（例: 24）の
コンプ `SB_test` を作り、別のコンプ `SB_src`（同じ fps、ワープ後の時間より長い尺）をレイヤーとして置き、Time Remap を有効にする。
`--origin` は Maya の再生範囲の開始フレーム（Maya の開始フレーム ⇔ コンプ時間 0、ソース時間 0）。以下は開始フレーム 1 の例。

1. Maya: `sbx.export_timewarp(r"<repo>/probe_results/v2_maya.json")`（`decode vs Maya` が PASS であること）
2. AE: `SB_src` のレイヤーを選び、`syncbridge_ae.jsx` → Export → `v2_ae_before.json`
3. PC: `.\syncbridge.cmd maya2ae probe_results\v2_maya.json -o probe_results\v2_ae_apply.json --ae-export probe_results\v2_ae_before.json --origin 1 --mode editable`
4. AE: 同じレイヤーを選び、`syncbridge_ae.jsx` → Apply… → `v2_ae_apply.json`（`v2_ae_apply_after.json` が出力される）
5. PC: `.\syncbridge.cmd readback probe_results\v2_ae_apply.json probe_results\v2_ae_apply_after.json`
6. `--mode precision`（出力名 `v2_ae_apply_precision.json`）でも 3〜5 を繰り返す。
7. AE で「編集 → 取り消し」1 回で元に戻ることも確認する。

### V-MY-3: レンダー一致（H-MY-8、R-5）

1. Maya でフレーム番号を焼き込んだテストシーン（例: フレーム番号を表示する文字オブジェクト）を用意する。
2. (a) ワープを **無効** にしてレンダリング → AE に読み込み、V-MY-2 の手順で Time Remap を適用する。
3. (b) ワープを **有効** にしてレンダリングする。
4. (a) の AE 出力と (b) を同じフレームで比較し、焼き込まれたフレーム番号が一致することを確認する。

### V-AE-1: AE プローブ（H-AE-1〜7）

1. PC: `.\syncbridge.cmd probe-vectors -o probe_results/ae_probe_vectors.json`
2. AE 2024 以降で任意のプロジェクトを開き、`File > Scripts > Run Script File...` → `after_effects/jsx/probe_ae.jsx` → 1. のファイルを選ぶ。
   一時コンプ `SB_probe_inner` と `SB_probe_outer` を作成し、終了時に削除する（既存のコンプは変更しない）。
3. PC: `.\syncbridge.cmd verify-ae-probe probe_results/ae_probe_results.json`
4. 判定: 左列「送信キー vs AE の評価値」がすべて PASS なら H-AE-2/3/6/7 は真。
   `@startTime0.5` が PASS なら H-AE-1 は真。右列「AE が読み返したキー vs AE の評価値」が FAIL の場合は、
   AE がキーを書き換えている（丸め、正規化）ので `readKeys` と `sentKeys` を比較する（H-AE-5）。

### V-AE-2: AE → Maya のエンドツーエンド

1. AE: V-MY-2 で適用したレイヤーの Time Remap を少し編集する（例: 中間のキーの値を変える）。レイヤーを選び Export → `v2_ae_edited.json`
2. PC: `.\syncbridge.cmd ae2maya probe_results\v2_ae_edited.json -o probe_results\v2_maya_apply.json --maya-export probe_results\v2_maya.json --origin 1 --mode editable`
3. Maya: `sbx.apply_timewarp(r"<repo>/probe_results/v2_maya_apply.json")` → 確認ダイアログ、JSON バックアップ、適用、
   リードバックの結果（`SyncBridge: readback PASS ...`）が Script Editor に表示される。
4. Maya で Ctrl+Z 1 回で元に戻ることを確認する。

### V-AE-3: CEP から localhost への通信（H-AE-8、Phase 1 の前提）

1. 開発用に PlayerDebugMode を有効にする（Windows レジストリ `HKEY_CURRENT_USER\Software\Adobe\CSXS.<バージョン>` の
   `PlayerDebugMode` = `1`）。**システム設定の変更なので利用者自身が行う。** CSXS のバージョン番号は AE のバージョンごとに確認する。
2. Phase 1 で用意する最小 CEP パネルから `ws://127.0.0.1:8765` に接続し、echo の往復を確認する。

---

## 7. 合格条件（Phase 0）

| # | 条件 | 状態 |
|---|---|---|
| P0-1 | 単体・結合テスト（`python -m unittest discover -s tests -t .`）が全件 PASS（CI: Windows/Ubuntu × Python 3.9/3.11） | ✅ ローカル 82 件 PASS（Python 3.10）。CI は 2026-10-16 の push で実行し、利用者が確認 |
| P0-2 | `.\syncbridge.cmd selftest` が全件 PASS（10 カーブ × 2 モード × 2 方向、誤差 0.1 フレーム以下） | ✅ |
| P0-3 | V-MY-1: H-MY-1〜7, 9 の判定が記録され、`write_roundtrip` が少なくとも 1 つの weight 候補で全カーブ 0.01 フレーム以下 | ✅ Maya 2024（2 回目）: H-MY-1〜7, 9 を判定、全カーブが "w (frames)" で誤差 0。Maya 2023 では未実施。3 回目で範囲外の評価（H-MY-11）も判定し、実データを回帰テスト化 |
| P0-4 | V-AE-1: `verify-ae-probe` が全件 PASS（許容 0.01 フレーム）、`@startTime` 版も PASS | ✅ AE 26.5（2 回目、13 ベクトル全て誤差 0。ただし `ae_mixed_linear_bezier` は H-AE-6 のモデル修正後の再判定）。AE 2024/2025 では未実施 |
| P0-5 | V-MY-2 / V-AE-2: 両方向・両モードでリードバックの誤差が 0.1 フレーム以下 | 実施中: **Editable は両方向とも合格**（リードバックとアプリ間の直接比較が誤差 0、8 章 #8・#9）。Precision モードの実機テストは先送り（利用者の判断、PROGRESS.md 参照） |
| P0-6 （先送り） | V-MY-3: レンダー比較で焼き込みのフレーム番号が一致 | 未実施 |

P0-3〜P0-6 の結果によって設計変更が必要になった場合は、`ARCHITECTURE.md` の「設計判断」に理由とともに追記する。

---

## 8. 実機プローブの実行記録

### 2026-10-16 #1 — Maya 2024（V-MY-1）

- 環境: Maya 2024（API 20240000）、Python 3.10.8、PySide2 5.15.2.1、Windows 11（26200）、時間単位 film（24fps）
- シーン: UI で Scene Time Warp を作成済み、`enableTimewarp` = true
- 結果:
  - `time1` の関連属性: `enableTimewarp`, `timewarpIn`（compound）, `timewarpIn_Raw`, `timewarpIn_Hidden`,
    `timewarpIn_Inmap`(`From`/`To`), `timewarpIn_Outmap`(`From`/`To`), `unwarpedTime`
  - 接続: `timewarp.apply` → `time1.timewarpIn_Raw`（animCurveTT は `timewarp` の 1 つだけ）→ H-MY-1 ✅
  - 関連コマンド: `sceneTimeWarp "add" / "delete" / "select"`、`EnableTimeWarp` = `enableTimewarp` を反転して `currentTime` を再設定
  - **読み取りは全て失敗:** `setInfinity -q` が `None` を返し `read_raw` が TypeError で停止。
    書き込み（`setKeyframe`, `cutKey`, `keyTangent`, `setInfinity` 編集）は全カーブでエラーなし。
- 対応: `query_infinity()`（ノード属性へのフォールバック）、クエリ結果の検査、プローブの記録項目の追加
  （トレースバック、カーブの属性、`.apply` の評価、`unwarpedTime`）。ダミー cmds の回帰テストを追加。
- 次: 修正版で V-MY-1 を再実行し、H-MY-3〜7, 9 を判定する。

### 2026-10-16 #2 — After Effects 26.5（`syncbridge_ae.jsx` Export、V-AE-1 ではない）

- 環境: AE `app.version` = 26.5x89、日本語 UI、Windows 11
- 経緯: スクリプトの起動と `#include` は問題なし。レイヤー未選択や平面レイヤーで前提チェックが働いた
  （表示を案内文に改善、平面などは Time Remap を使えない旨を表示）。プリコンのレイヤーで Export に成功。
- データ: コンプ「コンポ 1」3840×2160、29.97fps、11.011 秒。レイヤー「コンポ 2」（プリコン、startTime 0、stretch 100%）。
  Time Remap は有効にした直後の状態で、キーは 2 つ（0 → 0、11.011 → 11.011、LINEAR）。
- 結果:
  - 日本語の名前は UTF-8 で正しく書き出された（Python のコンソール表示が cp932 で文字化けしただけ）
  - `ae_codec` の評価と AE の `valueAtTime`（1321 点）が誤差 0 で一致
  - **AE の 29.97 は 2997/100**（H-AE-9）→ `FrameRate.from_ae()` を追加し、CLI で使用
  - 既定の最後のキーの値はソース長そのもの（H-AE-10）
- 次: `probe_ae.jsx`（V-AE-1）で H-AE-1〜7 を判定する。23.976fps などのコンプで H-AE-9 を追加確認する。

### 2026-10-16 #3 — After Effects 26.5 プローブ 1 回目（V-AE-1）

- 環境: AE 26.5x89、ExtendScript 4.5.6、Windows 11。ベクトル 8 種 + `@startTime0.5` 版 2 種、24fps、エラー 0
- Time Remap を有効にした直後のキー（60 秒の内側コンプ）: 0 → 0、60 → 60（H-AE-10 と一致）
- 結果（`probe_results/ae_probe_results_run1.json`）:

| ベクトル | 送ったキー vs AE の評価 | AE が読み返したキー vs AE の評価 |
|---|---|---|
| speed_ramp_bezier / asymmetric_ease / nonmonotonic_bezier / speed_ramp_bezier@startTime0.5 | PASS（誤差 0） | PASS |
| identity / slowmo_linear / freeze_hold / jump_hold / reverse / slowmo_linear@startTime0.5 | FAIL（2.3〜48 フレーム） | PASS |

- 原因: 送った LINEAR / HOLD が全て BEZIER/BEZIER になっていた（時刻・値・イーズの値は送ったとおり）。
  `applyKeys` が補間の種類 → イーズの順に設定しており、イーズの設定で BEZIER に戻ったと判断（H-AE-11）。
- 判定: H-AE-1 ✅、H-AE-3 ✅、H-AE-4 ✅、H-AE-7 ✅、H-AE-2 一部 ✅、H-AE-11 ✅（新規）。
  H-AE-5 と H-AE-6 は、ベクトルが該当する状況を含んでいなかったため未判定。
- 対応: `applyKeys` をイーズ → 補間の種類の順に変更。ベクトル `linear_then_ease`（途中のキーの片側が LINEAR）、
  `subframe_keys`（H-AE-5）、`ae_mixed_linear_bezier`（AE 形式で直接送る、H-AE-6）を追加。
  `verify-ae-probe` に送ったキーと読み返したキーの差（キー数、時刻、補間の種類、イーズ）の列を追加。
- 次: 修正版で V-AE-1 を再実行する（11 ベクトル + `@startTime` 版 2 種）。

### 2026-10-16 #4 — After Effects 26.5 プローブ 2 回目（V-AE-1）

- 実行: 13 回（11 ベクトル + `@startTime0.5` 版 2 種）、エラー 0
- 1 回目の判定（修正前のデコーダ）: `ae_mixed_linear_bezier` 以外の 12 ベクトルが誤差 0、キーの時刻と補間の種類は送ったとおり。
  `ae_mixed_linear_bezier` だけ 2.85 フレームのずれ。全ベクトルで LINEAR 側のイーズの値が書き換わっていた。
- 分析: `ae_mixed_linear_bezier` の AE のサンプルに候補モデルを当てはめた。
  弦の 1/3（従来）2.85 フレーム、長さ 0 のハンドル 3.02 フレーム、**弦の方向に区間の 1/6：誤差 0**。
  AE が LINEAR 側に保存するイーズ（直線の傾き、16.667%）をそのまま使っても同じ結果（H-AE-12）。
- 判定: H-AE-5 ✅、H-AE-6 ❌（1/6 に修正）、H-AE-11 修正の効果を確認、H-AE-12 ✅（新規）。
- 対応: `ae_codec` の片側 LINEAR の区間を 1/6 で評価するよう修正 → 13 ベクトル全て誤差 0。
  `verify-ae-probe` は BEZIER 側のイーズだけを比較するよう変更。
  実データの一部を `tests/fixtures/ae26.5_probe_run2.json` として保存し、回帰テスト（`tests/unit/test_ae_real_data.py`）を追加。
- 残り: AE 2024/2025 では未確認。片側 LINEAR の 1/6 モデルを別のデータで確かめる。

### 2026-10-16 #5 — Maya 2024 プローブ 2 回目（V-MY-1）

- 環境: 1 回目と同じ（Maya 2024、film / 24fps）。モジュールを読み込み直して修正版を実行
- シーンの Scene Time Warp: キー 3 つ（1→1、10→15.685、24→24）、接線 fixed、非 weighted、**前後とも Linear 外挿**
- 結果:
  - `setInfinity -q` はシーンのカーブでも `None`、`getAttr -asString` は `Linear`（H-MY-9 ✅）
  - `keyframe -vc` / `-eval` / `getAttr curve.output` は同じフレーム値（H-MY-3 ✅）。`getAttr time1.outTime -time t` はワープ後の時間（H-MY-2 ✅）
  - シーンのカーブのデコード vs Maya の評価: 誤差 0（93 サンプル）
  - 書き込みテスト: 非 weighted の 8 カーブ（HOLD、サブフレームのキーを含む）が誤差 0（H-MY-4/6/7 ✅）
  - weighted の 3 カーブ（`asymmetric_ease`、`nonmonotonic_bezier`、`linear_then_ease`）は **"w (frames)" だけが誤差 0**、
    他の候補は 5.9〜54 フレームずれ（H-MY-5 ✅、c = 1）
- 対応: `DEFAULT_WEIGHT_SCALE` を "w (frames)" に変更。換算式を `angle_weight_to_tangent` / `tangent_to_angle_weight` にまとめ、
  逆変換のテストを追加（計 65 件 OK）。
  プローブを拡張: キーの範囲外 ±12 フレームもサンプル、Linear 外挿のテストカーブを追加、
  シーンのカーブの範囲外の値を記録（H-MY-11）、書き込みテストのサンプル値を保存（次回の結果を回帰テストのデータにする）。
- 次: プローブ 3 回目で H-MY-11 を判定する。24fps 以外の時間単位で H-MY-5 を確認する。Maya 2023 でも実行する。

### 2026-10-16 #6 — Maya 2024 プローブ 3 回目（V-MY-1）

- 出力先が 2 回目と同じ名前だったため、結果ファイルを `maya_probe_run3.json` に改名した（2 回目の内容は #5 に記録済み）
- 結果:
  - シーンのカーブの範囲外（前後 12 フレーム）: 従来のデコードは最大 12 フレームずれ（Maya 24.0、デコード 36.0）。
    「最初のキーの入り・最後のキーの出の接線で延ばす」モデルで 24 点すべて誤差 0（H-MY-11 は偽 → 修正）
  - `linear_infinity` の書き込み: 6 フレームのずれ。Maya に残った外挿は Constant（`setInfinity` の設定が効いていない、H-MY-12）。
    加えて、エンコーダが外側の接線を傾き 0 で書いていた
  - 書き込みテストの他のカーブは 2 回目と同じ（weighted は "w (frames)" のみ誤差 0）
  - 誤った単位で書いた 20 件の読み戻しを正しい単位で再デコード → 18 件は誤差 0、
    1 本のハンドルが区間より長い 2 件だけ 15〜20 フレームずれた（H-MY-13、未解決）
- 対応:
  - 中立カーブ: 外挿の傾きに外側ハンドル（最初のキーの入り・最後のキーの出）を使う（`TimeCurve.edge_slope`）
  - Maya コーデック: 外側の接線をデコード／エンコードする。区間より長いハンドルを警告する
  - Maya アダプタ: 外挿の種類を enum 属性に直接書き、書いた後に読み戻して確認する（`set_infinity`）
  - 実データを `tests/fixtures/maya2024_probe_run3.json` に保存し、回帰テスト（`tests/unit/test_maya_real_data.py`）を追加（計 80 件 OK）
- 次: プローブ 4 回目で `set_infinity` の修正（H-MY-12）を確認する。24fps 以外、Maya 2023 でも実行する。

### 2026-10-16 #7 — Maya 2024 プローブ 4 回目（V-MY-1）

- 結果（`probe_results/maya_probe_run4.json`）:
  - シーンのカーブの範囲外: 誤差 0（3 回目は 12 フレーム）→ 外側の接線で延ばす修正（H-MY-11）を確認
  - `linear_infinity` の書き込み: 誤差 0（3 回目は 6 フレーム）。Maya に残った外挿は linear/linear、外側の接線は 26.565°（傾き 0.5）、
    キーの前後 12 フレームで 18.0 / 42.0 → `set_infinity`（H-MY-12 の修正）を確認
  - その他の書き込みテストは 3 回目と同じ（weighted は "w (frames)" のみ誤差 0、区間より長いハンドルは H-MY-13 のまま）
- 対応: `linear_infinity` の結果を `tests/fixtures/maya2024_probe_run3.json` の `run4_linear_infinity` に追加し、回帰テストを追加（計 81 件 OK）
- 残り（Maya）: 24fps 以外の時間単位（H-MY-5）、Maya 2023、レンダー（H-MY-8）、自動作成（H-MY-10）、H-MY-13

### 2026-10-16 #8 — 転送テスト V-MY-2（Maya 2024 → AE 26.5、Editable）

- 構成: Maya のシーン（film、Scene Time Warp 3 キー、前後 Linear・外側の接線 0°）、AE のコンプ `SB_test`（24fps）に
  プリコン `SB_src`（startTime 0、stretch 100%）、`--origin 1`
- 手順と結果:
  - Maya `export_timewarp` → 成功（初めての実行）
  - CLI `maya2ae --mode editable`: conversion PASS（誤差 0）、source fidelity PASS、評価範囲 0〜2 秒（AE のコンプ範囲）
  - AE Apply → 3 キー適用、JSON バックアップ作成（初めての実行）
  - `readback`: **PASS（誤差 0、185 点）**
  - Maya の評価値と AE の Time Remap の直接比較（Maya フレーム 1 ⇔ コンプ 0 秒・ソース 0 秒）: **PASS（誤差 0、92 点）**
- 見つかった問題と対応:
  - AE の保存・読み込みダイアログが `probe_results` ではなくスクリプトのフォルダで開き、適用ファイルが見つからなかった
    → Export はファイル名の入力で `probe_results` に保存、Apply は `probe_results` の適用ファイルを新しい順に一覧から選ぶ形に変更。
    存在しないファイルは「File not found」と表示。`after_effects/jsx/*.json` を `.gitignore` に追加
  - 外側の接線が 0° の Linear 外挿にも「表現できない」警告が出ていた → 傾きがあるときだけ警告するよう変更（transfer、ae_codec）
- 次: 取り消しの確認、Precision モード、AE → Maya（V-AE-2）
- 追記: AE の Apply は「編集 → 取り消し」1 回で元に戻ることを利用者が確認

### 2026-10-16 #9 — 転送テスト V-AE-2（AE 26.5 → Maya 2024、Editable）

- AE で中間のキーを編集（時刻 9 → 16 フレーム、値 約 14.7 → 7.58 フレーム）し、入力式の Export で `v2_ae_edited.json` を保存
- CLI `ae2maya --mode editable --origin 1`: source fidelity PASS（誤差 0）、conversion PASS（誤差 0）、3 キー、警告なし
- Maya のキー: 1→1、**17→8.58**、24→24（AE のフレーム + 1 の対応どおり）。非 weighted、外挿は Constant（AE に Linear 外挿は無い）
- Maya `apply_timewarp`（初めての実行）: 確認ダイアログ → JSON バックアップ → 適用 → **readback PASS（誤差 0、93 点）**
- AE の評価値と、Maya に適用したカーブの直接比較: **誤差 0（93 点）**
- 取り消し: Maya で Ctrl+Z 1 回で元のカーブ（10→15.69）に戻ることを利用者が確認
- 結論: Editable モードで Maya ⇔ AE の両方向を実機で確認（Maya 2024・AE 26.5、24fps、stretch 100%、startTime 0）。
  Precision モード、AE の取り消し、startTime ≠ 0 や fps 違いの構成は未確認
