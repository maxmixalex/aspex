OUTPUT_FORMAT("elf32-littlearm")
OUTPUT_ARCH(arm)
ENTRY(_start)
MEMORY { SRAM (rwx) : ORIGIN = 0x00010000, LENGTH = 0x00010000 }
PHDRS { code PT_LOAD FLAGS(5); data PT_LOAD FLAGS(6); stack PT_GNU_STACK FLAGS(6); }
SECTIONS {
  . = ORIGIN(SRAM);
  .text : { KEEP(*(.text.start)) *(.text .text.*) } > SRAM :code
  .rodata : { *(.rodata .rodata.*) } > SRAM :code
  .data : { *(.data .data.*) } > SRAM :data
  . = ALIGN(4);
  __image_end = .;
  .bss (NOLOAD) : ALIGN(2048) {
    __bss_start = .;
    *(.bss .bss.*) *(COMMON)
    . = ALIGN(4);
    __bss_end = .;
  } > SRAM :data
  __stack_top = ORIGIN(SRAM) + LENGTH(SRAM);
  __stack_bottom = __stack_top - 8192;
  ASSERT(__bss_end <= __stack_bottom, "reader exceeds bounded SRAM region")
  ASSERT(_start == ORIGIN(SRAM), "entry differs from constrained ROM download")
  /DISCARD/ : { *(.comment .note* .ARM.exidx* .ARM.extab* .eh_frame*) }
}
