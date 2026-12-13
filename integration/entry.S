#include "stock_assembly_profile.h"
/* Explicit new registry veneers. ARM C stack boundary aligned to 8 bytes.
 * These are additions to a separately labeled modified-image experiment.
 * They do not replace any of the 327 original command handlers.
 */
.syntax unified
.cpu arm926ej-s
.section .text.aspex_entries,"ax",%progbits
.arm
.align 2
.macro aligned_entry public, implementation
.global \public
.type \public, %function
\public:
    stmdb sp!, {r4, lr}
    mov r4, sp
    bic sp, sp, #7
    bl \implementation
    mov sp, r4
    ldmia sp!, {r4, lr}
    bx lr
.size \public, .-\public
.endm

aligned_entry aspex_identifier_entry, aspex_identifier_lookup
aligned_entry aspex_rebind_entry, aspex_rebind_lookup
aligned_entry aspex_command_entry, aspex_command

.thumb
.align 2
.global original_identifier_prologue
.type original_identifier_prologue, %function
.thumb_func
original_identifier_prologue:
    /* Replay original 0x12F418..0x12F41F; relocated literal value is exact. */
    push {r4, r5, lr}
    adds r5, r0, #0
    ldr r4, =AX_ASM_IDENTIFIER_TABLE
    ldr r1, [r4]
    /* Original next instruction overwrites R0 before use; R1/R4/R5 retained. */
    ldr r0, =AX_ASM_IDENTIFIER_RESUME
    bx r0
.size original_identifier_prologue, .-original_identifier_prologue

.align 2
.global original_rebind_prologue
.type original_rebind_prologue, %function
.thumb_func
original_rebind_prologue:
    /* Replay original 0x12F446..0x12F44F, including its live R3 character. */
    push {r4, r5, lr}
    adds r5, r0, #0
    ldr r4, =AX_ASM_COMMAND_TABLE
    ldr r1, [r4]
    ldrh r3, [r1]
    /* Original 0x12F450 is MOVS R0,#0x13; R3 must not be used for this branch. */
    ldr r0, =AX_ASM_REBIND_RESUME
    bx r0
.size original_rebind_prologue, .-original_rebind_prologue
.ltorg
.section .note.GNU-stack,"",%progbits
