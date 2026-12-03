# Contributing

## Workflow for every increment

1. Read `docs/DEVELOPMENT_STATE.md` and `TASKS.md`.
2. State the goal and the acceptance criteria before writing code.
3. Inspect the existing code and its dependencies; reuse the ports in
   `backend/sis/interfaces.py` rather than adding parallel abstractions.
4. Write the tests first when the behaviour is specifiable (scientific code: compare
   against an analytical solution or recover known parameters with a fixed seed).
5. Implement the smallest thing that satisfies the criteria.
6. Run `pytest`, `ruff check .` and `mypy`, and paste the real output in the pull request.
7. Update `CHANGELOG.md`, `TASKS.md`, `docs/DEVELOPMENT_STATE.md` and
   `backend/sis/engines/capabilities.py` in the same change.
8. Record non-obvious decisions as an ADR in `docs/adr/`.

## Non-negotiables

- Do not change a test to make failing code pass. Fix the code, or report the defect.
- Do not weaken `backend/sis/security/`.
- Do not claim a capability that has no executed test behind it.
- Do not add a dependency without saying which phase needs it and why an existing library
  cannot do the job.
- Do not commit secrets, real API keys, patient data or personal data.
- Do not use a language model for deterministic computation.
- Physical quantities carry units and go through the units engine.

## Style

Python 3.12+, 100 columns, ruff (E, F, I, B, UP, SIM), strict mypy, Pydantic v2 models
inheriting `SISModel`, `StrEnum` for enumerations, docstrings that state scope *and* what
is not implemented.

## Review checklist

- [ ] Acceptance criteria met and demonstrated by executed tests
- [ ] Limitations documented in the result contract, not only in prose
- [ ] Errors handled; failures reported rather than swallowed
- [ ] No new cross-module coupling; nothing imports `sis.api`
- [ ] Capability registry, changelog and development state updated
