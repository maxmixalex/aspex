/* SPDX-License-Identifier: MIT */
/* Independently authored semantic fixture, not original firmware bytes.
 * Read table[pool], return its u16 field at offset20, or0 if absent.
 * Construct the synthetic table address without an embedded firmware literal.
 * Only caller-saved registers change; no memory writes or further calls. */
.syntax unified
.cpu arm926ej-s
.thumb
.text
.align 1
.global ax_test_query_unlocked
.type ax_test_query_unlocked, %function
.thumb_func
ax_test_query_unlocked:
    movs r3, #0x57
    lsls r3, r3, #8
    adds r3, r3, #0xd8
    lsls r0, r0, #2
    ldr r3, [r3, r0]
    cmp r3, #0
    beq absent_descriptor
    ldrh r0, [r3, #20]
    bx lr
absent_descriptor:
    movs r0, #0
    bx lr
.size ax_test_query_unlocked, .-ax_test_query_unlocked
