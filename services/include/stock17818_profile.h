#ifndef ASPEX_STOCK17818_PROFILE_H
#define ASPEX_STOCK17818_PROFILE_H
/* Static bindings from the independently decoded Rev17818 original ARM SB:
 * a4173914004ca01b8104bda81a83042d4a3e4f8b036bc9384e23e040763bd934.
 * These are individually identified addresses, not a uniform relocation of
 * Rev19148. Thumb function pointers include bit 0. Original early Main has
 * been observed under an explicitly experimental model hardware identity.
 * Explicit model builds admit the fixed read-only lifecycle or ordinary
 * Bootstrap/Runtime/archive roles. These flags confer no physical admission.
 * A separately bound finalizer model still requires immutable native admission.
 * Standalone journal trials remain blocked; missing roles never
 * inherit values from another revision. */
#if defined(ASPEX_STOCK_REVISION) && ASPEX_STOCK_REVISION == 17818
#if defined(ASPEX_STOCK_FINALIZER_MODEL)
#if ASPEX_STOCK_FINALIZER_MODEL != 1 || !defined(ASPEX_NATIVE_FINALIZER) ||                        \
    ASPEX_NATIVE_FINALIZER != 1 || !defined(ASPEX_STOCK_BOOT_QUIET) ||                             \
    ASPEX_STOCK_BOOT_QUIET != 1 || !defined(ASPEX_STOCK_WORKER_CONTINUITY) ||                      \
    ASPEX_STOCK_WORKER_CONTINUITY != 1 || !defined(ASPEX_STOCK_PRODUCER_FENCE) ||                  \
    ASPEX_STOCK_PRODUCER_FENCE != 1 || !defined(ASPEX_STOCK_POWER_LIVE) ||                         \
    ASPEX_STOCK_POWER_LIVE != 1 || defined(ASPEX_STOCK_MODEL_NATIVE) ||                            \
    defined(ASPEX_STOCK_MODEL_ROLE) || defined(ASPEX_STOCK_READONLY_MODEL) ||                      \
    defined(ASPEX_STOCK_CHAIN_TRIAL) || defined(ASPEX_STOCK_JOURNAL_TRIAL) ||                      \
    defined(ASPEX_STOCK_WORKER_LEASE)
#error "Rev17818 finalizer model requires its independent complete power-live entry"
#endif
#elif defined(ASPEX_STOCK_MODEL_NATIVE)
#if ASPEX_STOCK_MODEL_NATIVE != 1 || !defined(ASPEX_STOCK_MODEL_ROLE) ||                           \
    ASPEX_STOCK_MODEL_ROLE < 1 || ASPEX_STOCK_MODEL_ROLE > 3 ||                                    \
    defined(ASPEX_STOCK_READONLY_MODEL) || defined(ASPEX_STOCK_CHAIN_TRIAL) ||                     \
    defined(ASPEX_STOCK_BOOT_QUIET) || defined(ASPEX_STOCK_WORKER_CONTINUITY) ||                   \
    defined(ASPEX_STOCK_PRODUCER_FENCE) || defined(ASPEX_STOCK_POWER_LIVE) ||                      \
    defined(ASPEX_NATIVE_FINALIZER) || defined(ASPEX_STOCK_JOURNAL_TRIAL) ||                       \
    defined(ASPEX_STOCK_WORKER_LEASE)
#error "Rev17818 ordinary model admission excludes maintenance trials and destructive finalizers"
#endif
#if ASPEX_STOCK_MODEL_ROLE == 2 && (!defined(ASPEX_CATALOG) || ASPEX_CATALOG != 1)
#error "Rev17818 model Runtime requires its ordinary Catalog build"
#endif
#if ASPEX_STOCK_MODEL_ROLE == 3 &&                                                                 \
    (!defined(AX_UNINSTALL_ARCHIVE_ONLY) || AX_UNINSTALL_ARCHIVE_ONLY != 1)
#error "Rev17818 model helper is confined to archive-only operation"
#endif
#else
#if !defined(ASPEX_STOCK_READONLY_MODEL) || ASPEX_STOCK_READONLY_MODEL != 1 ||                     \
    !defined(ASPEX_STOCK_CHAIN_TRIAL) || ASPEX_STOCK_CHAIN_TRIAL != 1 ||                           \
    !defined(ASPEX_STOCK_BOOT_QUIET) || ASPEX_STOCK_BOOT_QUIET != 1 ||                             \
    !defined(ASPEX_STOCK_WORKER_CONTINUITY) || ASPEX_STOCK_WORKER_CONTINUITY != 1 ||               \
    !defined(ASPEX_STOCK_PRODUCER_FENCE) || ASPEX_STOCK_PRODUCER_FENCE != 1 ||                     \
    !defined(ASPEX_STOCK_POWER_LIVE) || ASPEX_STOCK_POWER_LIVE != 1 ||                             \
    defined(ASPEX_NATIVE_FINALIZER) || defined(ASPEX_STOCK_JOURNAL_TRIAL) ||                       \
    defined(ASPEX_STOCK_WORKER_LEASE)
#error "Rev17818 native execution is confined to the fixed read-only model lifecycle"
#endif
#endif
#endif

#define AX17818_ALLOCATE_STATUS 0x000EF4C5u
#define AX17818_ALLOCATION_GUARD 0x000EF3D5u
#define AX17818_RELEASE_RAW 0x000EF513u
#define AX17818_RELEASE 0x000EF3FFu
#define AX17818_ALLOCATION_COUNT 0x0001939Cu
#define AX17818_UNLOCKED_PAGE_COUNT 0x0002BA6Fu
#define AX17818_DCACHE_CLEAN_DRAIN 0x000243ECu
#define AX17818_ICACHE_INVALIDATE 0x00024328u

#define AX17818_FILE_OPEN 0x003B0915u
#define AX17818_FILE_READ 0x00029001u
#define AX17818_FILE_WRITE 0x00028F77u
#define AX17818_FILE_CLOSE 0x00028F59u
#define AX17818_FILE_SEEK 0x00028FA5u
#define AX17818_FILE_SIZE 0x001089D5u
#define AX17818_FILE_FIND_FIRST 0x003B0D29u
#define AX17818_FILE_FIND_NEXT 0x003B0B79u
#define AX17818_STORAGE_CACHE_FLUSH 0x00108409u
#define AX17818_STORAGE_MEDIA_FLUSH 0x003B5A51u

/* These pointer locations were resolved from original instructions. Their
 * contents and ownership still require an actual initialized-state capture. */
#define AX17818_G0_POINTER 0x000091A8u
#define AX17818_MANAGER_POINTER 0x000091A4u

/* Individually located original service entries. Unique instruction windows,
 * callsite references and the manually decoded register-allocation variants
 * establish these static identities; they do not establish initialized RAM,
 * task/interrupt ownership, or permission to execute this profile. */
#define AX17818_RESULT_U32 0x0013607Fu
#define AX17818_READ_U31 0x00136FC9u
#define AX17818_TIME_NOW 0x0013AAE3u
#define AX17818_KEY_WAIT 0x0013A787u
#define AX17818_NUMERIC_ADD 0x0012608Du
#define AX17818_FILE_LONG_NAME 0x003B06F9u
#define AX17818_PIXEL 0x001A3A47u
#define AX17818_LINE 0x001A3969u
#define AX17818_REDRAW 0x001A7083u
#define AX17818_DISPLAY_REQUEST 0x0013A479u
#define AX17818_TASK_ABORT_UNSTARTED 0x0002782Du
#define AX17818_TASK_CURRENT 0x00027885u
#define AX17818_SLEEP_TICKS 0x00027891u
#define AX17818_TASK_RESUME 0x00027A45u
#define AX17818_TASK_SUSPEND 0x00027A91u
#define AX17818_CRITICAL_ENTER 0x00027DB0u
#define AX17818_CRITICAL_LEAVE 0x00027DC0u
#define AX17818_MUTEX_UNLOCK 0x000282B9u
#define AX17818_MUTEX_LOCK 0x00028409u
#define AX17818_FS_TAKE 0x00029039u
#define AX17818_FS_GIVE 0x00029079u
/* Independently decoded original resident data roles. The FS wrappers,
 * current-thread query and NAND wrappers are byte-identical to Rev19148;
 * the original FS initializer separately pins the same eight 44-byte handles.
 * Live ownership must still pass admission; these constants do not unlock it. */
#define AX17818_CURRENT_THREAD_POINTER 0x0001BB90u
#define AX17818_MAIN_THREAD 0x0000A3C4u
#define AX17818_FS_MUTEX 0x0001F84Cu
#define AX17818_FS_MUTEX_POINTER 0x0001F878u
#define AX17818_NAND_MUTEX 0x00022050u
#define AX17818_FILE_TABLE_POINTER 0x0001F87Cu
#define AX17818_FILE_HANDLE_COUNT_POINTER 0x00024068u
#define AX17818_IRQ_ENABLE 0x0002E8F1u
#define AX17818_MUTEX_CREATE 0x000E82D1u
#define AX17818_MUTEX_DESTROY 0x000E8321u
#define AX17818_TASK_CREATE 0x000E861Du
#define AX17818_TASK_DESTROY 0x000E8719u
#define AX17818_FAT_NEXT_CLUSTER 0x00108721u
#define AX17818_RAW_DIRECTORY_SLOT 0x00108D35u
#define AX17818_UI_PREPROCESS 0x00109CD7u
#define AX17818_UI_EVENT 0x00109F19u
#define AX17818_APP_RELOAD 0x0010A3DFu
#define AX17818_APP_RETURN_HOME 0x0010B5ADu
#define AX17818_APP_FIND 0x0010B64Du
#define AX17818_APP_REMOVE 0x0010B6A9u
#define AX17818_APP_SELECT 0x0010B757u
#define AX17818_APP_LOAD_BODY 0x0010C49Bu
#define AX17818_APP_SAVE 0x0010C6D5u
#define AX17818_MESSAGE_WIDGET 0x0010D6F1u
#define AX17818_PROGRAM_SOURCE 0x0010E601u
#define AX17818_PROGRAM_REPLACE 0x0010E761u
#define AX17818_OBJECT_DISPOSE 0x00135D69u
#define AX17818_UI_MESSAGE 0x0013B66Fu
#define AX17818_UI_CURRENT_CHOOSE 0x0013CEB5u
#define AX17818_CATALOG_DRAW_ROW 0x00141205u
#define AX17818_CATALOG_VIEW_FACTORY 0x0014143Du
#define AX17818_CATALOG_SORT 0x001409C9u
#define AX17818_CATALOG_ROWS_REFRESH 0x0019E2A7u
#define AX17818_TYPED_FILE_OPEN 0x001656FFu
#define AX17818_TYPED_FILE_REMOVE 0x00165759u
#define AX17818_UTF16_LENGTH 0x0019D397u
#define AX17818_FILL_RECTANGLE 0x001A41F1u
#define AX17818_DRAW_TEXT 0x001A5B6Bu
#define AX17818_HOME_INSERT 0x001A6EDDu
#define AX17818_UI_DISPATCH 0x001A78D1u
#define AX17818_UI_DRAIN 0x001A84CDu
#define AX17818_UI_WAIT 0x001A8527u
#define AX17818_FILE_UNLINK 0x003B07F9u
#define AX17818_FILE_CWD 0x003B0E59u
#define AX17818_RESULT_U32_ANCHOR 0x00136080u
#define AX17818_RESULT_U32_WORD 0x1C0F1C06u
#define AX17818_NUMERIC_ADD_ANCHOR 0x0012608Cu
#define AX17818_NUMERIC_ADD_WORD 0xB089B5F0u
#define AX17818_NUMERIC_ADD_DESCRIPTOR 0x003E0290u
#define AX17818_G0_VTABLE 0x0054B6ECu
#define AX17818_PIXEL_ANCHOR 0x001A3A46u
#define AX17818_PIXEL_HALFWORD 0x0000B510u

/* Exact original data references and Home copy-path fingerprints. */
#define AX17818_MANAGER_VTABLE 0x004539C8u
#define AX17818_HOME_VTABLE 0x0054FAC4u
#define AX17818_HOME_EVENT7_SLOT 0x0054FB28u
#define AX17818_HOME_EVENT7 0x001A7DDDu
#define AX17818_CATALOG_VIEW_DESCRIPTOR 0x004250E0u
#define AX17818_MESSAGE_FONT 0x003DC5D0u
#define AX17818_TASK_EXECUTE_POINTER 0x0001BB8Cu
#define AX17818_OBJECT_ERROR 0x003E00EC
#define AX17818_CATALOG_TEMPLATE_00 0x004577D4u
#define AX17818_CATALOG_TEMPLATE_01 0x004579F4u
#define AX17818_CATALOG_TEMPLATE_02 0x0045815Cu
#define AX17818_CATALOG_TEMPLATE_03 0x00457AC8u
#define AX17818_CATALOG_TEMPLATE_04 0x00457384u
#define AX17818_CATALOG_TEMPLATE_05 0x0045781Cu
#define AX17818_CATALOG_TEMPLATE_06 0x004577F8u
#define AX17818_CATALOG_TEMPLATE_07 0x00457840u
#define AX17818_CATALOG_TEMPLATE_08 0x004572E8u
#define AX17818_CATALOG_TEMPLATE_09 0x004575BCu
#define AX17818_CATALOG_TEMPLATE_10 0x00457718u
#define AX17818_CATALOG_TEMPLATE_11 0x00457658u
#define AX17818_CATALOG_TEMPLATE_12 0x004576F4u
#define AX17818_CATALOG_TEMPLATE_13 0x0045723Cu
#define AX17818_CATALOG_TEMPLATE_14 0x00458AE0u
#define AX17818_HOME_INPUT_FINGERPRINTS                                                            \
  {0x001A6EDCu, 22, 0x5D59CA10u}, {0x001A7DDCu, 26, 0x5CA5CA98u}, {0x0019D63Eu, 120, 0x1782C01Fu}, \
      {0x001A7CDEu, 224, 0x2C4C2FF2u}, {0x0019D396u, 26, 0x3601DA92u}

/* Expected original object geometry and conservative allocator policy. Native
 * adapters must still validate the actual object and live page availability;
 * these definitions neither supply those values nor waive their checks. */
#define AX17818_OCRAM_PHYSICAL_PAGES 75u
#define AX17818_ORIGINAL_HEAP_RESERVE_PAGES 5u
#define AX17818_ALLOCATION_MAX_BYTES 0x0FFFF000u
#define AX17818_G0_WIDTH 256u
#define AX17818_G0_HEIGHT 127u
#define AX17818_G0_STRIDE 86u
#define AX17818_G0_PIXELS 0x0001168Cu
#define AX17818_LANGUAGE_OFFSET 0x1D0u
#define AX17818_DISPLAY_PERIOD 0x0000A360u
#define AX17818_DISPLAY_PIXELS 0x0000A364u

/* Pinned original image, font references, OTG callback and Function defaults. */
#define AX17818_HVMI_BASE 0x000E8000u
#define AX17818_HVMI_BYTES 6094576u
#define AX17818_FONT_SMALL 0x005934ECu
#define AX17818_FONT_LARGE 0x00604550u
#define AX17818_OTG_TIMER_CALLBACK 0x0013AD11u
#define AX17818_FUNCTION_DEFAULTS 0x00459D00u

/* Original early-Main task, deferred producer and power-event identities.
 * Exact live shapes remain mandatory in the native guards. Rev17818 values
 * have static bindings and an experimental-model early-Main capture; they do
 * not establish physical identity or waive the pending native admission. */
#define AX17818_TIMER_THREAD_ENTRY 0x0002EA6Fu
#define AX17818_PMI_THREAD_ENTRY 0x003AFE91u
#define AX17818_MAIN_THREAD_ENTRY 0x0013B0D7u
#define AX17818_SDK_THREAD_ENTRY 0x000F484Bu
#define AX17818_SDK_THREAD_INPUT 0x000F7F8Cu
#define AX17818_DEFAULT_IRQ_HANDLER 0x0002EA8Du
#define AX17818_DELAYED_FREE_CALLBACK 0x000EF33Du
#define AX17818_PERIODIC_TIMER_CALLBACK 0x003AB44Du
#define AX17818_TICK_IRQ_HANDLER 0x0002E6BDu
#define AX17818_UNDEFINED_VECTOR 0x0002E6D8u
#define AX17818_SUPERVISOR_VECTOR 0x0002E710u
#define AX17818_IRQ_VECTOR 0x0002EA9Cu
#define AX17818_FIQ_VECTOR 0x0002EC78u
#define AX17818_POWER_SUBSCRIBER_416 0x003AB24Bu
#define AX17818_POWER_SUBSCRIBER_417 0x003AB25Fu
#define AX17818_POWER_SUBSCRIBER_419 0x003AB28Fu
#define AX17818_POWER_EVENT_MUTEX_NAME 0x000ECEBCu
#define AX17818_POWER_PENDING_MUTEX_NAME 0x000ECED0u

/* Original MSC entry/return-bounded callbacks and exact initialized SCSI
 * dispatch words. The native adapter still checks all live controller, task,
 * endpoint, DMA and timer owners before publishing callbacks. */
#define AX17818_DCACHE_CLEAN_INVALIDATE 0x00024348u
#define AX17818_VIRTUAL_TO_PHYSICAL 0x00029F9Bu
#define AX17818_TIMER_DEACTIVATE 0x000276E9u
#define AX17818_TIMER_ACTIVATE 0x0002776Du
#define AX17818_DPC_POST 0x00026EEFu
#define AX17818_TASK_RELINQUISH 0x00028975u
/* Original OTG_DET timer setup at 0x13b200: callback literal 0x13b3a4,
 * timer 0x1150c, initial 13 ticks, period 100, timer-create 0x27789. */
#define AX17818_USB_MONITOR_CALLBACK 0x0013AD11u
#define AX17818_USB_SEND_ASYNC 0x0002C6A9u
#define AX17818_USB_RECEIVE_ASYNC 0x0002C6B1u
#define AX17818_USB_LUN_ACCOUNT 0x0002E0FDu
#define AX17818_USB_SHUTDOWN 0x00100387u
#define AX17818_USB_MSC_COMPLETE_IN 0x003B372Du
#define AX17818_USB_MSC_COMPLETE_OUT 0x003B36F9u
#define AX17818_USB_MSC_CANCEL 0x003B69D1u
#define AX17818_USB_INITIALIZE 0x003AB8ADu
#define AX17818_USB_SCSI_BINDINGS                                                                  \
  {0x0000002Au, 0x00105571u, 0x00000028u, 0x003B6853u, 0x00000012u, 0x003B71FDu, 0x00000025u,      \
   0x003B6F05u, 0x00000023u, 0x003B6E31u, 0x000000A8u, 0x003B685Du, 0x00000088u, 0x003B6867u,      \
   0x0000000Au, 0x00105567u, 0x000000AAu, 0x0010557Bu, 0x0000008Au, 0x00105585u, 0x00000003u,      \
   0x003B6D81u, 0x00000000u, 0x003B6C81u, 0x0000001Au, 0x003B7031u, 0x0000005Au, 0x003B7103u,      \
   0x0000001Bu, 0x003B6D09u, 0x0000001Eu, 0x003B700Du, 0x00000000u, 0x003B6C81u, 0x0000002Fu,      \
   0x003B6C5Du, 0x00FFFFFFu, 0x00000000u}

#endif
