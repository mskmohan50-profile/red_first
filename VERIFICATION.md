# RedFirst local verification

29 December 2026 • Linux x86-64 • local branch build/redfirst

| Check | Observed result |
|---|---|
| chainctl 0.2.435 checks validate . | Passed in the project and the three fixture repositories |
| chainctl checks explain . | One environment, four presubmit checks, paired inputs and outputs, registry egress on installation only |
| Python 3.12.16 and pytest 8.4.2 | 32/32 fixture expectations met |
| Node 24.24.0, npm 11.21.3 and Jest 30.2.0 | 12/12 fixture expectations met |
| Node 24.24.0, npm 11.21.3 and Vitest 4.0.18 | 12/12 fixture expectations met |
| YAML bootstrap | 4/4 entry points executed the base version on a synthetic two-parent commit |
| CEL predicates using cel-python 0.5.0 | 8/8 routing scenarios passed, including hostile text |
| chainctl checks failures . | Could not query hosted failures. No Chainguard login or default group |
| Live GitHub PR, Checks VM, package admission, UID dropping and actual egress | Pending |

## Regression experiment

Each runner used a fresh local Git repository with its own base and fix/demo
branch. We committed a useless test and then corrected only the test on the
same branch. This exercise used local commits, with no remote or real PR.

| Runner | Base with weak test | PR with weak test | Base with corrected test | PR with corrected test |
|---|---|---|---|---|
| pytest | Pass twice | Pass twice | Assertion twice | Pass twice |
| Jest | Pass twice | Pass twice | Assertion twice | Pass twice |
| Vitest | Pass twice | Pass twice | Assertion twice | Pass twice |

All three controllers exited 1 for the weak test and 0 for the correction.
The expected negative cases count as successful fixture expectations.
[Captured fixture logs](fixtures/results.txt) show both tables and case names.

## Changes made during verification

- The validator rejected scripts and package files inside .chainguard.
  Moving them to .redfirst let the configuration pass validation.
- The first flood case exposed pytest capture hiding a large print. Disabling
  pytest capture exposed the stream to the controller's output budget. The
  fixture then produced the required inconclusive failure.

## Scope

Registry downloads populated local caches first. The fresh repos installed
from cached npm packages and a local wheel directory using the verified
locks. Tests used the explicit trusted-fixture switch with the current UID.
The environment did not permit network namespaces. No live isolation or
branch protection is claimed. Hosted packages target Node 22 and Python 3.13,
which differ from the local runtimes. CLI validation checks syntax and
workflow structure, not package availability or runtime behaviour.
