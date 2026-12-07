.syntax unified
.cpu arm926ej-s
.arm
.section .text.ax_fence_entry,"ax",%progbits
.balign 4
.global ax_fence_entry
.type ax_fence_entry,%function
ax_fence_entry:
    mov r1, sp
    mov r2, lr
    tst sp, #3
    bne ax_fence_park
    bic sp, sp, #7
    bl ax_fence_run
.global ax_fence_park
.type ax_fence_park,%function
ax_fence_park:
    b ax_fence_park
.size ax_fence_entry, .-ax_fence_entry
.size ax_fence_park, .-ax_fence_park
.section .note.GNU-stack,"",%progbits
