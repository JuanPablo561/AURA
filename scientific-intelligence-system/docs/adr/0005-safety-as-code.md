# ADR-0005 — Safety screening is code, applied before any work

- **Status:** accepted
- **Date:** 2026-12-03

## Context

The specification requires biosafety controls from the first phase, applying to responses,
tool calls, simulations, agents and optimisation, and warns that agreement among agents is
not evidence of correctness. A "Safety and Governance Agent" implemented as a prompt
persona would be arguable, non-deterministic and unauditable.

## Decision

A deterministic `SafetyPolicy` implementation (`security/policies.py`) with a policy id and
version, applied by the API before any engine runs. It is stage-aware (`user_input`,
`tool_call`, `retrieved_content`, `final_output`), works sentence by sentence, and
distinguishes a hazard mention from a hazard term combined with an enabling verb, routing
mixed dual-use wording to human review. Every assessment is a record with matched rules
and an input hash; every block is written to the audit log. A model-based classifier may
later be added **in addition to** these rules, never instead of them.

## Consequences

Decisions are reproducible, testable and auditable, and cannot be talked out of by input
text. Because it is lexical, it can be evaded by paraphrase and may produce false
positives on legitimate defensive research — mitigated by the review path and documented
in `docs/security/SAFETY_POLICY.md`. Until a reviewer queue exists, `review` means the
request is refused with an explanation, which is a usability cost accepted on purpose.
