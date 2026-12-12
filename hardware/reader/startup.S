.syntax unified
.cpu arm926ej-s
.arm
.section .text.start,"ax",%progbits
.global _start
.type _start,%function
_start:
    mov r0, #0xd3
    msr cpsr_c, r0
    /* Refuse an MMU/D-cache handoff before any peripheral access. */
    mov r0, #0
    mcr p15, 0, r0, c7, c10, 4
    mrc p15, 0, r1, c1, c0, 0
    tst r1, #5
    bne 2f
    bic r1, r1, #0x1000
    mcr p15, 0, r1, c1, c0, 0
    mcr p15, 0, r0, c7, c5, 0
    mcr p15, 0, r0, c8, c7, 0
    ldr sp, =__stack_top
    ldr r1, =__bss_start
    ldr r2, =__bss_end
1:
    cmp r1, r2
    strlo r0, [r1], #4
    blo 1b
    bl anr_main
2:
    b 2b
.size _start, .-_start
.section .note.GNU-stack,"",%progbits
