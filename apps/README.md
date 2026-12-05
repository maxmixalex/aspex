# Independent applications and installers

An Aspex application is a standalone `.axf` file. It is compiled without the
Runtime, bootstrap or original firmware as link inputs. Installing a new app or
updating an existing app does not rebuild firmware. The Runtime itself is a
separately built `.axrt` module managed by the stable bootstrap.

The SDK supports either an explicit `axf_app_entry` using the public ABI, or a
standard `int main(void)` application linked with the SDK's newlib port. See
[`sdk/README.md`](../sdk/README.md) for the C-library contract and limitations,
[`services/README.md`](../services/README.md) for OS services, and
[`runtime/FORMAT.md`](../runtime/FORMAT.md) for metadata and transactions.

## Build

Install the pinned toolchain with `toolchain/install.py` and the Python
requirements. The toolchain manifest includes newlib's target library package,
not only its headers. From the repository root:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
python apps/build.py --out build/apps --dist dist/apps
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
`icon: {width, height, format: 1, data_hex}`. Set `standard_c: true` for an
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
| `aspexstore-1.0.0` | 3 | Legacy | Persistent private-slot read/write |
| `aspexclean-1.0.0` | 4 | Legacy | Cleanup after normal/error return |
| `graphpad-1.0.0` | 5 | GUI | Persistent pixel sketch sheet, drawing/erasing, undo and saves |
| `standard-c-1.0.0` | 6 | GUI | Standard main, allocation, sorting, formatting, file I/O and exit |

GraphPad uses the original arrow keys and its displayed function-key actions.
Its application data is independent of its package version. The standard-C
example writes and reads `standard-c.txt` inside its own private namespace and
exits with value 21 on success; that is an application result, not a system
process exit code.

## Install and launch

The host installer generator turns a complete AXF into ordinary HP Program
source. Use a sequential stream for packages that should not occupy the
original Program heap in full. Each small carrier has the same owned name:

```sh
python apps/tools/make_installer.py dist/apps/graphpad-1.0.0.axf \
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

There is no configured four-app or 8 KiB package ceiling. The manager extends
its directory and streams package/staging copies; actual filesystem space and
OS heap determine feasibility. The installer cannot guarantee that every u32
representable source or package fits the original interpreter or available
calculator memory. See the format document for transaction failure and retry
semantics.

## Development checks

```sh
python sdk/check.py --out build/sdk-checks
python runtime/build.py --apps dist/apps --out build/loader-checks
python runtime/tools/axf.py verify dist/apps/graphpad-1.0.0.axf
```

These commands validate host ownership/transactions and ARM package construction.
They are not substitutes for installing, launching, returning to the original
UI, and cold-start persistence in the original-OS emulator or a verified device.
