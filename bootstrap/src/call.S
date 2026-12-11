#include "stock_assembly_profile.h"
.syntax unified
.cpu arm926ej-s
.text
.arm
.align 2
.global ax_boot_call
.type ax_boot_call,%function
ax_boot_call:
    stmdb sp!,{r4,lr}
    mov r4,sp
    bic sp,sp,#7
    mov r12,r0
    mov r0,r1
    mov r1,r2
    blx r12
    mov sp,r4
    ldmia sp!,{r4,lr}
    bx lr
.size ax_boot_call,.-ax_boot_call

.section .text.ax_catalog_is_builtin,"ax",%progbits
.thumb
.align 1
.global ax_catalog_is_builtin
.type ax_catalog_is_builtin,%function
.thumb_func
ax_catalog_is_builtin:
    @ App.meta.type is at +0x48. Native apps are never stock built-ins,
    @ even when their user-visible name matches a localized stock suffix.
    ldr r3,[r0,#0x48]
    cmp r3,#15
    bne .Lstock_builtin
    movs r0,#0
    bx lr
.Lstock_builtin:
    @ Replay the exact Rev19148 prologue replaced at 0x10c2d2.
    push {r4,lr}
    adds r4,r0,#0
    ldr r3,[r4,#0x68]
    ldr r0,[r3,#4]
    lsls r3,r0,#8
    @ Preserve r0-r3, LR, SP and the replayed flags at the continuation.
    @ r12 is an AAPCS call scratch; no BL changes the caller's return state.
    push {r0}
    ldr r0,.Lstock_builtin_resume
    mov r12,r0
    pop {r0}
    bx r12
.align 2
.Lstock_builtin_resume:
    .word AX_ASM_BUILTIN_RESUME
.size ax_catalog_is_builtin,.-ax_catalog_is_builtin
.section .note.GNU-stack,"",%progbits
