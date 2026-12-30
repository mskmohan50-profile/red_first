"""Evaluate the actual CEL predicates with a local interpreter (optional)."""

from pathlib import Path

import celpy
import yaml

checks = yaml.safe_load(
    (Path(__file__).resolve().parents[1] / ".chainguard/ci.yaml").read_text()
)["checks"]
env = celpy.Environment()
programs = {k: env.program(env.compile(v["when"]["expr"])) for k, v in checks.items()}
for title, branch, want in [
    ("fix: missing value", "topic", "fix"),
    ("FiX(parser): reject null", "topic", "fix"),
    ("repair", "fix/issue-1", "fix"),
    ("prefix", "bugfix/task", "commits"),
    ("docs: fix a typo", "main", "commits"),
    ("fix: $(touch INJECTED)\n::warning::", "topic", "fix"),
    ("$(touch INJECTED)", "topic", "commits"),
    ("", "fix/", "fix"),
]:
    data = celpy.json_to_cel(
        {"github": {"pull_request": {"title": title, "head_ref": branch}}}
    )
    selected = {k for k, v in programs.items() if v.evaluate({"context": data})}
    assert selected == {want + "-install", want + "-verify"}, selected
print("8 CEL routing scenarios passed")
