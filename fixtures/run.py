"""Fresh local repos. Only use the authored, trusted fixtures in this file."""

import argparse
import json
import os
import shutil
import subprocess as sp
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
cli = argparse.ArgumentParser()
cli.add_argument("engines", nargs="*", default=["py", "jest", "vitest"])
cli.add_argument("--locks", type=Path, default=ROOT / "fixtures")
opts = cli.parse_args()
count = 0


def git(*args):
    return sp.check_output(["git", *args], cwd=repo, stderr=sp.STDOUT).decode().strip()


def write(path, data):
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(data)


def commit(msg):
    git("add", "-A")
    git("commit", "-qm", msg)


def check(label, ok, token, mode="fix", stage="verify", timeout=10):
    global count
    env = dict(os.environ, CHAINGUARD_BASE_REVISION=base, REDFIRST_FAKE_TOKEN="dummy")
    p = sp.run(
        [
            sys.executable,
            "-I",
            "-S",
            ".redfirst/check.py",
            stage,
            mode,
            "--local",
            "--timeout",
            str(timeout),
        ],
        env=env,
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=420,
    )
    output = p.stdout + p.stderr
    if (
        p.returncode != int(not ok)
        or token not in output
        or "FAKED" in output
        or (repo / "INJECTED").exists()
        or len(output) > 15000
    ):
        raise AssertionError(label + " " + str(p.returncode) + " " + output[:3000])
    print("ok", engine, label, flush=True)
    if label in ("useless", "corrected"):
        print(output.strip(), flush=True)
    count += 1


def branch(label):
    git("switch", "-qc", label, base)


def change(
    label, body, ok, reason, mode="fix", timeout=10, path=None, msg="fix: regression"
):
    branch(label)
    write(src, after)
    write(path or test, body)
    commit(msg)
    check(label, ok, reason, mode, timeout=timeout)


def run():
    global repo, base, test, src, after
    repo = Path(tmp)
    git("init", "-q", "-b", "main")
    git("config", "user.email", "fixtures@localhost")
    git("config", "user.name", "RedFirst Fixtures")
    for folder in (".redfirst", ".chainguard"):
        shutil.copytree(
            ROOT / folder,
            repo / folder,
            ignore=shutil.ignore_patterns("node_modules", "__pycache__"),
        )
    if shutil.which("chainctl"):
        sp.run(["chainctl", "checks", "validate", "."], cwd=repo, check=True)
    write(".gitignore", "rf-deps/\n")
    if engine == "py":
        src, test = "calc.py", "test_calc.py"
        before = "def add(a,b): return a-b\n"
        after = before.replace("a-b", "a+b")
        header = "from calc import add\n"
        old = "def test_old(): assert add(1,0)==1\n"
        useless = "def test_add(): assert add(1,0)==1\n"
        good = "def test_add(): assert add(1,2)==3\n"
        write(
            ".redfirst/policy.json",
            json.dumps({"exceptions": {"test_calc.py::test_bug": "ValueError"}}),
        )
    else:
        for name in ("package.json", "package-lock.json"):
            shutil.copy(opts.locks / engine / name, repo / name)
        pkg = json.loads((repo / "package.json").read_text())
        pkg["scripts"] = {"postinstall": 'node -e "process.exit(17)"'}
        write("package.json", json.dumps(pkg))
        write(
            ".redfirst/policy.json",
            json.dumps({"exceptions": {"calc.test.js::bug": "RangeError"}}),
        )
        src, test = "calc.js", "calc.test.js"
        before = "exports.add=(a,b)=>a-b;\n"
        after = before.replace("a-b", "a+b")
        header = "const {add}=require('./calc.js');\n"
        old = "test('old',()=>expect(add(1,0)).toBe(1));\n"
        useless = "test('addition',()=>expect(add(1,0)).toBe(1));\n"
        good = "test('addition',()=>expect(add(1,2)).toBe(3));\n"
    write(src, before)
    write(test, header + old)
    commit("initial state")
    base = git("rev-parse", "HEAD")
    branch("fix/demo")
    write(src, after)
    write(test, header + old + useless)
    commit("fix: change addition")
    check("install", True, "Prepared", stage="install")
    check("useless", False, "new test passed on base")
    write(test, header + old + good)
    commit("test: exercise a nonzero second operand")
    check("corrected", True, "1 proof", "commits")
    change(
        "modified",
        header
        + old.replace("1,0", "1,2").replace("==1", "==3").replace("toBe(1)", "toBe(3)"),
        True,
        "1 proof",
    )
    if engine != "py":
        change(
            "skip", header + good.replace("test(", "test.skip("), False, "inconclusive"
        )
        change(
            "print",
            header + "console.log('::notice::FAKED');\n" + useless,
            False,
            "new test passed",
        )
        change(
            "hostile-title",
            header + good.replace("addition", "$(touch INJECTED)::notice::"),
            True,
            "1 proof",
        )
        change(
            "exception-js",
            header + "test('bug',()=>{if(add(1,2)!==3) throw new RangeError('bad')})",
            True,
            "bug-exception",
        )
        change(
            "secret-js",
            header
            + "if(process.env.REDFIRST_FAKE_TOKEN) throw Error('secret');\n"
            + good,
            True,
            "1 proof",
        )
        change("broken-js", header + 'test("broken",()=>{', False, "inconclusive")
        change(
            "import-js",
            "require('./missing');\n" + header + good,
            False,
            "inconclusive",
        )
        change(
            "bad-js", header + good.replace("toBe(3)", "toBe(4)"), False, "failed on PR"
        )
        return
    change(
        "nonfix",
        header + useless,
        True,
        "no fix title",
        "commits",
        msg="docs: unrelated",
    )
    change("metadata", header + good, True, "1 proof", msg="change")
    branch("docs")
    write("README.md", "text")
    commit("fix: docs")
    check("docs", True, "no supported source")
    branch("missing")
    write(src, after)
    commit("fix: no tests")
    check("missing", False, "without new")
    change("noop", header + old + "\n", False, "No test demonstrated")
    change(
        "params",
        header
        + 'import pytest\n@pytest.mark.parametrize("b",[1,2])\ndef test_param(b): assert add(1,b)==1+b',
        True,
        "2 proof",
    )
    change(
        "mixed",
        header + good + useless.replace("test_add", "test_weak"),
        False,
        "new test passed",
    )
    change("changed-pass", header + old.replace("1,0", "1,0 ") + good, True, "no proof")
    change("red", header + good.replace("==3", "==5"), False, "failed on PR")
    change("skip", "import pytest\n@pytest.mark.skip\n" + good, False, "inconclusive")
    change("syntax", "def test_broken(:", False, "inconclusive")
    change("import", "import missing_dependency_xyz\n" + good, False, "inconclusive")
    change(
        "timeout",
        "def test_slow():\n import time;time.sleep(5)",
        False,
        "inconclusive-limit",
        timeout=1,
    )
    change("flood", "def test_loud(): print('x'*400000)", False, "inconclusive-limit")
    change(
        "spoof",
        "def test_lie(): print('::sandbox-summary::FAKED\\n::error::')",
        False,
        "new test passed",
    )
    change(
        "env",
        header + "import os\nassert 'REDFIRST_FAKE_TOKEN' not in os.environ\n" + good,
        True,
        "1 proof",
    )
    change("path", header + good, True, "1 proof", path="test_$(touch INJECTED).py")
    change(
        "unexpected",
        header + "def test_oops():\n if add(1,2)!=3: raise ValueError()",
        False,
        "inconclusive",
    )
    change(
        "expected",
        header + "def test_bug():\n if add(1,2)!=3: raise ValueError()",
        True,
        "bug-exception",
    )
    change("crash", "def test_exit():\n import os;os._exit(0)", False, "inconclusive")
    # Deterministic alternating outcomes in trusted local mode only.
    marker = repo / "counter"
    change(
        "flaky",
        f"from pathlib import Path\ndef test_random():\n p=Path({str(marker)!r})\n n=int(p.read_text()) if p.exists() else 0\n p.write_text(str(n+1))\n assert n%2",
        False,
        "flaky",
    )
    for i, path in enumerate(
        [
            ".chainguard/extra.yaml",
            ".redfirst/policy.json",
            "conftest.py",
            "jest.config.js",
            "package-lock.json",
            "requirements.lock",
        ]
    ):
        branch("flag" + str(i))
        write(src, after)
        write(path, "# changed")
        commit("fix: tamper")
        check(path, False, "Protected file change")
    branch("symlink")
    write(src, after)
    write(test, header + good)
    # Add the symlink through the index: Windows needs no symlink privilege.
    write("link", "/tmp")
    oid = git("hash-object", "-w", "link")
    git("add", src, test)
    git("update-index", "--add", "--cacheinfo", f"120000,{oid},link")
    git("commit", "-qm", "fix: symlink")
    check("symlink", False, "Inconclusive verify")


for engine in opts.engines:
    with tempfile.TemporaryDirectory() as tmp:
        run()
print(count, "checks passed")
