# 【実験】PC（GPU 8GB）で Nemotron Nano 9B v2 Japanese を試す（指示書88・89・90）

**これは実験です。** 本番の仕組みには入れません。Render・本番の DB・表示のフラグには触れません。結果が悪ければ、このフォルダごと捨ててよいものです。

- プロンプト・候補（A・B・C）・後段（確かめ・ラベルの語を消す・指示書85 の表示）は、選んだ版（1 回目は explain-v07＝ラベル v0.3・選ぶ段 v0.3、2 回目は explain-v08＝選ぶ段 v0.4 ＋ 取り違えを止める確かめ C1〜C5）と同じコードと設定を使います。変えるのはモデルとエンジンだけです
- **2 回目（指示書89）は、末尾の「2 回目」の節だけを行います**
- **3 回目（指示書90・診断）は、末尾の「3 回目」の節だけを行います**
- **1 回で判断します。** プロンプト・後段・設定を、このモデルに合わせて直して作り直しません
- KAORU×PA の入力・出力・画面は `local/t88/` と、この PC の中だけに置きます。会話・PR・報告に、二人の文を貼らないでください
- 鍵（HF のトークン・運営の口の鍵）は、その場の環境変数で渡します。ファイルに書かないでください
- 費用は 0 です（電気代だけ）

上から順に、一つずつ進めてください。困ったら、その番号と画面の文を Claude に伝えてください（鍵・二人の文は伝えないでください）。

---

## 必要なもの

| もの | 目安・今の PC |
|---|---|
| GPU | NVIDIA RTX 2070 SUPER（8GB・Turing／sm_75） |
| NVIDIA のドライバ | **570 以上が要る**（今は 560.94。§1 で新しくする） |
| Docker | Docker Desktop（WSL 2 を使う設定） |
| Python | **3.11 か 3.12**（3.13 では、日本語の辞書 unidic-lite が入らないことがある） |
| 空きディスク | 約 15GB（モデル 6.5GB・入れ物 約 2.5GB・辞書など） |
| Hugging Face のトークン | KAORU のもの（読むだけの権限でよい）。非公開のバケットからモデルを取るときだけ使う |
| 運営の口の鍵 | Render の `POX_EXPLAIN_DRAIN_TOKEN` と同じ値。本番から入力を取るときだけ使う |

### GPU のメモリの見積もり（8GB に入るか）

| 部分 | 大きさ（目安） |
|---|---|
| モデルの重み（Q4_K_M） | 6,223 MiB |
| 文脈の置き場（16,384 token。注意の層は 56 層のうち 4 つだけ） | 約 256 MiB |
| Mamba の状態（固定） | 約 150 MiB |
| 計算の置き場（`-ub 256`）と CUDA の分 | 約 600〜800 MiB |
| **合計** | **約 7.2〜7.4 GiB**（Windows の画面も GPU のメモリを使うので、ぎりぎり） |

足りないと言われたら、`.env` の `POX_T88_N_GPU_LAYERS` を **56**（出力の層だけ主メモリに置く。約 460MB 空く）→ **50** … と減らします。減らすほど遅くなります。

---

## 1. ドライバと Docker Desktop を整える

1. NVIDIA のドライバを新しくする（NVIDIA の公式のページから、RTX 2070 SUPER 用の最新の Game Ready か Studio）。**570 以上**であることを確かめる
   - 理由：入れ物の中の CUDA が 12.8 です。RTX 2070 SUPER（sm_75）向けの命令は、はじめの起動のときにドライバがその場で訳します。560 台のドライバでは、この訳しができません
2. Docker Desktop を入れ、設定の「General」で「Use the WSL 2 based engine」に印を付ける
3. PowerShell で確かめる：`docker run --rm --gpus all ubuntu nvidia-smi`
   - GPU の名前（RTX 2070 SUPER）とドライバの版が出れば、準備ができています

## 2. リポジトリと Python を整える

1. リポジトリを最新にする（`git pull`）
2. このフォルダ（`scripts/experiments/t88_nemotron_pc`）を PowerShell で開く
3. `py -3.11 -m pip install -r ..\..\..\requirements.txt "huggingface_hub>=2.8"`（3.12 なら `-3.12`）
4. `env.example` を `.env` という名前で写す（中身は空のままでよい）

以下、`py` は手順 3 で使った版（`py -3.11` など）に読み替えてください。

## 3. モデルのファイルを取る（約 6.5GB）

```powershell
$env:HF_TOKEN = "（KAORU の Hugging Face のトークン）"
py get_model.py
```

報告76 で公式の重み（revision `3979dd16…`）から作った Q4_K_M を、KAORU の非公開のバケット `pox-stage3a` から取り、sha256（`c6c8c69a…`）を確かめます。違えば止まります。

## 4. KAORU×PA の入力を取る

```powershell
$env:POX_EXPLAIN_DRAIN_TOKEN = "（運営の口の鍵）"
py fetch_input.py
```

本番の読み取りだけの口から取り、`local/t88/input.json` に置きます（コミットしません）。本番には書き込みません。

## 5. サーバーを起動して確かめる

1. `py start_server.py`
   - 入れ物は、PC の一式（指示書81）と同じ digest のものです（llama.cpp `b1b770d`・報告76 と同じ版）
   - この PC の中（127.0.0.1）からだけ呼べます
   - **はじめの起動は、GPU の命令を訳すので 5〜15 分かかることがあります。** 訳したものは `cuda_cache` に残り、2 回目からは速くなります
2. `py check_server.py`
   - 1. 返事をするか 2. モデル・文脈・チャットの型 3. JSON が返るか・考える部分が出ないか 4. 1 秒あたりのトークン数と GPU のメモリ
   - **この 4 つの数と状態を Claude に伝えてください**
3. GPU のメモリが足りないとき（`docker logs pox-t88` の最後に out of memory）：`.env` に `POX_T88_N_GPU_LAYERS=56` を入れて、`py start_server.py` からやり直す

## 6. 1 回だけ作る

`py run_t88.py`

- 数分かかります（見積もり：出力 約 5,000 token。毎秒 30〜50 token なら 2〜3 分）
- 終わると、数と状態だけが画面に出ます：段ごとの時間・入力と出力のトークン数・止まり方・JSON が読めたか・目的ごとの状態・① が出たか・機械の確かめで落ちた所・分類の言葉とラベルの語の数
- 出力は `local/t88/out/` に置きます（コミットしません）

## 7. 画面を作り、画面写しを取る

1. `py render_t88.py`
2. ブラウザで `local/t88/screens/index.html` を開く
3. 4 つの画面（画面1 を 2 つ・画面3 を 2 つ）を、「根拠を見る」を閉じた形と開いた形で写し、`local/t88/screens/` に置く

本番と同じ描き方・確かめ（指示書85 の後段）で描いた、手元だけの画面です。

## 8. Claude に伝える（数と状態だけ）

- §5 の 4 つの数、§6 で画面に出た数と状態
- 二人の文・画面写しは貼らないでください。画面写しは、KAORU が 120b の画面写し（2026-11-28 の 8 枚）と並べて見ます

## 9. 片付け

`docker stop pox-t88`（モデルのファイルと `cuda_cache` は、消してもよい）

---

## 2 回目（指示書89 順5）：explain-v08 ＋ 確かめで 1 回

1 回目と同じモデル・入れ物・入力で、版だけを explain-v08 にして **1 回だけ** 作ります。1 回目の出力（`local/t88/out/`・`local/t88/screens/`）は消さずに残します。

- 改行：sha256 で確かめるファイル（プロンプト・架空の組・設定など）は、リポジトリの `.gitattributes` で改行を変えずに取り出すようにした（Windows の CRLF の変換で sha256 が変わり、run_t88.py が止まった件。指示書89 追補）

1. リポジトリを最新にする：`cd $HOME\pox-t88` → `git pull`
2. サーバーを起動して確かめる：`py start_server.py` → `py check_server.py`（§5 と同じ。入力 `local/t88/input.json` は 1 回目のものをそのまま使う）
3. 作る：`py run_t88.py --version explain-v08`
   - KAORU×PA のあとに、架空の組 2 つ（synS・synL。指示書89 で事前に決めたもの）も同じ回に流します。全部で 3 組・12 回の答えなので、1 回目の 3 倍くらいかかります
   - 出力は `local/t88/out_v08/`（架空の組は `out_v08/fictional/<組>/`）。すでに記録があるフォルダには書きません（やり直しはしない）
   - 画面に出る数と状態は 1 回目と同じ項目に加えて、ラベルの分布（モデルの答えと確かめの後）・same_kind の組の数・C1〜C5 の当たった数
4. 画面を作る：`py render_t88.py --version explain-v08` → ブラウザで `local/t88/out_v08/screens/index.html` を開く
   - KAORU×PA の 4 画面と、架空の組の画面（各 4）。「根拠を見る」を閉じた形と開いた形で写し、`local/t88/out_v08/screens/` に置く
5. Claude に伝える（数と状態だけ）：手順 3 で画面に出た数と状態。二人の文・画面写しは貼らない
   - same_kind の組の中身（誰の文か・欄・種類・ラベル）は `out_v08/record.json` の `same_kind`、文は `out_v08/same_kind_texts.json` にだけあります（貼らない）
6. 片付け：`docker stop pox-t88`

## 3 回目（指示書90・診断）：explain-v09（候補を小分けにして読ませる）で 1 回

1 回目・2 回目と同じモデル・入れ物・入力で、版だけを explain-v09 にして **1 回だけ** 作ります。1 回目・2 回目の出力（`local/t88/out/`・`local/t88/out_v08/`）は消さずに残します。

- explain-v09 は、ラベルの段だけが explain-v08 と違います（ラベル v0.4）
  - 候補を 1 回に 10 組までに分けて送る
  - その回の部品だけを並べる
  - 区分けの文字（A・B・C）は見せない
  - ラベルの一覧は一つだけ
  - ラベルの定義の文は v0.3 のまま。選ぶ段・確かめ・画面は explain-v08 と同じ
- 小分けの一つでも JSON が崩れる・上限で止まる・候補が欠けると、その向きは失敗として止まり、答えは使いません。やり直しはしません
- 架空の組は 4 つ（synS・synL・synM_kyomei・synS10。指示書90 で事前に決めたもの）。synL・synM_kyomei・synS10 は、正解つきの対応表で採点します（KAORU×PA は採点しません）

1. リポジトリを最新にする：`cd $HOME\pox-t88` → `git pull`
2. サーバーを起動する：`py start_server.py`
3. サーバーを確かめる：`py check_server.py`（§5 と同じ。入力 `local/t88/input.json` は前の回のものをそのまま使う）
4. 作る：`py run_t88.py --version explain-v09`
   - KAORU×PA と架空の組 4 つを、同じ回に流します。全部で 5 組・約 78 回の答え（1 回の答えは短い）です
   - 出力は `local/t88/out_v09/`（架空の組は `out_v09/fictional/<組>/`）。すでに記録があるフォルダには書きません（やり直しはしない）
   - 画面に出る数と状態は、2 回目と同じ項目に加えて、次のものです
     - 小分けの回数・入力の合計のトークン（部品の繰り返しを含む）
     - 区分けに合わず unclear に下げた数
     - 向きごとに、通ったか失敗したか
5. 採点する：`py score_t90.py --version explain-v09`
   - 出るものは数と状態だけです：言い過ぎの割合・見つける力の割合・合否・区分けごとのラベルの分布・下げた数・候補なしの組が根拠に出たか
   - 書き出すのは `local/t88/out_v09/score_t90.json`（番号とラベルの名前だけ）
6. 画面を作る：`py render_t88.py --version explain-v09` → ブラウザで `local/t88/out_v09/screens/index.html` を開く
   - KAORU×PA の 4 画面と、架空の組の画面（各 4）。「根拠を見る」を閉じた形と開いた形で写し、`local/t88/out_v09/screens/` に置く
7. Claude に伝える（数と状態だけ）：手順 4 と 5 で画面に出た数と状態。二人の文・画面写しは貼らない
8. 片付け：`docker stop pox-t88`

---

## 付録 A：バケットにファイルが無いとき（作り直す）

報告76 と同じ道で作り直します（2026-12-26 に、バケットにファイルがあり、sha256 の記録が報告76 と同じことを確かめた）。

1. 公式 `nvidia/NVIDIA-Nemotron-Nano-9B-v2-Japanese` の revision `3979dd16634988c34cc3bd911583c51e6a731d10` の safetensors・設定・語彙を落とす（`*.py` は落とさない。リモートのコードは使わない）
2. llama.cpp の commit `b1b770d90d94cad9e9ea5b993bdbc383a522fb28` の `convert_hf_to_gguf.py` で F16 の GGUF にする（報告76 の Python：torch 2.11.0+cpu・transformers 4.57.6・safetensors 0.8.0・sentencepiece 0.2.3・numpy 2.2.6）
3. 同じ版の `llama-quantize` で Q4_K_M にする
4. sha256 が `c6c8c69a…` になるかを確かめる（ならなくても試しには使えるが、版の記録に作り直した値を書く）

## 付録 B：Docker を使わない道（確かめていない）

llama.cpp の公式の配布（同じ build 12359）に、Windows 用の CUDA 12.4 版の実行ファイルがあれば、ドライバを新しくしなくても動く見込みがあります。ただし、このセッションからは配布のファイルの一覧を確かめられませんでした。Docker の道で動かないときに、Claude と相談してください。
