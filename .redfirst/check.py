"""RedFirst controller. In Checks this file is read from HEAD^1, outside the checkout."""

import argparse
import ast
import ctypes
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess as sp
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path.cwd()
DEPS = ROOT / "rf-deps"
LIMIT = 256 * 1024
JS = r"\.[cm]?[jt]sx?$"
CONFIG = re.compile(
    r"^(?:conftest\.py|pytest\.ini|pyproject\.toml|setup\.cfg|tox\.ini|package\.json|.*\.lockb?|.*lock\.(?:json|yaml)|requirements.*\.txt|\.npmrc|\.yarnrc.*|(?:vite|vitest|jest|babel|tsconfig|jsconfig)\..*|\.babelrc.*|\.gitattributes|CODEOWNERS)$"
)
SAFE_ENV = {"PATH": os.environ["PATH"], "LANG": "C.UTF-8", "CI": "true"}
WIN = os.name == "nt"
if WIN:
    for k in ("SYSTEMROOT", "COMSPEC", "PATHEXT", "TEMP", "TMP"):
        if k in os.environ:
            SAFE_ENV[k] = os.environ[k]
else:
    import resource
FIX = "Add a regression assertion that fails on base and passes on the fix."
REPAIR = "Repair collection, dependencies or test setup and rerun both sides."
ROWS = []
findings = 0


def git(*args, data=None):
    return sp.run(
        ["git", *args],
        input=data,
        stdout=sp.PIPE,
        stderr=sp.DEVNULL,
        timeout=45,
        check=True,
        env=SAFE_ENV,
    ).stdout


def tree(rev):
    files = {}
    total = 0
    for row in git("ls-tree", "-rlz", rev).split(b"\0"):
        if not row:
            continue
        info, raw = row.split(b"\t", 1)
        mode, _, oid, size = info.split()
        name = raw.decode()
        total += int(size) if size.isdigit() else 0
        if total > 128 << 20 or len(files) >= 20000:
            raise ValueError("tree budget")
        files[name] = (mode, oid)
    return files


def blob(t, path):
    mode, oid = t[path]
    if mode not in (b"100644", b"100755"):
        raise ValueError("unsafe file")
    return git("cat-file", "blob", oid)


def sensitive(p):
    return p.split("/")[0] in (
        ".chainguard",
        ".redfirst",
        "rf-deps",
    ) or CONFIG.fullmatch(Path(p).name)


def testfile(p):
    n = Path(p).name
    if n.endswith(".py") and (n.startswith("test_") or n.endswith("_test.py")):
        return "py"
    if re.search(JS, n) and (
        "__tests__" in p.split("/") or re.search(r"\.(test|spec)" + JS, n)
    ):
        return "js"


def source(p):
    return (
        not sensitive(p) and not testfile(p) and (p.endswith(".py") or re.search(JS, p))
    )


def clean(s):
    # No raw test streams. Encode punctuation, control sequences, whitespace and
    # high bytes from identifiers before they reach the annotation/Markdown parser.
    b = str(s).encode("utf8", "replace")
    return "".join(
        chr(c)
        if c in b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._/-"
        else "%%%02X" % c
        for c in b[:128]
    ) + ("..." if len(b) > 128 else "")


def finding(path, line, name, reason, remedy, level="error"):
    global findings
    findings += 1
    prefix = "::" + level if findings <= 50 else level
    print(
        f"{prefix} file={clean(path)},line={line},title=RedFirst::{clean(name)} - {reason} {remedy}",
        flush=True,
    )


def finish(ok, reason):
    print("::sandbox-summary::")
    print("### RedFirst", "PASS" if ok else "FAIL", "-", reason)
    if findings > 50:
        print("See log for findings after the 50th annotation.")
    if ROWS:
        print("| File and test | Base 1 / 2 | PR 1 / 2 | Verdict |\n|---|---|---|---|")
        for row in ROWS[:30]:
            print("| " + " | ".join(row) + " |")
        if len(ROWS) > 30:
            print("Additional cases:", len(ROWS) - 30)
    print("::end-sandbox-summary::")
    raise SystemExit(0 if ok else 1)


def isolated(argv, cwd, timeout, env=None, uid=None, cap=LIMIT):
    """Bound stdout and stderr together. No inherited tokens, stdin or shell."""

    def limits():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (16 << 20, 16 << 20))
        if uid is not None:
            resource.setrlimit(resource.RLIMIT_NPROC, (128, 128))
            os.setgroups([])
            os.setgid(uid)
            os.setuid(uid)
            if ctypes.CDLL(None).prctl(38, 1, 0, 0, 0):  # PR_SET_NO_NEW_PRIVS
                os._exit(126)

    with tempfile.TemporaryFile() as out:
        with sp.Popen(
            argv,
            cwd=cwd,
            env={**SAFE_ENV, "HOME": str(cwd), "USERPROFILE": str(cwd), **(env or {})},
            stdin=sp.DEVNULL,
            stdout=out,
            stderr=sp.STDOUT,
            start_new_session=True,
            preexec_fn=None if WIN else limits,
        ) as proc:
            end = time.monotonic() + timeout
            try:
                while proc.poll() is None:
                    if time.monotonic() > end or os.fstat(out.fileno()).st_size > cap:
                        raise TimeoutError
                    time.sleep(0.02)
            finally:
                try:
                    if WIN:
                        sp.run(
                            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                            capture_output=True,
                            check=False,
                        )
                    else:
                        os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            out.seek(0)
            data = out.read(cap + 1)
            if len(data) > cap:
                raise TimeoutError
            return proc.returncode, data


def install(base, kinds):
    if DEPS.is_symlink() or (
        DEPS.exists() and any(x.name != "ready" for x in DEPS.iterdir())
    ):
        raise ValueError("reserved directory")
    DEPS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "deps"
        dest.mkdir()

        def run(argv, cwd):
            env = {}
            if ARGS.local:
                env = {
                    k: os.environ[k]
                    for k in (
                        "PIP_FIND_LINKS",
                        "PIP_NO_INDEX",
                        "npm_config_cache",
                        "npm_config_offline",
                    )
                    if k in os.environ
                }
            code, _ = isolated(argv, cwd, 300, env, cap=4 << 20)
            if code:
                raise ValueError("install")

        if "py" in kinds:
            lines = blob(base, ".redfirst/pytest.lock").decode().splitlines()
            if "requirements.lock" in base:
                lines += blob(base, "requirements.lock").decode().splitlines()
            if any(
                not re.fullmatch(
                    r"[\w.-]+==[\w.+-]+(?: --hash=sha256:[a-f0-9]{64})+", l
                )
                for l in lines
            ):
                raise ValueError("lock format")
            (Path(tmp) / "pins").write_text("\n".join(lines))
            run(
                [
                    sys.executable,
                    "-I",
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "--no-input",
                    "--no-deps",
                    "--only-binary=:all:",
                    "--require-hashes",
                    "--target",
                    str(dest / "python"),
                    "-r",
                    "pins",
                ],
                Path(tmp),
            )
        if "js" in kinds:
            for label, prefix in [("parser", ".redfirst/"), ("app", "")]:
                cwd = dest / label
                cwd.mkdir()
                for name in ("package.json", "package-lock.json"):
                    (cwd / name).write_bytes(blob(base, prefix + name))
                lock = json.loads((cwd / "package-lock.json").read_bytes())
                if lock["lockfileVersion"] != 3:
                    raise ValueError("lock version")
                for name, pkg in lock["packages"].items():
                    if name and (
                        not pkg.get("resolved", "").startswith(
                            "https://registry.npmjs.org/"
                        )
                        or not pkg.get("integrity", "").startswith("sha512-")
                    ):
                        raise ValueError("registry or integrity")
                run(
                    [
                        shutil.which("npm") or "npm",
                        "ci",
                        "--ignore-scripts",
                        "--no-audit",
                        "--no-fund",
                        "--no-bin-links",
                        "--registry=https://registry.npmjs.org/",
                    ],
                    cwd,
                )
                for cache in (".npm", "npm-cache"):
                    shutil.rmtree(cwd / cache, ignore_errors=True)
        with tarfile.open(DEPS / "bundle.tar.gz", "w:gz") as f:
            f.add(dest, arcname="deps")
        if (DEPS / "bundle.tar.gz").stat().st_size >= 64 << 20:
            raise ValueError("output too large")


def snapshot(t, root):
    names = [
        p
        for p in t
        if p.split("/")[0] not in (".redfirst", ".chainguard", ".git", "rf-deps")
    ]
    for p in names:
        if (
            t[p][0] not in (b"100644", b"100755")
            or any(x in ("..", ".git", "node_modules", ".rf") for x in Path(p).parts)
            or Path(p).is_absolute()
        ):
            raise ValueError("unsafe tree")
    data = git("cat-file", "--batch", data=b"".join(t[p][1] + b"\n" for p in names))
    pos = 0
    for name in names:
        end = data.index(b"\n", pos)
        length = int(data[pos:end].split()[2])
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data[end + 1 : end + 1 + length])
        pos = end + length + 2


def cases(path, data, deps, base):
    if testfile(path) == "py":
        result = []

        def visit(body, prefix=""):
            for node in body:
                if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                    visit(node.body, prefix + node.name + "::")
                if isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef)
                ) and node.name.startswith("test"):
                    start = min([node.lineno] + [d.lineno for d in node.decorator_list])
                    result.append(
                        (
                            prefix + node.name,
                            node.lineno,
                            hashlib.sha256(
                                b"\n".join(
                                    data.splitlines()[start - 1 : node.end_lineno]
                                )
                            ).hexdigest(),
                        )
                    )

        visit(ast.parse(data).body)
    else:
        parser = deps / "parser"
        (parser / "scan.cjs").write_bytes(blob(base, ".redfirst/scan.cjs"))
        (parser / "input").write_bytes(data)
        code, out = isolated(["node", "scan.cjs"], parser, 10)
        if code:
            raise ValueError("unsupported JS")
        result = json.loads(out)
    if len(result) > 100:
        raise ValueError("case budget")
    if len({x[0] for x in result}) != len(result):
        raise ValueError("ambiguous test")
    return {name: (line, digest) for name, line, digest in result}


def js_report(doc, path, engine):
    suites = doc["testResults"]
    if (
        len(suites) != 1
        or os.path.normcase(os.path.normpath(suites[0]["name"]))
        != os.path.normcase(str(path))
        or doc.get("numRuntimeErrorTestSuites")
    ):
        raise ValueError("wrong suite")
    results = {}
    for case in suites[0]["assertionResults"]:
        name = case["fullName"]
        if name in results:
            raise ValueError("ambiguous")
        status = case["status"]
        result = "inconclusive"
        if status == "passed" and not case.get("failing"):
            result = "pass"
        elif status == "failed" and len(case["failureMessages"]) == 1:
            msg = case["failureMessages"][0]
            details = case.get("failureDetails") or [{}]
            if (
                engine == "jest"
                and details[0].get("matcherResult", {}).get("pass") is False
                or re.match(r"^AssertionError(?:\s+\[ERR_ASSERTION\])?:", msg)
            ):
                result = "assertion"
            else:
                match = re.match(r"^([A-Za-z]+Error):", msg)
                if match:
                    result = "exception:" + match[1]
        results[name] = result
    return results


def run_once(project, deps, base, path, engine, uid):
    # Each execution receives a private copy. No .git, shared writes or credentials.
    with tempfile.TemporaryDirectory(dir=None if WIN else "/tmp") as tmp:
        root = Path(tmp).resolve()
        repo = root / "project"
        private = root / ".rf"
        private.mkdir()
        shutil.copytree(project, repo)
        env = {"TMPDIR": tmp,
            "TEMP": tmp,
            "TMP": tmp,
            "HOME": tmp,
            "USERPROFILE": tmp, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
        if engine == "py":
            shutil.copytree(deps / "python", private / "python")
            (private / "worker.py").write_bytes(blob(base, ".redfirst/worker.py"))
            (private / "empty.ini").write_text("[pytest]\n")
            cmd = [sys.executable, "-I", "-S", "../.rf/worker.py", path]
        else:
            shutil.copytree(deps / "app/node_modules", repo / "node_modules")
            if engine == "jest":
                cfg = json.dumps(
                    {
                        "rootDir": str(repo),
                        "transform": {},
                        "testEnvironment": "node",
                        "cache": False,
                        "testRegex": ".*",
                    }
                )
                cmd = [
                    "node",
                    "node_modules/jest/bin/jest.js",
                    "--config",
                    cfg,
                    "--runInBand",
                    "--json",
                    "--outputFile=../.rf/report",
                    "--runTestsByPath",
                    "./" + path,
                ]
            else:
                (private / "vitest.config.mjs").write_text(
                    "export default {test:{globals:true, fileParallelism:false}}"
                )
                cmd = [
                    "node",
                    "node_modules/vitest/vitest.mjs",
                    "run",
                    "--config",
                    "../.rf/vitest.config.mjs",
                    "--reporter=json",
                    "--outputFile=../.rf/report",
                    "./" + path,
                ]
        if uid is not None:
            for f in root.rglob("*"):
                os.chown(f, uid, uid, follow_symlinks=False)
            os.chown(root, uid, uid)
        try:
            code, _ = isolated(cmd, repo, ARGS.timeout, env, uid)
            if code not in (0, 1):
                return {}, "inconclusive"
            # Never follow test-written paths, including a replaced parent directory.
            if WIN:
                report = private / "report"
                if private.is_symlink() or report.is_symlink():
                    raise ValueError("report link")
            else:
                fd = os.open(private, os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    report = os.open(
                        "report",
                        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                        dir_fd=fd,
                    )
                finally:
                    os.close(fd)
            with open(report, "rb") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    raise ValueError("report type")
                raw = f.read(LIMIT + 1)
                if len(raw) > LIMIT:
                    raise ValueError("oversized")
                doc = json.loads(raw)
            results = doc if engine == "py" else js_report(doc, repo / path, engine)
            if not isinstance(results, dict) or not results:
                raise ValueError("missing")
            if any(
                not re.fullmatch(r"pass|assertion|inconclusive|exception:[\w.]+", v)
                for v in results.values()
            ):
                raise ValueError("malformed")
            if bool(code) != any(
                v not in ("pass", "inconclusive") for v in results.values()
            ):
                raise ValueError("exit mismatch")
            return results, "inconclusive"
        except TimeoutError:
            return {}, "inconclusive-limit"
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            IndexError,
            RecursionError,
        ):
            return {}, "inconclusive"


def decision(kind, left, right):
    if left[0] != left[1] or right[0] != right[1]:
        return "flaky", "Remove randomness, shared state and timing dependencies.", True
    if any(x.startswith("inconclusive") for x in left + right):
        return "inconclusive", REPAIR, True
    if right[0] != "pass":
        return (
            "failed on PR",
            "Correct the implementation until the regression passes.",
            True,
        )
    if left[0] == "pass":
        return (
            ("new test passed on base", FIX, True)
            if kind == "new"
            else ("no proof", FIX, False)
        )
    return "proof", "", False


def verify(base, head, tests, kinds):
    if not ARGS.local and os.geteuid() != 0:
        raise ValueError("need dedicated worker UIDs")
    policy = json.loads(blob(base, ".redfirst/policy.json"))
    allowed = policy["exceptions"]
    if any(
        not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", v)
        or re.search(
            "import|module|syntax|timeout|skip|interrupt|systemexit|^error$|^exception$",
            v,
            re.I,
        )
        for v in allowed.values()
    ):
        raise ValueError("unsafe exception")
    engine = None
    if "js" in kinds:
        package = json.loads(blob(base, "package.json"))
        names = set(package.get("dependencies", {})) | set(
            package.get("devDependencies", {})
        )
        runners = names & {"jest", "vitest"}
        engine = policy.get("runner") or (runners.pop() if len(runners) == 1 else None)
        if engine not in ("jest", "vitest") or engine not in names:
            raise ValueError("runner")
    errors = proofs = 0
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        with tarfile.open(DEPS / "bundle.tar.gz") as f:
            f.extractall(work, filter="data")
        deps = work / "deps"
        # Overlay the same PR tests on each source tree, including changed helpers.
        before, after = work / "base", work / "after"
        before.mkdir()
        after.mkdir()
        snapshot(base, before)
        snapshot(head, after)
        for p in tests:
            target = before / p
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(after / p, target)
        for index, p in enumerate(tests):
            try:
                prior = cases(p, blob(base, p), deps, base) if p in base else {}
                current = cases(p, blob(head, p), deps, base)
            except (ValueError, SyntaxError, TimeoutError, RecursionError) as e:
                finding(
                    p,
                    getattr(e, "lineno", None) or 1,
                    "collection",
                    "inconclusive syntax or unsupported test declaration.",
                    REPAIR,
                )
                errors += 1
                continue
            selected = {
                n: ("new" if n not in prior else "changed")
                for n in current
                if n not in prior or prior[n][1] != current[n][1]
            }
            if not selected:
                finding(
                    p, 1, "collection", "No new or modified test body.", FIX, "warning"
                )
                continue
            runs = []
            for i, side in enumerate([before, before, after, after]):
                uid = None if ARGS.local else 40000 + 4 * index + i
                runs.append(
                    run_once(
                        side,
                        deps,
                        base,
                        p,
                        "py" if testfile(p) == "py" else engine,
                        uid,
                    )
                )
            expanded = []
            for name, kind in selected.items():
                variants = {name}
                if testfile(p) == "py":
                    variants = {
                        k
                        for report, _ in runs
                        for k in report
                        if k == name or (k.startswith(name + "[") and k.endswith("]"))
                    } or {name}
                expanded.extend(
                    (key, kind, current[name][0]) for key in sorted(variants)
                )
            if len(ROWS) + len(expanded) > 200:
                raise ValueError("case budget")
            for name, kind, line in expanded:
                values = []
                for report, default in runs:
                    value = report.get(name, default)
                    if value.startswith("exception:"):
                        value = (
                            "bug-exception"
                            if value[10:] == allowed.get(p + "::" + name)
                            else "inconclusive-" + clean(value[10:])
                        )
                    values.append(value)
                reason, fix, bad = decision(kind, values[:2], values[2:])
                ROWS.append(
                    (
                        clean(p) + ":" + str(line) + " " + clean(name),
                        " / ".join(values[:2]),
                        " / ".join(values[2:]),
                        reason,
                    )
                )
                if reason == "proof":
                    proofs += 1
                else:
                    finding(
                        p, line, name, reason + ".", fix, "error" if bad else "warning"
                    )
                errors += int(bad)
    if not proofs:
        finding(tests[0], 1, "suite", "No test demonstrated the regression.", FIX)
    finish(
        proofs > 0 and not errors, f"{proofs} proof(s), {errors} blocking finding(s)"
    )


def main():
    if WIN and not ARGS.local:
        raise ValueError("Windows needs --local")
    rev = os.environ["CHAINGUARD_BASE_REVISION"]
    if not re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", rev):
        raise ValueError("invalid base")
    if not ARGS.local and git("rev-parse", "HEAD^1").decode().strip() != rev:
        raise ValueError("wrong parent")
    base, head = tree(rev), tree("HEAD")
    changed = sorted(p for p in set(base) | set(head) if base.get(p) != head.get(p))
    flags = [p for p in changed if sensitive(p)]
    sources = [p for p in changed if source(p)]
    tests = [p for p in changed if p in head and testfile(p)]
    if ARGS.stage == "install":
        if not DEPS.exists():
            DEPS.mkdir()
        if DEPS.is_symlink() or any(DEPS.iterdir()):
            raise ValueError("occupied output")
        (DEPS / "ready").touch()
    for p in flags[:50]:
        finding(
            p,
            1,
            "policy",
            "Protected configuration or dependency changed.",
            "Request owner review and land separately.",
            "warning",
        )
    if len(flags) > 50:
        print(len(flags) - 50, "additional protected paths omitted")
    if ARGS.mode == "commits":
        tip = "HEAD" if ARGS.local else "HEAD^2"
        subjects = git("log", "--format=%s%x00", rev + ".." + tip).split(b"\0")
        if not any(x.lstrip(b"\n").lower().startswith(b"fix") for x in subjects):
            finish(True, "Skipped, no fix title, branch or commit")
    if not sources:
        finish(True, "Skipped, no supported source changes")
    if flags:
        finding(
            flags[0],
            1,
            "policy",
            "Fix modifies protected files.",
            "Separate the reviewed configuration update.",
        )
        finish(False, "Protected file change")
    if not tests:
        finding(
            sources[0], 1, "suite", "Source changed without new or changed tests.", FIX
        )
        finish(False, "Missing regression tests")
    if len(tests) > 20:
        raise ValueError("test file budget")
    kinds = set(map(testfile, tests))
    if ARGS.stage == "install":
        install(base, kinds)
        print("Prepared locked dependencies for offline testing.")
    else:
        verify(base, head, tests, kinds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["install", "verify"])
    parser.add_argument("mode", choices=["fix", "commits"])
    parser.add_argument(
        "--local", action="store_true", help="trusted fixtures only, same UID"
    )
    parser.add_argument("--timeout", type=int, default=30)
    ARGS = parser.parse_args()
    try:
        main()
    except Exception as exc:
        finding(
            ".redfirst/check.py",
            1,
            "controller",
            "Inconclusive " + ARGS.stage + " (" + type(exc).__name__ + ").",
            "Check base policy, dependencies, supported paths and execution limits.",
        )
        finish(False, "Incomplete evidence")
