# ADR-007: LunaRoute model provider as a single-use, authority-free `ModelProvider`

- **Status:** Proposed (draft PR; not wired into any runtime path)
- **Date:** 2026-12-03
- **Deciders:** AutoDev maintainers (pending review)
- **Related:** `ADR-001-forgecore-execution.md`, `crates/forge-core/src/policy.rs`, `crates/forge-core/src/action_proposal.rs`

## Context

LunaRoute is a hosted, OpenAI-compatible gateway that is a candidate model backend. Under ADR-001 a model response is untrusted intent: it can propose an `AgentAction`, but policy and `AuthorizationGrant` decide what executes. A provider for a hosted gateway must therefore be unable to widen authority, must not hold credentials or a network client inside the trusted crate, and must be spendable exactly once under an admission that is decided outside ForgeCore.

## Decision

Add `forge_core::lunaroute::LunaRouteProvider<F>`, an implementation of `ModelProvider` with these properties:

- **No authority, no I/O.** It holds no network client, credential, `AuthorizationGrant` or policy type; the transport `F` is injected by a trusted host. A test fails if the production code mentions `AuthorizationGrant`, `PolicyDecision`, `approval_ref`, `effective_risk` or `Capability`.
- **One exact request, one use.** It serves a single pre-admitted `ModelRequest`, matched exactly. The grant is consumed before the transport is called, including when the transport errors or times out. A changed request is refused without spending the grant.
- **Bounded.** Expiry at most 300 s (compared as a `Duration`, not truncated seconds); `max_tokens` in `1..=2048`; one user message or prompt of at most 24 000 bytes; candidate at most 100 000 bytes; the model must appear in the admitted catalog with chat capability.
- **Fail-closed and honest.** `health()` always reports `Unavailable`; nothing here verifies the gateway.
- **Not constructible from outside the crate.** The constructor is `pub(crate)` and carries `#[allow(dead_code)]` because nothing in this PR calls it.

The limits are mirrored by an external, host-side admission gate. Both sides are tested against a shared file, `lunaroute_parity.json`, so one side cannot change a limit alone.

### How a host uses it with `propose_action`

`propose_action` builds its own request (prompt from a private function, `options: None`), but this provider refuses an unbounded request and serves only the request it was admitted for. The host therefore captures the request first, admits it with an output bound added, and runs through an adapter that adds that bound. The tests demonstrate this end to end (capture, admit, bound, propose), including that a hostile `execute` / `risk: low` response still ends as `Deny` or `RequireApproval` with empty capabilities and cannot be proposed twice. If the request varies between capture and use, the provider refuses; it never bypasses. **No production adapter ships in this PR.**

## Alternatives considered

- **Let `propose_action` accept host-supplied bounds.** Cleaner, but it changes trusted code for every provider and needs its own review. Deferred; revisit if the capture step proves unreliable.
- **Give the provider a network client.** Rejected: it would put credentials and I/O inside the trusted crate.

## Consequences

- One new module and one JSON file in `forge-core`; no new dependency (`serde_json` is already used, here only in tests).
- Nothing changes at runtime until a host constructs the provider.
- Admission, key custody and the real transport live outside this repository and are out of scope here.
- Known gap: clippy could not be run by the author on the development device; CI is the first clippy run for this module.
