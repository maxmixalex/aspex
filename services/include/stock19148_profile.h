#ifndef ASPEX_STOCK19148_PROFILE_H
#define ASPEX_STOCK19148_PROFILE_H
/* Rev19148 ARM firmware binding. These names describe the exact services and
 * fingerprints already used by the validated adapter; they are not portable
 * addresses and are not a Rev17818 profile. The firmware builder must verify
 * complete stock-image identity before enabling this adapter. Thumb function
 * pointers include bit 0; fingerprint/data addresses never include that bit. */
#define AX19148_ALLOCATE 0x000EF40Fu
#define AX19148_RELEASE 0x000EF3FBu
#define AX19148_DCACHE_CLEAN_DRAIN 0x000243ECu
#define AX19148_ICACHE_INVALIDATE 0x00024328u
#define AX19148_RESULT_U32 0x001360BBu
#define AX19148_RESULT_U32_ANCHOR 0x001360BCu
#define AX19148_RESULT_U32_WORD 0x1C0F1C06u
#define AX19148_READ_U31 0x00137005u
#define AX19148_TIME_NOW 0x0013AB1Bu
#define AX19148_KEY_WAIT 0x0013A7BFu
#define AX19148_NUMERIC_ADD 0x001260C5u
#define AX19148_NUMERIC_ADD_ANCHOR 0x001260C4u
#define AX19148_NUMERIC_ADD_WORD 0xB089B5F0u
#define AX19148_NUMERIC_ADD_DESCRIPTOR 0x003E02D8u
#define AX19148_FILE_OPEN 0x003B0945u
#define AX19148_FILE_READ 0x00029001u
#define AX19148_FILE_WRITE 0x00028F77u
#define AX19148_FILE_CLOSE 0x00028F59u
/* DriveFlush's NAND data handler only checks initialization. The media helper
 * below actually flushes NSSMs and the mapper without shutting down drives. */
#define AX19148_STORAGE_CACHE_FLUSH 0x00108409u
#define AX19148_STORAGE_MEDIA_FLUSH 0x003B5A81u
#define AX19148_G0_POINTER 0x000091A8u
#define AX19148_G0_VTABLE 0x0054BD34u
#define AX19148_G0_WIDTH 256u
#define AX19148_G0_HEIGHT 127u
#define AX19148_G0_STRIDE 86u
#define AX19148_PIXEL 0x001A3B27u
#define AX19148_PIXEL_ANCHOR 0x001A3B26u
#define AX19148_PIXEL_HALFWORD 0xB510u
#define AX19148_LINE 0x001A3A49u
#define AX19148_REDRAW 0x001A7163u
#endif
