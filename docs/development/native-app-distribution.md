# Distributing Aspex 3.0 applications

Distribute an independent `.axf` and any external resource files. The Runtime
loads the selected FAT file directly. There is one original **Aspex** entry;
application files do not each become original App objects. The built-in Shell is
part of the Runtime and is not another AXF dependency.

```sh
poetry run python apps/build.py --out build/apps --dist dist/apps
poetry run python runtime/tools/axf.py verify dist/apps/hello-world-3.0.0.axf
```

The normal manifest produces GraphPad, Standard C, Hello World and Tally at
3.0.0, plus System Information and Bounded Benchmark at 0.1.0.
`--include-test-fixtures` additionally builds legacy numeric/loader fixtures
for repository tests; the public platform bundler excludes these rows. No normal
`.axapp`, `.hpapp`, PPL carrier or installation Program is emitted.

Use the Shell's USB transfer mode, copy AXFs into `/Apps` and resources into
`/Resources`, then safely eject. Select an AXF and press **RUN**. Files in other
supported FAT directories can also run. For Standard C, copy the unchanged
`apps/resources/sdk.txt` to `/Resources/sdk.txt`. Also generate the separate large
resource and copy it to `/Resources/sdk-large.dat`:

```sh
poetry run python apps/generate_resources.py --output build/resources/sdk-large.dat
```

The generator refuses to overwrite a file. Its deterministic 1 MiB + 513 byte
output remains an ordinary resource, separate from the AXF.

Keep the package's app ID stable across updates; it selects
`/Data/<8-digit uppercase hex ID>/`. Moving, renaming or replacing an AXF does
not rename that directory. Choose a new app version for changed published bytes.
The package checksum detects corruption and the loader validates format, ARM
relocations, API requirements and memory declarations; this is not a publisher
signature or a security sandbox for arbitrary native code.

An application update is an ordinary file replacement while the application is
not running. Shell paste/rename refuses an existing destination, so choose a new
filename or deliberately remove the old file after preserving any desired copy.
USB host file replacement has the host filesystem's normal semantics. Native
app data is not deleted merely because its AXF is removed.

Runtime updates use a separate `.axrt` transaction. Review and confirm UPDATE in
Shell; inactive-bank write, readback and journal publication complete before the
new Runtime is selected. Leave and reopen Aspex to activate it. Bootstrap holds
an immutable recovery Runtime independent of public FAT paths and mutable banks.

[Historical 2.x App envelopes](../history/2.x/development/native-app-distribution-2.x.md) document old
`.axapp`/`.hpapp` records and transport behavior for migration analysis. They are
not the normal 3.0 distribution contract. [Deployment](../installation.md) and
[compatibility](../user/compatibility.md) describe the current target boundary.
