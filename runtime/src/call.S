.syntax unified
.cpu arm926ej-s
.arm
.text
.align 2
.global axl_native_call
.type axl_native_call,%function
/* entry, api, call, output; stacked stack_top, trace.
 * Two private words above app SP ferry the saved Core SP and trace address.
 * No host ever sets an app PC. BX below is the ordinary native call site. */
axl_native_call:
    push {r4-r11,lr}
    sub sp,sp,#4
    mov ip,r0
    ldr r4,[sp,#40]
    ldr r5,[sp,#44]
    str sp,[r4]
    str r5,[r4,#4]
    str r4,[r5,#64]
    mov sp,r4
    mov r0,r1
    mov r1,r2
    mov r2,r3
    ldr r4,=0x44444444
    ldr r5,=0x55555555
    ldr r6,=0x66666666
    ldr r7,=0x77777777
    ldr r8,=0x88888888
    ldr r9,=0x99999999
    ldr r10,=0xAAAAAAAA
    ldr r11,=0xBBBBBBBB
    ldr r3,[sp,#4]
    stmia r3,{r4-r11}
    adr lr,axl_app_return
.global axl_app_enter
axl_app_enter:
    bx ip
.global axl_app_return
axl_app_return:
    ldr ip,[sp,#4]
    add ip,ip,#32
    stmia ip,{r4-r11}
    str sp,[ip,#36]
    str r0,[ip,#40]
    ldr sp,[sp]
    add sp,sp,#4
    pop {r4-r11,lr}
    bx lr
.size axl_native_call,.-axl_native_call
.section .note.GNU-stack,"",%progbits
