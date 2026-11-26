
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
