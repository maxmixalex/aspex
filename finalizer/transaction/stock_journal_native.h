#ifndef ASPEX_STOCK_JOURNAL_NATIVE_H
#define ASPEX_STOCK_JOURNAL_NATIVE_H
#include <stdint.h>

/* Exact original ABI seams. The host fault fixture supplies these same seams;
 * the separately compiled native file binds them to Rev19148, with no mutable
 * native callback table and no caller-supplied success/authorization flags. */
struct ax_stock_journal_state {
  uint32_t thread, manager, fs_pointer, fs_count, fs_owner, nand_count, nand_owner;
};
int32_t ax_sj_state(struct ax_stock_journal_state*);
int32_t ax_sj_fs_take(void);
int32_t ax_sj_fs_give(void);
int32_t ax_sj_cwd(void);
int32_t ax_sj_first(void* entry);
uint64_t ax_sj_raw_slot(int32_t, uint32_t, uint8_t[32]);
/* The caller must first validate <=20 preceding LFN slots and their outer
 * non-LFN/directory-start boundary under its filesystem lease. The original
 * API has no capacity parameter, returns 26*slot_count bytes (not characters)
 * and writes one extra UTF-16 NUL. An SFN-only call returns zero/empty. */
#define AX_SJ_NAME_UNITS 261u
int32_t ax_sj_name(int32_t, uint32_t, uint16_t[AX_SJ_NAME_UNITS]);
int32_t ax_sj_open(const uint16_t*, const char*);
int32_t ax_sj_read(int32_t, void*, uint32_t);
int32_t ax_sj_write(int32_t, const void*, uint32_t);
int32_t ax_sj_seek_start(int32_t);
int32_t ax_sj_close(int32_t);
int32_t ax_sj_handle(int32_t, uint8_t[44]);
int32_t ax_sj_cache_flush(void);
int32_t ax_sj_media_flush(void);
#endif
