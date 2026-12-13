.syntax unified
.cpu arm926ej-s
.arm
.section .text.ax_fence_entry,"ax",%progbits
.align 3
.global ax_fence_entry
.type ax_fence_entry,%function
ax_fence_entry:
    tst sp, #3
    bne ax_finalizer_loader_park
    cmp sp, #0x1000
    blo ax_finalizer_loader_park
    cmp sp, #0x80000
    bhs ax_finalizer_loader_park
    mov r1, sp
    bic sp, sp, #7
    bl ax_finalizer_load
.global ax_finalizer_loader_park
.type ax_finalizer_loader_park,%function
ax_finalizer_loader_park:
    b ax_finalizer_loader_park
.size ax_fence_entry, .-ax_fence_entry
.size ax_finalizer_loader_park, .-ax_finalizer_loader_park
.section .note.GNU-stack,"",%progbits
