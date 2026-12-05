ENTRY(aspex_identifier_entry)
SECTIONS {
 . = 0x006B85B0;
 .text : { *(.text.aspex_entries) *(.text*) }
 .rodata ALIGN(4) : { *(.rodata*) }
 .data ALIGN(4) : { *(.data*) }
 .bss ALIGN(4) : { *(.bss*) *(COMMON) }
 ASSERT(SIZEOF(.data)==0 && SIZEOF(.bss)==0, "Core must be immutable")
 ASSERT(. <= 0x00700000, "Core exceeds existing six paged regions")
 /DISCARD/ : { *(.comment) *(.note*) *(.ARM.exidx*) *(.ARM.extab*) }
}
