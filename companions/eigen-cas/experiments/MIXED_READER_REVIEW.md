# Explicit mixed ARMv5TEJ reader review

`read_arm_image(..., instruction_set="arm-thumb-v5tej")` is an explicit build-tool
profile. Omitting the keyword preserves the ARM-only reader. Runtime and Bootstrap
build options, container ABI, loader code and compiler defaults remain unchanged.
The later [experimental AXF gate](MIXED_AXF_REVIEW.md) forwards an explicit
`pack_elf(..., instruction_set="arm-thumb-v5tej")` keyword. Neither the standard
packer CLI nor any ordinary product builder opts into this profile.

The opt-in profile requires:

- Explicit ARMv5TEJ and Thumb-1 attributes, an ARM entry, valid local `$a/$t/$d`
  mappings, matching function address tags/alignment, and internal function ranges.
- Existing absolute/relative relocation forms plus Thumb-1 `R_ARM_THM_CALL`.
  Thumb-2 attributes, unsupported relocation kinds and unknown mapping modes fail.
- Correct instruction/mapping spans for relocated ARM branches, Thumb BL/BLX,
  V4BX, and in-text data relocations. A decoded call must resolve to its named
  internal function or an exact recognized interworking veneer for that function.
- Exactly the measured GNU ld ARM-to-Thumb `ldr ip,[pc]; bx ip; target` shape
  (12 bytes) and Thumb-to-ARM `bx pc; b .-2; ARM b target` shape (8 bytes), including
  symbol suffix/prefix, mapping boundaries, target mode and target function symbol.
  Other veneer shapes are rejected when they intervene in a relocated call.
- Missing ARM-to-Thumb literal relocation sites are added to the normal absolute
  relocation list after validation, without duplicates or conflicting relocation
  types. The reader reports these sites separately for audit.

This is a stricter compiler-output profile, not a general linker or instruction
sandbox. It does not infer relocations for arbitrary numeric constants/handwritten
assembly, decode every non-relocation-bearing instruction, support arbitrary
long-branch/PIC veneers, permit external imports, or provide executable paging.
As in the existing ARM reader, explicitly encoded firmware-address constants are
not relocation records. Cache synchronization, stock-OS execution and memory
capacity remain separate Runtime/integration obligations.

Validation completed with ARM GCC 14.2 and Unicorn 2.1.4 explicitly selecting
`UC_CPU_ARM_926`:

- Eight focused tests cover both ld veneer and `--use-blx` direct-call output,
  both call directions, a tagged function-pointer call and data relocation at
  two nonzero bases, plus AAPCS stack/r4 preservation.
- Rejection tests cover unknown profile/mapping/Thumb-2 attributes, incorrect
  function tags, unsupported relocations, broken Thumb-call encoding, altered
  veneer opcodes/extent/target/name, and invalid Thumb-to-ARM padding/branch target.
- The default reader and standard AXF packer still reject mixed input. The pure
  ARM fixture has identical reader results in both modes (apart from explicit
  profile audit fields). Both real ARM CAS ELFs also produce byte-identical default
  reader output compared with the preserved prior reader.
- All 16 existing ARM archive-producer regression tests pass with the unchanged
  default profile.
- The real mixed CAS engine fixture passes through the new reader at bases
  0x01000000 and 0x01800000 on ARM926: 19 features, the fixture's 64 injected OOM
  positions, typed session replay, zero engine/scope live allocation, and all ten
  added veneer literal sites. The report is `reader-arm926-20261207.json`.

Run the focused gate with the installed compiler on PATH, or set `ASPEX_ARM_CC`:

```sh
python -m unittest tests.test_arm_mixed -v
python companions/eigen-cas/experiments/check_mixed_reader.py \
  --elf /path/to/prime-gap-thumb/eigen-cas-source/eigenmath-port/build-arm/cas-contract.elf \
  --out /path/to/reader-arm926.json
```

The native C gate also invokes the focused test. Optional profile acceptance is
reviewable independently of changing any product build. The measured CAS fixed
image remains too large for the established ordinary heap path; this patch does
not alter that conclusion.

The follow-up adds a ninth focused test for explicit AXF packaging, relocation
round-trip and execution at two nonzero bases. The eight reader tests and their
original evidence above remain valid; the follow-up does not broaden the accepted
instruction, mapping or veneer patterns.
