# PC で本番の説明を作る（explain-v18・指示書102）

PoX が、トンネルを通って、この PC の AI（Nemotron 9B）に説明を頼むための道具です。道具は 2 つです。
命令は、このフォルダ（`deploy/local_explain`）で、1 つの枠に 1 行ずつ打ちます（Linux は `py` を `python3` に）。
鍵・URL・通行証は、画面にも会話にも出しません。困ったら、番号と画面の文（数）だけを Claude に伝えてください。

## はじめに（1 回だけ）
モデルは、試しの一式（`scripts/experiments/t88_nemotron_pc/models`）に取ったものを使います。試しの入れ物を止めます。
```
docker stop pox-t88
```
起動します。鍵が無ければ作って `.env` に入れます（コミットしない・画面に出さない）。
```
py explain_ai.py start
```
Docker Desktop の設定で「Start Docker Desktop when you sign in」を入れておくと、PC を起動したときに AI も起き直します。

## いつも見るもの
AI・トンネル・照合の AI・GPU と主メモリの空きを、一目で出します（見るだけ。トンネルと照合の AI には触りません）。
照合の AI も見るときは、`.env` に `POX_MATCH_AI_HEALTH=http://127.0.0.1:〔照合の AI の口〕/health` を 1 行入れます。
```
py explain_ai.py status
```
GPU をほかのことに使うときは止めて、終わったら `start` で起こします。
```
py explain_ai.py stop
```

## 順2（この PC の中で、架空の 5 組を作る）
```
py run_t102.py check
```
```
py run_t102.py step2
```
途中で AI を 1 回止めて、起こし直します。最後に出た数を、設計のトークに渡します（`local/t102/step2/summary.json` にも残ります）。
GPU か主メモリが足りないときは、作らずに止まります。

## 順3（トンネルを通す）
- 3-a：Cloudflare で、行き先と通行証を足します（手順は、順2 の後に Claude が書きます）
- 3-b：`.env` に `POX_T102_TUNNEL_URL`・`POX_T102_ACCESS_ID`・`POX_T102_ACCESS_SECRET` を入れて、1 組だけ作ります
```
py run_t102.py step3b
```
- 3-c：PC を再起動します。スリープさせて戻します。その後に見ます
```
py run_t102.py step3c
```

## Render に貼る鍵（指示書の次の順で使う。いまは貼らない）
```
py explain_ai.py copy-key
```

## おかしいとき
1. **止める**：Render の環境変数 `POX_EXPLAIN_BACKEND` を消す（本番から PC に頼むのが止まります）
2. **鍵と通行証を替える**：`.env` の `POX_EXPLAIN_AI_KEY` の行を消して `py explain_ai.py start`（新しい鍵を作ります）。Cloudflare で通行証（サービストークン）を作り直す。どちらも Render に貼り直す
3. **その間に作られた説明を数えて、作り直す**：運営の口 `status` の数（`queue` の done・`last_batch`）を見る。直した後に、運営の口 `drain` に `{"enqueue": true}` を送ると、許可リストの組を作り直します（前の説明は消えます。申請・承認の写しは残ります）
