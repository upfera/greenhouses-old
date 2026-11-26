# ADR 0001: The run lifecycle and its state machine

- Status: accepted
- Date: 2026-11-20

## Context

A run has eleven ordered steps: receive a normalized trigger, resolve the automation and the
role, load and validate versioned configuration, resolve the input snapshot and the execution
policy, acquire the required state or lease, grant only the declared execution-scoped
capabilities, invoke an executor, validate and persist a versioned result artifact, re-read the
work item and validate the result against it, publish through the trusted boundary, then
persist the final state and release the lease.

Every path ends at step 11, including every failure, with two exceptions: a failure in the first step
leaves no record at all, because there is nothing to finalize, and a failure while reading or writing
the finalization itself leaves the record at the last state the store accepted. The set of outcomes
must be named rather than inferred. The state machine is the contract that makes that observable: it
is data, not a narrative, so a test can prove that every disallowed transition is rejected.

## Decision

The lifecycle is a closed state machine in `greenhouses.core.domain.lifecycle`.

`RunState` names each step, in order: `received`, `resolved`, `configured`, `prepared`,
`leased`, `granted`, `executing`, `artifact-persisted`, `validated`, `published`,
`finalized`.

`ALLOWED_TRANSITIONS` is the only source of truth. Each state advances to its successor, or
ends at `finalized`. `finalized` has no outgoing transition, so a finalized run is never
re-entered; a duplicate delivery is a read of the recorded record, not a second run.
`can_transition` asks the question and `require_transition` enforces it, raising
`InvalidTransition` for anything else. The state machine is only ever advanced through
`require_transition`, so an illegal move fails immediately rather than being recorded.

`Finalization` names the terminal outcomes, recorded when the run reaches `finalized`:

| Outcome | Meaning |
| --- | --- |
| `published` | the result was validated and publication succeeded |
| `stale` | the work item moved before publication, or the provider rejected the publication |
| `superseded` | an older trigger arrived after a newer one had already finalized |
| `denied` | the lease was held elsewhere, or a grant was undeclared or mis-scoped |
| `failed` | configuration, the work item, the executor or the result failed the contract |
| `lease-lost` | the lease expired or was taken over before publication |

The runtime maps a failure to an outcome by error type in one place
(`service._ERROR_OUTCOMES`): `LeaseLost` to `lease-lost`, `StaleWorkItem` to `stale`,
`LeaseUnavailable`, `InvalidGrant` and `SecretAccessDenied` to `denied`, and every other
`GreenhousesError` to `failed`. An error that is not a domain error still ends the run as
`failed`, but its message is dropped (`RunService` catches it at the trust boundary and
records only the error's type), because a boundary's exception text is not trustworthy state.

Failure handling is therefore uniform: `try` covers the ordering check and steps 2 to 10, `except`
finalizes, and `finally` releases the lease if one was acquired. A run never leaves a lease held,
whether it published, declined or crashed.

The ordering check sits inside that range on purpose. A store that failed it would otherwise leave a
record that never finalizes: the trigger stays where it is, and every later delivery returns that
unfinished record without a publication ever being attempted. Inside the range, the failure finalizes
`failed`, and a delivery after the store recovers returns that outcome.

`begin` is the one step that stays outside, and it can afford to: when it fails, no record exists.
`run` raises, and a later delivery starts cleanly instead of resuming a half-made record.

`RunRecord` is the observable state of a run: the idempotency key, the trigger, the work item,
the sequence, the current state, the finalization once terminal, a detail string, and the full
history of states. `history` is what "all eleven steps are observable" means in tests.

## Consequences

- A test enumerates all state pairs and proves every disallowed transition raises.
- Every failure path is one code path, so it is hard to add a step that can fail without
  finalizing.
- `finalized` being terminal is what makes duplicate delivery cheap and safe.
- The detail string is deliberately terse: it must never carry a secret value, so unexpected
  errors contribute only their type.

## When the publication succeeds and storing `PUBLISHED` fails

The artifact is with the provider, but the record cannot be advanced to `PUBLISHED`, so the run
finalizes `failed` with the store failure in the detail. A run must not claim a state it failed to
store, and it cannot know whether the store will accept it later.

This is deliberate, and it has a cost worth naming: `failed` beside an artifact that exists is
ambiguous to an operator. The detail carries the store failure, which is the only thing that
distinguishes it from an ordinary failed run.

Idempotency survives. The recorded outcome is `failed`, so a re-delivery returns it without running
the flow again, and the provider is not asked to publish a second time. The guarantee remains **at
most one publication**; what is lost is the ability to read the record as a statement about the
provider.

## When releasing the lease fails

The trace is kept. `_release_quietly` returns the failure and the `finally` appends a `cleanup:` note
to the detail of the stored record, through the same scrubbing as any other detail.

It is kept rather than swallowed because a lease that was never released is the difference between a
clean run and one that left a lock behind, and an operator cannot recover that from anywhere else.
The outcome is untouched: it was decided before the lease was released. Writing the note is best
effort, so a store that refuses it leaves the recorded outcome alone; and a run whose finalization
was never persisted gets no note, because there is no durable record to annotate.

## When the finalization itself cannot be written

Two calls in the failure path read or write the run state: `_current` reads the latest stored record
so the finalization does not drop the state the run entered, and `_finalize` writes it. If either
fails, the run raises, and the record stays at the last state the store accepted — there is nowhere
else to put the outcome, and a store that will not read or write cannot be repaired from inside the
flow.

The exception that leaves `run` is the store's, not the original failure. The original is not lost,
though: Python chains it as `__context__`, so it stays recoverable from a traceback and from
anything that inspects the chain. It is not in the record, because the record is what could not be
written.

A failing redaction is *not* in this group. `_detail` never raises: when it cannot produce a message
it records the type alone, because a detail is diagnostics and the record matters more than the
message. The distinction is who fails — a store that will not accept the outcome loses it either
way, while a redaction that fails has no business costing the outcome.

## The `cleanup:` note is on the stored record, not in the returned one

The note is written in `finally`, after the return value has already been computed, so the record
handed back to the caller predates it. `greenhouses run` prints the returned record, so a CLI reader
does not see the note either.

This is a real gap and it is deliberate rather than unnoticed: the durable record is the one an
operator reconciles against the lease store, and it carries the note; making the returned copy carry
it too would mean rewriting the return path of the flow to produce the record after cleanup. Until
that is worth doing, the rule is that the cleanup trace is read from the store, not from the object
the call returned.
