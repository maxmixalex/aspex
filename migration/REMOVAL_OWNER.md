# Removal backend ownership

`ax_removal_owner` wraps the abstract v2 journal backend with one synchronous
physical owner. It is not linked into the diagnostic fence and does not call
an original filesystem or authorize a write. A future original adapter must
still establish exact control-slot identity, a complete storage lease, safe
page/lock ordering and durable sync semantics.

The journal consumes each logical handle with exactly one close attempt. An
original close error may leave the physical descriptor active, so the wrapper
keeps that physical handle and blocks all later open/read/write/sync calls.
It records the first failure and a separate close result. The only permitted
operation after an I/O failure is the one outstanding close; failed close is
never retried by this wrapper. Arena/lease cleanup must also check the retained
physical and unknown-open owners, not just the journal's logical handle count.

A negative open is not generally proof that no descriptor was allocated.
Only the read-open `AX_REMOVAL_E_ABSENT` contract is exempt: the original adapter
must already have proved exact absence and no internal owner before returning
that code. Every other negative open, including ABSENT for a write open, poisons
the wrapper with an unknown owner. There is no reset or resume API. A fresh
wrapper cannot erase the obligations of an older poisoned wrapper.

The wrapper rejects callback reentry, overlapping handles, different handle
arguments, wrong read/write modes, invalid slot numbers and transfers that
cannot fit in a signed byte count. Short reads remain valid for EOF inspection;
negative or oversized reads poison the wrapper. Any nonexact write result and
any failed sync also poison it. `ax_removal_owner_quiescent` covers this object's
callbacks and physical owners only. It does not establish global exclusion,
thread safety, persisted journal correctness or permission to release memory.

`python -m unittest tests.test_removal_owner -v` compiles the real wrapper and
v2 journal with ASan/UBSan, exercises both independently reopened absent slots,
retained negative-open owners, failed close, failed reads followed by close,
short/failed/oversized writes, oversized reads, sync failure and callback
reentry. The synthetic backend deliberately retains an internal descriptor on
negative open and on failed close. These are component contracts, not an
original-system or physical-device test.
