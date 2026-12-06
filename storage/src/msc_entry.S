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
    ldr sp, =ax_usb_scsi_stack + 16384
    bl ax_usb_scsi_dispatch
    mov sp, r4
    pop {r4, lr}
    bx lr
.size ax_usb_scsi_entry, .-ax_usb_scsi_entry
.section .note.GNU-stack,"",%progbits
