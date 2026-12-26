"""指示書89 追補 — sha256 で確かめるファイルは、取り出すとき・入れるときに改行を変えない（.gitattributes の -text）。テスト 621。
Windows の core.autocrlf=true で取り出すと、プロンプト・架空の組・設定の sha256 が変わり、PC の実験の一式が止まった。"""
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# コードかテストが sha256 を確かめるファイル（代表）
CHECKED = ("docs/prompts/explanation_label_v0.3.txt", "docs/prompts/explanation_select_v0.3.txt", "docs/prompts/explanation_select_v0.4.txt",
           "data/explanation_bench/synthetic_v1.json", "data/explanation_bench/v2/v2_labels.json", "data/machine_a/a_rules_v1.json",
           "config/explain_v07.toml", "config/explain_v08.toml", "docs/prereg/v2_lines_2026-11-19.md", "docs/match_tables_v0.3.2-dev.md",
           "docs/answer_principle_v1.md", "scripts/experiments/t88_nemotron_pc/config.toml",
           "scripts/experiments/t88_nemotron_pc/schemas/label_v0.3.schema.json")


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


@pytest.mark.skipif(shutil.which("git") is None or not os.path.exists(os.path.join(ROOT, ".git")), reason="git の作業場所でない")
def test_t621_checked_files_keep_line_endings():
    assert os.path.exists(os.path.join(ROOT, ".gitattributes"))
    for f in CHECKED:
        assert os.path.exists(os.path.join(ROOT, f)), f
        r = _git("check-attr", "text", "--", f)
        assert r.returncode == 0 and r.stdout.strip().endswith("text: unset"), (f, r.stdout)
    # 本番のコードには当てない（いつもどおり）
    assert _git("check-attr", "text", "--", "app.py").stdout.strip().endswith("text: unspecified")
