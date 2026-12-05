# Original-OS services and public ABI

`include/aspex.h` is the application-facing ARM ABI. `stock19148.c` binds that
ABI to the verified Rev19148 original operating system; `resources.c` owns
per-invocation memory, file and drawing resources. The Runtime and applications
are independently linked. Applications include the public header and receive
an API table at entry.

## ABI compatibility

The current public ABI is **1.4, 112 bytes on ARM32**. The original ABI 1.2
68-byte prefix and ABI 1.3 104-byte prefix keep their exact field positions.
The two new fields are `file_open_named` and `mem_realloc`. New services have
capability bits; callers must negotiate the required ABI and capabilities.
Applications can pass `api->firmware_revision` to negotiation when they depend
only on the public contract. The adapter still verifies the actual revision and
stock-image anchors; this does not automatically enable another firmware.

| Service group | Contract |
|---|---|
| Original numeric objects | Borrow arguments for the invocation; `numeric_add` returns an original object |
| Time and keys | Original timer units, finite key wait, original key codes |
| Graphics | Borrow validated G0; pixel/line; explicit or automatically managed UI restoration |
| Memory | Scoped allocation, free and realloc using the original OS heap |
| Files | Private app-ID namespaces; read existing or replace/write; scoped handles |

The scope is created on the caller's stack. The immutable Runtime code contains
no mutable resource registry or fixed RAM arena. Tracker nodes are dynamically
allocated from the same original heap. There is no fixed allocation count,
open-file count or 64 KiB application quota. Allocation, open, read, write and
close failures are observable return values. Integer overflow and signed byte-
count representations are still rejected.

## Memory ownership

`mem_alloc(context, bytes)` returns a zero-filled owned buffer or NULL. A zero
request returns NULL at the raw API level. `mem_free` accepts NULL; it rejects
pointers that are not owned by the current scope. `mem_realloc` preserves the
old allocation if a nonzero resize fails, copies the retained prefix on success,
and zero-fills new bytes. Resizing to zero frees the buffer and returns NULL.
The standard-C SDK supplies the C `malloc(0)` behavior separately.

Every still-owned allocation is released after application return, including
application error return. This makes scoped ownership a lifecycle rule, not
memory protection: an invalid native pointer or an overrun can still damage
shared OS memory.

## File ownership and names

`file_open(context, slot, mode)` accepts a u32 slot. Slots 0..255 preserve ABI
1.3's exact `D<8-hex-app-id><2-hex-slot>.dat` names. Larger slots use
`D<8-hex-app-id>_<8-hex-slot>.dat`.

`file_open_named(context, utf8_leaf, mode)` uses `U<8-hex-app-id>_<leaf>`.
It validates UTF-8 and converts Unicode scalar values to UTF-16 for the stock
filesystem. Names are leaves: separators, traversal names, NUL/control bytes,
and reserved filename punctuation are rejected. Length is checked for allocation
representation, then the original filesystem decides whether it accepts it.
Different app IDs receive different prefixes. This is a naming contract in one
address space, not a security sandbox.

`AX_FILE_READ` opens existing content. `AX_FILE_WRITE` replaces the file;
append, seek, directory enumeration and raw OS handles are not public services.
Reads/writes can return partial counts. Positive tokens are never reused within
one scope. Closing removes ownership even when the original close reports an
error; finalization still attempts every remaining resource. In Runtime 2.0.3,
a writable close also invokes the original filesystem/cache and media-mapper
storage barrier, including when scope cleanup closes a forgotten handle. An
empty writable open still requires this barrier because opening it truncates
the file. Read-only closes do not flush storage. Either a close or barrier error
returns `AX_E_IO`; it does not assert that earlier writes were undone.

The barrier is an internal backend callback and does not extend the public ABI.
Its ordering and error propagation have host contracts; actual cold persistence
requires separate original-OS evidence. The original media routine masks some
internal NSSM errors, so its zero return is not a complete physical flash health
guarantee. Removing an app package preserves its private data namespace.

## Graphics and keys

The adapter borrows the original G0 object only after checking its dimensions,
stride and vtable. Pixel and line calls restore the original child-layer field
before returning. `managed_surface(context)` records the borrowed surface;
`managed_redraw` or scope finalization asks the original UI to restore itself.
`redraw` is UI restoration, not a generic framebuffer flush.

The observed Rev19148 front-panel key results are exported as constants:

| Keys | Codes |
|---|---|
| F1..F6 | 0..5 |
| Up, Right, Left, Down | 9, 10, 14, 15 |
| ON/C | 46 |
| Internal event | `0xd2` |
| No key | `0xffffffff` |

`key_wait` currently accepts a finite timeout of 0..30000 in the original
firmware's units. `time_now` is also uncalibrated firmware time. Neither API is
advertised as milliseconds or wall-clock time. Applications must handle internal
and no-key results without treating them as user commands.

## Exact firmware binding

`include/stock19148_profile.h` centralizes the existing stock allocator, cache,
numeric, file, drawing, timer and key addresses, together with the three runtime
fingerprint checks and G0 object constants. Thumb function pointers include bit
zero; data/fingerprint addresses do not. Moving those constants into the profile
header changes no service behavior. The firmware builder verifies full input
identity; the anchors are an additional runtime check, not a substitute for it.

Rev17818 requires its own target ARM firmware sample, relocated service entry
points, object layouts, cache/interrupt behavior and deployment validation.
The public ABI, SDK, package format and ownership model can be reused. No
Rev17818 addresses are invented by this adapter.

## Verification

`python sdk/check.py` builds ASan/UBSan host tests for dynamic resource ownership,
OS-allocation failure, stale tokens, UTF-8 naming, cleanup and C syscall adapters.
`python runtime/build.py` builds ARM loader objects and checks file transactions
with a host backend. Those checks do not execute ARM or emulate original services.
Original-OS application execution is a separate integration acceptance step.
