.syntax unified
.cpu arm926ej-s
.thumb
.text
.align 2
.global ax_boot_startup_entry
.type ax_boot_startup_entry, %function
.thumb_func
ax_boot_startup_entry:
    /* Exact Rev19148 primary-thread continuation at 0x13B20C. The original
     * 16-byte startup frame is live; [sp+12] is the stock retry value and
     * R5 is the restored manager. Replay the displaced final-handler load.
     * We replace its first queue dispatch, never a key-driver callback. */
    push {r4, lr}
    /* The original primary thread has a four-byte-aligned SP on observed
     * Rev19148 startup. New AAPCS code still requires eight-byte alignment. */
    mov r4, sp
    mov r0, sp
    movs r3, #7
    bics r0, r3
    mov sp, r0
    ldr r1, [r5, #32]
    ldr r0, =0x91AC
    ldr r0, [r0]
    ldr r2, [r4, #20]
    movs r3, r5
    bl ax_boot_startup_gate
    mov sp, r4
    pop {r4}
    pop {r3}
    mov lr, r3
    /* Preserve stock's scheduler-pointer load at 0x13B216: its own wait
     * loop branches back there, so it must never overlap our jump literal. */
    ldr r3, =0x13B217
    bx r3
.size ax_boot_startup_entry, .-ax_boot_startup_entry
.ltorg
.section .note.GNU-stack,"",%progbits
