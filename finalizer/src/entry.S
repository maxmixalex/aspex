.syntax unified
.cpu arm926ej-s
.arm
.section .text.ax_fence_entry,"ax",%progbits
.balign 4
.global ax_fence_entry
.type ax_fence_entry,%function
ax_fence_entry:
    tst sp, #3
    bne ax_fence_park
    cmp sp, #0x1000
    blo ax_fence_park
    cmp sp, #0x80000
    bhs ax_fence_park
    mov r4, r0
    mov r5, sp
    mov r6, lr
    bic sp, sp, #7
    mov r0, r5
    bl ax_fence_allocate
    cmp r0, #0
    beq ax_fence_park
    mov r7, r0
    add sp, r7, #0x5000
    bic sp, sp, #7
    mov r0, r4
    mov r1, r5
    mov r2, r6
    mov r3, r7
    bl ax_fence_run
    cmp r0, #0
    beq ax_fence_park
    /* No callback retains an arena pointer. Leave its stack before raw free;
     * this private status/guard/raw-release pair never publishes a counter. */
    bic sp, r5, #7
    mov r0, r7
    ldr r3, =0xef50f
    blx r3
.global ax_fence_released
ax_fence_released:
    b ax_fence_park
.global ax_fence_park
.type ax_fence_park,%function
ax_fence_park:
    b ax_fence_park
.size ax_fence_entry, .-ax_fence_entry
.size ax_fence_park, .-ax_fence_park
.section .note.GNU-stack,"",%progbits
