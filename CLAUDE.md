# PoX マッチングプラットフォーム — 開発引き継ぎ

## リポジトリ
- GitHub: `pox-praxis/matching-program` / ブランチ: `main`
- デプロイ先: Render（`pox-web.onrender.com`。render.yaml のサービス名 `pox-web` に対応）

## セキュリティ制約（絶対厳守）
- `ANTHROPIC_API_KEY` / `GITHUB_TOKEN` / `DATABASE_URL` はコードにもリポジトリにも書かない
- `.env`, `*.key`, `secrets.json` → コミット禁止
- `pox.db`, `*.db` → `.gitignore` 済み
- `seeker` カラムは viewer/public API レスポンスに絶対出さない
- `GET /profile/<id>` は必ず `get_profile_view()` のみ呼ぶ（`get_seeker()` は呼ばない）

## 費用のかかる実行の決まり（絶対厳守・決定ログ 2026-11-24・指示書81 追補1）
- モデルを走らせるジョブ（HF Jobs など費用のかかるもの）は、KAORU が明示に許可したときだけ起動する。原因を確かめるための試しの実行もこれに含む。費用 0 の調べは自由。

## スキーマ: v4 二軸（意志/現状）
v3.1（意志/求めている/能力/フェーズ）から v4（意志 + 現状4スロット）へ移行済み。

### v4 profile_view フィールド
`schema_version`, `headline`, `pursuing`, `state_have`, `state_can_type`, `state_bound`, `state_unsorted`, `seeking`, `keys`, `trajectory`

### v3 後方互換フィールド
`schema_version`, `headline`, `pursuing`, `needs`, `offering`, `phase_badge`, `keys`, `trajectory`

## 完了済みタスク
- v4 スキーマ全面移行（`src/profile_view.py`, `src/db.py`, `app.py`, 全テンプレート）
- 構造化プロンプト v4「判断しない採集者」を `templates/register.html` に反映
- 構造化プロンプト v5（2026-10-06 の文面）に差し替え（v4 の JSON も受け付ける）
- 構造化プロンプト v5 改訂2（A 対話・B 自分で書く）に差し替え（指示書60）。本文は `docs/prompts/` が唯一の正で、画面はそこから読み込む
- 構造化プロンプト v5 改訂3 に差し替え・共鳴の門・根拠の表示・生成元の記録・正準化 p3/c4（指示書61）
- 構造化プロンプト v5 rev4（```json のコードブロックで出す・根拠は「／」）に差し替え・登録の形式補正の告知（指示書62）
- 画面の整理（マイページの切り替えと説明の同意の欄を外す・同意をポリシーの版 2026-11 に一本化・つながる・登録者一覧）（指示書70 §4）
- 構造化プロンプト v5 rev5 A（本人が選ぶ: 必須・目的の種類・「縛られているもの」の説明への使用）に差し替え。B は rev4 のまま。正準形 c5（＋種類）・p4（＋説明への使用）。説明の生成は構造化の値を使う（指示書70 順2・§5）
- iOS スマートクォート（`“` `”`）によるJSON登録エラー修正
  - `src/profile_view.py`: `strip_code_fence()` でUnicodeエスケープ正規化
  - `templates/register.html`: 送信前にJS側でも正規化

## 継続中タスク
- [x] 指示書77a 追補2（照合の表 v0.3.1-dev を LLM なしで測る）。表 v0.3.1-dev は 2026-11-19 に凍結した（事前登録 §1）。凍結の後は、お手本と v2 を見て表を直さない（直すなら v0.3.2）
  - 照合は `src/match_table.py`（`match(..., version="v0.3.1-dev")`。既定は v0.2 のまま。v0.3 も残す）、表は `data/match_tables/<版>/`（文書の写し。Code は中身を変えない・表に無い分岐を足さない）
  - 計測は `scripts/t77a_measure.py --version v0.3.1-dev`（記録 `data/explanation_bench/runs/77a_match_tables_v0.3.1-dev.json`・gates_v1.2）。v0.2・v0.3 の表と記録は残す
  - fugashi＋unidic-lite は `requirements-bench.txt`（CI だけ。本番の requirements.txt には入れない）
- [x] v2 の正解は固定した（2026-11-19・`data/explanation_bench/v2/v2_labels.json`・sha256 2c47105e…・テスト 545）。固定の後は正解を変えない（直すなら新しい版として別のファイル）
  - 報告には v2 の文を書かない（id と数だけ）。v2 の中身を照合の表の作業に使わない。照合も LLM も、指示があるまで動かさない
- [ ] 指示書77b 順1（照合の表 v0.3.1-dev ＋ 機械の［A］で v2 を測る）は報告して止まった（`docs/reports/77b.md`）。**合否は否**（線 1 誤り 0・線 2 1/24・線 4 同じ）。順2（LLM の［A］を参考に測る）は KAORU の「進めて」まで動かさない
  - 機械の［A］は `scripts/machine_a.py`（規則 `data/machine_a/a_rules_v1.json` は指示書 §3 の写し。規則に無い変換を足さない・迷えば型の ①）
  - 計測は `scripts/t77b_measure.py`（記録 `data/explanation_bench/runs/77b_v2_machineA.json`。v2 の文は記録に書かない）。事前登録は `docs/prereg/v2_lines_2026-11-19.md`（封印・sha256 17d60c6c…）
  - v2 の ① の文は KAORU 用の `data/explanation_bench/v2/77b_sentences_for_KAORU.md` にだけある。落ちた後に v2 を開けば「探索」の扱い。直した表は新しい v3 で判定する
  - 追補（探索）：KAORU の指示で v2 を探索として開き、表が落とした 23 組を `data/explanation_bench/v2/77b_drops_explore.md` に書いた（報告 77b の「探索」の節）。表・機械の読み（M1〜M4）をどう直すかは決めていない。直した表は v3 で判定する
- [ ] 指示書78 順1（機械の読み M1〜M4・F1 を直して測る）は報告して止まった（`docs/reports/78.md`。合否は決めない）。表 v0.3.2-dev：60 組・gates は v0.3.1-dev と同じ、v2（探索）は説明 3/24・誤り 0
  - 表は `docs/match_tables_v0.3.2-dev.md`・`data/match_tables/v0.3.2-dev/`（読みは §0''' と `readings.json`。語は足していない）。照合は `match(..., version="v0.3.2-dev")`（読みは `_v032()` のときだけ）
  - 計測は `scripts/t78_measure.py`（記録 `data/explanation_bench/runs/78_match_tables_v0.3.2-dev.json`）。v0.3.1-dev は凍結のまま
  - 前からある読みの穴 N1〜N3（「〜たら」を過去と読む・「〜したいです」が希望の関門に当たらない・「〜んでいる」が継続にならない）は直していない
- [ ] 指示書79（説明の生成の時間を、過去の記録から測る）は報告して止まった（`docs/reports/79.md`）。走らせ直していない（費用 0）。速くする手の順番は KAORU と Claude が決める
  - 1 組 約 9.7 分＝起動 43 %・ラベルの段 48 %・選ぶ・まとめるの段 7 %。時間はほぼ出力のトークン数で決まる（毎秒約 99）
  - ラベルの段の JSON は fails_if 46 %・key 31 %。見積もり：B・C を外すと JSON −32 %、二回に分けると −37 %、キーを短くすると −3 %（考える部分の減りは分からない）
  - 記録に足りないもの：vLLM のログ（起動の内訳・速さ）・リクエストごとの時刻と最初のトークンまでの時間・機械の段の時間。KAORU×PA の記録と数の表は `local/` だけ
- [ ] 指示書80（出力を変えずに速くする）は順2 まで終えて止まった（`docs/reports/80.md`）。**b（組の中で二つの向きを同時に）で出力が変わった（4 組すべて。先に送った N_by_O だけ）**。§4 のとおり、向きは順に・組は 1 つずつ（既定のまま）。入れたのは §1-2（1 回の起動で何組か）と §1-3（時間の記録）だけ
  - 回 a は 2 回のジョブで一字同じ。KAORU×PA の a は v06 と違う（入力のトークンは同じ。同時の数 1→8 などの違い。切り分けていない）。同時の数を 1 に戻すかは KAORU が決める
  - 時間（a）：起動 256 秒、1 組 67〜196 秒（KAORU×PA 196 秒）、4 組まとめて 1 組あたり 197 秒。費用 約 $2.9〜3.0（1 回目は前払いの残高切れで回 a の後に止まった）
  - 流れ：fields → atoms → prompts（`docs/prompts/explanation_label_v0.3.txt` 02ec1ca8…・`explanation_select_v0.1.txt` 19e818fb…。直さない）→ checks（C8）→ card。KAORU×PA の 5・6 回目の出力を流すと、プロンプト 4 つ・カード 2 枚が一字同じ
  - 推論先：`endpoint.py`（local_http）・`hf_job.py`（hf_jobs。非公開のジョブで vLLM を起こし 127.0.0.1 に送る。設定は 5・6 回目のまま、同時の数 `--max-num-seqs 8` だけ足す）。記録は数と時刻だけ、vLLM のログは数だけ取り出す
  - 架空の組は `synthetic.py`（synthetic_v1 から 3 組）。KAORU×PA の組の JSON と出力は `local/t80/` だけ
- [ ] 指示書81（説明の生成を本番につなぐ・PC で同じ状態を作れる準備）は順3 まで終えて止まった（`docs/reports/81.md`・PR #222・#223）。KAORU が画面を見る。順4（表示のフラグ）は KAORU の許可の後。表示のフラグは切ったまま
  - 順3：本番と同じ流れ・hf_jobs・H200 で KAORU×PA を 1 回（入力は手元の公開の欄）。起動 246 秒・1 組 164 秒・約 $0.57。PA の求めている相手の ① は、部品の番号のような数が入って安全の確かめで出さなかった
  - PC の一式は `deploy/local_inference/`（README の手順 1〜8・get_model・start_server・check_server・nudge_pox・autostart・.env.example）。12/6 以降に KAORU が使う
  - HF Jobs の公開した口は Authorization を通さない。鍵は X-Api-Key にも入れる（llama-server は両方を見る）
  - 設定は `config/explain_runtime.toml` だけ（HF Jobs と PC が読む）：モデル ggml-org/gpt-oss-120b-GGUF・f5999036…・MXFP4 sha256 582bd40f…／llama.cpp b1b770d（build 12359）・公式の入れ物 ghcr.io/ggml-org/llama.cpp@sha256:a8cf841e…／温度 0・seed 0・medium・同時 1・候補 A。機械ごとに変えてよいのは置き場所だけ（POX_EXPLAIN_N_GPU_LAYERS・POX_EXPLAIN_N_CPU_MOE）。版の鍵（p81:…）に置き場所と推論先は入れない
  - 本番：`src/explain_service.py`・予定 `src/explain_queue.py`（表 explanation_queue・explanation_batches）。POX_EXPLAIN_BACKEND=hf_jobs（1 日 1 回。ジョブの口を公開し、llama-server の鍵で守る）／local_http（PC。すぐ作る・止まっていれば予定に残す）。未設定なら作らない。許可リストの組だけ。いまの入力・いまの版の説明だけを出す
  - 流れのカード（`X.is_pipeline`）には形の決まり（句 40 字・R1/R2 の述語・閉じた語彙）を当てず、安全の確かめだけを当てる。fugashi・unidic-lite を本番の requirements.txt にも入れた（流れを Render で動かすため）
  - 運営のルート `/ops/explanations/drain`・`status`（鍵 POX_EXPLAIN_DRAIN_TOKEN。enqueue・verify）。カードごとの版の記録は向きのレコードの meta_json
- [ ] 指示書81 追補1（走らせない決まり・画面のギャップを直す）は順1 まで終えて止まった（`docs/reports/81_addendum1.md`）。ジョブは起動していない。順2 は KAORU の明示の許可の後
  - 決定ログ 2026-11-24 は未受領（`docs/decisions/` にまだ無い。届いたら置く）
  - §2（費用 0）：llama.cpp と vLLM（harmony）が描くプロンプトは 24 件すべて一字同じ（トークン数も同じ・Reasoning: medium）。違いは重みの形（注意・埋め込み・出力が BF16→Q8_0）
  - 選ぶ段は `docs/prompts/explanation_select_v0.2.txt`（b767abf2…。v0.1 は残す）。流れのカードの ① は「可能性があります。」で終わる文だけ。禁止の語 forbid-v0.5（同種・ラベルの英語の名前）
  - ① の番号（部品・組・候補。括弧ごと）は `card.strip_ids` で消し、数を記録の form_fixes.ids_removed に。言い切りの数は meaning_end_ng
  - 縛りのスイッチ `EXPLAIN_BOUND_FOR_NO_PURPOSE`（設定 `[pipeline] bound_for_no_purpose`。既定は切る。版の鍵に入る）
  - 申し出の画面は、カードの route の meaning_purposes で目的を最初に選ぶ
- [ ] 指示書81 追補2（保存した出力で画面を出し直す）は報告して止まった（`docs/reports/81_addendum2.md`）。モデルは走らせていない
  - 同じ後段（追補1）に通すと、v06 の ① は 2/2 が出る。81 は 0/2（文の終わりの確かめ あり）・1/2（なし）。悪くなったのは 81 の出力の側（言い切り・ラベルの語・組の選びが v06 と同じ 0）
  - 手元の一式は `local/t81_addendum2/`（鍵の照合を外すのと型の ① は手元だけ。本番は変えていない）。画面写しは `local/kaoru_pa_screen/t81_addendum2/`
  - 決定ログ 2026-11-24 はまだ受け取っていない（プロジェクトのファイルがこの環境から開けない）
- [ ] 指示書81 追補3（v06 の条件を本番の版 explain-v06 にする）は本番の比べで止まった（`docs/reports/81_addendum3.md` §3-2）。本番の既定は explain-v06（PR #228）。p81 は `POX_EXPLAIN_VERSION=p81`
  - 本番の入力が v06 の記録と違う（入力 2/2・部品 69→57・候補 178→88・B・C が 0）。保存出力は入れていない。どうするかは KAORU が決める
  - 比べて入れる口は `/ops/explanations/replay`（drain の鍵・モデルは動かさない）。送る中身（記録と出力）は `local/t81_addendum3/request.json` だけ
  - HF Jobs のジョブは `POX_EXPLAIN_JOBS_PERMITTED=1` のときだけ起動する
- [ ] 指示書83（選ぶ段 v0.3・版 explain-v07）は報告して止まった（`docs/reports/83.md`・PR #234）。マージ・本番の既定・次の実行は KAORU が決める
  - 選ぶ段 v0.3：`docs/prompts/explanation_select_v0.3.txt`（ea02fa7d…。v0.1 がもと。目的ごとに 1 文・分類の言葉を書かない・目的の種類で言い方を分ける・架空のお手本 4 つ）
  - 版 explain-v07（`config/explain_v07.toml`）：v06 との違いは選ぶ段とラベルの語を消すスイッチ（入）。本番の既定は explain-v06 のまま
  - ラベルの語を消すスイッチ `EXPLAIN_STRIP_LABEL_WORDS`（設定 `[pipeline] strip_label_words`。切のときは版の鍵が前と同じ）
  - 順2（H200・1 回・約 $0.40）：ラベルの段は run_2026-11-26b の保存した出力。① は 2/3 目的で 1 文、分類の言葉 0。目的の欄が無い人の言い方は「関われる」でなく「補える」になった
- [ ] 指示書84（explain-v07 を本番の既定にし、KAORU×PA の説明を本番で作る）は順3 まで終えて止まった（`docs/reports/84.md`・PR #235）。KAORU が画面写しを見る。表示のフラグは入れない（順4 の 3 つがそろうまで）
  - 順3（2026-11-28）：drain 1 回・H200・待ち 45 秒・動いて約 7〜8 分・約 $0.6〜0.7。向き 2 つを本番に保存（鍵 explain-v07:331fa7d5…）。PA と KAORU p2 は ① 1 文、KAORU p1 は欠かせない要素が足りず not_covered。画面写し 8 枚は `local/kaoru_pa_screen/prod_2026-11-27_v07/` だけ
  - 1 か月の上限は 1（KAORU の値）。日本の 11 月はもう起動しない
  - 既定の版は explain-v07（`POX_EXPLAIN_VERSION` が無いとき）。explain-v06・p81 は残す
  - 生成は許可リスト（`POX_EXPLANATION_ALLOWLIST`。表示のフラグと同じ）の組だけ。許可リストに無い組・入力の無い人がいる組ではジョブを起こさない
  - 費用の歯止め：`POX_EXPLAIN_JOBS_PERMITTED=1`・日本の暦で 1 日 1 回（コードに固定）・1 か月 `POX_EXPLAIN_JOBS_PER_MONTH` 回（無ければ 0＝起動しない）。起動の前に表 explanation_job_launches に書いて数える。v07 のジョブは割り当て待ち 2 時間で取り消し・動き出してから 55 分でジョブの中で止まる（1 回 約 $4.58 まで）
  - 起動のきっかけ：登録・編集・同意は積むだけ／裏の見回り（入れ物が起きているあいだ・24 時間ごと）／運営の口 drain。定時（日本の朝 6:10・外から drain の口を呼ぶ）は案だけ
  - v4 の人の登録・編集でも組を積む（前は積んでいなかった）。v5 の確定はベクトルに失敗しても積む。入力が変わらなければ積まない
- [ ] 指示書85（根拠の言い方と画面の小さな直し・費用 0）は報告して止まった（`docs/reports/85.md`・PR #236）。良いかどうか・印の語・マージは KAORU
  - 表示の版 v0.9（仕様 §18）。カードの JSON・スキーマ・関係の規則の版・説明の版の鍵は変えない（本番に保存したカードがそのまま新しい表示で出る）
  - 根拠の行「〇〇さんの「〔欄の名前〕」に、こう書いています：「句」」・関係の名前は対ごと（共鳴→同じ関心／資源→資源に関わる／経験・申告・能力→役割に関わる／決まらない→出さず ① も出さない）・印は根拠の行の役割の対だけ（`KIND_MARKS`）
  - v4 の人は「〇〇さんが求めている相手」（見る人が v4 かは流れのカードの as-of の necessity で見る）。合意の正準形 a1.1（関係の名前入り）
  - 否定の句は `explain_pipeline/atoms.negated`（表 §1 の関門「否定」）を `explain_service` が `X.NEGATION_CHECK` に入れる。「〜ではなく」は見ない
  - 承認の記録の数は運営の口 status の renders。マージ・デプロイの後に 1 回確かめる（本番は一時 allowlist だったことがある）
- [ ] 指示書86 順1（選ぶ段 v0.4・explain-v08）は報告して止まった（`docs/reports/86.md`）。マージは KAORU。順2（ジョブ 1 回）は 12 月に KAORU の明示の許可のときだけ
  - 選ぶ段 v0.4：`docs/prompts/explanation_select_v0.4.txt`（f4b3c466…。v0.3 ＋ ① の強さの決まり 6〜12・架空の例 1〜3・指示書89 §2-1 の「引用に無い内容語を足さない」）。版 explain-v08（`config/explain_v08.toml`。v07 と選ぶ段だけ違う・鍵 explain-v08:0ab4dd2f…）。本番の既定は explain-v07 のまま
  - 指示書89 順1（報告86 §6）：「〔名詞〕ではなく、」は部品が分かれる。「〔動詞〕のではなく、」は「〜ので」「はなく」に切れる・読点の無い形は 1 つの部品のまま（部品の切り方は変えていない）
  - 後段：「〜ではなく」「〜でなく」で終わる句は形だけで見て「文からは分からないこと」に並べない（11-28 のカードで各画面 1 つ外れた）
  - 11-28 のラベルの段の出力は残っていない（本番はカードと数だけ）。順2 の道は（ア'）：同じジョブでラベルの段を同じ条件で走らせ直し、記録の数で 11-28 と同じか確かめる案。費用の上限 2 ドルのため動き出してから 24 分で止める
  - 指示書85 は PR #236 でマージ済み（2026-12-01）。本番の承認の記録：承認済み 0・申請中 1（表示のフラグが allowlist だった時期のもの）
- [ ] 指示書88 順1（【実験】PC の GPU 8GB で Nemotron Nano 9B v2 Japanese）は報告して止まった（`docs/reports/88.md`）。順2 は KAORU が PC で README の順に行う
  - 一式は `scripts/experiments/t88_nemotron_pc/`（本番の流れからは呼ばれない。テスト 613）。プロンプト・候補・後段は explain-v07 と同じ。推論先だけ LocalHttp を継いで、enable_thinking=false・報告76 の生成の設定・段ごとの JSON スキーマ
  - モデル：非公開のバケット pox-stage3a の models/nemotron-9b-ja-Q4_K_M.gguf（sha256 c6c8c69a…・報告76 と同じ）。入れ物は PC の一式と同じ公式の digest（b1b770d）。sm_75 は PTX をその場で訳す（ドライバ 570 以上が要る）
  - 入力 約 3.8〜5.0k token・出力 約 0.2〜2.8k token。文脈 16384・-ub 256。8GB はぎりぎり（足りなければ -ngl 56）
  - KAORU×PA の入力・出力・画面は local/t88/ だけ
- [ ] 指示書89 順2〜順4・順6 は報告して止まった（`docs/reports/89.md`・#239 マージ済み 6ad91da）。KAORU が PC で Nemotron の 2 回目（順5）をして画面を見比べるまで、次へ進まない
  - 順6（2026-12-26・B の道・H200・1 回・約 $0.61・待ち 11 秒）：状態の並びは 11-28 と同じ、C1〜C5 で落とした ① 0、C5 1 目的。PA の側の組が 2→1（ラベルの段の答えの回ごとの違い。プロンプトは同じ）で、事前の回帰 2 に当たる。出力・画面写しは `local/t89/` だけ
  - 追補（報告89 §7）：揺れの原因は記録からは分からない（ジョブの bash・入れ物・GPU・vLLM の版・送る設定・入力の token は 11-28 と同じ。11-28 のラベルの答えと vLLM のログは残っていない）。`.gitattributes` で sha256 を確かめるファイルの改行を変えない（テスト 621）
  - 確かめ C1〜C5：`scripts/explain_pipeline/guards.py`（規則の版 g89-v1・仕様 §19）。`[pipeline] guards` のある版（explain-v08）だけ。鍵 explain-v08:89bdbfb9…。v07 は前のまま
  - C1・C2・C4 は ① を落として not_covered、C3 は記録だけ、C4 はラベルの段の後でも組を外す、C5 は表示（`X.PARAGRAPH_PART`）。C2 の値は内容語 2 語・8 字（架空の例で決めた）
  - 11-28 の 120b のカードを新しい後段に通すと、状態の並び・組の構成は同じ、C1〜C5 は 0（手元 `local/t89/`）
  - PC の一式は `--version explain-v08` で 2 回目（`local/t88/out_v08/`）。架空の組 synS・synL は固定（テスト 620）
- [ ] 指示書90（正解つきの架空の組・ラベル v0.4）。順1 の対応表は KAORU の決定（2026-12-27）を入れて作り直した（`docs/reports/90.md` §7・#241）
  - 表 `data/explanation_bench/synthetic_v1_r2_candidates_v1.json`（sha256 6d5f9435…で固定。作り直しは `scripts/t90_r2_candidates.py --check`・テスト 622〜624）。札は r2 のまま写した
  - 覆う組は synL・synM_kyomei・synS10（`synthetic.all_pairs()`。`pairs()` の 3 組は前のまま）。synS は参考
  - 採点は 39 組（関係あり 12・関係ない 27）。候補なし 17・参考 4（S27・S32・S47・S57）は外す。合格の線は言い過ぎ 1 割以下・見つける力 半分以上
  - 順3【B】〜【D】は PR #242 でマージした（`docs/reports/90.md` §8・§9）。KAORU が PC で 3 回目（README「3 回目」）を 1 回作るまで、次へ進まない
  - ラベル v0.4（`docs/prompts/explanation_label_v0.4.txt`・a26a2aa0…）：定義の文は v0.3 と同じ・一覧は一つ・区分けの文字を見せない。小分けは `prompts.label_batches`（同じ左の部品ごと・10 組まで・Q01…・種 0）、答えの読みは `runner.read_batch`（区分けに合わなければ unclear に下げて数える・崩れたらその向きを止める）
  - 版 explain-v09（`config/explain_v09.toml`・鍵 explain-v09:7256a09c…・`[pipeline] label_batch_size`・`label_seed`）。既定は explain-v07 のまま。`explanation.is_pipeline` はラベル v0.3・v0.4 のカードを流れのカードと見る
  - PC の一式：`--version explain-v09`（out_v09）・架空の組 4 つ（`[fictional_v09]`）・採点 `score_t90.py`（正式の合否はモデルの答えのまま・確かめの後は参考。KAORU の決定 2026-12-27・報告90 §9）。入力の合計は v0.3 の 3〜5 倍（KAORU×PA 7,922→34,967 token。今回の診断では受け入れる）
- [ ] 指示書91 順1（質問の方式・explain-v10）と追補1・追補2 は報告して止まった（`docs/reports/91.md` §8・§9・PR #243）。マージと予備の 1 回（順3・120b で r3 の練習用だけ）の起動は KAORU が別々に決める
  - 質問のプロンプト `docs/prompts/explanation_questions_v0.1.txt`（acb05d68…。節ごとに指示書91 の文と一字同じ）・答えの形 10 個（`questions.SCHEMAS`・ed7b9ead…）・規則の版 q91-v2（`scripts/explain_pipeline/questions.py`。追補1 で v1 から）
  - 求めの質問（部品ごと・否定の句だけは外す・目的の文と「関心がある人」は種類を機械で決め N3 だけ）→ 組の質問（1 回に 1 組・候補 A だけ・種類はモデルの答えで選ぶ・C は N3 が はい／わからない のときだけ）→ 語句の確かめ（落ちた質問の「はい」だけ下げる）→ 判定表 → 今の機械の確かめ。ラベルは「AI の答えのまま」と「確かめの後」の 2 つ
  - 形の失敗はその組だけ わからない。向きの中で形の失敗が送った回数の 1 割を超えたら、その向きを止める（make_pair は failed・questions）
  - 選ぶ段 v0.5（`explanation_select_v0.5.txt`・4f0e8848…）：v0.4 に same_field の説明を足し fails_if を外しただけ。same_field は共鳴の目的だけに渡し状態に数える（補完は「目的が補完」と残す）
  - 版 explain-v10（`config/explain_v10.toml`・鍵 explain-v10:23e307a5…・`[pipeline] questions`・`question_max_tokens` 4,000）。既定は explain-v07 のまま。推論先にはスキーマを渡したときだけ response_format を送る。replay は断る
  - 判定表は `scripts/t91_table_check.py` で全組み合わせ（81・27・81・729）が同じ。回数と token は `scripts/t91_count.py`（KAORU×PA 90 回・59,467〜77,386 token）。偽の推論先は `tests/t91_fake.py`（テスト 631〜641）。KAORU×PA の偽の通しは `local/t91_fake/` だけ
  - 追補1：条件はラベルを下げず、印 condition_flag（C いいえ → 違う・わからない → 分からない・はい／聞かない → なし・cond_clash → 違う）。印は AI の答えのままと確かめの後の 2 つ。違う・分からないの組は記録だけ（選ぶ段・カード・状態に渡さない）
  - 追補2：質問の段の上限 4,000（選ぶ段は 30,000）。r3 の練習用 `data/explanation_bench/r3/r3_practice.json`（c94ae654…・試験用は置かない）・流し方 `scripts/explain_pipeline/r3.py`（一文のまま・同じ関数・送らない欄はテスト 643）・ジョブの中 `r3_main.py`・採点 `scripts/t91_r3_score.py`（外す id stage4）・テスト 642〜648
  - 起動：`python scripts/explain_pipeline/hf_job.py r3-launch --kaoru-permitted YYYY-MM-DD`（許可の引数が無ければ動かない・1 回だけ `local/t91_r3/launch.json`・割り当て待ち 2 時間・中身は timeout 3300）。見積もり 59 回・入力 36,107〜46,149 token・約 6.5〜10 分・約 $0.54〜0.82（上限 約 $4.58）。出力は `local/t91_r3/run/`
  - 順3（予備の 1 回）は 2026-12-28 に済んだ（報告91 §10。もう起動しない）：H200・54 回・形の失敗 0・落ちた「はい」0・1 回の出力 中央 1,327 token・12.0 秒・起動 190 秒・全体 871 秒・約 $1.21。参考：言い過ぎ 4/17・見つける力 26/30（T006・T012・T045 を除く）
  - 採点の直し（KAORU の決定 2026-12-28・別の PR）：言い過ぎは正解が関係なし・わからないの組を合わせて数える／練習用は T006・T012・T045 を参考にし除いた数と全部の数の両方（`--aside`）／stage4 は 11 組（`t91_r3_score.STAGE4_EXCLUDE`）・テスト 649
- [ ] 指示書92 順1（質問 v0.2・explain-v11／explain-v11-low・下見の 2 回目の準備）は報告して止まった（`docs/reports/92.md`・PR #245 でマージ済み d1a5928）。**指示書93 §0 で、120b の試験は済ませた 1 回で終わり・low と下見の 2 回目は行わない（`t92-launch` は使わない）と決まった**
  - 質問 v0.2 `docs/prompts/explanation_questions_v0.2.txt`（9d48f140…）：N1・N2・A1・A2・B1・B2・I1・I2 を指示書92 §2 の文に・求めの例（N1〜N3 をすべて聞くときだけ）・行いの例 1 行。ほかは v0.1 と一字同じ。規則の版は q91-v2 のまま
  - 版 explain-v11（`config/explain_v11.toml`・鍵 explain-v11:d63a8e24…・medium）・explain-v11-low（`config/explain_v11_low.toml`・鍵 explain-v11-low:14d4f07d…・`[pipeline] question_reasoning_effort = "low"`：質問の段だけ low・選ぶ段は medium）。どちらも既定ではない。質問のファイルは版の label_sha256 で選ぶ
  - 起動：`python scripts/explain_pipeline/hf_job.py t92-launch --kaoru-permitted YYYY-MM-DD`（1 つのジョブ・1 つの vLLM で v11 → v11-low の順・50 組ずつ・1 回だけ `local/t92_r3/launch.json`・歯止めは 1 回目と同じ）。出力は `local/t92_r3/run/medium`・`low`
  - 見積もり：1 つの版で最大 59 回・入力 40,687〜53,426 token（v0.1 より 13〜16 % 多い）。ジョブ全体 約 20〜27 分・約 $1.7〜2.2（low は測っていない。上限 約 $4.58）
  - 採点 `scripts/t92_r3_score.py --run local/t92_r3/run`：2 つを並べ、§5 の決まり（47 組・AI の答えのまま・low を使う条件・段階 4 の条件）を流す前に固定した。テスト 650〜656
- [ ] 指示書93 順1（【実験】PC の Nemotron 9B に、質問の方式で r3 の練習用 50 組）は報告して止まった（`docs/reports/93.md`・PR #246）。KAORU が PC で流した：練習用の線に届いた（言い過ぎ 2/17・見つける力 24/30・形の失敗 0/59・落ちた「はい」5/64。指示書94 §0）
  - 一式は `scripts/experiments/t88_nemotron_pc/`：`run_t93.py`（`r3.run` をそのまま・explain-v11 の質問 v0.2・質問ごとの JSON スキーマ・上限 1,000・出力 `local/t93/run/`・1 回だけ）・`score_t93.py`（§3 の線を固定・120b の 1 回目と並べる・数と id と札の名前だけ）・`check_server.py --t93`・README「4 回目」
  - 生成の設定は 1〜3 回目と同じ（考える機能を切る・温度 0・top-k 1・seed 0・同時 1・cache_prompt false）。入力 `local/t88/input.json` と鍵は使わない。テスト 657〜659
  - 見積もり：最大 59 回・入力 36,175〜48,175 token（Nemotron の tokenizer）・全体 約 5〜30 分（PC の速さは測っていない）
  - 線（47 組・AI の答えのまま）：届いた＝形の失敗 1 割以下・落ちた「はい」2 割以下・言い過ぎ 2/17 まで・見つける力 15/30 から／惜しい＝形の失敗 1 割以下・言い過ぎ 5/17 まで・見つける力 12/30 から／ほかは大きく届かない
- [ ] 指示書94 順1（【実験】段階 4：PC の Nemotron 9B に、試験用の組を 1 回）は報告して止まった（`docs/reports/94.md`・PR #247）。マージ（順2）と PC で流すこと（順3）は KAORU
  - 試験用 `r3_test.json`（100 組・sha256 b943fbf3…）は KAORU の手元だけ。Code は受け取らない・求めない。中身の文・札をリポジトリ・報告・テスト・画面に出さない。KAORU が `local/t94/r3_test.json` に置く
  - 一式は `scripts/experiments/t88_nemotron_pc/`：`run_t94.py`（`r3.run`・4 回目と同じ設定・出力 `local/t94/run/`・1 回だけ・`--check`・`--resume`）・`score_t94.py`（89 組・言い過ぎ 2/28 まで・見つける力 31/61 から・`--t93-times`）・README「5 回目」。テスト 660〜663
  - 流す前に止める確かめ：ファイル（sha256・100 組・欄・外す 11 組・89 組 28・61）と、`local/t93/run/record.json`（モデル・入れ物・起動・生成・質問・規則・チャットの型・版の鍵）が同じこと
  - 呼び出しごとに timings と GPU（nvidia-smi）を記録。画面と採点の JSON に組ごとの札・外れた組の id を出さない
  - 試験の後、試験用の文を見て質問を直さない
  - 追補1（報告94 §9）：呼び出しの記録に error（サーバーが落ちた・返事をしない）があれば、その答えを記録せずに止まる（状態 error）。`--resume` で、その呼び出しから聞き直す。同じ呼び出しで 2 回続けて止まれば Claude に伝える。AI の答えの失敗（上限・JSON など）は答えとみなす。テスト 664
- [ ] 指示書95 順1（質問の方式の調整・explain-v12・6 回目の準備）は報告して止まった（`docs/reports/95.md`）。マージと、KAORU が PC で 6 回目を流すことは KAORU
  - 試験用（`local/t94/`）は調整にも確かめにも使わない（読み直し・数え直しもしない）。定義 v1.1 の札の意味・質問 v0.2 の文は変えない（足すだけ）
  - 質問 v0.3 `docs/prompts/explanation_questions_v0.3.txt`（d0955de9…）＝ v0.2 ＋ 節 PAIR R・R・EX R（PAIR R は追補1 の R 専用の頭。`r_prompt` が使う・報告95 §10）。規則の版は質問のファイルで決まる（v0.1・v0.2 → q91-v2、v0.3 → q95-v1。`questions.rules_of`）
  - q95-v1：機械の決まり M1〜M4（AI の答えを「いいえ」にするだけ・`ruled` に残す）→ 判定表の直し（行いで A3 が はい なら 補う・`decide95`）→ 札が 同じ の組だけ R を別の 1 回（`.r`・形 `q_r`・`SCHEMAS_R`。いいえ → 同じ、はい・わからない・形の失敗 → 一部）。札は R の前と決まりを入れない札も残す
  - 版 explain-v12（`config/explain_v12.toml`・鍵 explain-v12:2511b9db…。v11 と違うのは質問のファイルと規則の版だけ・既定ではない）。explain-v06〜v11・p81 の鍵と v10／v11 の動きは main と同じ（テスト 668）
  - PC の一式：`run_t95.py`（練習用 50 組・`local/t95/run/`・1 回だけ・`--check`・`--resume`・10 回ごとに `docker stats`）・`score_t95.py`（§7 の決め方を固定）・`score_t95.py --reread-t93`（4 回目の記録に §2・§3 だけ。指示書の表と比べる。費用 0）・`start_server.py --t95`（`--cache-ram 0`・`--ctx-checkpoints 0`）・`check_server.py --t95`・README「6 回目」。テスト 665〜674
  - 判定表の確かめ `scripts/t95_table_check.py`：「はい」を弱めて強くなるのは行いの A3 だけ（10。補う→一部 もある）
- [ ] 指示書96 順1（R を外した版 explain-v13・7 回目の準備）は報告して止まった（`docs/reports/96.md`）。マージと、KAORU が PC で 7 回目を流すことは KAORU
  - 指示書96 §1：R は使わない。前の試験用（r3 の 100 組）は練習用に回した（文を見て質問を直してよい）。数えるのは機械の決まりを入れた札（語句の確かめの前）
  - 規則の版 q95-v2＝q95-v1 から R を外しただけ（M1〜M4・判定表の直しは同じ）。質問のファイルは v0.3 のまま。規則の版は版の設定から渡す（`questions.rules_of(sha, rules)`・`ALLOWED`。渡さなければ質問のファイルで決まる）
  - 版 explain-v13（`config/explain_v13.toml`・鍵 explain-v13:5b71a429…。v12 と違うのは版の名前と規則の版だけ・既定ではない）。explain-v06〜v12・p81 の鍵と v10〜v12 の動きは main と同じ（テスト 675）
  - PC の一式：`run_t96.py --set practice・r3old・r4`（出力 `local/t96/<組>/`・1 組につき 1 回・`--check`・`--resume`・起動は `start_server.py --t95` のまま）・`score_t96.py --set`（§3 の線を固定）・README「7 回目」。テスト 675〜682
  - r3old は `local/t94/r3_test.json`（b943fbf3…・採点 89）、r4 は `local/t96/r4_test.json`（45520604…・120 組・採点 102・reference 18）。**r4 は Code は受け取らない・求めない。画面・採点の JSON に id も出さない**
  - 前の組の線：r4 は r3old が届いた（言い過ぎ 2/28 まで・見つける力 31/61 から）、r3old は practice の答えが 6 回目と違う組 2 組まで。採点の記録 `local/t96/score_<組>.json` と数え直しの両方。無ければ組のファイルを開かずに止まる
  - r4 の線：言い過ぎ 4/42 まで・見つける力 30/60 から → KAORU×PA の画面へ／届かなければ追加学習の案へ
- [ ] 指示書97 順1（「好き」と「広すぎる文」の決まり・explain-v14・8 回目の準備）は報告して止まった（`docs/reports/97.md`）。マージと、KAORU が PC で 8 回目を流すことは KAORU
  - 7 回目（KAORU の PC）：practice 言い過ぎ 2/17・見つける力 25/30、r3old 3/28・48/61 で届かなかった（r4 は流していない）
  - 規則の版 q95-v3（`questions.machine_rules97`・`decide97`・`has_give`）：M1〜M4 → M5（関心で「好き」などとだけ書いた文：I1・I2 を いいえ・AI のどれかが はい なら I3 を はい）→ M6（広すぎる語：A1・A2・B1・B2・I2 の はい を わからない）→ 判定表（行いで A3 が はい のとき 補う は、相手の見る部分に渡す言葉があるときだけ）。語の一覧は指示書97 §1 のまま。組の記録に give
  - 全組み合わせの確かめ `scripts/t97_table_check.py`（札が一つに決まる・M5・M6 は札を強くしない・当てる順で答えが変わらない）
  - 版 explain-v14（`config/explain_v14.toml`・鍵 explain-v14:8eeb8c94…。v13 と違うのは版の名前と規則の版だけ・既定ではない）。explain-v06〜v13・p81 の鍵と v10〜v13 の動きは main と同じ（テスト 685）
  - PC の一式：`score_t97.py --reread`（7 回目の `local/t96/practice`・`r3old` に当て直す・AI に聞かない・`local/t97/reread.json`）→ `run_t97.py --set r4`（出力 `local/t97/r4/`・流し方は run_t96 と同じ）→ `score_t97.py --set r4`（数と札の名前だけ・id も出さない）・README「8 回目」。テスト 683〜690
  - 関門：当て直しで practice 言い過ぎ 1/17 まで・見つける力 15/30 から、r3old 2/28 まで・31/61 から。両方に届いた記録（と、その場の当て直し）が無ければ r4 のファイルを開かずに止まる
  - r4 の線は指示書96 のまま（言い過ぎ 4/42 まで・見つける力 30/60 から）。**r4 は Code は受け取らない・求めない**
- [ ] 指示書98 順1（【実験】KAORU×PA の説明を PC で 1 回作り、KAORU が画面で見る準備）は報告して止まった（`docs/reports/98.md`）。マージと、KAORU が PC で 9 回目を流すことは KAORU
  - 8 回目（KAORU の PC）：r4 は届いた（言い過ぎ 2/42・見つける力 42/60）
  - 一式は `scripts/experiments/t88_nemotron_pc/`：`run_t98.py`（explain-v14 のまま 3 組を 1 回ずつ：架空 synS → 架空 synL → KAORU×PA。出力 `local/t98/<組>/`・`--check`・`--resume`・1 回だけ）・`render_t98.py`（`local/t98/index.html`）・README「9 回目」・`config.toml` [t98]。テスト 691〜699
  - 推論先 `t88_endpoint.NemotronExplainEndpoint`：質問の段は 8 回目と同じ中身（上限 1,000）、選ぶ段は 1〜3 回目と同じ中身（`select_v0.3.schema.json`・上限 6,144）。入力は前に取った `local/t88/input.json`（鍵は要らない・本番に保存しない）
  - 流す前に止める確かめ：入力・架空の組の sha256・8 回目（`local/t97/r4/record.json`）と同じ AI と設定・`local/t97/score_r4.json` が「届いた」。**r4 のファイルは使わない・求めない**
  - 画面（手元だけ・本番の部品は変えない）：条件の行（N3 はい・わからない・cond_clash の根拠の組に二人の元の一文）・条件を確かめたいつながり（画面 1 の下の別の枠）・裏側の一覧 `behind.html`・`fictional_for_claude.html`（架空の 2 組だけ。設計のトークに渡すのはこれと PowerShell の数だけ）。画面に数値を出さない
  - KAORU×PA の入力・答え・画面は `local/t98/` と KAORU の PC の中だけ。KAORU が §3 のア・イ・ウに答える（1 回で見る・流し直さない）
- [ ] 指示書99 順1（段5 を小さくする・explain-v15・10 回目の準備）は報告して止まった（`docs/reports/99.md`）。マージと、KAORU が PC で 10 回目を流すことは KAORU
  - 9 回目（KAORU の PC）：架空の組で、見る人の文が相手のことにされた（二人の全部の文を選ぶ段に渡していた）
  - 段5（規則 w99-v1・`scripts/explain_pipeline/write.py`）：根拠の組は機械が目的ごとに 2 組まで選ぶ（1-1）・状態も機械（1-2：欠けがあっても open・目的の文の「一部」は出さない・unknown は候補の組が無い要素だけ）→ AI には 1 回に 1 組、二つの一文と見る部分だけ（`docs/prompts/explanation_write_v0.1.txt`・433251ef…・答えは who・need・上限 300）→ 形 A（AI の言い方）を確かめ 1〜6・C1・C2・C2b で見て、外れたら形 B（決まった形）、形 B も外れたら最後の文
  - 版 explain-v15（`config/explain_v15.toml`・鍵 explain-v15:30665fde…。v14 と違うのは段5 だけ・既定ではない）。本番の流れは起動で断る。explain-v06〜v14・p81 の鍵と動き・ジョブの一式（`hf_job.CODE`）は main と同じ（write.py は v15 のときだけ読む）
  - C1 は v15 だけ書く段の型の終わりで見る（`write.C1_ENDS`。共鳴・ほか と最後の文が「関われる」で終わるため）。C2 は組ごとにも先に当てて形 B にする（目的の ① をまるごと落とさない）。C2b は形 A だけ
  - PC の一式：`run_t99.py`（6 組：synS・synL → synM・synS10・synM_kyomei → KAORU×PA・出力 `local/t99/`・`--check`・`--resume`・1 回だけ。9 回目の 3 組は段4 を聞き直さず `local/t98/` の答えを返し、組の終わりに札と条件の印が 9 回目と同じか確かめる。`--check` で fugashi・unidic-lite・jsonschema も見る）・`render_t99.py`（目的ごとに形 A・形 B を上下に・外れた理由は架空の組だけ・`fictional_for_claude.html` は架空の 5 組）・README「10 回目」・`config.toml` [t99]。テスト 700〜711
  - **r4 は使わない・求めない。** KAORU×PA の文・答え・画面は `local/` と KAORU の PC だけ。渡すのは PowerShell の数と `fictional_for_claude.html`
- [ ] 指示書100 順1（言い方の直しと、説明が出ない側も見せる・explain-v16・11 回目の準備）は報告して止まった（`docs/reports/100.md`）。マージと、KAORU が PC で 11 回目（当て直し）をすることは KAORU
  - 版 explain-v16（`config/explain_v16.toml`・鍵 explain-v16:49d0f99c…。v15 と違うのは版の名前・`[pipeline] write = "w100-v1"`・`display = "d100-v1"` だけ・既定ではない）。本番の流れは起動で断る。explain-v06〜v15・p81 の鍵・動き・表示は main と同じ（テスト 716・719）
  - 書く段の規則 w100-v1（`write.py`。`rules` を渡したときだけ）：a 求めの見る部分が「人」で終わるときは AI の need を使わず見る部分（need の確かめをしない・who は今のまま）／b「役立つものを提供できる」は根拠が資源のときだけ／c 共鳴の［関心］は目的の文か「関心」「興味」がある求めの文だけ（ほかは［求め］）／d 形 B の句が一文の途中で切れていれば元の一文（80 字まで・確かめは入れた文で・外れたら句の形 B → 最後の文）
  - 表示の規則 d100-v1（`src/explanation.py` の `DISPLAY_D100`。C5 と同じ形の切り替え・流れのカードだけ）：e 組も欠かせない要素も無い目的でも、分からないことがあれば状態「分からない」で出す／f 目的の欄が無い人の側は「この求めについては、公開の文からは分かりません。」／g「この目的に、つながる意味があります。」。`showable` と並べ直す道は変えていない。保存した表示は描き直さない
  - PC の一式：`reapply_t100.py`（10 回目の答え `local/t99/`・`local/t98/` に当て直す・サーバーも AI も使わない・選んだ組とプロンプトが 10 回目と同じでなければ止まる・`--check`・出力 `local/t100/`）・`render_t100.py`（形 A・B の並べ書きを外した画面・`fictional_for_claude.html` は架空の 5 組・`kaoru_pa_screens.html` は local だけ）・README「11 回目」・`config.toml` [t100]。テスト 712〜722
  - **r4 は使わない・求めない。** KAORU×PA の文・画面は `local/` と KAORU の PC だけ。決定ログ（§5）はオペレーションのトークが書く
- [ ] 指示書101 順1（二人の文を枠の中で並べて見せる画面・explain-v17・12 回目の準備）は報告して止まった（`docs/reports/101.md`）。マージと、KAORU が PC で 12 回目（描き直し）をすることは KAORU
  - 版 explain-v17（`config/explain_v17.toml`・鍵 explain-v17:60472a94…。v16 と違うのは版の名前と `[pipeline] display = "d101-v1"` だけ・既定ではない）。本番の流れは起動で断る。explain-v06〜v16・p81 の鍵・動き・表示は main と同じ（テスト 728・729）
  - 表示の規則 d101-v1（`src/explanation.py` の `DISPLAY_D101`・`_render_d101`。流れのカードだけ・d100-v1 の e を含む）：読む人は「あなた」（画面 3・承認の後も。記号 ⟦V⟧⟦T⟧ と色の記号 ⟦cV⟧⟦cT⟧ を読む人で置き換える）・注意 → 二人の側（申請した人の求めの側が先・片方だけならその側）→「この説明について」（閉じる）・組ごとの枠（上＝求めの文・間＝AI の読み・下＝根拠の欄の文。引用を含む元の一文・長ければ「全文を見る」）・見つからない目的は「近い内容を見つけられませんでした。」
  - 保存した表示に印 `<!--ex:d101-->`。並べ直す道（画面 3・承認の後）は印で見分ける（印の無い表示は前のまま）。受信の口は d101-v1 の申請だけ layout・screen3 を返し、受信箱は `renderD101` で §3 の形にする。テンプレートに足したものは `/* d101-v1 { */` の塊と 4 か所（`tests/t101_revert.py` で外すと main と同じ）
  - PC の一式：`render_t101.py`（`local/t100/` の 6 組を描き直す・サーバーも AI も使わない・カード・選んだ組・① の文が 11 回目と違えば止まる・`--check`・出力 `local/t101/`）・README「12 回目」・`config.toml` [t101]。テスト 723〜732
  - **r4 は使わない・求めない。** KAORU×PA の画面は `local/` と KAORU の PC だけ。決定ログ（§8）はオペレーションのトークが書く
- [ ] 指示書102 順1（本番の流れがトンネルを通って PC の AI に頼む・explain-v18）は報告して止まった（`docs/reports/102.md`・PR #255）。マージと、KAORU が PC で順2・順3 をすることは KAORU
  - 版 explain-v18（`config/explain_v18.toml`・`[version] kind = "pc-llamacpp"`・鍵 explain-v18:fe029f73…。既定ではない）：Nemotron 9B Q4_K_M・llama.cpp b1b770d・試しと同じ生成の設定・質問の上限 1,000・書く段 300・入力の規則 i102-v1（supporting_material を渡さない・`RT.used_inputs`・`Context.inputs_of`）・表示 d102-v1（d101-v1 ＋「この説明について」の一文・`X.DISPLAY_D102`）。explain-v06〜v17 の鍵・動き・表示とジョブの一式は main と同じ
  - 推論先 `scripts/explain_pipeline/pc_endpoint.py`（PcHttp。送る中身は NemotronWriteEndpoint と一字同じ・口は 4 つだけ・転送に従わない・90 秒・一度届かなければその組を止める・`check_engine`）。鍵と通行証（POX_EXPLAIN_ACCESS_ID・SECRET → CF-Access-Client-*）がそろわない外の口は起動しない・送らない（`endpoint_problem`）
  - 流れ（v18 だけ）：続けて 5 回失敗で held（`Q.finish_failed`・運営の口 status の failures・enqueue で積み直す）・止まった組は 30 分で戻す・保存の後に同じ向きの古い生成した説明を消す（`S.delete_older_generated`。renders は触らない）
  - PC の道具 `deploy/local_explain/`（`explain_ai.py` start・stop・status・copy-key・入れ物 pox-explain・127.0.0.1:8090・鍵は .env／`run_t102.py` check・step2・step3b・step3c・count-t100・出力 `local/t102/`／README 1 ページ）。照合の AI は .env の POX_MATCH_AI_HEALTH があるときだけ見る。テスト 733〜750・偽の AI `tests/t102_fake.py`
  - §3b との違い：申請・承認の写しは更新しても残る・退会の口はアプリに無い（運営の `scripts/explanation_delete.py`）。口を絞るのは Cloudflare の path の決まり（順3-a）
- [ ] 指示書103 と追補1（ポリシー 2026-12・押したときだけ同意・同意するまで PC に送らない・外の AI の道を消す・説明は v18 だけ）は報告して止まった（`docs/reports/103.md`・PR #256）。マージは KAORU。決定ログ（103 §6・追補1 §7）はオペレーションのトークが書く
  - `TERMS_VERSION = "2026-12"`。初回のログインは subject.created だけ。同意していない人はログインの後に一度だけ `/policy-update`（初めての人は §1-5・前の版の人は §1-4）。「同意する」（`/api/my/policy_consent`）だけが terms.accepted を書く
  - PC に文を送る門は `_pc_send_allowed`（いまの版の同意）の 1 つ。3 つのジョブ（`_v4_async_job`・`_v5_sentence_job`・`_state_slot_job`）の入口。止めたら表 `pc_send_waiting`（文は入れない）に印、同意で `_pc_catch_up`。登録の確定は同意を照合の計算より先に記録する。編集の保存・いまある数値での照合・申し出・承認は止めない
  - 外の AI：`POST /match` を消した・`/v4/match` で移行しない・必要像の無い再試行は 409（登録のやり直しへ）・`necessity_gen`・`connection_layer`・`matching_engine_live` から外の AI の関数と仮の必要像を消した（テストの部品は `tests/necessity_fake.py`）・`render.yaml` と案内から鍵を消した
  - 説明の門は `explain_service.policy_problem()`（off・config・version・backend）。作るのは PC の版で supporting_material を外す版（explain-v18）＋ local_http だけ。ほかは積まない・送らない・運営の口に理由の種類。`scripts/` と v06〜v17 は変えていない
  - 文は privacy・policy_update・login・トップ。直しの組と §1 の文は `tests/t103_policy.py`。noindex は `/u/`・`/profile/`・`/api/profile/`・`/api/timeline/`。テスト 751〜765
  - 三人目の前に決めること（追補1 §6）：プロフィールをログインした人だけにするか・時点の記録とアカウントを消す道具
- [ ] 指示書104（案）・105（案）の順0（調べるだけ）は報告して止まった（`docs/reports/104_105_step0.md`）。コード・設定・DB は変えていない。順1 は、Claude が仕上げた指示書と KAORU の決定（105 は台帳の形の承認）の後。「今後は受けない」・ボタン・退会は別々の PR
  - 台帳：新しい出来事を足しても鎖・アンカー・再計算は壊れない（種類を見ない）。`connection.closed` は終わった日を at から取るので、そのままでは「退会した日」にならない。相手が接続を終える口はいま無い
  - 休止は DB だけで持てるが、コミュニティ・プロジェクトの分母は台帳から数えるので休止の人も入る。離脱は last_member・founder_bootstrap で断られる
  - 照合の組は `_v5_match_response` で引ける（保存した数値だけ・向きがある・presentation_log に書く所を分ける）。予定の並びは `Q.pending` の 1 か所で優先の列を足せる。drain は始めに一覧を取る
  - 待ちが長いとき：AI が止まっていれば予定に残るだけ。届くが切れるときは先頭の組が 5 回で held になるまで後ろが進まない（架空の 3 組・11 回で確かめた）
  - 決めること 18 件は報告の最後の表
- [ ] 指示書106（未登録の人の申請を止める・ログインの後の画面）は順0・順1 を報告して止まった（`docs/reports/106.md`・PR #258）。**マージは KAORU が順0 の人数を見た後**（0 人でなければ相談）
  - 人数は KAORU が PC で `py scripts\t106_count.py`（読み取り専用・数だけ。接続先は画面で聞く）。Code は本番の DB につながない
  - 判定は `src/registration.py` の 1 つ（台帳の profile.structured・v4/v5 を分けない・読めなければ「分からない」で未登録と見なさない）。画面はサーバーの true／false／null を読むだけ。文は `registration.TEXT`（テンプレートには REG_TEXT）
  - `/approve` は記録の前に断る（profile_required・other_profile_required は 409、profile_check_failed は 503）。成立の条件・台帳は変えていない。「承認しました」は消した
  - 前のテストの準備の登録は `tests/t106_register.py`、直した 3 つのテンプレートの読み替えは `tests/t106_screens.py`。画面の写しは `local/t106_shots/`
  - 追補（報告106 §8）：プロフィールの［取り下げる］［メッセージを送る］の枠が display:none だった（指示書69 順3 から）のを直した（`stateActions`）。見えるかのテストは 779（node・CI でも）・780（ブラウザ・CI では飛ぶ）
- [ ] 指示書109 順1（「今後は受けない」と、接続を終えるボタン）は報告して止まった（`docs/reports/109.md`）。マージは KAORU。本番で試さない（台帳は消せない・KAORU×PA の接続を試しに終わらせない）
  - 終える：相手のプロフィールの［メッセージを送る］の下の［接続を終える］→ ページの中の確認（欄「今後は受けない」は最初は入っていない）→ `POST /api/connections/close`。台帳に `connection.closed` {a, b, by}（actor＝by・reason の欄は無い）を 1 件だけ。確かめと追記は `ledger_events.append_event_if`（同じ鍵・同じ接続）
  - 二人の間の操作は `ledger.pair_lock`（Postgres は advisory lock 906735）。順は二人の鍵 → 台帳の鍵。いま見送った・いま終えたときの「受けない」は、選べるかを見直さない（鍵の外の作り直しで落ちた・テスト 786b）
  - 通常DB の表 `connection_marks`（subject_id・other_id・kind＝closed／blocked・created_at）。台帳に書かない。決まりは `ledger._Facts`（`apply_refusal`・`restricted_pair`・`pair_view`）。§3：見送り→どちらも作り直すまで／終えた→B→A は作り直すまで・A→B はいつでも／受けない→A が解除するまで（作り直しても）。A の申請が通ったら A の印は外れる。断られた申請で印は外れない
  - 終わった後：/messages は 403・会話は読める・申し出の文は冒頭・マイページ「接続 成立日 〜 終わった日」・軌跡は事実だけ・期間はすべて残す（`_derive_periods`・`current_period`）・前の承認の説明は `approved_render(since=)` で出さない。§3 の間は照合・説明の一覧・カード・プレビューから外し、予定を外す（`explain_service.unqueue`・reason paused）
  - 文は `src/connection_text.py` の 1 か所（CONN_TEXT）。口 `/api/connections/block`・`/unblock`・`GET /api/my/blocks`（本人だけ・数を出さない）。B の返事は受けないの有無で同じ（テスト 785）
  - テスト 781〜794・786b。782 は POX_TEST_PG_DSN のときだけ（`tests/t109_pg.py`）。画面の固定は `tests/t109_screens.py`。写しは `local/t109_shots/`。ポリシーに要る文は報告109 §7（ポリシーは変えていない）
- [ ] 指示書107 順1（受信箱のお知らせと印・承認した直後・取り下げの確認）は報告して止まった（`docs/reports/107.md`）。マージは KAORU。本番で試さない（承認・終わりを押さない）
  - 印：☰ と ☰ の中の受信箱に点・マイページの 1 行。口 `GET /api/my/notice_dot` は {dot, line} だけ（本人・no-store・失敗なら両方 false）。聞くのは `_nav.html` の `PoX.notices()` の 1 か所。行き先の画面（申請の詳細・会話・相手のページ）は `POX_DOT_LATER` で、消した後に聞く
  - 「新しいもの」5 つ：届いた申請で詳細を開いていない（notices の request）・お知らせ（connected・closed）・申請中のやり取りの未読（`explanation_store.unread_exchanges`。`enabled_for` の組だけ）・未読メッセージ。line は request だけのときは出さない
  - 通常DB の表 `notices`（subject_id・other_id・kind・ref・created_at。台帳に書かない。文・名前は入れない）。`notices_one`（request 以外は 1 人・相手・種類で 1 行）・`notices_event`（一つの成立・終わりに 1 行）。書くのは `ledger.approve(on_requested, on_established)`・`close_connection(on_closed)` のコールバック（二人の鍵の中・失敗しても止めない・やり直さない）。出すときに `notices.live` で確かめる（申請が待っているか・その後に接続が動いたか）
  - お知らせ欄 `/api/my/notices`（文は `notices.LINES`・名前は出すときに引く）。消すのは画面が中身を描いた後の `POST /api/my/notices/opened`（会話 → connected・相手のページ → closed・申請の詳細 → その人の request 全部）。受信箱を見ただけでは消えない。入れる前の申請にはさかのぼらない
  - 画面の文は `notices.TEXT`（テンプレートには NOTICE_TEXT）。受信箱「受信箱」・メッセージは行の一覧（60 字・「新しいメッセージ」）・承認した直後は「〇〇さんとつながりました。」（見出しに移る）・取り下げはページの中の確認（相手のページとマイページ）・取り下げの口は `pair_lock` の中・about の 1 文を消した
  - テスト 796〜820（`tests/test_t107.py`・ブラウザは `tests/t107_browser.js`・Postgres は `tests/t107_pg.py`）。画面の固定は `tests/t107_screens.py`。写しは `local/t107_shots/report/`。ポリシーに要る文は報告107 §7
- [ ] 指示書110 順1（うまくいかないときの画面）は報告して止まった（`docs/reports/110.md`）。マージは KAORU。本番で試さない（承認・見送り・確定を押さない）
  - 文は `src/failure_text.py` の 1 か所（テンプレートには FAIL_TEXT）。失敗の文は押したボタンのすぐ下の枠（role=alert）・小窓なし。書いた文は画面の欄に残すだけ（端末・URL・ログに入れない）
  - ログイン前の登録は貼る欄の代わりに §1 の枠（確かめが 401 のときだけ）。文のある画面（登録・メッセージ・申し出・やり取り・見送りの補足）は 401 でも移らず「ログインが切れました…」・［別のタブでログインする］。共通の部品は `_nav.html` の `PoX.handle(res, {keep})`・`beforeSend`（押すたびに確かめ直す・別の人なら送らない）・`session()`（確かめの失敗は未ログインと見なさない）
  - 確定：`drafts.confirm_lock`（Postgres は advisory lock 906736・人ごと）の中で下書きを読み直し、確定済みなら何も書かずに 202 already_confirmed。途中で止まった確定は次で終える。ハンドルが確定の間に取られたら handle_lost。台帳の形は変えていない
  - メッセージ：1 通ごとの印 client_key（`messages.CLIENT_KEY_RE`）・一意の決まり `messages_client_key`（from_id, client_key）。同じ印は前の 1 通を 200 で返す（接続の確かめより先）・ほかの宛先は 409。印なしは今までどおり
  - 見送りのやり直しは `ledger.redecline`（pair_lock の中）：もう見送っていれば 200（受けないの付け直しが効く・補足は入れない）・つながっている 409・ほか 404（文は `failure_text.DECLINE_*`）
  - 日付は日本の時刻（`src/jst_date.py`・画面は `PoX.jstYmd`・`jstMd`）。相手のページで状態が読めなければボタンを出さず、107 のお知らせを消さない
  - テスト 821〜837（`tests/test_t110.py`・ブラウザ `tests/t110_browser.js`・Postgres `tests/t110_pg.py`）。画面の固定の読み替えは `tests/t110_screens.py`。写しは `local/t110_shots/report/`。残っている画面の一覧は報告110 §6
- [ ] Render デプロイ後の動作確認（登録 → マイページ v4 表示）
- [ ] Windows PC で Qwen3-Embedding ローカルサーバー起動
  - `py -m pip install -r requirements.txt`（`pip` でなく `py -m pip`）
  - `py qwen3_server\run_qwen3.bat`
- [ ] Cloudflare トンネル: `cloudflared tunnel --url http://localhost:8000`
- [ ] Render 環境変数を更新:
  - `POX_EMBED_BACKEND=qwen3`
  - `POX_QWEN3_ENDPOINT=https://<tunnel-url>/embed`
  - `POX_EMBED_MODEL_TAG=qwen3-embedding-0.6b-d1024`

## 主要ファイル構成
```
app.py                        # Flask ルート
src/
  db.py                       # DB層（profiles/seekers 二層保存）
  profile_view.py             # seeker → profile_view 変換（v3/v4 両対応）
  db_connect.py               # SQLite/Postgres 接続切替
templates/
  register.html               # 登録フォーム（プロンプトは docs/prompts/ から読み込む・v4 JSON も受付）
  mypage.html                 # マイページ（v4/v3 分岐表示）
  profile.html                # 公開プロフィール
  edit.html                   # 編集フォーム（意志 + 現状4スロット）
qwen3_server/                 # Qwen3-Embedding ローカル推論サーバー
docs/prompts/
  v5_A_dialogue.txt                   # ① 構造化プロンプト v5 rev5 A（対話して作る・推奨）＝唯一の正
  v5_B_selfwrite.txt                  # ① 同 B（自分で書いて作る・簡易。rev4 のまま。指示書70 の確認 2）
spec/
  structuring_prompt_v5.md            # ① v5 の旧文面（2026-10-06・一発変換。改訂2 で置き換え）
  structuring_prompt_v4_interview.md  # ① 構造化プロンプト v4 仕様書（旧）
```
