ENTRY(ax_fence_entry)
SECTIONS
{
  . = 0x006b85b0;
  .text : {
    KEEP(*(.text.ax_fence_entry))
    *(.text*)
  }
  .rodata : ALIGN(4) { *(.rodata*) }
  .data : { *(.data*) }
  .bss : { *(.bss*) *(COMMON) }
  /DISCARD/ : { *(.comment) *(.note*) *(.ARM.attributes) *(.ARM.exidx*) }
  ASSERT(SIZEOF(.data) == 0, "The diagnostic fence may not contain static mutable data")
  ASSERT(SIZEOF(.bss) == 0, "The diagnostic fence may not contain static BSS")
  ASSERT(. <= 0x006ba000, "The F4 diagnostic fence exceeds its single extra pager page")
}
