"""Exercise the actual YAML entry points on synthetic two-parent commits."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

root = Path(__file__).resolve().parents[1]
checks = yaml.safe_load((root / ".chainguard/ci.yaml").read_text())["checks"]
assert (
    checks["commits-install"]["when"]["expr"]
    == "!(" + checks["fix-install"]["when"]["expr"] + ")"
)
for mode in ("fix", "commits"):
    install, verify = (checks[mode + "-" + s] for s in ("install", "verify"))
    assert install["when"] == verify["when"]
    assert "network" not in verify
    assert install["network"]["egress"] == [
        "pypi.org",
        "files.pythonhosted.org",
        "registry.npmjs.org",
    ]
    assert verify["inputs"][0]["from"]["check"] == mode + "-install"
    for check in (install, verify):
        assert set(check) == (
            {"description", "timeout", "when", "script", "inputs"}
            if check is verify
            else {"description", "timeout", "when", "script", "network", "outputs"}
        )
        assert "context." not in check["script"]

with tempfile.TemporaryDirectory() as d:

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=d).decode().strip()

    def commit(subject):
        git("add", ".")
        git("commit", "-qm", subject)
        return git("rev-parse", "HEAD")

    git("init", "-qb", "main")
    git("config", "user.name", "Local")
    git("config", "user.email", "test@localhost")
    shutil.copytree(
        root / ".redfirst",
        Path(d) / ".redfirst",
        ignore=shutil.ignore_patterns("node_modules", "__pycache__"),
    )
    base = commit("base")
    git("switch", "-qc", "topic")
    (Path(d) / ".redfirst/check.py").write_text(
        'raise RuntimeError("PR controller ran")'
    )
    head = commit("docs: change controller")
    test_commit = git(
        "commit-tree", "HEAD^{tree}", "-p", base, "-p", head, "-m", "Synthetic test"
    )
    git("switch", "-q", "--detach", test_commit)
    for name, check in checks.items():
        result = subprocess.run(
            ["sh", "-e", "-c", check["script"]],
            cwd=d,
            text=True,
            capture_output=True,
            env=dict(os.environ, CHAINGUARD_BASE_REVISION=base),
        )
        assert result.returncode == 0 and "Protected configuration" in result.stdout, (
            result
        )
        assert (
            "no supported source" if name.startswith("fix") else "no fix title"
        ) in result.stdout
        if name.endswith("install"):
            (Path(d) / "rf-deps").rename(Path(d) / name)
        print("ok", name, "base-loaded script and skip reason")
