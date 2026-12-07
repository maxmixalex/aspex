#ifndef ASPEX_STOCK19148_PROFILE_H
#define ASPEX_STOCK19148_PROFILE_H
/* Rev19148 ARM firmware binding. These names describe the exact services and
 * fingerprints already used by the validated adapter; they are not portable
 * addresses and are not a Rev17818 profile. The firmware builder must verify
 * complete stock-image identity before enabling this adapter. Thumb function
 * pointers include bit 0; fingerprint/data addresses never include that bit. */
/* The C++-style wrapper at 0xEF40F invokes the original UI error unwinder on
 * failure. Native callers must use the status-returning service underneath it.
 * The final two arguments are the same 1, 2 used by that original wrapper. */
#define AX19148_ALLOCATE_STATUS 0x000EF4C1u
#define AX19148_ALLOCATION_GUARD 0x000EF3D1u
#define AX19148_RELEASE_RAW 0x000EF50Fu
#define AX19148_ALLOCATION_COUNT 0x0001939Cu
/* Resident read-only kernel query: u32(u32 pool_class), returning descriptor
 * +20 (not-locked pages), or zero for an absent pool. No heap/pager mutation. */
#define AX19148_UNLOCKED_PAGE_COUNT 0x0002BA6Fu
#define AX19148_OCRAM_PHYSICAL_PAGES 75u
#define AX19148_ORIGINAL_HEAP_RESERVE_PAGES 5u
/* Allocation descriptors contain a u16 count of 4096-byte pages. This is a
 * representation bound; available RAM and fragmentation are decided by OS. */
#define AX19148_ALLOCATION_MAX_BYTES 0x0FFFF000u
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
#define AX19148_FILE_SEEK 0x00028FA5u
#define AX19148_FILE_SIZE 0x001089D5u
#define AX19148_FILE_FIND_FIRST 0x003B0D59u
#define AX19148_FILE_FIND_NEXT 0x003B0BA9u
#define AX19148_FILE_LONG_NAME 0x003B0729u
/* DriveFlush's NAND data handler only checks initialization. The media helper
 * below actually flushes NSSMs and the mapper without shutting down drives. */
#define AX19148_STORAGE_CACHE_FLUSH 0x00108409u
#define AX19148_STORAGE_MEDIA_FLUSH 0x003B5A81u
#define AX19148_G0_POINTER 0x000091A8u
#define AX19148_G0_VTABLE 0x0054BD34u
#define AX19148_G0_WIDTH 256u
#define AX19148_G0_HEIGHT 127u
#define AX19148_G0_STRIDE 86u
/* Ordinary G0 constructor (144-byte original object) uses this fixed LCD
 * backing. Generic resized/heap surfaces are not a supported batch target. */
#define AX19148_G0_PIXELS 0x0001168Cu
#define AX19148_MANAGER_POINTER 0x000091A4u
#define AX19148_LANGUAGE_OFFSET 0x1D0u
#define AX19148_PIXEL 0x001A3B27u
#define AX19148_PIXEL_ANCHOR 0x001A3B26u
#define AX19148_PIXEL_HALFWORD 0xB510u
#define AX19148_LINE 0x001A3A49u
#define AX19148_REDRAW 0x001A7163u
/* Separate original display request. The refresh callback transfers the fixed
 * packed G0 buffer; REDRAW above reconstructs the original UI instead. */
#define AX19148_DISPLAY_REQUEST 0x0013A4B1u
#define AX19148_DISPLAY_PERIOD 0x0000A360u
#define AX19148_DISPLAY_PIXELS 0x0000A364u
#endif
