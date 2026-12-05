/* C-only newlib image. No C++ exceptions or ARM unwind ABI is exported.
 * Init/fini arrays contain ordinary relocated ARM function pointers. */
OUTPUT_FORMAT("elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(axf_app_entry)
PHDRS { code PT_LOAD FLAGS(5); writable PT_LOAD FLAGS(6); }
SECTIONS
{
    . = 0;
    .text : ALIGN(8) { KEEP(*(.text.axf_app_entry)) *(.text .text.*) . = ALIGN(8); } :code
    .rodata (READONLY) : ALIGN(8) { *(.rodata .rodata.*) . = ALIGN(8); } :code
    .data : ALIGN(8) {
        *(.data .data.*)
        . = ALIGN(4);
        __preinit_array_start = .; KEEP(*(.preinit_array)) __preinit_array_end = .;
        __init_array_start = .; KEEP(*(SORT_BY_INIT_PRIORITY(.init_array.*))) KEEP(*(.init_array)) __init_array_end = .;
        __fini_array_start = .; KEEP(*(SORT_BY_INIT_PRIORITY(.fini_array.*))) KEEP(*(.fini_array)) __fini_array_end = .;
        . = ALIGN(8);
    } :writable
    .bss (NOLOAD) : ALIGN(8) { *(.bss .bss.*) *(COMMON) . = ALIGN(8); } :writable
    /DISCARD/ : { *(.comment) *(.note*) *(.ARM.exidx*) *(.ARM.extab*) }
}
