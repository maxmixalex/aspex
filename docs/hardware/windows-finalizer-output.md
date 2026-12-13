# Windows finalizer proof output

`finalizer.windows_output.WindowsFeatures` supplies the Windows feature transport
for `finalizer.output_host.read_output`. It opens only an **already-running,
separately admitted** finalizer. There is no live command-line entry, ROM launch,
firmware transfer, NAND read/program/erase or driver installation in this module.
It does not modify or reuse the deployed NAND Reader executable.

The exact private HID collection is `1209:0001`, release `0300`, usage page
`ff00`, usage `1`: feature IDs `1` and `2` each have 1,057 bytes including the ID;
input ID `3` has two bytes; there is no output report. The native parser checks
all value-capability counts, report IDs, usages and field widths. Release `0200`
(the NAND Reader), ROM mode and original-OS HID are rejected. The same physical
USB parent and `pci-usb-location-v2` port-key rules as ReaderV2 bind the endpoint.
The caller must also supply the exact admission object used by `read_output`;
its code, transaction and admission hashes remain separate protocol checks.

Native `HidD_SetFeature` and `HidD_GetFeature` are synchronous. The timeout argument
is enforced by a separate process, rather than passed to an API that lacks it:

1. Spawn one worker that waits at a pipe gate before loading native USB APIs.
2. Assign it to a Windows JobObject with `KILL_ON_JOB_CLOSE`, verify membership,
   and durably record the assignment. Only then release the open gate.
3. The worker owns the actual HID handle and every feature buffer. The parent
   enforces each operation deadline and records the bounded request/reply in
   the existing `EventJournal`, including raw feature replies for diagnostics.
4. A timeout or native/trace error permanently faults the session, terminates
   and joins the worker, and preserves partial evidence. An unresolved worker
   remains owned and cannot produce a success result. There is no command retry.
5. For STOP, return the response to the protocol parser only after the HID
   handle closes and the worker has actually exited with code zero. Thus the
   higher-level output routine cannot publish its STOP receipt after a worker
   timeout or failed close.

The high-level routine performs its own exact INFO validation, two independent
reads of both fixed 1,024-byte outputs, byte/hash comparisons, file fsync and
reopen checks before STOP. A Windows worker completion is evidence about the
host process; it does not by itself prove physical controller detachment,
backup power-loss durability, full uninstall, or permission to flash anything.
Partial output and trace directories must be retained after failure.

For an admitted developer call, create a new trace directory and its
`EventJournal`, construct `WindowsFeatures(pinned_endpoint, journal)`, pass it to
`read_output`, and close it in `finally`. Seal the trace only after the whole
operation succeeds. This is an integration API, not a user-facing authorization
flow. The desktop installer still needs the separately reviewed physical entry,
complete backup, revision compatibility and recovery conditions.

Focused tests are run with:

```sh
python -m unittest tests.test_finalizer_windows_output
```

The native job test runs only on Windows: it starts a pipe-only process, checks
actual job membership, and confirms job close terminates it without opening any
device. It is explicitly skipped on other systems. The remaining tests use fake
native/worker boundaries for profile rejection, gate ordering, timeout, unknown
worker ownership, trace failure and STOP/exit ordering. Those tests are not
Windows-driver or calculator acceptance. They run in the existing desktop CI
matrix; no additional workflow is required.

Windows layouts use fixed 16/32/64-bit ctypes scalars and pointer-sized handles;
Linux's `c_long` is never used as a Windows `LONG`. The job layout matches the
existing C# Reader supervisor. The HID calls follow Microsoft's
[SetFeature](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidsdi/nf-hidsdi-hidd_setfeature)
and [GetFeature](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/hidsdi/nf-hidsdi-hidd_getfeature)
contracts; their Boolean success result does not expose an independent USB byte
count. The fixed capability profile and complete protocol frame validation
remain required.
