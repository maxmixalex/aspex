/* SPDX-License-Identifier: MIT */
#include "aspex_paged.h"
#include <stddef.h>
#include <stdint.h>

#define AXP_MAGIC 0x3150584du
#define AXP_MAX 0x7fffffffu
struct frame {
  ax_u32 page, valid, dirty, token;
};
struct axp_store {
  ax_u32 magic, closing, file_closed, next_token, hand;
  ax_i32 file;
  struct axp_config config;
  struct axp_backend backend;
  struct axp_stats stats;
  struct frame* frames;
  ax_u32* backing_slot;
  ax_u8* cache;
};

static void zero(void* data, ax_u32 bytes) {
  ax_u8* p = data;
  while (bytes--)
    *p++ = 0;
}
static void copy(void* output, const void* input, ax_u32 bytes) {
  ax_u8* out = output;
  const ax_u8* in = input;
  while (bytes--)
    *out++ = *in++;
}
static void add(ax_u32* value, ax_u32 amount) {
  *value = amount > 0xffffffffu - *value ? 0xffffffffu : *value + amount;
}
static ax_u32 pages(const struct axp_config* c) {
  return 1u + (c->logical_bytes - 1u) / c->page_bytes;
}
static ax_status layout(const struct axp_config* c, ax_u32* total, ax_u32* metadata) {
  if (!c || c->size < sizeof(*c) || !c->logical_bytes || c->logical_bytes > AXP_MAX ||
      c->page_bytes < 512u || c->page_bytes > 65536u || (c->page_bytes & (c->page_bytes - 1u)) ||
      !c->cache_pages || c->cache_pages > 1024u || c->cache_pages > pages(c) || !c->ram_limit_bytes)
    return AX_E_ARGUMENT;
  /* Full padded backing pages must fit the existing signed seek/count range.
   * Dense slots avoid zero-filling a huge gap after a high logical-page write. */
  if (pages(c) > AXP_MAX / c->page_bytes)
    return AX_E_RANGE;
  ax_u32 map_bytes = pages(c) * (ax_u32)sizeof(ax_u32);
  ax_u32 meta =
      (ax_u32)sizeof(struct axp_store) + c->cache_pages * (ax_u32)sizeof(struct frame) + map_bytes;
  meta = (meta + 7u) & ~7u;
  ax_u32 size = meta + c->cache_pages * c->page_bytes;
  if (size > c->ram_limit_bytes)
    return AX_E_RESOURCE;
  *total = size;
  *metadata = meta;
  return AX_OK;
}
ax_status axp_required_ram(const struct axp_config* c, ax_u32* bytes) {
  ax_u32 total, metadata;
  if (!bytes)
    return AX_E_ARGUMENT;
  ax_status result = layout(c, &total, &metadata);
  if (!result)
    *bytes = total;
  return result;
}
static ax_status create_store(const struct axp_config* c, const struct axp_backend* b,
                              struct axp_store** out, int lazy) {
  ax_u32 bytes, metadata;
  if (!out || !b || !b->allocate || !b->release || !b->open || !b->close || !b->read_at ||
      !b->write_at)
    return AX_E_ARGUMENT;
  *out = NULL;
  ax_status status = layout(c, &bytes, &metadata);
  if (status)
    return status;
  struct axp_store* s = b->allocate(b->context, bytes);
  if (!s)
    return AX_E_RESOURCE;
  zero(s, bytes);
  s->config = *c;
  s->backend = *b;
  s->frames = (struct frame*)(s + 1);
  s->backing_slot = (ax_u32*)(s->frames + c->cache_pages);
  s->cache = (ax_u8*)s + metadata;
  s->magic = AXP_MAGIC;
  s->next_token = 1;
  s->stats = (struct axp_stats){.size = sizeof(s->stats),
                                .logical_bytes = c->logical_bytes,
                                .allocated_ram_bytes = bytes,
                                .cache_bytes = c->cache_pages * c->page_bytes,
                                .metadata_bytes = metadata,
                                .cache_pages = c->cache_pages};
  if (lazy) {
    /* No file token or volume lease exists until the first actual page I/O. */
    s->file_closed = 1;
    *out = s;
    return AX_OK;
  }
  s->file = b->open(b->context);
  if (s->file <= 0) {
    status = s->file < 0 ? s->file : AX_E_IO;
    s->closing = s->file_closed = 1;
    s->stats.io_errors = 1;
    /* Preserve a retry owner if two backend failures prevent rollback. No
     * file was opened, so later destroy must only retry the RAM release. */
    if (b->release(b->context, s))
      *out = s;
    return status;
  }
  *out = s;
  return AX_OK;
}
ax_status axp_create_with_backend(const struct axp_config* c, const struct axp_backend* b,
                                  struct axp_store** out) {
  return create_store(c, b, out, 0);
}
ax_status axp_create_lazy_with_backend(const struct axp_config* c, const struct axp_backend* b,
                                       struct axp_store** out) {
  return create_store(c, b, out, 1);
}
static int valid(const struct axp_store* s) {
  return s && s->magic == AXP_MAGIC;
}
static int backed(const struct axp_store* s, ax_u32 page) {
  return s->backing_slot[page] != 0;
}
static ax_u32 page_bytes(const struct axp_store* s, ax_u32 page) {
  ax_u32 remaining = s->config.logical_bytes - page * s->config.page_bytes;
  return remaining < s->config.page_bytes ? remaining : s->config.page_bytes;
}
static ax_status io(struct axp_store* s, ax_u32 slot, int write) {
  struct frame* f = &s->frames[slot];
  ax_u32 done = 0, bytes = s->config.page_bytes;
  ax_u32 slot_number = backed(s, f->page) ? s->backing_slot[f->page] - 1u : s->stats.backed_pages;
  ax_u32 offset = slot_number * s->config.page_bytes;
  ax_u8* data = s->cache + slot * s->config.page_bytes;
  if (!s->file) {
    ax_i32 file = s->backend.open(s->backend.context);
    if (file <= 0) {
      add(&s->stats.io_errors, 1);
      return file < 0 ? file : AX_E_IO;
    }
    s->file = file;
    s->file_closed = 0;
  }
  while (done < bytes) {
    ax_i32 n = write ? s->backend.write_at(s->backend.context, s->file, offset + done, data + done,
                                           bytes - done)
                     : s->backend.read_at(s->backend.context, s->file, offset + done, data + done,
                                          bytes - done);
    if (n <= 0 || (ax_u32)n > bytes - done) {
      add(&s->stats.io_errors, 1);
      return n < 0 ? n : AX_E_IO;
    }
    done += (ax_u32)n;
    add(write ? &s->stats.write_bytes : &s->stats.read_bytes, (ax_u32)n);
  }
  if (write) {
    if (!backed(s, f->page)) {
      s->backing_slot[f->page] = slot_number + 1u;
      ++s->stats.backed_pages;
    }
    f->dirty = 0;
    add(&s->stats.page_writes, 1);
  } else {
    add(&s->stats.page_reads, 1);
  }
  return AX_OK;
}
static ax_status busy(struct axp_store* s) {
  add(&s->stats.busy_errors, 1);
  return AX_E_BUSY;
}
ax_status axp_pin(struct axp_store* s, ax_u32 offset, ax_u32 mode, struct axp_view* view) {
  if (!valid(s))
    return AX_E_HANDLE;
  if (!view || (mode != AXP_READ && mode != AXP_WRITE))
    return AX_E_ARGUMENT;
  if (s->closing)
    return AX_E_BUSY;
  if (offset >= s->config.logical_bytes)
    return AX_E_RANGE;
  if (!s->next_token)
    return AX_E_RESOURCE;
  ax_u32 page = offset / s->config.page_bytes, slot = s->config.cache_pages;
  for (ax_u32 i = 0; i < s->config.cache_pages; ++i)
    if (s->frames[i].valid && s->frames[i].page == page) {
      if (s->frames[i].token)
        return busy(s);
      slot = i;
      add(&s->stats.hits, 1);
      break;
    }
  if (slot == s->config.cache_pages) {
    add(&s->stats.misses, 1);
    /* Deterministic bounded round-robin replacement, preferring empty slots.
     * Pins are never evicted. No allocation is performed on a page fault. */
    for (ax_u32 i = 0; i < s->config.cache_pages; ++i)
      if (!s->frames[i].valid) {
        slot = i;
        break;
      }
    if (slot == s->config.cache_pages)
      for (ax_u32 n = 0; n < s->config.cache_pages; ++n) {
        ax_u32 candidate = (s->hand + n) % s->config.cache_pages;
        if (!s->frames[candidate].token) {
          slot = candidate;
          break;
        }
      }
    if (slot == s->config.cache_pages)
      return busy(s);
    struct frame* f = &s->frames[slot];
    if (f->valid && f->dirty) {
      ax_status status = io(s, slot, 1);
      if (status)
        return status;
    }
    if (f->valid)
      add(&s->stats.evictions, 1);
    *f = (struct frame){.page = page};
    if (backed(s, page)) {
      ax_status status = io(s, slot, 0);
      if (status)
        return status;
    } else {
      zero(s->cache + slot * s->config.page_bytes, s->config.page_bytes);
    }
    f->valid = 1;
    s->hand = (slot + 1u) % s->config.cache_pages;
  }
  struct frame* f = &s->frames[slot];
  f->token = s->next_token++;
  if (mode == AXP_WRITE)
    f->dirty = 1;
  ax_u32 in_page = offset % s->config.page_bytes;
  *view = (struct axp_view){s->cache + slot * s->config.page_bytes + in_page,
                            page_bytes(s, page) - in_page, s, slot, f->token};
  return AX_OK;
}
ax_status axp_unpin(struct axp_store* s, struct axp_view* v) {
  if (!valid(s) || !v || v->owner != s || v->slot >= s->config.cache_pages || !v->token ||
      s->frames[v->slot].token != v->token)
    return AX_E_HANDLE;
  s->frames[v->slot].token = 0;
  *v = (struct axp_view){0};
  return AX_OK;
}
static ax_status transfer(struct axp_store* s, ax_u32 offset, void* data, ax_u32 count,
                          ax_u32* completed, int write) {
  if (!completed)
    return AX_E_ARGUMENT;
  *completed = 0;
  if (!valid(s))
    return AX_E_HANDLE;
  if (s->closing)
    return AX_E_BUSY;
  if (offset > s->config.logical_bytes || count > s->config.logical_bytes - offset)
    return AX_E_RANGE;
  if (count && !data)
    return AX_E_ARGUMENT;
  ax_u8* p = data;
  while (*completed < count) {
    struct axp_view v;
    ax_status status = axp_pin(s, offset + *completed, write ? AXP_WRITE : AXP_READ, &v);
    if (status)
      return status;
    ax_u32 n = count - *completed;
    if (n > v.bytes)
      n = v.bytes;
    if (write)
      copy(v.data, p + *completed, n);
    else
      copy(p + *completed, v.data, n);
    axp_unpin(s, &v);
    *completed += n;
  }
  return AX_OK;
}
ax_status axp_read(struct axp_store* s, ax_u32 offset, void* data, ax_u32 count,
                   ax_u32* completed) {
  return transfer(s, offset, data, count, completed, 0);
}
ax_status axp_write(struct axp_store* s, ax_u32 offset, const void* data, ax_u32 count,
                    ax_u32* completed) {
  return transfer(s, offset, (void*)data, count, completed, 1);
}
ax_status axp_flush(struct axp_store* s) {
  if (!valid(s))
    return AX_E_HANDLE;
  if (s->closing)
    return AX_E_BUSY;
  for (ax_u32 i = 0; i < s->config.cache_pages; ++i)
    if (s->frames[i].token)
      return busy(s);
  for (ax_u32 i = 0; i < s->config.cache_pages; ++i)
    if (s->frames[i].valid && s->frames[i].dirty) {
      ax_status status = io(s, i, 1);
      if (status)
        return status;
    }
  return AX_OK;
}
ax_status axp_get_stats(const struct axp_store* s, struct axp_stats* result) {
  if (!valid(s))
    return AX_E_HANDLE;
  if (!result || result->size < sizeof(*result))
    return AX_E_ARGUMENT;
  *result = s->stats;
  for (ax_u32 i = 0; i < s->config.cache_pages; ++i) {
    result->resident_pages += !!s->frames[i].valid;
    result->pinned_pages += !!s->frames[i].token;
    result->dirty_pages += !!s->frames[i].dirty;
  }
  return AX_OK;
}
ax_status axp_destroy(struct axp_store** owner) {
  if (!owner || !valid(*owner))
    return AX_E_HANDLE;
  struct axp_store* s = *owner;
  for (ax_u32 i = 0; i < s->config.cache_pages; ++i)
    if (s->frames[i].token)
      return busy(s);
  s->closing = 1;
  if (!s->file_closed) {
    ax_status status = s->backend.close(s->backend.context, s->file);
    if (status) {
      add(&s->stats.io_errors, 1);
      return status;
    }
    s->file_closed = 1;
  }
  const struct axp_backend backend = s->backend;
  ax_status status = backend.release(backend.context, s);
  if (!status)
    *owner = NULL;
  return status;
}
