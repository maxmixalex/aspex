# Bounded Program chains

**Experimental format; not an accepted Runtime installation workflow.** The
full Runtime 2.0.3 plus GraphPad chain did not finish uploading in the Rev 19148
model: the original OS reset while importing the eleventh distinct helper,
before the driver was uploaded or run. The first ten source readbacks matched.
The cause has not been established; no physical-device limit follows from this
result. The accepted installation path reuses one bounded Program and executes
each part before replacing its source.

`aspex.program-chain.v1` carries independently built AXRT and AXF packages through
the original HP 39gII Program transport. Its intended workflow uploads small
helper Programs and one driver, then runs the driver from the Program Catalog once.
Each helper calls the existing native BEGIN, PUT and SEAL operations; the driver
calls the helpers in package order and returns the final helper's result.

This is a transport and execution workflow. It does not install the permanent
Bootstrap, provide a remote USB RUN command or establish physical compatibility.
GUI applications still launch from the original Apps Catalog after installation.

## Generate a chain

From a development checkout:

```sh
poetry run python apps/tools/make_installer.py dist/apps/graphpad-1.0.0.axf \
  --chain --name AXSETUP --out dist/graphpad-install
```

The output contains a `.chain.json` manifest, distinct helper `.ppl` files and a
small `.driver.ppl` file. The default helper budget is 2,048 container bytes.
Each PUT carries at most 256 bytes as an ordinary uppercase hexadecimal String.
This bounds each helper's source size; all imported helpers remain resident, so
it does not bound total original-interpreter memory. It is not an AXF file-size
or native-memory limit. Increasing `--part-bytes` requires separate original-OS
acceptance for the resulting source size.

The generator exposes two typed host APIs:

```python
make_chain_sources(
    blob,
    name,
    runtime=False,
    part_bytes=2048,
    helper_prefix="AXP",
    first_helper=1,
)
make_chain_driver(name, parts)
```

`make_chain_sources` returns `parts` and `driver`. Each part retains the existing
`SourcePart` fields: its export name, source text, package digest, part index and
count, expected native calls and expected result. For multiple packages, generate
parts with successive `first_helper` values, concatenate them in installation
order, and call `make_chain_driver` once for the complete list. The desktop
manager's `prepare_packages` implements that composition without an ARM compiler.

## Manifest contract

| Field | Meaning |
| --- | --- |
| `schema` | Exactly `aspex.program-chain.v1`. |
| `program_name` | The driver export name. |
| `part_bytes` | Declared maximum container bytes appended by one helper; a positive multiple of 256. |
| `packages` | Ordered AXRT/AXF identities, byte lengths, versions and application IDs. |
| `parts` | Ordered, contiguous package parts with distinct export names, source filenames, UTF-8 SHA-256, UTF-16 byte lengths and native-call expectations. |
| `driver` | Driver name, ordered helper names, source filename and hashes, flattened native-call expectations and final result. |

Source files must resolve inside the manifest directory. The driver and every
helper have distinct files and names. The driver grammar permits only ordered,
zero-argument helper calls and a final `RETURN(last_helper())`. Extra expressions,
additional exports, native calls in the driver, missing calls, duplicate names
and reordered helpers are rejected.

`emulator.program_stream.validate_chain` reads and validates the entire plan
before starting the model. It verifies the source hashes and exact export names,
reconstructs every package from the authorized PUT literals, validates container
headers and CRCs, and derives the expected native returns independently of the
manifest's declarations. A changed declaration cannot authorize a different
command. The existing `aspex.program-stream.v1` remains the separate mode that
reuses one Program name and runs each part before replacement.

## Original-OS acceptance requirements

The model runner adds `--execute-chain --imports <manifest>` to the same firmware,
seed, model, Bootstrap receipt and Runtime arguments used by `--execute-stream`.
It uploads all helpers first and the driver last, then requires exact F8 source
readback for every Program. Only after all transfers finish does it disconnect
USB and select the driver through ordinary front-panel input.

One Catalog RUN must produce the complete ordered sequence of real native
returns. The observer checks gateway names, native statuses, results, preserved
registers and original Program RUN/evaluation completion. Evidence labels each
helper's native-call interval inside that single driver invocation; it does not
invent a separate front-panel RUN for each helper. Screenshots preserve the
original system's displayed result.

The chain does not replace the driver with a second receipt Program. Package
SEAL operations provide their existing persistence barriers. The runner then
requests normal original-OS OFF/save and observes its actual completion. A new
cold model process must separately establish that the installed Runtime,
application and private data survive restart. Successful source readback or a
returned native command alone is not that cold-start proof.
