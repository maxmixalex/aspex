#include "stock_assembly_profile.h"
.syntax unified
.cpu arm926ej-s
.thumb
.text
.align 2
.global ax_boot_startup_entry
.type ax_boot_startup_entry, %function
.thumb_func
ax_boot_startup_entry:
    /* Rev19148 0x13B20C. Preserve the stock scheduler back edge at 0x13B216.
     * Frame layout is asserted in maintenance.c. Stock SP may be 4 mod 8. */
    push {r4, r5, r6, lr}
    mov r6, sp
    sub sp, #32
    mov r0, sp
    movs r3, #7
    bics r0, r3
    mov sp, r0
    movs r1, r6
    adds r1, #16
    str r1, [sp, #0]
    str r4, [sp, #4]
    str r5, [sp, #8]
    ldr r1, =0x91AC
    ldr r1, [r1]
    str r1, [sp, #12]
    ldr r1, [r5, #32]
    str r1, [sp, #16]
    ldr r1, [r6, #28]
    str r1, [sp, #20]
    mov r0, sp
    bl ax_boot_startup_prepare
    mov sp, r6
    movs r2, r0
    pop {r4, r5, r6}
    pop {r3}
    mov lr, r3
    cmp r2, #0
    beq .Lordinary_dispatch_done
    /* R4 is dead in the intervening stock instructions. The stack slot is
     * not read until after the second gate, and independently binds ownership.
     * Its original retry value is retained in the owned context. */
    str r2, [sp, #12]
    movs r4, r2
    movs r3, #1
    lsls r3, r3, #31
    orrs r4, r3
    ldr r3, =AX_ASM_STARTUP_SKIP_DISPATCH
    bx r3
.Lordinary_dispatch_done:
    ldr r3, =AX_ASM_STARTUP_DISPATCH_DONE
    bx r3
.size ax_boot_startup_entry, .-ax_boot_startup_entry
.ltorg

.align 2
.global ax_boot_startup_ready_entry
.type ax_boot_startup_ready_entry, %function
.thumb_func
ax_boot_startup_ready_entry:
    /* Rev19148 0x13B25E, after its one OTG_DET creation and before key_wait.
     * Untagged stock R4 takes only the displaced instruction replay. */
    cmp r4, #0
    bpl .Lreplay_key_wait
    push {r4, r5, r6, lr}
    mov r6, sp
    sub sp, #8
    mov r0, sp
    movs r3, #7
    bics r0, r3
    mov sp, r0
    movs r0, r4
    movs r1, r6
    adds r1, #16
    bl ax_boot_startup_enter
    /* enter returns the original R4, or zero on invalid ownership. Never
     * return a tag, even after failed validation or after freeing context. */
    str r0, [r6, #0]
    mov sp, r6
    pop {r4, r5, r6}
    pop {r3}
    mov lr, r3
.Lreplay_key_wait:
    movs r0, #0
    ldr r3, =AX_ASM_KEY_WAIT
    blx r3
    ldr r3, =AX_ASM_STARTUP_KEY_RETURN
    mov lr, r3
    cmp r0, #46
    beq .Lstock_escape
    ldr r3, =AX_ASM_STARTUP_KEY_CONTINUE
    bx r3
.Lstock_escape:
    ldr r3, =AX_ASM_STARTUP_ESCAPE
    bx r3
.size ax_boot_startup_ready_entry, .-ax_boot_startup_ready_entry
.ltorg
.section .note.GNU-stack,"",%progbits
