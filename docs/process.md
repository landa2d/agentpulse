# How this project was built

AgentPulse was built by one person working with AI coding agents, using a spec-driven loop
(the GSD workflow). The planning files are not part of this repository, with one
exception. **One complete phase is included as a sample:**
[`process-sample/28-layer-1-deterministic-gate/`](process-sample/28-layer-1-deterministic-gate/).
That phase built Layer 1 of the evaluation gate described in the README.

## The loop

Every non-trivial change went through the same steps, and each one leaves a file:

| Step | File in the sample | What it holds |
|---|---|---|
| Context | `28-CONTEXT.md` | The decisions already taken (`D-01…`) and what is out of scope |
| Research | `28-RESEARCH.md` | Reading the existing code before designing: what to reuse, what to avoid |
| Plan | `28-0N-PLAN.md` | One plan per wave. Each lists the "must-have truths" the result has to satisfy, the files it touches and how each truth will be checked |
| Execute | `28-0N-SUMMARY.md` | What was actually done, deviations from the plan, commits |
| Verify | `28-VERIFICATION.md` | Each must-have checked against the code and tests, not against the summary |
| Review | `28-REVIEW.md` | Code review findings and their resolution |
| Security / validation | `28-SECURITY.md`, `28-VALIDATION.md` | Threat review of the change and test coverage map |

## What the sample shows

- **Reuse over rebuild.** The gate wraps the existing, calibrated verification engine
  instead of writing a new one (decision D-04). The research file says why.
- **"Unverified" is not "passed".** A network failure while checking a GitHub repository is
  its own state. It is never folded into a pass or into a fabrication (D-01).
- **Purity contracts.** The gate only emits flags. It does not write to the DB, call an
  LLM or change state; all of that is the caller's job (D-05). The tests enforce it.
- **Golden fixtures from real incidents.** Several tests reproduce fabrications that
  happened in real editions (for example a benchmark name that did not exist in any
  source).

## Working rules that shaped the code

- Edit in one place and deploy over SSH. Production is never edited by hand.
- Every design decision made in conversation is written into a document the same day.
  Context from a conversation does not survive the next session.
- Report outcomes faithfully. A failing test is reported as failing, and a skipped step
  as skipped. See `tests/BASELINE.md`: the suite went from 40 failures to 0 by fixing
  out-of-date tests, without changing production code to make a test pass.
