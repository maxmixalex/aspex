# Integration-rule stream lifetime

The compact supervisor opens the pinned integration-rule resource lazily and
retains one read-only stream during a rule scan. Consecutive rules use the known
file position. A nonconsecutive rule seeks to its pinned offset. Every rule is
still copied into the engine's bounded caller buffer and checked for its exact
length, terminator and CRC32; the resource size is checked at every open.

The stream state is three ARM words on the active supervisor stack. It adds no
static buffer, heap reservation, shared cache, Runtime service or background
work. The original file provider still owns its ordinary open-file allocation;
that allocation lives longer during the scan. An instruction-level fixture
cannot establish the original allocator's fragmentation or physical timing.

There are three explicit close boundaries:

- A completed transform calls the existing end-of-rules callback with
  `UINT32_MAX`, `NULL`, `0` **before** evaluating the matched result or exporting
  session bindings. A close failure follows the normal evaluator error path,
  preserving the previous serialized bindings.
- A numeric overlay closes the rule stream before loading or publishing its
  executable image. A later rule reopens and seeks as needed. Nested scans can
  therefore close the stream without invalidating any borrowed rule pointers:
  each caller already owns its complete copied rule.
- An interrupted or failed evaluator may unwind over the normal close point.
  The supervisor closes the remaining stream before unloading the engine and
  returning to the UI. Read-only close consumes its token even when it reports
  an error, so the supervisor never closes that token twice.

The stream-lifetime optimization kept the mathematical profile, GC interval,
default 32 KiB engine heap budget, 16 KiB application stack and rule identities.
The later optional 48 KiB workspace uses this same stream policy. The engine
and supervisor are rebuilt together; their pinned resource identities change.

The linked ARM fixture records total and rule-only opens, seeks, reads, bytes,
closes and size queries for each evaluation. In the `integral(sin(x),x)` case,
the prior implementation opens/sizes/seeks/closes the resource 96 times. Stream
reuse needs one open, size and close, no seek, and the same 96 rule reads totaling
6,721 bytes. These are public synthetic file-provider counts, not device time.

Run the bounded checks after a matched build:

```sh
python companions/eigen-cas/compact/check_rule_io.py build/cas-compact
python companions/eigen-cas/compact/check_engine.py build/cas-compact
python companions/eigen-cas/compact/check_phase.py build/cas-compact
python companions/eigen-cas/compact/check_phase.py build/cas-compact --offset 4096
```

The sanitized supervisor contract covers short reads, sequential and repeated
indices, seek and content failures, all close boundaries, and prevention of
numeric publication after close failure. The actual ARM phase contract also
checks rule-resource failures after assigning a candidate binding, cancellation
with an open scan, and heap exhaustion after rule I/O begins. Each path requires
zero retained allocations and files; failed evaluations retain the preceding
session. Host math tests use host `libm` and a larger host allocation budget;
only the ARM phase fixture exercises the actual target modules and 32 KiB budget.
