ENTRY(ax_fence_entry)
SECTIONS
{
  . = DEFINED(AX_JOURNAL_ENTRY) ? AX_JOURNAL_ENTRY : 0x006b85b0;
  .text : { KEEP(*(.text.ax_fence_entry)) *(.text*) }
  .rodata : ALIGN(8) { *(.rodata*) }
  .data : { *(.data*) }
  .bss : { *(.bss*) *(COMMON) }
  /DISCARD/ : { *(.comment) *(.note*) *(.ARM.attributes) *(.ARM.exidx*) }
  ASSERT(SIZEOF(.data) == 0, "Journal boot loader has no mutable static state")
  ASSERT(SIZEOF(.bss) == 0, "Journal boot loader has no static BSS")
  ASSERT(. <= 0x00700000, "Journal candidate must retain six original coarse tables")
}
