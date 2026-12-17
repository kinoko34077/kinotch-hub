# KiNoTch. Hub — 公開カタログ・状態契約 v1

Owner: #4。上位要件: #1。ロードマップ: #2。
状態: #1 v2に従う現行契約。R1（#4）は受入済み。配信schema v1互換。実装・検証の現行判定は #9。独立site形状はschemaの予約範囲であり、現行収集・admissionの対応範囲ではない。

## 1. 目的と責務

主表示は利用可能な公開Webアプリ、副表示は公開GitHubリポジトリの参照一覧とする。GitHub上の公開、Pagesの設定有効、URLの到達可能、実アプリの稼働、Hub内起動の互換性は互いに別の事実である。公開repoの存在からアプリ公開を推定しない。公開確認済みアプリは個別の起動許可不要。

- 収集・検証（R2/#5）: Publicのみの取得、ページネーション、公開候補・証拠の照合、安全なカタログ生成。
- カタログ: アプリ・公開repoの公開情報を一つの版付きsnapshotにする。UIを変更せずデータ更新できる。
- ランチャー（R3/#6）: アプリを選択し共有する。GitHub参照は副次。検索等は#1の拡張候補。
- 起動（R4/#7）: アプリIDから公開URLを解決し、共通起動・代替・復帰を管理。公開性と技術的互換性は別。
- PWA（R5/#8）: Hub自体のインストール・更新・安全なキャッシュ。埋込先のオフライン動作を一律保証しない。

Site Kitの公開検索・site lifecycle等と意味が一致する部分は既存ownerの版付き契約を優先する。Repo MonitorのControl/開発状態投影をカタログとして流用しない。公開GitHub取得・ページングは既存共通機構 devflow_mapped_read.github_pages.read_linked_rows を再利用する。Hub固有の台帳・起動状態はHub所有。既存repoへの一律導入は非目標。

## 2. データ

外部配布形状の正本は [catalog-snapshot.v1.schema.json](../schemas/catalog-snapshot.v1.schema.json)。schema検証に加え、相互参照・URL安全性・時刻・重複・出典の実証をアプリケーション契約で検証する。

| データ | 所有者・寿命 | 不変条件 |
|---|---|---|
| Repository | 収集器 / snapshot | GitHub numeric repository IDを文字列として保持。repo改名でIDを変えない。ownerはkinoko34077、公開と確認済みのものだけ。 |
| Application | 公開台帳 / snapshot | repoに0..Nアプリ。任意のiconUrlは既存公開アイコンの確認済みHTTPS URLであり、存在しない/取得失敗時は代替表示する。app keyは同一アプリのURL移動で変えない。repoに属する場合は repo:<repoId>:<key>、独立公開サイト用の予約形状は site:<key>（現行収集・admissionはrepo紐付きのみ）。将来対応時も公開所有根拠を明示し、Private repoの代替掲載には使わない。 |
| CatalogSnapshot | 収集器→Hub / 更新単位 | schema version、生成時刻、鮮度目安時刻（旧validUntilフィールド）、完全な公開repo集合と確認済みアプリ。原子的に切り替える。 |
| LaunchMethod | Hub / 実行方式 | 公開済みURLを共通方式で起動。互換性情報は方式選択にのみ使用し、個別事前許可を要求しない。 |
| UserPreference | 端末 / 利用者設定 | お気に入り・起動履歴・手動配置・表示形式・テーマをHub固有のlocalStorageキーに保存。公開カタログ、起動資格、外部通信から分離。 |
| RuntimeSession | Hub / セッション | active app ID、起動世代、復帰状態、エラー状態。実行中iframeや音声等は必要時だけ保持し、破棄時の復元は対応アプリの契約に限定。 |

任意categoryは確認済みappの用途表示ラベル。旧版や未設定は未分類として扱い、分類で公開性や起動資格を変更しない。

Catalogのapp配列には所有・公開URLの確認を満たすアプリのみ入れる。デモ・開発プレビューは種別を記録し、現行一覧の名称でも区別する。資料ページはdocumentation種別として起動一覧から除外する。未公開・不明・到達不能・埋込不可は別状態。未公開・不明のURLを起動可能として出さない。repo一覧には公開が確認済みでもアプリがないrepoを表示できる。Hub自身はアプリ起動対象外。

## 3. 収集・更新・公開境界

1. 公開APIを最小権限で取得し、owner、repository ID、visibility=publicを再確認する。Privateデータの取得を設計前提にしない。ページング完了を観測し、エラーを空集合に変換しない。
2. Pages有効、明示homepage、公開デプロイ、管理者の公開サイト定義は候補発見の証拠。URL文字列を推測で確定しない。HTTPS・canonical URL・公開所有根拠・到達性を確認する。HTTP成功は機能やiframe互換性とは別。複数候補は同一アプリのaliasか別アプリかを識別する。曖昧な自動分類を確定扱いしない。
3. repo ID・app ID・canonical URLの重複、owner/visibility、参照整合、URL safety、時刻、allowlistフィールドを検証。表示テキストはtextとして扱い、HTMLを注入しない。収集とブラウザ受入のアプリ名長上限はUnicodeコードポイント数100（UTF-16コードユニット数ではない）。空白・BOMのみ、C0制御文字、孤立サロゲートを含む名称は収録・受入しない。不正な公開メタデータは既存の代替名称・個別保持経路で局所化する。資格情報付きURL・署名付き一時URL・非HTTPS・任意ローカルURL・秘密・Private由来情報を配信しない。公開URLは既存の確認済みHTTPS origin・repo path scopeを維持し、通常query/fragment・単一UTF-8 percent符号化pathを扱う。資格情報、明示的なtoken/署名パラメータ、制御文字、曖昧な符号化区切り/多重符号化、path越境を拒否する。任意の秘密判別を保証するものではなく、入力は公開根拠または明示済み公開定義に限る。取得ではfragmentを送らず、非認証GETのredirectのみ最大5回、同じ確認済みscope内で毎hop再検証。API認証経路はredirectを追わない。新規外部origin・任意URL取得はこの契約で追加しない。Python/ブラウザは同一正常・負例fixtureで整合確認。
4. 完全取得・検証に成功したsnapshotだけを公開候補として作成。不完全取得・一時失敗では直前の有効snapshotを保持し、鮮度を表示する。既に公開取り消しを確認した項目を再掲載しない。新しい成功版は古いキャッシュを置換する。鮮度低下のみで利用を禁止しない。既知非公開・削除を除去し、通信復帰で更新する。個別一時障害の旧観測保持は#18で実装済み。対応repoの確認時刻より古いapp公開観測は一覧状態で確認保留件数として示し、起動資格には影響させない。実行中snapshotと保存済みsnapshotの新しい方を比較基準にし、古い応答を再保存しない。保存可能になれば保持版を保存する。
5. オフライン端末の古い公開済み情報を完全回収できないことは明示的な境界。既に確認した非公開化は端末が受信した時点から表示・起動を止める。新規のPrivate情報を含めないことと過去公開情報の完全消去は同じ保証ではない。
6. 公開配信には最小限の明示フィールドのみ含める。生のAPI response・debug log・token・ローカルパスは配信しない。有料サービスは前提にしない。現行の自動更新と実行頻度は CATALOG_COLLECTION.md に従う。

## 4. 起動契約（R0方式選択済）

起動方式はデータ契約と独立に選べるようにする。Hubがユーザー操作のapp IDを解決する。URLパラメータで任意URLを受けない。公開確認済みアプリは共通方式で内部起動を試行する。個別IDの許可や事前互換性試験を要求しない。技術的な不成立時はホームへ復帰し、既存一覧の操作メニューから明示的外部起動。起動画面の再読込・直リンク常設は要求しない。iframe loadを機能成功と断定しない。自動外部遷移しない。

R0でsandboxed iframeを採用。管理下Pagesの同一originは保存連続性を優先し、既存管理外部先は通常originのiframe。別site分離は保存partition、scope外遷移はURLバー・復帰要件のため採用しない。同一originは相互DOM・storage等へのアクセス可能性があり、隔離とみなさない。allow-scripts + allow-same-origin の組合せを同一originの安全境界にしない。#25では、admit済みPagesかつHubの実origin一致に限り allow-same-origin と allow-downloads を追加し、WebKitのBlob出力拒否を解消するため生成CSPのframe-srcへblob:を追加した（公開・代表実操作受入済み）。R4の#26変更では、既存publication-networkで明示された管理下外部公開先のadmit済み項目を、同じHub実originに限って allow-scripts allow-same-origin で起動する。外部へのallow-downloadsは付与しない。診断fixture・未収録項目・別originで実行されるHubはallow-scriptsを維持する。外部初期起動時は同一origin policyで親DOMアクセスを拒否するが、後続遷移の完全隔離を保証しない。外部サイトの直接起動と埋込で保存領域が分離される場合もある。新しい外部公開先の追加時は管理・信頼境界を確認する。管理下外部公開先の初期originに限り、利用中の画面スリープ防止を復元するためscreen-wake-lockを委譲する。画面消灯・OSの省電力制御は保証しない。2026-12-01の利用者指示に従い、元ページの既存機能に必要な能力はHub経由でのみ不必要に制限しない。現行Standbyの天気・月齢に必要なgeolocationを既存管理下の初期外部originに限定して委譲する。これはブラウザの利用者許可を付与・代替するものではない。元ページの既存API送信・保存処理を変更せず、Hub自身による位置取得も行わない。未確認の外部origin・カメラ・マイク・クリップボード等に一律追加委譲しない。CSP・利用者の端末権限設定は変更しない。権限は個別に必要最小限。CSP/X-Frame-Optionsの迂回、未信頼の埋込、認証情報の共有を行わない。postMessageを導入する場合は送信元origin・Window・型・状態を検証する専用契約が必要で、初期実装の必須条件ではない。

通常利用ではHubの表示領域を最大化し、復帰・切替の操作点だけを維持する。同一ID・URLのカタログ更新では操作中メニュー・フォーカス・実行中iframeを維持する。active appが消えた、URLが変わったときは自動で新URLを起動せず、旧対象への新規操作を無効化する。状態を保持する場合は音声・メモリ・再生停止などの副作用とアプリの正式な復元契約を確認する。

## 5. 受入・実装への追跡

| 要件 | 実装Owner | 検証 |
|---|---|---|
| HUB-01/02/03 | #5 | 公開だけを収集、Pages falseの外部公開、1:N、repo改名、URL移転、重複・未知・未公開、追加に伴うUI無変更 |
| HUB-04/05/06 | #7/#8/#9 | ホーム画面起動・scope・縦横・safe area・URLバー実観測 |
| HUB-07/08 | #7/#9 | 復帰・切替、音声・入力・ファイル・保存・タッチの代表実操作 |
| HUB-09/10 | #5/#7/#8 | 部分取得/失敗・失効・Private混入拒否・公開配信検査・不正URL・権限拒否・更新回復 |
| HUB-11 | #5/#8/#10 | 無料運用、CI/配信コストと外部依存を確認 |
| HUB-12 | #9/#10 | 既存URLと独立PWAの動作に影響なし、既存repo改変なし |

R0方式選択・R1契約は受入済み。独立site等の一般化は未実装の予約範囲であり、現行収録範囲とは区別する。R6では実機試験、R7では公開前後の実URL検証と初回/新規公開承認を別々に扱う。既存公開先への通常更新はdevflow #760の承認範囲で行う。

#77 説明カードは既存admit済みApplicationのdescription/category/canonicalUrl/iconUrlと参照先RepositoryのfullNameを利用する。説明は明示的な公開head/manifestまたは公開資料に基づく安定IDの用途要約から生成し、欠損は明示する。repo生description非投影、schema v1・収集/起動資格・通信境界不変。

#87 Misc Toolsのルート索引は既存kind `documentation` として公開記録を保持し、起動可能な個別ツールと区別する。個別ツールの既存ID/URL/アイコンは維持。タブの所属は安定repo IDから導出する表示責務のみで、schema・公開収集・URL検証・起動権限を変更しない。
