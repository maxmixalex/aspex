.syntax unified
.cpu arm926ej-s
.thumb
.text
.align 2
.global ax_catalog_send_entry
.type ax_catalog_send_entry, %function
.thumb_func
ax_catalog_send_entry:
    /* The ten-byte stock entry veneer saves its live fourth argument
     * before using r3 for the absolute branch. Restore the caller's ABI. */
    pop {r3}
    push {r4, lr}
    bl ax_catalog_send
    pop {r4, pc}
.size ax_catalog_send_entry, .-ax_catalog_send_entry

.align 2
.global ax_catalog_receive_entry
.type ax_catalog_receive_entry, %function
.thumb_func
ax_catalog_receive_entry:
    pop {r3}
    push {r4, lr}
    sub sp, #8
    /* The original receiver has a fifth timeout argument on the stack.
     * Preserve both the eight-byte call alignment and that argument. */
    ldr r4, [sp, #16]
    str r4, [sp, #0]
    bl ax_catalog_receive
    add sp, #8
    pop {r4, pc}
.size ax_catalog_receive_entry, .-ax_catalog_receive_entry

.align 2
.global ax_catalog_original_receive
.type ax_catalog_original_receive, %function
.thumb_func
ax_catalog_original_receive:
    /* Replay 0x1401a6..0x1401af, including its PC-relative manager literal.
     * The next original instruction replaces R0 before using its value. */
    push {r4, r5, r6, r7, lr}
    sub sp, #136
    adds r4, r0, #0
    adds r5, r1, #0
    ldr r6, =0x91a4
    ldr r0, =0x1401b1
    bx r0
.size ax_catalog_original_receive, .-ax_catalog_original_receive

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
    ldr r3, =0x141481
    bx r3
.size ax_catalog_view_allocate_entry, .-ax_catalog_view_allocate_entry

.align 2
.global ax_catalog_original_send
.type ax_catalog_original_send, %function
.thumb_func
ax_catalog_original_send:
    /* Replay 0x13f412..0x13f41b exactly. The next original instruction
     * overwrites r0, while r3 still supplies the caller's transfer flags. */
    push {r4, r5, r6, r7, lr}
    sub sp, #36
    adds r7, r0, #0
    adds r4, r1, #0
    str r2, [sp, #32]
    ldr r0, =0x13f41d
    bx r0
.size ax_catalog_original_send, .-ax_catalog_original_send
.ltorg
.section .note.GNU-stack,"",%progbits
