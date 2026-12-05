/* Zero-linked intermediate only. Integrated Core chooses the allocation. */
OUTPUT_FORMAT("elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(axf_app_entry)
PHDRS { code PT_LOAD FLAGS(5); writable PT_LOAD FLAGS(6); }
SECTIONS
{
    . = 0;
    .text : ALIGN(4) { KEEP(*(.text.axf_app_entry)) *(.text .text.*) . = ALIGN(4); } :code
    .rodata (READONLY) : ALIGN(4) { *(.rodata .rodata.*) . = ALIGN(4); } :code
    .data : ALIGN(4) { *(.data .data.*) . = ALIGN(4); } :writable
    .bss (NOLOAD) : ALIGN(4) { *(.bss .bss.*) *(COMMON) . = ALIGN(4); } :writable
    /DISCARD/ : { *(.comment) *(.note*) }
}
