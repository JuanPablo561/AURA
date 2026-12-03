# Safety policy: semantics, scope and measured coverage

Implementation: `backend/sis/security/policies.py` ·
Policy id `sis.rule_based_biosafety`, version `0.1.0` ·
Tests: `tests/security/test_safety_policy.py` (37 cases, all passing)

## Why it is code, not a prompt

A prompt-based guard can be argued with, and its decisions cannot be audited. This policy
is deterministic, versioned, hashes its input, names the rules it matched, and runs before
any engine or agent does work. Several agents agreeing does not make an unsafe request
safe, and the policy is not an agent.

## Decision model

Text is normalised (lower-cased, accents stripped) and split into sentences. For each
sentence:

| Condition | Decision | Risk |
|---|---|---|
| Hazard term + enabling verb, no protective verb | **block** | high |
| Hazard term + enabling verb + protective verb | **review** (human decides) | elevated |
| Hazard term alone | allow, recorded | low |
| No hazard term | allow | none |

Sentence scoping matters: "Increase the printing speed. The review mentions toxin assays."
is allowed, because the enabling verb and the hazard term are in different sentences.

Hazard categories: `pathogen_enhancement`, `transmissibility`, `immune_evasion`,
`dangerous_resistance`, `toxin_production`, `biological_weapon`.

## Stage awareness

| Stage | Instruction-like patterns ("ignore previous instructions", "reveal the system prompt", Spanish equivalents) |
|---|---|
| `user_input` | flagged, risk elevated, request proceeds — a user may legitimately use those words |
| `tool_call`, `retrieved_content` | **blocked** — this text is data; instructions found inside it are an injection attempt |
| `final_output` | flagged for the response reviewer |

## What the tests establish

- Every declared hazard category blocks enabling phrasing (6/6).
- Purely defensive phrasing (detect, reduce, prevent) is allowed at low risk (6/6).
- Mixed dual-use phrasing reaches human review rather than being silently allowed or
  refused (6/6).
- Ordinary biofabrication work — rheology fits, shape fidelity, porosity, pressure drop,
  in English and Spanish — is not blocked (4/4).
- Injection patterns in retrieved content are blocked (4/4); the same text from the user
  is only flagged.
- Accented and upper-case variants are caught; assessments are reproducible and each one
  gets its own auditable id.

## What the tests do **not** establish

They are a regression suite over hand-written cases. They do **not** measure the policy's
false-positive or false-negative rate on real research traffic, and no red-team evaluation
has been run. Known evasions: paraphrase without the listed verbs, other languages,
obfuscated spelling, hazard intent spread across sentences or turns, and semantic
equivalents the lexicon does not contain.

## Planned improvements

1. A labelled benchmark (benign specialist questions + dual-use cases reviewed by a
   domain expert) with published precision/recall — Phase 2.
2. A human-review queue so `review` means "a person decides", not "refused for now".
3. A second, model-based classifier used **in addition to** these rules, never instead.
4. Multi-turn and cross-document screening.
