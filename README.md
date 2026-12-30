# RedFirst

**Would this test have caught the bug?** RedFirst runs the PR's regression
tests twice on the base source and twice on the proposed result. It reports
per-test evidence in Chainguard Checks for Checkmate Track 2, Keep Your Agent in Check.

| Example | Base runs | PR runs | Outcome |
|---|---|---|---|
| New test expects add(1, 0) = 1 | Pass / pass | Pass / pass | Block. Both addition and subtraction satisfy it. |
| New test expects add(1, 2) = 3 | Assertion / assertion | Pass / pass | Proof. Subtraction returned −1. |
| Same test changes outcome | Assertion / pass | Pass / pass | Block as flaky. |

## Install in three steps

1. **Prepare the trusted base.** Enable Checks on GitHub. From the unpacked
   RedFirst directory copy `.redfirst/` to the target repository root. Copy
   `skills/red-first/` into its agent skills directory if desired. Review and
   land the controller, policy, locks and ownership rules **before** adding
   the workflow. The workflow deliberately fails if the base lacks the
   controller. Python uses the bundled hashed pytest lock. For JS commit a root
   npm v3 package lock with Jest or Vitest as a direct dependency. Reserve the
   untracked path `rf-deps/` for the installation output.
2. **Protect the gate.** Adapt [CODEOWNERS.example](CODEOWNERS.example) with
   your real team and combine it with the active GitHub CODEOWNERS file. Require
   code-owner approval on the target branch, dismiss stale approvals and limit
   bypass rights. Include the owners file itself. Review all changes to these
   paths separately. A file alone does not enforce GitHub approval.
3. **Activate and verify.** Copy `.chainguard/ci.yaml` into a repo without
   Checks or integrate its environment and four checks into the existing layout.
   Do not overwrite existing workflows or mix single-file and directory layouts.
   Run `chainctl checks validate .` and `chainctl checks explain .` from the
   target root. Open an activation PR, review the configuration warning, then
   require the **Chainguard Checks (presubmit)** summary from the Chainguard App.
   Test the failing and passing examples on a separate fix PR before relying on it.

## What runs

The two complementary CEL conditions check for a case-insensitive title prefix
`fix` or a case-sensitive `fix/` head branch. One pair of install and verify
checks runs. In the complementary pair the controller also scans every PR-only
commit subject for the case-insensitive prefix `fix`, including earlier commits.
This preserves commit-only triggers. Titles and branch names stay in CEL.

The active checks appear as `presubmit / ci / fix-install` and
`presubmit / ci / fix-verify`, or their `commits-` equivalents. Require the
summary because the inactive pair is skipped. Non-fixes and changes without
supported source files pass with an explanation. Protected paths still produce
warnings. A source-changing fix that also edits protected paths fails closed.

The base is `CHAINGUARD_BASE_REVISION` (HEAD^1). HEAD^2 identifies the PR
commit for the history scan. Source comparisons use the Checks test merge
(HEAD) so the proposed result includes current base changes. Git blobs are
read directly. New and modified test files are copied onto base unchanged.
Each execution gets a fresh copy of one side. The entire touched file runs
for context. Python AST and a locked Babel parser identify individual new
or modified declarations for scoring. A renamed test counts as new.

| Observation for a selected case | Policy |
|---|---|
| Stable assertion failure or approved bug exception, then two passes | Counts as proof |
| New case passes on base | Blocks even if another case proves the fix |
| Modified case passes on both sides | Warning only, contributes no proof |
| Fails on PR | Blocks |
| Outcomes differ within a side | Blocks as flaky |
| Missing record, collection problem, skip, unexpected exception, timeout or output overflow | Inconclusive, blocks conservatively |
| No test changes, deleted tests alone, or no proof | Blocks |

Each finding includes a file, line, identifier, reason and next action.
File-level findings use line 1 and a suite or policy identifier. The first 50
findings use annotation syntax. The summary shows the first 30 cases.
A test file that fails static parsing receives a collection finding before
execution. The unchanged suite is outside the scope of this gate. Keep normal CI.

## Configuration and compatibility

- **Python** detects `test_*.py` and `*_test.py`. Use standard pytest functions,
  Test classes and stable parameter IDs. The worker disables conftest discovery,
  external plugin autoload and project pytest configuration. Use root imports.
  Base-only `requirements.lock` is optional. Each line must contain a single
  exact pin and one or more SHA-256 hashes. Include all transitive dependencies.
  Only wheels are installed. For example, see [.redfirst/pytest.lock](.redfirst/pytest.lock).
- **JavaScript** detects .test and .spec files and files under `__tests__` with
  JS/TS family extensions. Use literal `test`, `it` and `describe` names.
  Jest uses Node and disables transforms. Vitest uses its own explicit config
  and globals. TypeScript or JSX requiring custom transforms, dynamic cases,
  aliases, browser suites and project setup hooks can be inconclusive.
  When both runners are direct dependencies set `"runner": "jest"` or
  `"runner": "vitest"` in the base policy. One JS runner per repository.
- **Bug exceptions** are off by default. After checking the original report,
  have an owner add an exact test-to-exception mapping to the base policy
  in a separate reviewed change. Use the full framework test name. See the example below.

```json
{
  "exceptions": {
    "test_calc.py::test_bug": "ValueError",
    "calc.test.js::bug": "RangeError"
  }
}
```

  Never approve a generic exception as a shortcut. JS classification uses
  structured matcher details and the first exception class in the framework's
  failure record. Review false positives, especially custom matchers or hooks.
- **Bounds** default to 30 seconds per file per attempt, 256 KiB for captured
  output and for a report, 300 seconds per package command, 15 minutes per
  check, 20 changed test files, 100 declarations per file, 200 scored cases,
  20,000 Git entries and 128 MiB per source tree. Oversize inputs fail.
  The compressed dependency bundle must fit below 64 MiB. Versioned OS packages
  are admission-resolved. Validate package availability in your organization.
- Source includes .py and JS/TS family files outside recognized test or
  policy paths. Changes to test helpers outside these conventions can count
  as source. Symlinks, submodules, vendored node_modules, non-UTF-8 paths,
  private registries, workspace links and native packages requiring install
  scripts are unsupported. Fix locked dependencies separately before the fix.

## Threat model

Treat all PR-controlled bytes as untrusted. The workflow asks for no identity,
token or secret. Never commit sensitive material or provide credentials to
these jobs. The installer copies only trusted base manifests to temporary
directories. npm requires SHA-512 registry entries and runs with scripts,
audit and funding disabled. pip requires SHA-256 pins and skips source builds.
Only pypi.org, files.pythonhosted.org and registry.npmjs.org are allowed
during installation. Both package ecosystems share that allowlist.
The separate verification VM declares no egress and receives the bundle
as a read-only Checks input.

The YAML loads the controller from the base in isolated Python mode.
Arguments are passed directly, with no shell interpolation of PR data.
The privileged controller runs workers under distinct numeric UIDs with
cleared supplementary groups, no new privileges and an explicit environment.
It refuses normal verification without root in the disposable VM. Each worker
runs in a fresh directory. A parent checks report sizes, file types, case IDs,
statuses and exit codes. Raw stdout and stderr are discarded. Only bounded,
escaped identifiers and fixed messages reach the summary. Treat identifiers
as data even when they look like instructions.

### What remains outside the guarantee

- **The PR can change the YAML that launches RedFirst.** An owner review rule
  protects merging, not execution before review. A malicious workflow can remove
  checks or request other capabilities. Restrict identities and network policy
  at the organization level. Never rely on this gate alone for deployment.
- **The worker can lie.** A test can introspect source, sabotage the framework,
  fabricate a report with a matching exit status or assert an unrelated
  difference. Printed summaries alone cannot pass. Structured reports are
  observations from untrusted code. Review the test and its relation to the bug.
- Separate UIDs protect the parent from ordinary file writes. They provide
  no separate kernel, filesystem namespace or complete descendant containment.
  Tests may read world-readable VM files, cause resource exhaustion or leave
  detached processes until teardown. Timeouts kill the process group. Never
  use this as a general sandbox on a developer machine.
- Two runs reveal some flakes. Equal normalized categories can mask different
  causes. Scanner coverage depends on supported declarations. Shared fixtures,
  dynamic registration, deleted tests, renamed files and custom exception
  formatting need review. A fix author can also omit every fix marker.
  Use broader CI and human review where classification matters.

## Local verification

Only run these authored fixtures on a trusted Linux machine. Windows support is
experimental and untested: it requires `--local` (the fixture runner passes it),
and applies no UID isolation or resource limits. On Windows use
`python fixtures/run.py py jest vitest`. They generate
fresh Git repositories and exercise actual framework processes. Local mode
shares the account and host network and does not simulate Checks isolation.
Use Python 3.12+, pip, Git, Node 22+ and npm. The optional bootstrap test
needs PyYAML. The routing fixture uses cel-python 0.5.0 and PyYAML. The committed hashes cover runtime dependencies. Local development
tools come from your environment.

```sh
chainctl checks validate .
chainctl checks explain .
python3 fixtures/bootstrap.py
python3 fixtures/routing.py
python3 fixtures/run.py py jest vitest
```

The bootstrap fixture runs the four literal YAML scripts against a synthetic
two-parent Git commit with a changed controller. It checks the routing
expressions for complementarity. The routing fixture evaluates the YAML conditions locally with a separate CEL interpreter. Hosted evaluation is still pending.
The main suite exercises test selection, regressions, stable passes, flaky
outcomes, failures, denial of test output spoofing, hostile names and other
guardrails. The fixtures use temporary repos and never push.

For hosted verification, push a useless test to a new fix branch, open a PR,
record the failed run, then push the corrected test to the same branch.
Run `chainctl checks failures .` against the authenticated repository and
review the hosted summary and egress. Do not merge during verification.

[Three-minute demo](DEMO.md) · [Agent skill](skills/red-first/SKILL.md) ·
[Local results](VERIFICATION.md) · [MIT license](LICENSE)

[Checks overview](https://www.chainguard.dev/docs/chainguard/checks),
[configuration](https://www.chainguard.dev/docs/chainguard/checks/configuration),
[example repository](https://github.com/erikaheidi/checks-examples).
