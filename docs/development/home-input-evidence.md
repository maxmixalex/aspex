# Original Home input acceptance

The completed `home30121-r6` run exercises the optional Home-input protocol in
the original Rev 19148 OS inside the instruction model. It is not a physical
device test and does not yet establish the CAS product's own Home UI flow.
The independent probe returns the literal `1/2` only after its explicit Send
button; it does not evaluate or assign the result.

| Exact input | SHA-256 |
| --- | --- |
| Core 0x30121 AXRT | `5ca7abd45fa5d32f0298cd106bd08b014bb2778f8d7c9bfec96a2db7353fa1be` |
| Home-input probe AXF | `f0d7702d06ecb5e77b8b81a43ac4a203fc2673c83c0751a20af1163974b1c216` |
| Original run report | `b69bdb213f84cab3640220bec31dfc7abc0443232abf534a1afd9c31345e7fc5` |
| Complete uncompressed RSP journal | `4b4caf4930886ca7befb8c95c169237fd56046e608fa1a4bba96083272f9d2aa` |
| Normal-OFF NAND bytes | `30aae363e7bd5733213dabfcd42f41d364cc31cedd525f927ef9264c5ede70aa` |

The run completes 56 planned commands and three independent application/Core
lifecycles. Cold Home initially has an empty input with capacity zero. The
ordinary ALPHA+Apps Shell/application entry path reaches an empty native input
with capacity 32 before capture; no preliminary typing, private buffer writes,
or allocator calls from the Home-input provider are needed. These are different
stages, so the initial zero capacity is not used as the capture-stage capacity.

The first explicit Send captures the exact ASCII text with status 0. Core's
actual allocator release has returned before Bootstrap rechecks the target and
performs the native synchronous copy. The displayed original Home input is
exactly `1/2`, still unevaluated. A second application launch requests the same
text while that input is nonempty: capture returns `AX_E_BUSY` (-11), no second
insertion occurs, and the input remains `1/2`. A third launch cancels without
requesting capture. It preserves the empty input, releases all application,
Shell and Core resources, passes the HID check and completes original SAVE/OFF.
The source checkpoint remains unchanged.

An independent offline audit hashes every calls/events/commands journal, checks
all 1,104,094 RSP sequence numbers, and binds 25 reported Home snapshots to their
actual bounded RSP memory-read responses. It decodes each UTF-16 text, checks the
Bootstrap-owned copy, verifies unchanged state during capture/inspect, and checks
the capture/finish/insert ordering against the actual Core release return. There
is exactly one native insertion, two captures with statuses 0 and -11, and no
capture on cancellation. The independently replayed allocation ledger pairs all
795 observed original allocator requests with releases. At each of the three
Core release returns, the sampled original allocator reports 19 primary free
pages, 67 unlocked pages and 8 locked pages. These are sampled boundaries, not
an inferred allocation guarantee or an unsampled physical peak.

The separate `home-nonhome30121-r1` attempt first reached the original Function
symbolic view. Ordinary ALPHA+Apps entry then changed the native manager to Home
before the probe was asked to Send. Its planned assertion that the target would
remain outside Home failed, and the attempt stopped without sending or normal
OFF. That preserved failure establishes an entry-path behavior, not original-OS
evidence of a non-Home capture rejection. The provider's non-Home rejection
remains covered by its separate ARM boundary fixture. No alternate entry,
private state modification or weaker assertion was used to manufacture that
case.

Earlier Home attempts and their original failures remain separate. In
particular, a dead stack slot eliminated by Core LTO is not evidence of a live
display-restoration owner, and ordinary native navigation may relocate an edit
buffer while preserving its text and user state. The accepted run checks the
exact compiled restoration callback and resource lifetime, requires strict
immutability during capture/inspect, and compares text/cursor/scroll across
ordinary navigation. The private firmware, NAND media and raw journals are not
part of the public repository.
