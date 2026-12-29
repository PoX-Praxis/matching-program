"""説明の生成の設定を読み、版の鍵と版の記録を作る（指示書81 §2-2・追補3）。

- 版は 2 つ：explain-v06（本番の既定。config/explain_v06.toml。vLLM v0.33.0・条件 B・候補 A・B・C・選ぶ段 v0.1）と
  p81（config/explain_runtime.toml。llama.cpp・候補 A）。環境変数 POX_EXPLAIN_VERSION で選ぶ
- HF Jobs と PC の両方が、選んだ版のファイルを読む
- p81 で機械ごとに変えてよいのは置き場所（[placement]）だけ。環境変数 POX_EXPLAIN_N_GPU_LAYERS・POX_EXPLAIN_N_CPU_MOE で上書きする
- 説明の版（version_key）は、置き場所と推論先を含めない"""
import hashlib
import json
import os
from datetime import datetime, timezone

try:
    import tomllib
except ModuleNotFoundError:          # Python 3.10 以前（使わない想定）
    tomllib = None

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PATH = os.path.join(_ROOT, "config", "explain_runtime.toml")             # p81
VERSION_ENV = "POX_EXPLAIN_VERSION"
DEFAULT_VERSION = "explain-v07"                                          # 本番の既定（指示書84。explain-v06・p81 は残す）
VERSIONS = {"explain-v06": os.path.join(_ROOT, "config", "explain_v06.toml"), "p81": PATH,
            "explain-v07": os.path.join(_ROOT, "config", "explain_v07.toml"),           # 指示書83（選ぶ段 v0.3）・指示書84 で既定
            "explain-v08": os.path.join(_ROOT, "config", "explain_v08.toml"),           # 指示書86（選ぶ段 v0.4。既定ではない）
            "explain-v09": os.path.join(_ROOT, "config", "explain_v09.toml"),           # 指示書90（ラベル v0.4・小分け。既定ではない）
            "explain-v10": os.path.join(_ROOT, "config", "explain_v10.toml"),           # 指示書91（質問の方式・選ぶ段 v0.5。既定ではない）
            "explain-v11": os.path.join(_ROOT, "config", "explain_v11.toml"),           # 指示書92（質問 v0.2。既定ではない）
            "explain-v11-low": os.path.join(_ROOT, "config", "explain_v11_low.toml"),   # 指示書92（質問 v0.2・質問の段だけ low。既定ではない）
            "explain-v12": os.path.join(_ROOT, "config", "explain_v12.toml"),           # 指示書95（質問 v0.3・規則 q95-v1。既定ではない）
            "explain-v13": os.path.join(_ROOT, "config", "explain_v13.toml"),           # 指示書96（質問 v0.3・規則 q95-v2＝R なし。既定ではない）
            "explain-v14": os.path.join(_ROOT, "config", "explain_v14.toml"),           # 指示書97（質問 v0.3・規則 q95-v3＝M5・M6・渡す言葉。既定ではない）
            "explain-v15": os.path.join(_ROOT, "config", "explain_v15.toml"),          # 指示書99（段4 は v14 のまま・文を書く段 w99-v1。既定ではない）
            "explain-v16": os.path.join(_ROOT, "config", "explain_v16.toml"),           # 指示書100（v15 ＋ 書く段 w100-v1・表示 d100-v1。既定ではない）
            "explain-v17": os.path.join(_ROOT, "config", "explain_v17.toml"),           # 指示書101（v16 の表示を d101-v1 に。既定ではない）
            "explain-v18": os.path.join(_ROOT, "config", "explain_v18.toml")}           # 指示書102（PC の Nemotron に頼む・入力 i102-v1・表示 d102-v1。既定ではない）
EFFORTS = ("low", "medium", "high")                                     # reasoning_effort の値
PLACEMENT_ENV = {"n_gpu_layers": "POX_EXPLAIN_N_GPU_LAYERS", "n_cpu_moe": "POX_EXPLAIN_N_CPU_MOE"}
CELLS_ENV = "EXPLAIN_CELLS"
BOUND_ENV = "EXPLAIN_BOUND_FOR_NO_PURPOSE"      # 目的の欄が無い人の縛りの目的（指示書81 追補1 §3-3。既定は切る）
STRIP_ENV = "EXPLAIN_STRIP_LABEL_WORDS"         # ① からラベルの語を機械で消す（2026-11-26。既定は切る）
REQUIRED = {"model": ("repo", "revision", "file", "sha256"), "engine": ("commit", "image", "port"),
            "generation": ("temperature", "top_p", "seed", "reasoning_effort", "max_tokens", "ctx_size", "parallel"),
            "placement": ("n_gpu_layers", "n_cpu_moe"), "prompts": ("label_sha256", "select_sha256"), "pipeline": ("cells",)}
# 指示書102：PC の llama-server（Nemotron）に頼む版（[version] kind = "pc-llamacpp"）。生成の設定は試しと同じ項目（考える深さは無い）
PC_KIND = "pc-llamacpp"
PC_GENERATION = ("temperature", "top_k", "top_p", "min_p", "seed", "repeat_penalty", "enable_thinking", "cache_prompt", "response_format",
                 "max_tokens", "ctx_size", "parallel")
REQUIRED_PC = {"version": ("id", "kind"), "model": ("name", "repo", "revision", "file", "sha256"), "engine": ("name", "commit", "build", "image", "port"),
               "generation": PC_GENERATION, "server": ("batch_size", "ubatch_size", "n_gpu_layers", "flash_attn", "extra", "closed"),
               "prompts": ("label_sha256", "select_sha256"), "pipeline": ("cells", "inputs"),
               "pc": ("call_timeout_seconds", "stale_minutes", "max_failures")}
INPUT_RULES = {"i102-v1": ("supporting_material",)}   # 入力の規則（指示書102 §1-3）：渡さない欄（経験・意志（なぜ）・背景）
REQUIRED_VLLM = {"version": ("id",), "model": ("repo", "revision"),
                 "engine": ("version", "image", "port", "batch_invariant", "prefix_caching", "max_num_seqs", "max_model_len"),
                 "generation": REQUIRED["generation"], "prompts": REQUIRED["prompts"], "pipeline": ("cells",)}


def version_of(env=None):
    """選ぶ版（POX_EXPLAIN_VERSION。無ければ explain-v07）。知らない版なら ValueError。"""
    env = os.environ if env is None else env
    v = (env.get(VERSION_ENV) or "").strip() or DEFAULT_VERSION
    if v not in VERSIONS:
        raise ValueError(f"知らない説明の版: {v}")
    return v


def is_vllm(cfg):
    return str(cfg["engine"].get("name", "llama.cpp")).lower() == "vllm"


def is_pc(cfg):
    """本番の流れが PC の llama-server（Nemotron）に頼む版か（指示書102・explain-v18）。"""
    return (cfg.get("version") or {}).get("kind") == PC_KIND


def file_sha256(path=PATH):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def load(path=None, env=None, version=None):
    """設定を読む。path が無ければ版（version か POX_EXPLAIN_VERSION。既定 explain-v07）のファイル。
    p81 は置き場所だけ環境変数で上書きできる。足りない項目があれば ValueError。"""
    env = os.environ if env is None else env
    path = path or VERSIONS[version or version_of(env)]
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    cfg.setdefault("version", {}).setdefault("id", "p81")
    for sec, keys in (REQUIRED_PC if is_pc(cfg) else REQUIRED_VLLM if is_vllm(cfg) else REQUIRED).items():
        miss = [k for k in keys if k not in (cfg.get(sec) or {})]
        if miss:
            raise ValueError(f"設定に無い項目: [{sec}] {', '.join(miss)}")
    for key, name in PLACEMENT_ENV.items():
        if (env.get(name) or "").strip() and "placement" in cfg:
            cfg["placement"][key] = int(env[name])
    cells = (env.get(CELLS_ENV) or "").strip() or str(cfg["pipeline"]["cells"])
    cfg["pipeline"]["cells"] = "".join(c for c in "ABC" if c in cells.upper())
    if not cfg["pipeline"]["cells"]:
        raise ValueError("候補の種類が空")
    raw = (env.get(BOUND_ENV) or "").strip().lower()
    cfg["pipeline"]["bound_for_no_purpose"] = (raw in ("1", "true", "on", "yes") if raw
                                               else bool(cfg["pipeline"].get("bound_for_no_purpose", False)))
    raw = (env.get(STRIP_ENV) or "").strip().lower()
    cfg["pipeline"]["strip_label_words"] = (raw in ("1", "true", "on", "yes") if raw
                                            else bool(cfg["pipeline"].get("strip_label_words", False)))
    if int(cfg["generation"]["parallel"]) != 1:
        raise ValueError("同時の数は 1（報告80）")
    label_batch(cfg)                                                    # ラベルのプロンプトと小分けの設定が合うか（合わなければ ValueError）
    questions(cfg)                                                      # 質問の方式の設定が合うか（指示書91。合わなければ ValueError）
    write(cfg)                                                          # 文を書く段の設定が合うか（指示書99。合わなければ ValueError）
    display(cfg)                                                        # 表示の規則（指示書100。合わなければ ValueError）
    inputs(cfg)                                                         # 入力の規則（指示書102。合わなければ ValueError）
    if is_pc(cfg):
        pc(cfg)
    cfg["_path_sha256"] = file_sha256(path)
    return cfg


def label_batch(cfg):
    """ラベル v0.4 の小分けの設定 {"size", "seed"}（指示書90。`[pipeline] label_batch_size`・`label_seed`）。無ければ None（v0.3）。
    ラベル v0.4 は小分けがあるときだけ、小分けはラベル v0.4 のときだけ使える（合わなければ ValueError）。"""
    from . import prompts as PR
    p = cfg["pipeline"]
    n = int(p.get("label_batch_size") or 0)
    batched = PR.is_batched(cfg["prompts"]["label_sha256"])
    if bool(n) != batched:
        raise ValueError("ラベルの段のプロンプトと小分けの設定が合わない（v0.4 は小分けあり・v0.3 は小分けなし）")
    return {"size": n, "seed": int(p.get("label_seed") or 0)} if n else None


def questions(cfg):
    """質問の方式（指示書91・`[pipeline] questions` に規則の版）。無ければ None（ラベルの段のまま）。
    質問のプロンプトは規則の版があるときだけ、規則の版は質問のプロンプトのときだけ。候補は A だけ・選ぶ段は v0.5。合わなければ ValueError。"""
    from . import prompts as PR
    v = str(cfg["pipeline"].get("questions") or "").strip() or None
    q = PR.is_questions(cfg["prompts"]["label_sha256"])
    if bool(v) != q:
        raise ValueError("ラベルの段のプロンプトと質問の方式の設定が合わない")
    if v:
        from . import questions as QS
        if v not in QS.RULES:
            raise ValueError("知らない質問の方式の規則の版")
        if v not in QS.ALLOWED[cfg["prompts"]["label_sha256"]]:          # 質問のファイルに使える規則の版（指示書95・96・97）
            raise ValueError("質問のプロンプトと規則の版が合わない（q95-v1・q95-v2・q95-v3 は質問 v0.3・q91-v2 は v0.1／v0.2）")
        if cfg["pipeline"]["cells"] != "A":
            raise ValueError("質問の方式は候補 A だけ")
        if not PR.is_select_v05(cfg["prompts"]["select_sha256"]) and not _is_write_prompt(cfg):
            raise ValueError("質問の方式の選ぶ段は v0.5（文を書く段の版は、書く段のプロンプト）")
    if cfg["pipeline"].get("question_max_tokens") is not None and not v:
        raise ValueError("質問の段の上限は質問の方式のときだけ")
    e = cfg["pipeline"].get("question_reasoning_effort")
    if e is not None and (not v or e not in EFFORTS):
        raise ValueError("質問の段の考える深さは、質問の方式のときだけ・low／medium／high")
    return v


def _is_write_prompt(cfg):
    from . import prompts as PR
    return cfg["prompts"]["select_sha256"] == PR.WRITE_SHA256


def write(cfg):
    """文を書く段（指示書99・`[pipeline] write` に規則の版）。無ければ None（選ぶ段のまま）。書く段は質問の方式のときだけ・
    [prompts] select_sha256 は書く段のプロンプト（docs/prompts/explanation_write_v0.1.txt）。合わなければ ValueError。
    write.py は、書く段の版のときだけ読む（ほかの版は前のまま）。"""
    v = str(cfg["pipeline"].get("write") or "").strip() or None
    if bool(v) != _is_write_prompt(cfg):
        raise ValueError("選ぶ段のプロンプトと文を書く段の設定が合わない")
    if v:
        from . import write as WR
        if v not in WR.WRITE_VERSIONS:                                 # w99-v1（explain-v15）・w100-v1（explain-v16・指示書100）
            raise ValueError("知らない文を書く段の規則の版")
    if v and not (str(cfg["pipeline"].get("questions") or "").strip()):
        raise ValueError("文を書く段は質問の方式のときだけ")
    if cfg["pipeline"].get("write_max_tokens") is not None and not v:
        raise ValueError("文を書く段の上限は、文を書く段のときだけ")
    return v


DISPLAYS = ("d100-v1", "d101-v1", "d102-v1")


def display(cfg):
    """表示の規則（指示書100 §1-2・指示書101・指示書102・`[pipeline] display`）。無ければ None（表示は前のまま・鍵も前と同じ）。
    d100-v1（explain-v16）・d101-v1（explain-v17）・d102-v1（explain-v18）は文を書く段の版（w100-v1）と一緒のときだけ。合わなければ ValueError。"""
    v = str(cfg["pipeline"].get("display") or "").strip() or None
    if v and v not in DISPLAYS:
        raise ValueError("知らない表示の規則の版")
    if v and write(cfg) != "w100-v1":
        raise ValueError(f"表示の規則 {v} は、文を書く段の規則 w100-v1 と一緒のときだけ")
    return v


def inputs(cfg):
    """入力の規則（指示書102 §1-3・`[pipeline] inputs`）。無ければ None（入力は前のまま・鍵も前と同じ）。
    i102-v1：経験・意志（なぜ）・背景（supporting_material）を渡さない。PC に頼む版（is_pc）のときだけ。合わなければ ValueError。"""
    v = str(cfg["pipeline"].get("inputs") or "").strip() or None
    if v and v not in INPUT_RULES:
        raise ValueError("知らない入力の規則の版")
    if bool(v) != is_pc(cfg):
        raise ValueError("入力の規則は、PC に頼む版（[version] kind）のときだけ・PC に頼む版には要る")
    return v


def used_inputs(person, cfg):
    """人の入力から、版の入力の規則で渡さない欄を除いた写し（規則が無ければ、そのまま同じものを返す）。"""
    v = inputs(cfg)
    if not v or not isinstance(person, dict):
        return person
    drop = INPUT_RULES[v]
    return {k: x for k, x in person.items() if k not in drop}


def pc(cfg):
    """PC に頼むときの決まり（指示書102 §2-3・5・6・`[pc]`）：{"call_timeout_seconds", "stale_minutes", "max_failures"}。PC に頼む版でなければ None。
    PC に頼む版は、質問の方式・文を書く段・答えの形は JSON スキーマ・同時 1 のときだけ。合わなければ ValueError。"""
    if not is_pc(cfg):
        return None
    p = {k: int(cfg["pc"][k]) for k in REQUIRED_PC["pc"]}
    if not (0 < p["call_timeout_seconds"] <= 120 and 0 < p["stale_minutes"] and 0 < p["max_failures"]):
        raise ValueError("PC に頼むときの決まりの値が違う")
    g = cfg["generation"]
    if str(g["response_format"]) != "json_schema" or bool(g["cache_prompt"]) or bool(g["enable_thinking"]):
        raise ValueError("PC に頼む版の生成の設定が違う（答えの形は JSON スキーマ・cache_prompt なし・考える機能を切る）")
    if not questions(cfg) or not write(cfg) or str(cfg["engine"]["name"]) != "llama.cpp":
        raise ValueError("PC に頼む版は、質問の方式・文を書く段・llama.cpp のときだけ")
    return p


def write_max_tokens(cfg):
    """文を書く段の 1 回の上限（指示書99 §1-3。`[pipeline] write_max_tokens`）。無ければ write.MAX_TOKENS（300）。"""
    n = cfg["pipeline"].get("write_max_tokens")
    if n is not None:
        return int(n)
    from . import write as WR
    return WR.MAX_TOKENS


def question_max_tokens(cfg):
    """質問の段（求めの質問・組の質問）の出力の上限（指示書91 追補2 §1。`[pipeline] question_max_tokens`）。
    無ければ None（選ぶ段と同じ [generation] max_tokens）。上限で止まった答えは形の失敗（length）。"""
    n = cfg["pipeline"].get("question_max_tokens")
    return int(n) if n is not None else None


def question_reasoning_effort(cfg):
    """質問の段（求めの質問・組の質問）だけの reasoning_effort（指示書92 §3・`[pipeline] question_reasoning_effort`）。
    無ければ None（[generation] reasoning_effort のまま）。選ぶ段は [generation] のまま。"""
    e = cfg["pipeline"].get("question_reasoning_effort")
    return str(e) if e is not None else None


def cells(cfg):
    return tuple(cfg["pipeline"]["cells"])


def bound_for_no_purpose(cfg):
    return bool(cfg["pipeline"].get("bound_for_no_purpose", False))


def strip_label_words(cfg):
    return bool(cfg["pipeline"].get("strip_label_words", False))


def _strip_part(cfg):
    """版の鍵に足す部分。切のときは何も足さない（切のときの鍵は前と同じ）。入のときだけ別の鍵になる。
    取り違えを止める確かめ（指示書89・`[pipeline] guards` に規則の版）も、入のときだけ鍵に入る。"""
    out = {"strip_labels": True} if strip_label_words(cfg) else {}
    if guards(cfg):
        out["guards"] = guards(cfg)
    lb = label_batch(cfg)                                              # ラベル v0.4 の小分け（指示書90）。無い版の鍵は前と同じ
    if lb:
        out["label_batch"] = [lb["size"], lb["seed"]]
    if questions(cfg):                                                 # 質問の方式（指示書91）：規則の版と答えの形のスキーマ
        from . import questions as QS
        qv = questions(cfg)
        out["questions"] = [qv, QS.SCHEMAS_SHA256] + ([QS.SCHEMAS_R_SHA256] if qv in QS.R_RULES else []) \
            + ([question_max_tokens(cfg)] if question_max_tokens(cfg) else [])
        if question_reasoning_effort(cfg):                             # 質問の段だけの考える深さ（指示書92）。無い版の鍵は前と同じ
            out["questions"].append({"reasoning_effort": question_reasoning_effort(cfg)})
    if write(cfg):                                                     # 文を書く段（指示書99）：規則の版・答えの形・上限。無い版の鍵は前と同じ
        from . import write as WR
        out["write"] = [write(cfg), WR.SCHEMA_SHA256, write_max_tokens(cfg)]
    if display(cfg):                                                   # 表示の規則（指示書100）。無い版の鍵は前と同じ
        out["display"] = display(cfg)
    if inputs(cfg):                                                    # 入力の規則（指示書102）。無い版の鍵は前と同じ
        out["inputs"] = inputs(cfg)
    return out


def guards(cfg):
    """取り違えを止める機械の確かめ（指示書89）の規則の版。無ければ None（当てない・鍵は前と同じ）。
    知らない版なら ValueError（コードの規則の版と違う設定で作らない）。"""
    v = str(cfg["pipeline"].get("guards") or "").strip() or None
    if v:
        from . import guards as GD
        if v != GD.GUARD_VERSION:
            raise ValueError("知らない確かめの版")
    return v


def model_url(cfg):
    m = cfg["model"]
    return f"https://huggingface.co/{m['repo']}/resolve/{m['revision']}/{m['file']}"


def image_digest(cfg):
    return cfg["engine"]["image"].rsplit("@", 1)[-1]


def server_args(cfg, model_path, host="0.0.0.0", port=None):
    """llama-server の引数（HF Jobs と PC で同じ。違うのは置き場所だけ）。鍵は環境変数 LLAMA_ARG_API_KEY で渡す。"""
    g, p = cfg["generation"], cfg["placement"]
    args = ["-m", model_path, "--host", host, "--port", str(port or cfg["engine"]["port"]),
            "-c", str(g["ctx_size"]), "-np", str(g["parallel"]), "--seed", str(g["seed"]),
            "-ngl", str(p["n_gpu_layers"]), "--jinja", "--no-webui",
            "--chat-template-kwargs", json.dumps({"reasoning_effort": g["reasoning_effort"]}, separators=(",", ":"))]
    if int(p["n_cpu_moe"]) > 0:
        args += ["--n-cpu-moe", str(p["n_cpu_moe"])]
    return args


def decoding(cfg):
    g = cfg["generation"]
    if is_pc(cfg):                                                     # 指示書102：試しと同じ生成の設定（考える深さは無い）
        return {k: g[k] for k in PC_GENERATION}
    return {"temperature": g["temperature"], "top_p": g["top_p"], "seed": g["seed"], "reasoning_effort": g["reasoning_effort"],
            "max_tokens": g["max_tokens"], "ctx_size": g["ctx_size"], "parallel": g["parallel"]}


def _canon(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def version_id(cfg):
    return cfg.get("version", {}).get("id", "p81")


def version_key(cfg, schema_version=None, relation_rule_version=None):
    """説明の版の鍵。モデル・エンジン・入れ物・生成の設定・プロンプト・切る候補・カードの版。置き場所と推論先は入れない。
    vLLM の版は版の名前（explain-v06・explain-v07）で、p81 は「p81:」で始まる。"""
    m, e = cfg["model"], cfg["engine"]
    if is_pc(cfg):                                                     # 指示書102：モデルのファイル・エンジン（commit・build・入れ物）・生成の設定・入力の規則
        return f"{version_id(cfg)}:" + _canon({"model": [m["repo"], m["revision"], m["file"], m["sha256"]],
                                         "engine": ["llama.cpp", e["commit"], int(e["build"]), image_digest(cfg)],
                                         "generation": decoding(cfg),
                                         "prompts": [cfg["prompts"]["label_sha256"], cfg["prompts"]["select_sha256"]],
                                         "cells": cfg["pipeline"]["cells"], "bound": bound_for_no_purpose(cfg),
                                         "card": [schema_version, relation_rule_version], **_strip_part(cfg)})
    if is_vllm(cfg):
        return f"{version_id(cfg)}:" + _canon({"model": [m["repo"], m["revision"]],
                                         "engine": ["vllm", e["version"], image_digest(cfg), bool(e["batch_invariant"]),
                                                    bool(e["prefix_caching"]), int(e["max_num_seqs"]), int(e["max_model_len"])],
                                         "generation": decoding(cfg),
                                         "prompts": [cfg["prompts"]["label_sha256"], cfg["prompts"]["select_sha256"]],
                                         "cells": cfg["pipeline"]["cells"], "bound": bound_for_no_purpose(cfg),
                                         "card": [schema_version, relation_rule_version], **_strip_part(cfg)})
    return "p81:" + _canon({"model": [m["repo"], m["revision"], m["file"], m["sha256"]], "engine": [e["commit"], image_digest(cfg)],
                            "generation": decoding(cfg), "prompts": [cfg["prompts"]["label_sha256"], cfg["prompts"]["select_sha256"]],
                            "cells": cfg["pipeline"]["cells"], "bound": bound_for_no_purpose(cfg),
                            "card": [schema_version, relation_rule_version], **_strip_part(cfg)})


def _questions_record(cfg):
    from . import questions as QS
    qv = questions(cfg)
    return {"rules": qv, "prompt_sha256": cfg["prompts"]["label_sha256"], "schemas_sha256": QS.SCHEMAS_SHA256,
            **({"schemas_r_sha256": QS.SCHEMAS_R_SHA256} if qv in QS.R_RULES else {}),
            "schemas": {k: QS.schema_sha256(k) for k in QS.schema_names(qv)}, "max_tokens": question_max_tokens(cfg),
            **({"reasoning_effort": question_reasoning_effort(cfg)} if question_reasoning_effort(cfg) else {})}


def _write_record(cfg):
    from . import write as WR
    return {"rules": write(cfg), "prompt_sha256": cfg["prompts"]["select_sha256"], "schema_sha256": WR.SCHEMA_SHA256,
            "max_tokens": write_max_tokens(cfg)}


def version_record(cfg, backend, gpu=None, code_commit=None, extra=None):
    """カードごとに残す版の記録（根幹 §4-4・指示書81 §2-3）。数と名前と時刻だけ（文は入れない）。"""
    m, e = cfg["model"], cfg["engine"]
    if is_vllm(cfg):
        model = {"repo": m["repo"], "revision": m["revision"]}
        engine = {"name": "vllm", "version": e["version"], "image": e["image"], "batch_invariant": bool(e["batch_invariant"]),
                  "prefix_caching": bool(e["prefix_caching"]), "max_num_seqs": int(e["max_num_seqs"]),
                  "max_model_len": int(e["max_model_len"])}
    else:
        model = {"repo": m["repo"], "revision": m["revision"], "file": m["file"], "sha256": m["sha256"]}
        engine = {"name": e.get("name", "llama.cpp"), "commit": e["commit"], "build": e.get("build"), "image": e["image"]}
    rec = {"version": version_id(cfg), "model": model, "engine": engine,
           "gpu": gpu, "placement": dict(cfg.get("placement") or {}), "generation": decoding(cfg),
           "prompts": {"label": cfg["prompts"]["label_sha256"], "select": cfg["prompts"]["select_sha256"]},
           "cells": cfg["pipeline"]["cells"], "bound_for_no_purpose": bound_for_no_purpose(cfg),
           "strip_label_words": strip_label_words(cfg), **({"guards": guards(cfg)} if guards(cfg) else {}),
           **({"label_batch": label_batch(cfg)} if label_batch(cfg) else {}),
           **({"questions": _questions_record(cfg)} if questions(cfg) else {}),
           **({"write": _write_record(cfg)} if write(cfg) else {}),
           **({"display": display(cfg)} if display(cfg) else {}),
           **({"inputs": inputs(cfg)} if inputs(cfg) else {}),
           "backend": backend, "config_sha256": cfg.get("_path_sha256"),
           "code_commit": code_commit, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    rec.update(extra or {})
    return rec
