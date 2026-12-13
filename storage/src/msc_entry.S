#include "msc_stack.h"
.syntax unified
.cpu arm926ej-s
.arm
.text
.align 2
.global ax_usb_scsi_entry
.type ax_usb_scsi_entry, %function
/* The original MSC task has only a 1 KiB stack. File/mapper operations use a
 * guarded private 16 KiB stack, following the existing AXF call trampoline.
 * The original thread and scheduler are unchanged; no IRQ handler uses this
 * entry and the original BOT task serializes command callbacks. */
ax_usb_scsi_entry:
    push {r4, lr}
    mov r4, sp
    ldr r12, =ax_usb_scsi_stack
    ldr r12, [r12]
    cmp r12, #0
    mvneq r0, #0
    beq 1f
    add sp, r12, #AX_USB_SCSI_STACK_TOP
    bl ax_usb_scsi_dispatch
1:
    mov sp, r4
    pop {r4, lr}
    bx lr
.size ax_usb_scsi_entry, .-ax_usb_scsi_entry

.align 2
.global ax_usb_completion_entry
.type ax_usb_completion_entry, %function
/* Stock completion callers may supply SP == 4 (mod 8). Keep their stack and
 * fifth argument, and establish the C ABI without borrowing the live SCSI
 * command stack. This callback performs no file or allocation operations. */
ax_usb_completion_entry:
    push {r4, lr}
    mov r4, sp
    bic sp, sp, #7
    sub sp, sp, #8
    ldr r12, [r4, #8]
    str r12, [sp]
    bl ax_usb_dma_complete
    mov sp, r4
    pop {r4, lr}
    bx lr
.size ax_usb_completion_entry, .-ax_usb_completion_entry
.section .note.GNU-stack,"",%progbits
