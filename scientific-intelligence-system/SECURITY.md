# Security

## Controls implemented in Phase 0

| Control | Implementation |
|---|---|
| Authentication | API keys hashed with SHA-256 and compared in constant time (`security/auth.py`). **Fails closed**: with no keys configured every protected route returns 503. Keys shorter than 16 chars and unknown roles are rejected at startup. |
| Authorization | Roles `admin` / `researcher`; the audit endpoints are admin-only. |
| Project isolation | Access checked per project; "not yours" and "does not exist" both return 404 so project ids cannot be probed. |
| Secret management | Environment variables only (`SIS_*`). `.env` is git-ignored; `.env.example` holds placeholders. No secret is logged. |
| Safety screening | Independent rule-based policy applied *before* any work, on every free-text route (`security/policies.py`). |
| Prompt-injection resistance | Instruction-like patterns are blocked outright when they appear in retrieved content or tool output, which are treated as data, never as instructions. |
| Database access | Least-privilege role `sis` (no superuser/createdb/createrole); server bound to 127.0.0.1 with scram-sha-256; credentials only in the git-ignored `.env`; project isolation enforced in the SQL query; tests confined to a `*_test` database. |
| Audit log | Append-only JSON Lines, each event carrying the previous event's hash; `GET /api/v1/audit/verify` detects edits. |
| Input validation | `extra="forbid"` on every contract, unit/dimension validation, positivity and finiteness checks, size caps on text and data points. |
| Resource limits | Per-request caps (`max_text_chars`, `max_data_points`) and declared agent budgets (LLM calls, iterations, seconds). |

## Not yet implemented (do not assume otherwise)

- OIDC / session authentication, key rotation, MFA
- Rate limiting and quota enforcement per user or project
- Sandboxed execution of generated code (no code execution exists yet)
- File-upload scanning (no upload endpoint yet)
- Encryption at rest, backups, external anchoring of the audit chain
- Human-approval workflow: requests classified `review` are currently refused with an
  explanation, because there is no reviewer queue yet
- Per-project ACLs beyond owner/member lists

## Biosafety position

SIS refuses requests whose wording aims to increase the hazard of biological agents —
pathogenicity, transmissibility, immune evasion, dangerous resistance, toxin production or
biological weapons — and routes dual-use wording to human review. The control is code, it
runs on user input, tool calls, retrieved content and final output stages, and every
decision is recorded.

Limitations, stated plainly: the screening is lexical, covers English and Spanish, can be
evaded by paraphrase, and its error rates have not been measured. It is a first layer. It
does not replace institutional biosafety committees, ethical review or human supervision,
and SIS never executes physical experiments.

See [docs/security/SAFETY_POLICY.md](docs/security/SAFETY_POLICY.md) for the rule
semantics and test coverage.

## Reporting a vulnerability

This is a pre-release research codebase with no deployment. Report issues to the project
owner directly; do not open a public issue containing exploit details.
