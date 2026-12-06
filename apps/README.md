# Independent applications and installers

An Aspex application has a standalone `.axf` executable. GUI applications also
build a complete original App `.axapp` containing that executable and initial
workspace data. Both are compiled without the
Runtime, bootstrap or original firmware as link inputs. Installing a new app or
updating an existing app does not rebuild firmware. The Runtime itself is a
separately built `.axrt` module managed by the stable bootstrap.

The SDK supports either an explicit `axf_app_entry` using the public ABI, or a
standard `int main(void)` application linked with the SDK's newlib port. See
[`sdk/README.md`](../sdk/README.md) for the C-library contract and limitations,
[`services/README.md`](../services/README.md) for OS services, and
[`runtime/FORMAT.md`](../runtime/FORMAT.md) for metadata and transactions.

## Build

Install the pinned toolchain with `toolchain/install.py` and the Poetry-locked
Python dependencies. The toolchain manifest includes newlib's target library package,
not only its headers. From the repository root:

```sh
poetry sync
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run python apps/build.py --out build/apps --dist dist/apps
```

`apps/build.py` also accepts `--toolchain-prefix /path/to/arm-none-eabi-`,
`--newlib-dir /path/containing/libc.a`, and `--newlib-include /path/to/headers`.
A custom manifest's source paths are relative to that manifest, so an application
can live outside the repository. The build report contains source, compiler,
ELF, package and linked-library hashes and confirms `core_link_inputs: []`.

A manifest contains top-level `abi`, `min_core`, and `apps`. Each app has
`artifact`, `source` (or `sources`), `name`, `app_id`, `app_version`,
`capabilities`, `stack_bytes`, and `heap_bytes: 0`. AXF v2 presentation fields are
`display_name`, `description`, `entry_kind` (`gui` or `legacy`), and optional
`icon: {width, height, format: 1, data_hex}` or a PNG source through the
[icon manifest](../docs/development/icons.md). Set `standard_c: true` for an
`int main(void)` application; otherwise define `axf_app_entry` yourself.

GUI applications receive no PPL arguments. Legacy examples still accept the
existing two borrowed original numeric objects through `ASPEX(id, x, y)`.
An application's u32 ID is its persistent identity; changing its display name
does not create another identity. Versions must increase for an update.

## Examples

| Artifact | ID | Entry | Purpose |
|---|---:|---|---|
| `aspexnum-1.0.0` / `aspexnum-1.1.0` | 1 | Legacy | Separate app update; integer vs original numeric addition |
| `aspexgfx-1.0.0` | 2 | Legacy | Pixel/line services and original key wait |
| `aspexstore-1.0.1` | 3 | Legacy | Persistent private-slot read/write; explicit ABI 1.3 prefix |
| `aspexclean-1.0.1` | 4 | Legacy | Cleanup after normal/error return; explicit ABI 1.3 prefix |
| `graphpad-1.0.0` | 5 | GUI | Persistent pixel sketch sheet, drawing/erasing, undo and saves |
| `standard-c-1.1.1` | 6 | GUI | Standard C, random access, three file namespaces, persistence and allocation failure recovery; ABI 1.6 |
| `hello-world-1.0.1` | 7 | GUI | Small graphical standard-C application; ABI 1.4 |
| `tally-1.0.2` | 8 | GUI | Shared application and independent workspace counters; ABI 1.5 |
| `aspex-files-1.0.2` | 9 | GUI | Calculator file browser, USB exchange and package installation; ABI 1.6 |

The command above writes each `.axf` to `dist/apps/` and its independently linked
`.elf` to `build/apps/`, and a `.axapp` beside each GUI AXF. The default manifest
builds ten executables, including
the two versions of app ID 1. The GraphPad 1.0.1 metadata-update example below
is a separate packaging step, so it does not appear in the default build list.

GraphPad uses the original arrow keys and its displayed function-key actions.
Its application data is independent of its package version.

Standard C 1.1.1 retains the allocation/sorting/formatting example, then checks
`w+`, `r+`, `a+`, seeks, zero-filled gaps and append behavior in the shared and `workspace:`
namespaces. Separate append-only run counters show persistence across launches
and cold boots. It exercises a representable allocation failure and a failed
`realloc`, verifies the previous allocation, and continues with normal file I/O.
The original 1.0.0 binary remains useful for ABI 1.4 regression; its successful
application result was 21. The current version displays each result and returns a
failure bit mask, zero when every row passes.

Standard C 1.1.1 and Files 1.0.2 use the corrected newlib adapter for binary
stdio modes such as `rb` and `w+b`. The adapter accepts newlib's `O_BINARY`
flag before dispatching to the file services and still rejects unsupported
flags. Standard C also recognizes ASCII case variants of `sdk.txt` returned
by FAT directory enumeration; its resource content and length checks remain exact.

For the external-resource row, copy `sdk.txt` into the exchange volume's `Inbox`
using USB file transfer. Its exact UTF-8/ASCII content is the following line
with one LF newline, 35 bytes in total:

```text
Aspex standard C external resource
```

The example discovers the file using `aspex_opendir`/`aspex_readdir`, then reads
and seeks through `fopen("exchange:/Inbox/sdk.txt", "rb")`. It only reads this
external resource. **F1** repeats the checks and increments the two private
counters; **F6** or **ON/C** exits. A missing exchange volume or resource leaves
the resource row incomplete without preventing the private-file checks.

Hello World exits with **F6** or **ON/C**. Tally uses **F1** for the shared count,
**F2** for the selected workspace count, **F5** to save both and **F6** or
**ON/C** to exit. Its 1.0.2 build uses the current C adapter and checks only its
declared ABI 1.5 prefix; storage semantics remain unchanged. See the
[workspace storage contract](../docs/development/workspace-storage.md).

## Install and launch

For a compatible platform with Aspex Files, copy the complete GUI `.axapp` or
standalone `.axf` to `Inbox` through USB file transfer. Safely eject the disk,
return to Files, review the package and confirm installation. The original
Apps Catalog launches GUI applications directly. An original App transfer
also carries the complete code and workspace; first START installs the code
when necessary. See [Files](../docs/user/files.md) and
[native App distribution](../docs/development/native-app-distribution.md).
Windows Connectivity Kit does not provide an App-file import command.

An update retains existing workspaces, names, Notes, linked Programs and
settings for the same application identity. Files can retry Catalog repair
after an identical package has already committed; different contents at the
same version are rejected. Raise the application version whenever changed
source, SDK or linking produces different executable bytes.

### Compatibility transport

The optional host installer generator turns a complete AXF into ordinary HP Program
source. Use a sequential stream for packages that should not occupy the
original Program heap in full. Each small carrier has the same owned name:

```sh
poetry run python apps/tools/make_installer.py dist/apps/graphpad-1.0.0.axf \
  --stream --name AXCHUNK --out dist/installers
```

The generated `.stream.json` describes the package identity, source hashes and
expected native command results. The USB importer's explicit `--execute-stream`
mode reconstructs and verifies the complete AXF/AXRT before starting. It imports
one carrier, checks exact F8 source readback, disconnects USB and selects that
Program in the original Program Catalog. It verifies the selected name and
source before pressing RUN through ordinary front-panel input. It checks
every actual native return and waits for the original Program RUN to finish
before replacing the same Program with the next carrier. Default USB import
only transfers source and does not run it. See the complete invocation in
[`emulator/usb-model/README.md`](../emulator/usb-model/README.md).

The default 2,048 container bytes per carrier controls temporary interpreter
memory, not native package size. Loading all carrier sources at once defeats
that purpose. The older single-Program and u16 encodings remain explicit
compatibility options for suitable small packages.

F7 uses the original Program parser and registers EXPORT definitions on
success. Its USB acknowledgement and F8 readback can also succeed after a
parser error, so neither alone proves a callable installer. A normal Program
Catalog **EDIT → CHECK** exposes source errors when diagnosis is needed; it is
not required for every successful USB import.

A successful SEAL creates or updates the manager record and synchronizes the
original Apps Catalog. Start a GUI application from its Apps entry. Installing
the package does not itself execute the ARM application. Normal original-OS
OFF/save followed by a new cold process separately verifies persistence.

Same or older application versions are deliberately rejected by SEAL with
`AXL_E_VERSION` (-13). Re-running an identical installer is not reported as an
idempotent successful update. Use a newer version, or explicitly remove and
reinstall when resetting a package is intended.

## Management

`ASPEXCTL(6, id)` disables an app, `ASPEXCTL(7, id)` enables it, and
`ASPEXCTL(3, id)` removes its package. `ASPEXCTL(4, id)` inspects it. The manager
persists these states in paired journals; package removal preserves private
application data. Runtime update/uninstall and restoration of the original
firmware are separate deployment operations described by the integration tools.

With a configured emulator, PC Manager's **Run management operation** performs
the selected action through an original Program and saves the resulting OS
state. Its CLI equivalent accepts `--model CONFIG manage ACTION --app-id ID
--out DIRECTORY`. Physical mode provides **Prepare management Program**, which
only creates local source. The [management guide](../docs/development/management-commands.md)
defines the verified command/result boundary.

There is no configured four-app or 8 KiB package ceiling. The manager extends
its directory and streams package/staging copies; actual filesystem space and
OS heap determine feasibility. The installer cannot guarantee that every u32
representable source or package fits the original interpreter or available
calculator memory. See the format document for transaction failure and retry
semantics.

## Development checks

```sh
poetry run python sdk/check.py --out build/sdk-checks
poetry run python runtime/build.py --apps dist/apps --out build/loader-checks
poetry run python runtime/tools/axf.py verify dist/apps/graphpad-1.0.0.axf
```

These commands validate host ownership/transactions and ARM package construction.
They are not substitutes for installing, launching, returning to the original
UI, and cold-start persistence in the original-OS emulator or a verified device.

## Package an independent update

`graphpad-update.json` is a metadata-only update example for the same independently
built GraphPad ELF. It keeps application ID 5 and changes the version to 1.0.1.
After building the apps above, package it without rebuilding Bootstrap or Runtime:

```sh
poetry run python runtime/tools/axf.py pack \
  build/apps/graphpad-1.0.0.elf dist/apps/graphpad-1.0.1.axf \
  apps/graphpad-update.json
poetry run python runtime/tools/axf.py verify dist/apps/graphpad-1.0.1.axf
```

Install the new AXF with Files or the optional Manager. The original App workspace name and saved page
remain user-owned; the Catalog's package version and description are updated.
An equal or older version is rejected. This manifest does not contain a second
copy of the application source.

The pinned GraphPad ELF and this manifest reproduce a 3,404-byte update package,
SHA-256 `d605fc75b727f19d95477d96f072c2ec628859751d1a09936f37a4dfe3535e5d`.
This verifies the independent packing example; the original-OS installation
and saved-page checks are recorded in [2.1.0 acceptance](../docs/acceptance/2.1.0.md).
