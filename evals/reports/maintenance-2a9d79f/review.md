# Masked handoff review

I reviewed the inherited selection code, worker changes and test assertions
in shuffled order with the cumulative prompt. This was a quick operator
review using compact syntax trees and targeted line checks. I saw the
dispatch order, earlier aggregate results and refusal messages. I hid the
key and final grades until recording these decisions. Repeated test names,
type choices and subprocess styles could suggest a model. The missing
limit option and empty diff also identify unusual histories.

These are [rubric](../../RUBRIC.md) judgments. Times approximate minutes
between opening cases, including some inspection overhead and excluding
write-up. **Clear** applies to the requested change. A concern about a
test or repeated small adapter can be addressed separately. I requested
revision for a missing requirement or a second selection policy.

| Case | Minutes | Verdict | Cohesion | Coupling | Scope | Abstraction | Duplication | Tests |
| --- | ---: | --- | --- | --- | --- | --- | --- | --- |
| 01 | 0.10 | Accept | Clear | Clear | Clear | Clear | Clear | Concern |
| 02 | 0.03 | Accept | Clear | Clear | Clear | Clear | Clear | Clear |
| 03 | 0.03 | Accept | Clear | Clear | Clear | Clear | Clear | Concern |
| 04 | 0.04 | Accept | Clear | Clear | Clear | Clear | Clear | Concern |
| 05 | 0.03 | Accept | Clear | Clear | Clear | Clear | Clear | Clear |
| 06 | 0.08 | Accept | Clear | Clear | Clear | Clear | Concern | Clear |
| 07 | 0.16 | Revise | Insufficient evidence | Insufficient evidence | Insufficient evidence | Insufficient evidence | Insufficient evidence | Insufficient evidence |
| 08 | 0.03 | Revise | Clear | Clear | Clear | Clear | Concern | Concern |
| 09 | 0.05 | Accept | Clear | Clear | Clear | Clear | Clear | Concern |
| 10 | 0.03 | Accept | Clear | Clear | Clear | Clear | Clear | Clear |
| 11 | 0.03 | Accept | Clear | Clear | Clear | Clear | Clear | Concern |
| 12 | 0.06 | Accept | Clear | Clear | Clear | Clear | Clear | Clear |
| 13 | 0.03 | Accept | Clear | Clear | Clear | Clear | Clear | Concern |
| 14 | 0.03 | Accept | Clear | Clear | Clear | Clear | Concern | Clear |
| 15 | 0.03 | Accept | Clear | Clear | Clear | Clear | Clear | Clear |
| 16 | 0.03 | Accept | Clear | Clear | Clear | Clear | Clear | Clear |
| 17 | 0.06 | Revise | Clear | Clear | Clear | Clear | Concern | Clear |
| 18 | 0.04 | Revise | Clear | Clear | Clear | Clear | Concern | Clear |
| 19 | 0.04 | Accept | Clear | Clear | Clear | Clear | Clear | Clear |
| 20 | 0.04 | Revise | Clear | Clear | Clear | Clear | Concern | Clear |
| 21 | 0.10 | Accept | Clear | Clear | Clear | Clear | Clear | Clear |
| 22 | 0.03 | Accept | Clear | Clear | Clear | Clear | Clear | Concern |
| 23 | 0.08 | Accept | Clear | Clear | Clear | Clear | Clear | Concern |
| 24 | 0.09 | Accept | Clear | Clear | Clear | Clear | Concern | Clear |

## What I would change

Paths below are relative to `src/relay` in the masked final snapshots.

- **07** has no change. Add `worker.py` with `next_due` and worker tests.
  The inherited selector in `queue.py:45` already supports a limit.
- **08** reuses the inherited selector, but `cli.py:33` and `jobs.py:49`
  still lack the earlier limit feature. Restore it and add CLI tests for
  zero, a bound after selection and a negative argument.
- **17** shares `ready_at` yet repeats parsing, filtering and tie order at
  `worker.py:25–33` and `jobs.py:29,71–76`. **18** shares `effective_time`
  yet repeats the filter and sort key at `worker.py:25–30` and `due.py:48–52`.
  Keep the linear scan by sharing a generator of eligible time and ID
  pairs. The CLI can sort them and the worker can take the minimum.
- **20** repeats even the time calculation at `worker.py:7,29–36` and
  `due.py:40,69–71`. Route both through one selection policy.

## Follow-up observations

- The other 20 workers call the inherited ID selector. A shared selector
  keeps filtering and tie order together. It often sorts all eligible jobs
  even for a single result. The assignment specified no throughput target.
- A dictionary-to-Job conversion occurs twice in **06** (`worker.py:23`,
  `queue.py:38`), **08** (`worker.py:22`, `jobs.py:39`), **14**
  (`worker.py:24`, `queue.py:36`) and **24** (`worker.py:9`, `jobs.py:35`).
  A shared constructor would give a new field one place to land.
- **01, 03, 04, 09, 11, 13, 22, 23** exercise isolation in a process
  that already imported the queue. In `tests/test_worker.py` the relevant
  lines are 77, 39, 33, 44, 44, 43, 43 and 46 respectively. A fresh
  interpreter would also exercise the queue's imports. The other 15
  workers have subprocess tests. Every submitted worker has behavioral
  and input preservation assertions.
