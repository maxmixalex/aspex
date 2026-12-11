#include "ax_archive_directory.h"
#include "ax_archive_directory_native.h"
#include "stock_profile.h"
#include "aspex_boot.h"
#include "ax_archive_binding.h"

static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static uint32_t cluster(const uint8_t* raw) {
  return (uint32_t)raw[26] | (uint32_t)raw[27] << 8 | (uint32_t)raw[20] << 16 |
         (uint32_t)raw[21] << 24;
}
static int same(const void* left, const void* right, uint32_t bytes) {
  const uint8_t *a = left, *b = right;
  for (uint32_t i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static int path_valid(const char* path, uint32_t root) {
  if (!path || path[0] != 'A' || path[1] != ':' || path[2] != '/')
    return 0;
  if (root)
    return !path[3];
  uint32_t base = 0, extension = 0, dot = 0;
  for (uint32_t i = 3; i < AX_ARCHIVE_DIRECTORY_PATH_BYTES; ++i) {
    uint8_t c = (uint8_t)path[i];
    if (!c || c == '/') {
      if (!base || (dot && !extension))
        return 0;
      if (!c)
        return 1;
      base = extension = dot = 0;
    } else if (c == '.') {
      if (!base || dot)
        return 0;
      dot = 1;
    } else {
      if (c <= 32 || c >= 127 || c == '"' || c == '*' || c == ':' || c == '<' || c == '>' ||
          c == '?' || c == '\\' || c == '|' || c == '+' || c == ',' || c == ';' || c == '=' ||
          c == '[' || c == ']')
        return 0;
      if (dot ? ++extension > 3 : ++base > 8)
        return 0;
    }
  }
  return 0;
}
static int owned(const struct ax_archive_directory_state* s) {
  return s->fs.thread == AX_STOCK(MAIN_THREAD) && s->fs.thread_magic == 0x54485244u &&
         s->fs.fs_pointer == AX_STOCK(FS_MUTEX) && s->fs.fs_magic == 0x4d555445u &&
         s->fs.fs_count == 1 && s->fs.fs_owner == s->fs.thread && s->fs.nand_magic == 0x4d555445u &&
         /* Original mutex release leaves its last-owner word intact. Only
          * the zero recursion count establishes that NAND is unlocked. */
         !s->fs.nand_count && s->table == AX_ARCHIVE_BINDING_TABLE && s->count == 8 &&
         s->handles[0][0] == 1 && !(s->handles[0][1] & 0x80u) && !s->handles[1][0];
}
int32_t ax_archive_directory_state_locked(struct ax_archive_directory_state* output) {
  if (!output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  int32_t status = ax_archive_directory_native_state(output);
  return status ? status : owned(output) ? 0 : AX_ARCHIVE_V2_E_BINDING;
}
static int dot_valid(const struct ax_archive_v2_slot* s, uint32_t index, uint32_t expected) {
  if (s->index != index || s->role != AX_ARCHIVE_V2_SFN || !(s->token_low | s->token_high) ||
      (s->token_high & 0x80000000u) || s->raw[0] != '.' || (index && s->raw[1] != '.') ||
      s->raw[11] != 0x10 || cluster(s->raw) != expected || word(s->raw + 28))
    return 0;
  for (uint32_t i = index ? 2u : 1u; i < 11; ++i)
    if (s->raw[i] != ' ')
      return 0;
  return 1;
}
int32_t ax_archive_directory_enter_locked(const char* path, uint32_t expected, uint32_t parent,
                                          struct ax_archive_directory_snapshot* output) {
  if (!output)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  *output = (struct ax_archive_directory_snapshot){0};
  if (!path_valid(path, expected == 0) || expected == 1 || expected >= 0x0ffffff0u || parent == 1 ||
      parent >= 0x0ffffff0u || (!expected && parent))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_directory_state before, after;
  int32_t status = ax_archive_directory_native_state(&before);
  if (status || !owned(&before))
    return status ? status : AX_ARCHIVE_V2_E_BINDING;
  output->phase = 1;
  output->revision = AX_BOOT_REVISION;
  output->thread = before.fs.thread;
  output->fs_owner = before.fs.fs_owner;
  output->first_cluster = expected;
  output->parent_cluster = parent;
  status = ax_archive_directory_native_cwd(path);
  if (status)
    return status;
  output->phase = 2;
  status = ax_archive_directory_native_state(&after);
  if (status || !owned(&after) || !same(before.handles + 2, after.handles + 2, 6u * 44u) ||
      word(after.handles[0] + 4) != expected)
    return status ? status : AX_ARCHIVE_V2_E_BINDING;
  for (uint32_t i = 0; i < 44; ++i)
    output->handle[i] = after.handles[0][i];
  if (!expected)
    output->phase = 4;
  return 0;
}
int32_t ax_archive_directory_capture_locked(int32_t directory,
                                            struct ax_archive_directory_snapshot* output) {
  if (!output || output->phase != 2 || !output->first_cluster || directory < 2 || directory >= 8)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_directory_state before, after;
  int32_t status = ax_archive_directory_native_state(&before);
  if (status || !owned(&before) || word(before.handles[0] + 4) != output->first_cluster ||
      before.handles[directory][0] != 1 || before.handles[directory][2] != 0x11 ||
      (before.handles[directory][1] & 0x80u) ||
      word(before.handles[directory] + 4) != output->first_cluster)
    return status ? status : AX_ARCHIVE_V2_E_BINDING;
  {
    for (uint32_t i = 0; i < 2; ++i) {
      struct ax_archive_v2_slot second = {0};
      for (uint32_t j = 0; j < 32; ++j) {
        output->dots[i].raw[j] = 0xa5;
        second.raw[j] = 0x5a;
      }
      status = ax_archive_directory_native_slot(directory, i, &output->dots[i]);
      if (!status)
        status = ax_archive_directory_native_slot(directory, i, &second);
      if (status || !same(&output->dots[i], &second, sizeof second) ||
          !dot_valid(&second, i, i ? output->parent_cluster : output->first_cluster))
        return status ? status : AX_ARCHIVE_V2_E_BINDING;
    }
  }
  output->phase = 3;
  status = ax_archive_directory_native_state(&after);
  if (status || !owned(&after) || word(after.handles[0] + 4) != output->first_cluster ||
      after.handles[directory][0] != 1 || after.handles[directory][2] != 0x11 ||
      (after.handles[directory][1] & 0x80u) ||
      word(after.handles[directory] + 4) != output->first_cluster)
    return status ? status : AX_ARCHIVE_V2_E_BINDING;
  for (uint32_t i = 2; i < 8; ++i)
    if (i != (uint32_t)directory && !same(before.handles[i], after.handles[i], 44))
      return AX_ARCHIVE_V2_E_BINDING;
  output->phase = 4;
  return 0;
}
