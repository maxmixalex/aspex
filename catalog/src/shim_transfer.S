#include "stock_assembly_profile.h"
.syntax unified
.cpu arm926ej-s
.thumb
.text
.align 2
.global ax_catalog_view_allocate_entry
.type ax_catalog_view_allocate_entry, %function
.thumb_func
ax_catalog_view_allocate_entry:
    /* Inside the original Apps factory: its saved LR and stack locals are
     * already live. Replace only allocation and restore R4 and the Z flag
     * expected by the original null-allocation branch at 0x141480. */
    bl ax_catalog_view_allocate
    adds r4, r0, #0
    ldr r3, =AX_ASM_CATALOG_ALLOCATE_RESUME
    bx r3
.size ax_catalog_view_allocate_entry, .-ax_catalog_view_allocate_entry
.ltorg
.section .note.GNU-stack,"",%progbits
