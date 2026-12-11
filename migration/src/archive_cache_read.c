#include "ax_archive_cache_read.h"
#include "aspex_boot.h"
#include <stddef.h>

static int same(const void* left, const void* right, uint32_t bytes) {
  const uint8_t *a = left, *b = right;
  for (uint32_t i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static int overlap_address(uintptr_t x, uint32_t an, uintptr_t y, uint32_t bn) {
  return x > UINTPTR_MAX - an || y > UINTPTR_MAX - bn || (x < y + bn && y < x + an);
}
static int overlap(const void* a, uint32_t an, const void* b, uint32_t bn) {
  return overlap_address((uintptr_t)a, an, (uintptr_t)b, bn);
}
static int32_t fail(struct ax_archive_cache_owner* o, int32_t status) {
  if (!o->poisoned || !o->first_status)
    o->first_status = status ? status : AX_ARCHIVE_V2_E_BINDING;
  o->poisoned = 1;
  return o->first_status;
}
static int32_t retain(struct ax_archive_cache_owner* o, int32_t status) {
  o->attempted = o->live = 1;
  return fail(o, status);
}
static int range(uint32_t address, uint32_t bytes) {
  return address >= 0x1000u && bytes <= 0x7f000u && address <= 0x80000u - bytes && !(address & 3u);
}
static int power(uint32_t value) {
  return value && !(value & (value - 1u));
}
static int owner_matches(const struct ax_archive_cache_owner* o, uint32_t token,
                         const uint8_t* pointer, uint32_t releasing) {
  return o->attempted == 1u && o->live == 1u && o->release_attempted == releasing && !o->poisoned &&
         !o->first_status && o->token == token && o->pointer == pointer;
}
static int outside_native(const void* p, uint32_t bytes, const struct ax_archive_cache_state* s,
                          const struct ax_archive_directory_state* scope) {
  return !overlap_address((uintptr_t)p, bytes, s->table, s->count * 44u) &&
         !overlap_address((uintptr_t)p, bytes, s->entries[0].buffer, s->count * s->stride) &&
         !overlap_address((uintptr_t)p, bytes, s->media_pointer, 68u) &&
         !overlap_address((uintptr_t)p, bytes, s->fat_pointer, 80u) &&
         !overlap_address((uintptr_t)p, bytes, scope->table, 8u * 44u);
}
static int scope_matches(const struct ax_archive_directory_state* bound) {
  struct ax_archive_directory_state now;
  return !ax_archive_directory_state_locked(&now) && now.table == bound->table &&
         now.count == bound->count && now.fs.thread == bound->fs.thread &&
         now.fs.fs_owner == bound->fs.fs_owner &&
         same(now.handles, bound->handles, sizeof now.handles);
}
static int state_valid(const struct ax_archive_cache_state* s) {
  if ((AX_BOOT_REVISION != 17818u && AX_BOOT_REVISION != 19148u) ||
      s->revision != AX_BOOT_REVISION || s->initialized != 1u || s->mutex_magic != 0x4d555445u ||
      s->mutex_count || !s->count || s->count > AX_ARCHIVE_CACHE_LIMIT ||
      !range(s->table, s->count * 44u) || !power(s->stride) || s->stride < 2048u ||
      s->stride > 4096u || !range(s->media_pointer, 68u) || !s->media_total ||
      !power(s->logical_bytes) || s->logical_bytes < 512u || s->logical_bytes > 4096u ||
      s->block_shift > 3u || s->physical_bytes != s->logical_bytes << s->block_shift ||
      s->physical_bytes > s->stride || s->fat_pointer != 0x1a6b4u || s->fat_count != 1u ||
      s->fat_active != 1u || s->fat_kind < 1u || s->fat_kind > 3u || !power(s->cluster_sectors) ||
      s->cluster_sectors > 128u || !s->fat_sector || s->fat_sector >= s->data_sector ||
      s->data_sector >= s->total_sectors || s->total_sectors > s->media_total ||
      s->logical_base > UINT32_MAX - s->media_total ||
      (s->total_sectors - s->data_sector) / s->cluster_sectors > 65534u)
    return 0;
  uint32_t base = s->entries[0].buffer;
  if (!range(base, s->count * s->stride) ||
      overlap_address(s->table, s->count * 44u, base, s->count * s->stride))
    return 0;
  for (uint32_t i = 0; i < s->count; ++i)
    if (s->entries[i].buffer != base + i * s->stride || (s->entries[i].flags & 0xeeu))
      return 0;
  return 1;
}

static int unowned(const struct ax_archive_cache_state* s);
int32_t ax_archive_cache_geometry_locked(const struct ax_archive_directory_state* scope,
                                         struct ax_archive_cache_geometry* output) {
  if (!scope || !output || overlap(scope, sizeof *scope, output, sizeof *output))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_cache_state actual;
  if (!scope_matches(scope) || ax_archive_cache_native_state(&actual) || !unowned(&actual) ||
      !outside_native(output, sizeof *output, &actual, scope) || !scope_matches(scope))
    return AX_ARCHIVE_V2_E_BINDING;
  *output = (struct ax_archive_cache_geometry){actual.revision,        actual.logical_bytes,
                                               actual.cluster_sectors, actual.total_sectors,
                                               actual.data_sector,     actual.fat_kind};
  return 0;
}
int32_t ax_archive_cache_storage_locked(const struct ax_archive_directory_state* scope,
                                        const void* p, uint32_t bytes) {
  if (!scope || !p || !bytes)
    return AX_ARCHIVE_V2_E_ARGUMENT;
  struct ax_archive_cache_state actual;
  return !scope_matches(scope) || ax_archive_cache_native_state(&actual) || !unowned(&actual) ||
                 !outside_native(p, bytes, &actual, scope) || !scope_matches(scope)
             ? AX_ARCHIVE_V2_E_BINDING
             : 0;
}
int32_t ax_archive_cache_next_locked(struct ax_archive_cache_owner* o,
                                     const struct ax_archive_directory_state* scope,
                                     uint32_t cluster, uint32_t* output) {
  if (!o || !scope || !output || overlap(o, sizeof *o, scope, sizeof *scope) ||
      overlap(o, sizeof *o, output, sizeof *output) ||
      overlap(scope, sizeof *scope, output, sizeof *output))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (o->attempted || o->live || o->release_attempted || o->poisoned || o->token || o->pointer ||
      o->first_status)
    return AX_ARCHIVE_V2_E_BINDING;
  struct ax_archive_cache_state before, after;
  if (!scope_matches(scope) || ax_archive_cache_native_state(&before) || !unowned(&before) ||
      !outside_native(o, sizeof *o, &before, scope) ||
      !outside_native(output, sizeof *output, &before, scope))
    return fail(o, AX_ARCHIVE_V2_E_BINDING);
  uint32_t limit = (before.total_sectors - before.data_sector) / before.cluster_sectors + 2u;
  if (cluster < 2u || cluster >= limit || cluster >= 65536u)
    return fail(o, AX_ARCHIVE_V2_E_ARGUMENT);
  o->attempted = o->live = 1;
  uint32_t next = ax_archive_cache_native_next(cluster);
  if (!scope_matches(scope) || ax_archive_cache_native_state(&after) || !unowned(&after) ||
      !same(&before, &after, offsetof(struct ax_archive_cache_state, entries)) ||
      (next != 0xf0305008u && (next < 2u || next >= limit || next >= 65536u)))
    return retain(o, AX_ARCHIVE_V2_E_BINDING);
  for (uint32_t i = 0; i < before.count; ++i)
    if (before.entries[i].buffer != after.entries[i].buffer)
      return retain(o, AX_ARCHIVE_V2_E_BINDING);
  if (o->attempted != 1 || o->live != 1 || o->release_attempted || o->poisoned || o->first_status ||
      o->pointer || o->token)
    return retain(o, AX_ARCHIVE_V2_E_BINDING);
  o->release_attempted = 1;
  o->live = 0;
  *output = next;
  return 0;
}
static int unowned(const struct ax_archive_cache_state* s) {
  if (!state_valid(s))
    return 0;
  for (uint32_t i = 0; i < s->count; ++i)
    if (s->entries[i].flags & 0xff00u)
      return 0;
  return 1;
}
static int reference_matches(const struct ax_archive_cache_state* before,
                             const struct ax_archive_cache_state* now, uint32_t index,
                             uint32_t normalized_sector, uint32_t references,
                             uint32_t acquired_flags) {
  if (!state_valid(now) || !same(before, now, offsetof(struct ax_archive_cache_state, entries)))
    return 0;
  for (uint32_t i = 0; i < now->count; ++i) {
    if (i != index) {
      if (!same(&before->entries[i], &now->entries[i], sizeof now->entries[i]))
        return 0;
      continue;
    }
    const struct ax_archive_cache_entry* e = &now->entries[i];
    uint32_t priority = e->flags >> 16 & 255u;
    if (e->buffer != before->entries[i].buffer || e->sector != normalized_sector ||
        (e->flags & 255u) != 1u || (e->flags >> 8 & 255u) != references || e->flags >> 24 ||
        (priority != 5u && priority != 10u) ||
        (acquired_flags && e->flags != (acquired_flags & ~0xff00u)))
      return 0;
  }
  return 1;
}

int32_t ax_archive_cache_slot_locked(struct ax_archive_cache_owner* o,
                                     const struct ax_archive_directory_state* scope,
                                     uint32_t cluster, uint32_t cluster_slot,
                                     uint32_t logical_index, struct ax_archive_v2_slot* output) {
  if (!o || !scope || !output || overlap(o, sizeof *o, scope, sizeof *scope) ||
      overlap(o, sizeof *o, output, sizeof *output) ||
      overlap(scope, sizeof *scope, output, sizeof *output))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  if (o->attempted || o->live || o->release_attempted || o->poisoned || o->token || o->pointer ||
      o->first_status)
    return AX_ARCHIVE_V2_E_BINDING;
  struct ax_archive_cache_state before, after;
  if (!scope_matches(scope) || ax_archive_cache_native_state(&before) || !unowned(&before))
    return fail(o, AX_ARCHIVE_V2_E_BINDING);
  /* No result/state writes into original native metadata or cache buffers. */
  if (!outside_native(o, sizeof *o, &before, scope) ||
      !outside_native(output, sizeof *output, &before, scope))
    return AX_ARCHIVE_V2_E_ARGUMENT;
  uint32_t clusters = (before.total_sectors - before.data_sector) / before.cluster_sectors;
  uint32_t cluster_bytes = before.logical_bytes * before.cluster_sectors;
  if (cluster < 2u || cluster >= 65536u || cluster - 2u >= clusters ||
      cluster_slot >= cluster_bytes / 32u)
    return fail(o, AX_ARCHIVE_V2_E_ARGUMENT);
  uint32_t position = cluster_slot * 32u;
  uint32_t sector = before.data_sector + (cluster - 2u) * before.cluster_sectors +
                    position / before.logical_bytes;
  uint32_t offset = position & (before.logical_bytes - 1u);
  uint32_t translated = sector + before.logical_base;
  uint32_t normalized = translated >> before.block_shift;
  uint32_t buffer_offset = (translated & ((1u << before.block_shift) - 1u)) * before.logical_bytes;
  if (!scope_matches(scope))
    return fail(o, AX_ARCHIVE_V2_E_BINDING);
  /* Publication precedes the call: even a NULL result has unknown native
   * reference ownership, so the outer owner must remain retained. */
  o->attempted = o->live = 1;
  o->pointer = ax_archive_cache_native_acquire(sector, &o->token);
  uint32_t index = o->token & 0xffffu;
  if (!o->pointer || (o->token & 0xffff0000u) != 0x5a000000u || index >= before.count ||
      !scope_matches(scope) || ax_archive_cache_native_state(&after) ||
      !reference_matches(&before, &after, index, normalized, 1u, 0) ||
      (uintptr_t)o->pointer != (uintptr_t)before.entries[index].buffer + buffer_offset ||
      buffer_offset > before.stride - before.logical_bytes)
    return retain(o, AX_ARCHIVE_V2_E_BINDING);
  uint32_t acquired_flags = after.entries[index].flags;
  uint32_t token = o->token;
  const uint8_t* pointer = o->pointer;
  if (!owner_matches(o, token, pointer, 0))
    return retain(o, AX_ARCHIVE_V2_E_BINDING);
  struct ax_archive_v2_slot result = {
      .index = logical_index, .role = AX_ARCHIVE_V2_SFN, .token_low = sector, .token_high = offset};
  ax_archive_cache_native_copy(pointer, offset, result.raw);
  if (!scope_matches(scope) || ax_archive_cache_native_state(&after) ||
      !reference_matches(&before, &after, index, normalized, 1u, 0) ||
      after.entries[index].flags != acquired_flags || !owner_matches(o, token, pointer, 0))
    return retain(o, AX_ARCHIVE_V2_E_BINDING);
  o->release_attempted = 1;
  int32_t status = ax_archive_cache_native_release(token);
  if (status || !scope_matches(scope) || ax_archive_cache_native_state(&after) ||
      !reference_matches(&before, &after, index, normalized, 0u, acquired_flags) ||
      !owner_matches(o, token, pointer, 1))
    return retain(o, status ? status : AX_ARCHIVE_V2_E_BINDING);
  o->live = 0;
  *output = result;
  return 0;
}
