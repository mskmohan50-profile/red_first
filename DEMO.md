# RedFirst • three-minute Checkmate demo

## Prepare off the clock

Use Linux, Python 3.12+, pip, Git, Node 22+, npm and chainctl. From the unpacked
project run the following on a trusted machine. The suite creates disposable local
Git repositories. Save the output in advance so registry latency cannot interrupt
the presentation.

```sh
chainctl checks validate .
chainctl checks explain .
python3 fixtures/run.py py jest vitest | tee /tmp/redfirst-demo.log
```

Open the log at the first two tables, the fixture's addition example, the YAML,
and the agent skill. Use the real terminal log. Label this a local replay until a
hosted PR has run.

## 0:00–0:25 • Ask the question

“An agent says it fixed addition. The test suite passes. Would the new test
have caught the original bug? RedFirst asks that question on every fix.”
Show the base function returning a minus b, and the repair returning a plus b.

## 0:25–1:00 • Show the useless test

Point to the first commit on fix/demo. The test expects add(1, 0) to equal 1.
“Both implementations return one. Look at the base column. Two greens mean
this new test cannot protect us.” Show the failed finding with the file, line,
case and suggested repair. Explain why another good test cannot hide this one.

## 1:00–1:35 • Correct only the test

Show the next commit on the same local branch. “Now we ask for add(1, 2).
The old implementation returns minus one. The repair returns three.”
Point to assertion / assertion on base and pass / pass on the PR.
Scroll to the same result for Jest and Vitest. Mention that one mismatched
repeat blocks the fix as flaky.

## 1:35–2:10 • Show an agent getting feedback

Show the skip, import, flood and fake printed summary fixtures. “A broken import
is never proof. Child output stays out of the check log. The controller makes its
decision from structured records and exit codes.” Open the skill. Show how
the agent should return to the reported input before changing production code.

## 2:10–2:45 • Show the trust boundary

Open the resolved checks. “Installation has three allowed registry hosts.
Verification declares no network access. The controller comes from the base
commit. Chainguard reads YAML from the test merge, so reviewers must protect
that YAML and its owners file.” Explain that a deliberately deceptive test
can still lie through the runner. Keep human review of the actual assertion.

## 2:45–3:00 • Close

“RedFirst gives reviewers four observations for each regression. Here is
what broke before, what works now, and which cases still need attention.”
End on the corrected table and the local verification counts.
