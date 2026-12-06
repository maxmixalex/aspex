/* Runtime modules use the same ARM relocation contract as independent apps. */
OUTPUT_FORMAT("elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(ax_runtime_dispatch)
PHDRS { code PT_LOAD FLAGS(5); writable PT_LOAD FLAGS(6); }
SECTIONS
{
    . = 0;
    .text : ALIGN(8) { KEEP(*(.text.ax_runtime_dispatch)) *(.text .text.*) . = ALIGN(8); } :code
    .rodata (READONLY) : ALIGN(8) { *(.rodata .rodata.*) . = ALIGN(8); } :code
    .data : ALIGN(8) { *(.data .data.*) . = ALIGN(8); } :writable
    .bss (NOLOAD) : ALIGN(8) { *(.bss .bss.*) *(COMMON) . = ALIGN(8); } :writable
    /DISCARD/ : { *(.comment) *(.note*) *(.ARM.exidx*) *(.ARM.extab*) }
}
