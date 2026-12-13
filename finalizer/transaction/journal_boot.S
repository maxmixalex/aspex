.syntax unified
.cpu arm926ej-s
.arm
.section .text.ax_fence_entry,"ax",%progbits
.align 3
.global ax_fence_entry
.type ax_fence_entry,%function
ax_fence_entry:
    tst sp, #3
    bne ax_journal_trial_park
    cmp sp, #0x1000
    blo ax_journal_trial_park
    cmp sp, #0x80000
    bhs ax_journal_trial_park
    mov r1, sp
    bic sp, sp, #7
    bl ax_journal_trial_load
.global ax_journal_trial_park
.type ax_journal_trial_park,%function
ax_journal_trial_park:
    b ax_journal_trial_park
.size ax_fence_entry, .-ax_fence_entry
.size ax_journal_trial_park, .-ax_journal_trial_park
.section .note.GNU-stack,"",%progbits
