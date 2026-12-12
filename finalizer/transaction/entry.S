/* Resident transaction entry. The default target is the compile-only purge
 * component. ASPEX_STOCK_JOURNAL_TRIAL selects the explicit model-only journal
 * lifecycle and its fixed native adapter; it never selects a purge operation.
 * The eventual immutable fence owns the allocation, verifies all callback and
 * capsule residency, and retains it after ANY nonzero result. This entry never
 * releases a lease/allocation or resumes the original manager.
 * Arguments are ax_removal_purge_step's four private pointers. */
.syntax unified
.cpu arm926ej-s
.arm
.section .text.ax_runtime_dispatch,"ax",%progbits
.align 3
.global ax_runtime_dispatch
.type ax_runtime_dispatch,%function
ax_runtime_dispatch:
    stmdb sp!, {r4-r11, lr}
    mov r4, sp
    ldr r6, =ax_purge_module_busy
    ldr r7, [r6]
    cmp r7, #0
    bne .Lbusy
    mov r7, #1
    str r7, [r6]
    ldr sp, =ax_purge_stack_top
    ldr r8, =0x41585053
    ldr r7, =ax_purge_stack_guard_low
    str r8, [r7]
    str r8, [r7, #4]
    str r8, [r7, #8]
    str r8, [r7, #12]
    ldr r7, =ax_purge_stack_guard_high
    str r8, [r7]
    str r8, [r7, #4]
    str r8, [r7, #8]
    str r8, [r7, #12]
#if defined(ASPEX_NATIVE_FINALIZER)
    bl ax_finalizer_entry
#elif defined(ASPEX_STOCK_CHAIN_TRIAL)
    bl ax_stock_chain_trial
#elif defined(ASPEX_STOCK_JOURNAL_TRIAL)
    bl ax_stock_journal_trial
#else
    bl ax_removal_purge_step
#endif
    ldr r7, =ax_purge_stack_guard_low
    mov r9, #4
.Llow:
    ldr r10, [r7], #4
    cmp r10, r8
    bne .Lguard
    subs r9, r9, #1
    bne .Llow
    ldr r7, =ax_purge_stack_guard_high
    mov r9, #4
.Lhigh:
    ldr r10, [r7], #4
    cmp r10, r8
    bne .Lguard
    subs r9, r9, #1
    bne .Lhigh
#if defined(ASPEX_NATIVE_FINALIZER)
    b .Lfinalizerpark
#endif
    cmp r0, #0
    streq r0, [r6]
    b .Lreturn
.Lguard:
    mvn r0, #7
#if defined(ASPEX_NATIVE_FINALIZER)
.Lfinalizerpark:
    mov r1, r0
    ldr r0, =ax_finalizer_terminal_report
    str r1, [r0, #20]
    b ax_finalizer_terminal_park
#endif
    b .Lreturn
.Lbusy:
    mvn r0, #9
.Lreturn:
    mov sp, r4
    ldmia sp!, {r4-r11, lr}
    bx lr
.size ax_runtime_dispatch, .-ax_runtime_dispatch
.ltorg

#if defined(ASPEX_NATIVE_FINALIZER)
.section .text.ax_finalizer_terminal_park,"ax",%progbits
.align 2
.global ax_finalizer_terminal_park
.type ax_finalizer_terminal_park,%function
ax_finalizer_terminal_park:
#if defined(ASPEX_FINALIZER_OUTPUT)
    bl ax_finalizer_export
.Loutputpark:
    ldr r4, =ax_finalizer_output_admitted
    ldr r4, [r4]
    cmp r4, #1
    bne .Loutputhalt
    bl ax_sbq_wait_one_tick
    cmp r0, #0
    bne .Loutputhalt
    b .Loutputpark
.Loutputhalt:
    b .Loutputhalt
#else
    b ax_finalizer_terminal_park
#endif
.size ax_finalizer_terminal_park, .-ax_finalizer_terminal_park
#endif

.section .bss.ax_purge_owner,"aw",%nobits
.align 3
.global ax_purge_module_busy
ax_purge_module_busy:
    .space 8
.global ax_purge_stack_guard_low
ax_purge_stack_guard_low:
    .space 16
.global ax_purge_stack_bottom
ax_purge_stack_bottom:
    .space 16384
.global ax_purge_stack_top
.global ax_purge_stack_guard_high
ax_purge_stack_top:
ax_purge_stack_guard_high:
    .space 16
.section .note.GNU-stack,"",%progbits
