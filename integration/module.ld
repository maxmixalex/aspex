/* Runtime modules use the same ARM relocation contract as independent apps. */
OUTPUT_FORMAT("elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(ax_runtime_dispatch)
PHDRS { code PT_LOAD FLAGS(5); writable PT_LOAD FLAGS(6); }
SECTIONS
{
    . = 0;
    .text : ALIGN(4) { KEEP(*(.text.ax_runtime_dispatch)) *(.text .text.*) . = ALIGN(4); } :code
    .rodata (READONLY) : ALIGN(4) { *(.rodata .rodata.*) . = ALIGN(4); } :code
    .data : ALIGN(4) { *(.data .data.*) . = ALIGN(4); } :writable
    .bss (NOLOAD) : ALIGN(4) { *(.bss .bss.*) *(COMMON) . = ALIGN(4); } :writable
    /DISCARD/ : { *(.comment) *(.note*) *(.ARM.exidx*) *(.ARM.extab*) }
}
