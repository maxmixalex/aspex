#include "ax_stock_chain.h"
#include "stock_chain_native.h"
#include "stock_journal_native.h"

static int32_t fail(struct ax_stock_chain* s, int32_t status) {
  if (!s->poisoned)
    s->first_status = status;
  s->poisoned = 1;
  /* A native allocation-read error can leave an internal cache owner
   * uncertain. Prevent the enclosing journal from releasing the same arena
   * or FS lease merely because its own file descriptors happen to be closed. */
  if (s->owner && !s->owner->poisoned) {
    s->owner->first_status = status;
    s->owner->poisoned = 1;
  }
  return status;
}
static uint32_t equal(const void* a, const void* b, uint32_t bytes) {
  const uint8_t *x = a, *y = b;
  uint32_t difference = 0;
  for (uint32_t i = 0; i < bytes; ++i)
    difference |= x[i] ^ y[i];
  return !difference;
}
static int32_t lease(struct ax_stock_chain* s) {
  struct ax_stock_journal_state state;
  struct ax_stock_chain_geometry geometry;
  if (!s->owner || !ax_stock_journal_quiescent(s->owner) || !s->owner->lease_owned ||
      ax_sj_state(&state) || state.thread != s->owner->thread || state.manager ||
      state.fs_pointer != 0x1f84cu || state.fs_count != 1 || state.fs_owner != state.thread ||
      (state.nand_count && state.nand_owner == state.thread) || ax_sc_geometry(&geometry) ||
      !equal(&geometry, &s->geometry, sizeof geometry))
    return fail(s, AX_REMOVAL_E_RECOVERY);
  return 0;
}
static uint32_t cluster_shift(const struct ax_stock_chain* s) {
  uint32_t shift = 0, sectors = s->geometry.cluster_sectors;
  while (sectors > 1u) {
    sectors >>= 1;
    ++shift;
  }
  return shift;
}
static uint32_t cluster_valid(const struct ax_stock_chain* s, uint32_t cluster) {
  return cluster >= 2u && cluster < AX_STOCK_CHAIN_LIMIT &&
         cluster - 2u < ((s->geometry.total_sectors - s->geometry.data_sector) >> cluster_shift(s));
}
static int32_t visit(struct ax_stock_chain* s, uint32_t cluster) {
  if (!cluster_valid(s, cluster))
    return fail(s, AX_REMOVAL_E_RANGE);
  uint32_t index = cluster / 8u, mask = 1u << (cluster & 7u);
  if (s->visited[index] & mask)
    return fail(s, AX_REMOVAL_E_CONFLICT);
  s->visited[index] |= (uint8_t)mask;
  return 0;
}
static int32_t begin(struct ax_stock_chain* s) {
  if (!s || !s->initialized)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->busy)
    return AX_REMOVAL_E_BUSY;
  if (s->poisoned)
    return AX_REMOVAL_E_RECOVERY;
  if (lease(s))
    return AX_REMOVAL_E_RECOVERY;
  s->busy = 1;
  s->count = 0;
  for (uint32_t i = 0; i < sizeof s->visited; ++i)
    s->visited[i] = 0;
  return 0;
}
static int32_t finish(struct ax_stock_chain* s, int32_t status) {
  if (!status)
    status = lease(s);
  if (status)
    fail(s, status);
  else if (++s->sequence == 0)
    status = fail(s, AX_REMOVAL_E_RANGE);
  s->busy = 0;
  return status;
}
int32_t ax_stock_chain_init(struct ax_stock_chain* s, struct ax_stock_journal* owner) {
  if (!s || !owner)
    return AX_REMOVAL_E_ARGUMENT;
  if (s->initialized || s->busy || s->poisoned)
    return AX_REMOVAL_E_RECOVERY;
  s->initialized = 1;
  s->owner = owner;
  if (ax_sc_geometry(&s->geometry))
    return fail(s, AX_REMOVAL_E_RECOVERY);
  const struct ax_stock_chain_geometry* g = &s->geometry;
  if (g->sector_bytes < 512u || g->sector_bytes > 4096u ||
      (g->sector_bytes & (g->sector_bytes - 1u)) || !g->cluster_sectors ||
      g->cluster_sectors > 128u || (g->cluster_sectors & (g->cluster_sectors - 1u)) ||
      g->kind < 1u || g->kind > 3u || !g->fat_sector || g->fat_sector >= g->data_sector ||
      g->data_sector >= g->total_sectors || g->sector_shift > 12u ||
      (1u << g->sector_shift) != g->sector_bytes || g->sector_mask != g->sector_bytes - 1u ||
      ((g->total_sectors - g->data_sector) >> cluster_shift(s)) > AX_STOCK_CHAIN_LIMIT - 2u)
    return fail(s, AX_REMOVAL_E_RANGE);
  return lease(s);
}
int32_t ax_stock_chain_collect(struct ax_stock_chain* s, uint32_t first, uint32_t bytes,
                               struct ax_stock_chain_link* links, uint32_t capacity) {
  if ((!links && capacity) || capacity > AX_STOCK_CHAIN_LIMIT - 2u)
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = begin(s);
  if (status)
    return status;
  if (!first)
    return finish(s, bytes ? AX_REMOVAL_E_CONFLICT : 0);
  uint32_t cluster = first;
  for (;;) {
    if (s->count >= capacity) {
      status = AX_REMOVAL_E_RANGE;
      break;
    }
    status = visit(s, cluster);
    if (status || lease(s)) {
      status = status ? status : AX_REMOVAL_E_RECOVERY;
      break;
    }
    uint32_t next = ax_sc_next(cluster);
    if (lease(s)) {
      status = AX_REMOVAL_E_RECOVERY;
      break;
    }
    links[s->count++] = (struct ax_stock_chain_link){cluster, next};
    if (next == AX_STOCK_CHAIN_EOF)
      break;
    if (!cluster_valid(s, next)) {
      status = AX_REMOVAL_E_CONFLICT;
      break;
    }
    cluster = next;
  }
  uint32_t cluster_bytes = s->geometry.sector_bytes * s->geometry.cluster_sectors;
  if (!status && s->count < (bytes >> (s->geometry.sector_shift + cluster_shift(s))) +
                                ((bytes & (cluster_bytes - 1u)) != 0))
    status = AX_REMOVAL_E_CONFLICT;
  return finish(s, status);
}
int32_t ax_stock_chain_check(struct ax_stock_chain* s, const struct ax_stock_chain_link* links,
                             uint32_t count, uint32_t freed) {
  if ((!links && count) || count > AX_STOCK_CHAIN_LIMIT - 2u || freed > 1u)
    return AX_REMOVAL_E_ARGUMENT;
  int32_t status = begin(s);
  if (status)
    return status;
  for (uint32_t i = 0; i < count; ++i) {
    if (links[i].next != (i + 1u == count ? AX_STOCK_CHAIN_EOF : links[i + 1u].cluster) ||
        visit(s, links[i].cluster)) {
      status = AX_REMOVAL_E_CONFLICT;
      break;
    }
    if (lease(s)) {
      status = AX_REMOVAL_E_RECOVERY;
      break;
    }
    uint32_t actual = ax_sc_next(links[i].cluster);
    if (lease(s)) {
      status = AX_REMOVAL_E_RECOVERY;
      break;
    }
    ++s->count;
    if (actual != (freed ? 0 : links[i].next)) {
      status = AX_REMOVAL_E_CONFLICT;
      break;
    }
  }
  return finish(s, status);
}
