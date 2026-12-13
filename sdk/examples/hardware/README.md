# Hardware observation example

The independent AXF queries optional service 7 version 1, samples the read-only
hardware snapshot, times a bounded integer loop with the hardware microsecond
counter, samples again, and writes `hardware-v1.bin` into its own app namespace.
It returns the elapsed microseconds. Missing services and invalid timer readings
are errors; no assumed frequency or successful placeholder is used. The example
does not configure a clock, voltage, ADC, RTC, interrupt or task.

Build with the ordinary application builder:

```sh
python apps/build.py --manifest sdk/examples/hardware/manifest.json \
  --out build/hardware-probe --dist dist/hardware-probe
```

The 240-byte little-endian record is eight `u32` words followed by two 104-byte
`ax_hardware_snapshot` records. Its prefix is magic `0x31574841` (AHW1), version,
record byte length, start/end/difference in microseconds, checksum and zero.
This evidence is app data, not an implementation of a trustworthy external clock
or physical battery calibration. Snapshot valid bits must be checked individually.
