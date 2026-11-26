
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
