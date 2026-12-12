#include "private.h"
#define RECORD_BYTES 40u
#define RECORD_MAGIC 0x364D4341u    /* Legacy ACM6 journal. */
#define DIRECTORY_MAGIC 0x37445841u /* AXD7 */
#define STAGE_MAGIC 0x37535841u     /* AXS7 */
#define ACTIVE AXL_RECORD_ACTIVE
#define REMOVED AXL_RECORD_REMOVED
#define DISABLED AXL_RECORD_DISABLED
struct index_record {
  uint32_t valid, sequence, value, extra, journal;
};
struct catalog {
  struct axl_record* records;
  uint32_t count;
  struct index_record extent;
};
static uint32_t bank_file(uint32_t slot, uint32_t bank) {
  return 2u + slot * 4u + bank;
}
static uint32_t journal_file(uint32_t slot, uint32_t journal) {
  return 4u + slot * 4u + journal;
}
static uint32_t stage_file(uint32_t bank) {
  return bank ? AXL_STAGE_BANK1 : AXL_STAGE_FILE;
}

/* All bulk operations are sequential. The working buffer does not scale
 * with an application, and every successful open has exactly one close. */
int32_t axl_file_read(const struct axl_io* io, uint32_t file, void* p, uint32_t capacity,
                      uint32_t* bytes) {
  uint8_t *q = p, tail;
  uint32_t done = 0, chunk;
  int32_t fd, n, s = AXL_OK;
  *bytes = 0;
  fd = io->open(io->user, file, 0);
  if (fd < 0)
    return fd == AXL_E_NOFILE ? AXL_E_NOFILE : AXL_E_IO;
  while (done < capacity) {
    chunk = capacity - done;
    if (chunk > 512)
      chunk = 512;
    n = io->read(io->user, fd, q + done, chunk);
    if (n < 0 || (uint32_t)n > chunk) {
      s = AXL_E_IO;
      break;
    }
    if (!n)
      break;
    done += (uint32_t)n;
  }
  if (!s && done == capacity) {
    n = io->read(io->user, fd, &tail, 1);
    if (n)
      s = n < 0 ? AXL_E_IO : AXL_E_FORMAT;
  }
  if (io->close(io->user, fd) != 0)
    s = AXL_E_IO;
  *bytes = done;
  return s;
}
static int32_t write_all(const struct axl_io* io, int32_t fd, const uint8_t* p, uint32_t count) {
  uint32_t done = 0, chunk;
  int32_t n;
  while (done < count) {
    chunk = count - done;
    if (chunk > 512)
      chunk = 512;
    n = io->write(io->user, fd, p + done, chunk);
    if (n <= 0 || (uint32_t)n > chunk)
      return AXL_E_IO;
    done += (uint32_t)n;
  }
  return AXL_OK;
}
int32_t axl_file_replace(const struct axl_io* io, uint32_t file, const void* p, uint32_t bytes) {
  int32_t fd = io->open(io->user, file, 1), s;
  if (fd < 0)
    return AXL_E_IO;
  s = write_all(io, fd, p, bytes);
  if (io->close(io->user, fd) != 0)
    s = AXL_E_IO;
  return s;
}
static int32_t file_size(const struct axl_io* io, uint32_t file, uint32_t* size) {
  uint8_t b[512];
  int32_t fd, n, s = AXL_OK;
  uint32_t count = 0;
  *size = 0;
  fd = io->open(io->user, file, 0);
  if (fd < 0)
    return fd == AXL_E_NOFILE ? fd : AXL_E_IO;
  for (;;) {
    n = io->read(io->user, fd, b, sizeof(b));
    if (n < 0 || n > (int32_t)sizeof(b)) {
      s = AXL_E_IO;
      break;
    }
    if (!n)
      break;
    if ((uint32_t)n > 0x7FFFFFFFu - count) {
      s = AXL_E_RESOURCE;
      break;
    }
    count += (uint32_t)n;
  }
  if (io->close(io->user, fd) != 0)
    s = AXL_E_IO;
  *size = count;
  return s;
}
/* Copy a committed prefix to an inactive file and optionally append bytes.
 * No append/rename/seek service is presumed available in the stock OS. */
static int32_t copy_append(const struct axl_io* io, uint32_t source, uint32_t destination,
                           uint32_t old_bytes, const uint8_t* append, uint32_t count) {
  uint8_t b[512], tail;
  uint32_t left = old_bytes, n;
  int32_t in, out = -1, s;
  in = io->open(io->user, source, 0);
  if (in < 0)
    return in == AXL_E_NOFILE ? in : AXL_E_IO;
  out = io->open(io->user, destination, 1);
  if (out < 0) {
    s = AXL_E_IO;
    goto done;
  }
  while (left) {
    n = left > sizeof(b) ? sizeof(b) : left;
    s = axl_exact(io, in, b, n);
    if (s)
      goto done;
    s = write_all(io, out, b, n);
    if (s)
      goto done;
    left -= n;
  }
  s = io->read(io->user, in, &tail, 1);
  if (s) {
    s = s < 0 ? AXL_E_IO : AXL_E_STATE;
    goto done;
  }
  s = write_all(io, out, append, count);
done:
  if (out >= 0 && io->close(io->user, out) != 0)
    s = AXL_E_IO;
  if (io->close(io->user, in) != 0)
    s = AXL_E_IO;
  return s;
}
static int bad_structural(int32_t s) {
  return s == AXL_E_STATE || s == AXL_E_FORMAT;
}
static int32_t read_index(const struct axl_io* io, uint32_t file, uint32_t magic, uint32_t journal,
                          struct index_record* r) {
  uint8_t b[24];
  uint32_t n, c;
  int32_t s;
  axl_zero(r, sizeof(*r));
  s = axl_file_read(io, file, b, sizeof(b), &n);
  if (s == AXL_E_NOFILE || (!s && !n))
    return AXL_OK;
  if (s)
    return s;
  if (n != sizeof(b))
    return AXL_E_STATE;
  c = axl_u32(b + 20);
  axl_w32(b + 20, 0);
  if (axl_u32(b) != magic || axl_u32(b + 4) != 1 || ~axl_crc(~0u, b, sizeof(b)) != c)
    return AXL_E_STATE;
  r->sequence = axl_u32(b + 8);
  r->value = axl_u32(b + 12);
  r->extra = axl_u32(b + 16);
  r->journal = journal;
  if (!r->sequence || r->sequence > 0x7FFFFFFFu)
    return AXL_E_STATE;
  if (magic == DIRECTORY_MAGIC
          ? (r->value < AXL_LEGACY_SLOTS || r->value > AXL_SLOT_REPRESENTATION_MAX || r->extra)
          : (r->value > 1 || r->extra > 0x7FFFFFFFu))
    return AXL_E_STATE;
  r->valid = 1;
  return AXL_OK;
}
static int32_t select_index(const struct axl_io* io, uint32_t first, uint32_t magic,
                            struct index_record* out) {
  /* Keep the output defined on every failure path, including failed reads. */
  axl_zero(out, sizeof(*out));
  struct index_record a, b;
  int32_t sa = read_index(io, first, magic, 0, &a), sb = read_index(io, first + 1, magic, 1, &b);
  if (sa && !bad_structural(sa))
    return sa;
  if (sb && !bad_structural(sb))
    return sb;
  if (sa)
    a.valid = 0;
  if (sb)
    b.valid = 0;
  if (!a.valid && !b.valid) {
    return sa ? sa : sb;
  }
  if (a.valid && b.valid && a.sequence == b.sequence)
    return AXL_E_CONFLICT;
  *out = (!b.valid || (a.valid && a.sequence > b.sequence)) ? a : b;
  return AXL_OK;
}
static int32_t commit_index(const struct axl_io* io, uint32_t first, uint32_t magic,
                            const struct index_record* old, struct index_record* next) {
  uint8_t b[24], check[24];
  uint32_t n, i;
  int32_t s;
  if (old->valid && old->sequence == 0x7FFFFFFFu)
    return AXL_E_EXHAUSTED;
  next->sequence = old->valid ? old->sequence + 1 : 1;
  next->journal = old->valid ? 1u - old->journal : 0;
  axl_zero(b, sizeof(b));
  axl_w32(b, magic);
  axl_w32(b + 4, 1);
  axl_w32(b + 8, next->sequence);
  axl_w32(b + 12, next->value);
  axl_w32(b + 16, next->extra);
  axl_w32(b + 20, ~axl_crc(~0u, b, sizeof(b)));
  s = axl_file_replace(io, first + next->journal, b, sizeof(b));
  if (s)
    return s;
  s = axl_file_read(io, first + next->journal, check, sizeof(check), &n);
  if (s)
    return s;
  if (n != sizeof(b))
    return AXL_E_IO;
  for (i = 0; i < n; i++)
    if (b[i] != check[i])
      return AXL_E_IO;
  next->valid = 1;
  return AXL_OK;
}
static int32_t stage_record(const struct axl_io* io, struct index_record* r) {
  int32_t s = select_index(io, AXL_STAGE_JOURNAL0, STAGE_MAGIC, r);
  if (s)
    return s;
  if (!r->valid) {
    r->value = 0;
    return file_size(io, AXL_STAGE_FILE, &r->extra);
  }
  return AXL_OK;
}
static int32_t read_record(const struct axl_io* io, uint32_t slot, uint32_t journal,
                           struct axl_record* r) {
  uint8_t b[RECORD_BYTES];
  uint32_t n, c;
  int32_t s;
  axl_zero(r, sizeof(*r));
  s = axl_file_read(io, journal_file(slot, journal), b, sizeof(b), &n);
  if (s == AXL_E_NOFILE || (!s && !n))
    return AXL_OK;
  if (s)
    return s;
  if (n != RECORD_BYTES)
    return AXL_E_STATE;
  c = axl_u32(b + 36);
  axl_w32(b + 36, 0);
  if (axl_u32(b) != RECORD_MAGIC || axl_u32(b + 4) != 1 || ~axl_crc(~0u, b, sizeof(b)) != c)
    return AXL_E_STATE;
  r->sequence = axl_u32(b + 8);
  r->state = axl_u32(b + 12);
  r->bank = axl_u32(b + 16);
  r->app_id = axl_u32(b + 20);
  r->version = axl_u32(b + 24);
  r->content_crc = axl_u32(b + 28);
  r->file_bytes = axl_u32(b + 32);
  if (!r->sequence || r->sequence > 0x7FFFFFFFu || r->state < ACTIVE || r->state > DISABLED ||
      r->bank > 1 || !r->app_id || r->app_id > 0x7FFFFFFFu || !r->version ||
      r->version > 0x7FFFFFFFu)
    return AXL_E_STATE;
  if (r->state == REMOVED ? (r->file_bytes || r->content_crc)
                          : (r->file_bytes < 128 || r->file_bytes > 0x7FFFFFFFu))
    return AXL_E_STATE;
  r->valid = 1;
  r->journal = journal;
  return AXL_OK;
}
static int32_t slot_record(const struct axl_io* io, uint32_t slot, struct axl_record* out) {
  struct axl_record a, b;
  int32_t sa = read_record(io, slot, 0, &a), sb = read_record(io, slot, 1, &b);
  if (sa && !bad_structural(sa))
    return sa;
  if (sb && !bad_structural(sb))
    return sb;
  if (sa)
    a.valid = 0;
  if (sb)
    b.valid = 0;
  if (!a.valid && !b.valid) {
    axl_zero(out, sizeof(*out));
    return sa ? sa : sb;
  }
  if (a.valid && b.valid && a.sequence == b.sequence)
    return AXL_E_CONFLICT;
  *out = (!b.valid || (a.valid && a.sequence > b.sequence)) ? a : b;
  return AXL_OK;
}
static void catalog_free(const struct axl_io* io, struct catalog* c) {
  if (c->records)
    io->release(io->user, c->records);
  axl_zero(c, sizeof(*c));
}
static int32_t catalog_read(const struct axl_io* io, struct catalog* c) {
  uint32_t i, j;
  int32_t s;
  axl_zero(c, sizeof(*c));
  s = select_index(io, AXL_DIRECTORY0, DIRECTORY_MAGIC, &c->extent);
  if (s)
    return s;
  c->count = c->extent.valid ? c->extent.value : AXL_LEGACY_SLOTS;
  if (c->count > 0xFFFFFFFFu / (uint32_t)sizeof(*c->records))
    return AXL_E_RESOURCE;
  c->records = io->allocate(io->user, c->count * (uint32_t)sizeof(*c->records));
  if (!c->records)
    return AXL_E_RESOURCE;
  for (i = 0; i < c->count; i++) {
    s = slot_record(io, i, &c->records[i]);
    if (s)
      goto fail;
  }
  for (i = 0; i < c->count; i++)
    for (j = i + 1; j < c->count; j++)
      if (c->records[i].valid && c->records[j].valid && c->records[i].state != REMOVED &&
          c->records[j].state != REMOVED && c->records[i].app_id == c->records[j].app_id) {
        s = AXL_E_CONFLICT;
        goto fail;
      }
  return AXL_OK;
fail:
  catalog_free(io, c);
  return s;
}
static int find(const struct catalog* c, uint32_t id) {
  uint32_t i;
  for (i = 0; i < c->count; i++)
    if (c->records[i].valid && c->records[i].state != REMOVED && c->records[i].app_id == id)
      return (int)i;
  return -1;
}
int32_t axl_find(const struct axl_io* io, uint32_t id, struct axl_record* record, uint32_t* file) {
  struct catalog c;
  int slot;
  int32_t s;
  if (!record || !file || !axl_io_valid(io) || !id || id > 0x7FFFFFFFu)
    return AXL_E_ARGUMENT;
  s = catalog_read(io, &c);
  if (s)
    return s;
  slot = find(&c, id);
  if (slot < 0)
    s = AXL_E_NOTFOUND;
  else {
    *record = c.records[slot];
    *file = bank_file((uint32_t)slot, record->bank);
  }
  catalog_free(io, &c);
  return s;
}
int32_t axl_enumerate(const struct axl_io* io, const struct ax_api* api,
                      axl_catalog_visitor visitor, void* user) {
  struct catalog c;
  struct axl_catalog_entry entry;
  uint32_t i;
  int32_t s;
  if (!axl_io_valid(io) || !visitor)
    return AXL_E_ARGUMENT;
  s = catalog_read(io, &c);
  if (s)
    return s;
  for (i = 0; i < c.count; i++) {
    if (!c.records[i].valid || c.records[i].state == REMOVED)
      continue;
    axl_zero(&entry, sizeof(entry));
    entry.slot = i;
    entry.record = c.records[i];
    s = axl_metadata_file(io, bank_file(i, entry.record.bank), api, &entry.metadata);
    if (s)
      break;
    if (entry.metadata.h.app_id != entry.record.app_id ||
        entry.metadata.h.version != entry.record.version ||
        entry.metadata.h.crc != entry.record.content_crc ||
        entry.metadata.h.file_bytes != entry.record.file_bytes)
      s = AXL_E_CONFLICT;
    else
      s = visitor(user, &entry);
    axl_metadata_free(io, &entry.metadata);
    if (s)
      break;
  }
  catalog_free(io, &c);
  return s;
}
static int32_t commit(const struct axl_io* io, uint32_t slot, const struct axl_record* old,
                      struct axl_record* r) {
  uint8_t b[RECORD_BYTES], check[RECORD_BYTES];
  uint32_t n, j;
  int32_t s;
  if (old->valid && old->sequence == 0x7FFFFFFFu)
    return AXL_E_EXHAUSTED;
  r->sequence = old->valid ? old->sequence + 1 : 1;
  r->journal = old->valid ? 1u - old->journal : 0;
  axl_zero(b, sizeof(b));
  axl_w32(b, RECORD_MAGIC);
  axl_w32(b + 4, 1);
  axl_w32(b + 8, r->sequence);
  axl_w32(b + 12, r->state);
  axl_w32(b + 16, r->bank);
  axl_w32(b + 20, r->app_id);
  axl_w32(b + 24, r->version);
  axl_w32(b + 28, r->content_crc);
  axl_w32(b + 32, r->file_bytes);
  axl_w32(b + 36, ~axl_crc(~0u, b, sizeof(b)));
  s = axl_file_replace(io, journal_file(slot, r->journal), b, sizeof(b));
  if (s)
    return s;
  s = axl_file_read(io, journal_file(slot, r->journal), check, sizeof(check), &n);
  if (s)
    return s;
  if (n != sizeof(b))
    return AXL_E_IO;
  for (j = 0; j < sizeof(b); j++)
    if (b[j] != check[j])
      return AXL_E_IO;
  r->valid = 1;
  return AXL_OK;
}
int32_t axl_put_bytes(const struct axl_io* io, uint32_t offset, const void* bytes, uint32_t count) {
  struct index_record old, next;
  uint32_t measured;
  int32_t s;
  if (!axl_io_valid(io) || (!bytes && count) || offset > 0x7FFFFFFFu ||
      count > 0x7FFFFFFFu - offset)
    return AXL_E_ARGUMENT;
  s = stage_record(io, &old);
  if (s)
    return s;
  if (offset != old.extra)
    return AXL_E_STATE;
  if (!count) {
    s = file_size(io, stage_file(old.value), &measured);
    return s ? s : (measured == offset ? AXL_OK : AXL_E_STATE);
  }
  next = old;
  next.value = 1u - old.value;
  next.extra = offset + count;
  s = copy_append(io, stage_file(old.value), stage_file(next.value), offset, bytes, count);
  if (s)
    return s;
  s = file_size(io, stage_file(next.value), &measured);
  if (s)
    return s;
  if (measured != next.extra)
    return AXL_E_IO;
  return commit_index(io, AXL_STAGE_JOURNAL0, STAGE_MAGIC, &old, &next);
}
int32_t axl_put(const struct axl_io* io, uint32_t offset, uint32_t value) {
  uint8_t b[2];
  if ((offset & 1u) || value > 65535u)
    return AXL_E_ARGUMENT;
  b[0] = (uint8_t)value;
  b[1] = (uint8_t)(value >> 8);
  return axl_put_bytes(io, offset, b, 2);
}
int32_t axl_stage_source(const struct axl_io* io, axl_source_read read_source, void* context,
                         uint32_t bytes) {
  if (!axl_io_valid(io) || !read_source || !bytes || bytes > 0x7FFFFFFFu)
    return AXL_E_ARGUMENT;
  struct index_record old = {0}, next;
  int32_t status = stage_record(io, &old);
  if (status && status != AXL_E_NOFILE)
    return status;
  next = old;
  next.value = 1u - old.value;
  next.extra = bytes;
  int32_t fd = io->open(io->user, stage_file(next.value), 1);
  if (fd < 0)
    return AXL_E_IO;
  uint8_t buffer[512];
  uint32_t checksum = ~0u;
  status = AXL_OK;
  for (uint32_t offset = 0; offset < bytes && !status;) {
    uint32_t count = bytes - offset;
    if (count > sizeof(buffer))
      count = sizeof(buffer);
    if (read_source(context, offset, buffer, count) != (int32_t)count)
      status = AXL_E_IO;
    else {
      checksum = axl_crc(checksum, buffer, count);
      status = write_all(io, fd, buffer, count);
    }
    offset += count;
  }
  if (io->close(io->user, fd) && !status)
    status = AXL_E_IO;
  if (status)
    return status;
  fd = io->open(io->user, stage_file(next.value), 0);
  if (fd < 0)
    return AXL_E_IO;
  uint32_t checked = ~0u, total = 0;
  for (;;) {
    int32_t count = io->read(io->user, fd, buffer, sizeof(buffer));
    if (count < 0 || (uint32_t)count > sizeof(buffer) || (uint32_t)count > bytes - total) {
      status = AXL_E_IO;
      break;
    }
    if (!count)
      break;
    total += (uint32_t)count;
    checked = axl_crc(checked, buffer, (uint32_t)count);
  }
  if (io->close(io->user, fd) && !status)
    status = AXL_E_IO;
  if (!status && (total != bytes || checked != checksum))
    status = AXL_E_IO;
  if (!status && io->sync && io->sync(io->user))
    status = AXL_E_IO;
  return status ? status : commit_index(io, AXL_STAGE_JOURNAL0, STAGE_MAGIC, &old, &next);
}
static int32_t seal(const struct axl_io* io, const struct ax_api* api, struct catalog* c,
                    struct axl_receipt* reply) {
  struct axl_image im = {0}, verified = {0};
  struct axl_record r, empty = {0}, *old;
  struct index_record stage, next;
  uint32_t slot, bank;
  int existing;
  int32_t s;
  s = stage_record(io, &stage);
  if (s)
    return s;
  s = axl_load(io, stage_file(stage.value), api, &im);
  if (s)
    return s;
  if (im.h.file_bytes != stage.extra) {
    axl_unload(io, &im);
    return AXL_E_STATE;
  }
  existing = find(c, im.h.app_id);
  if (existing >= 0) {
    slot = (uint32_t)existing;
    if (im.h.version <= c->records[slot].version) {
      axl_unload(io, &im);
      return AXL_E_VERSION;
    }
  } else
    for (slot = 0; slot < c->count; slot++)
      if (!c->records[slot].valid || c->records[slot].state == REMOVED)
        break;
  old = slot < c->count ? &c->records[slot] : &empty;
  if (old->valid && old->sequence == 0x7FFFFFFFu) {
    axl_unload(io, &im);
    return AXL_E_EXHAUSTED;
  }
  bank = old->valid ? 1u - old->bank : 0;
  axl_zero(&r, sizeof(r));
  r.state = existing >= 0 ? old->state : ACTIVE;
  r.bank = bank;
  r.app_id = im.h.app_id;
  r.version = im.h.version;
  r.content_crc = im.h.crc;
  r.file_bytes = im.h.file_bytes;
  axl_unload(io, &im);
  if (slot == c->count) {
    if (c->count == AXL_SLOT_REPRESENTATION_MAX)
      return AXL_E_RESOURCE;
    /* Publish the extent first: interruption can leave an empty reusable slot,
     * but never an installed app that is unreachable from the directory. */
    next = c->extent;
    next.value = c->count + 1;
    next.extra = 0;
    s = commit_index(io, AXL_DIRECTORY0, DIRECTORY_MAGIC, &c->extent, &next);
    if (s)
      return s;
  }
  s = copy_append(io, stage_file(stage.value), bank_file(slot, bank), r.file_bytes, 0, 0);
  if (s)
    return s;
  s = axl_load(io, bank_file(slot, bank), api, &verified);
  if (s)
    return s;
  if (verified.h.app_id != r.app_id || verified.h.version != r.version ||
      verified.h.crc != r.content_crc || verified.h.file_bytes != r.file_bytes)
    s = AXL_E_CONFLICT;
  axl_unload(io, &verified);
  if (s)
    return s;
  /* Publish the new bank's storage state before its authoritative journal.
   * On failure the prior journal stays selected and reply is uncommitted.
   * The caller must still persist the journal and Catalog after commit. */
  if (io->sync && io->sync(io->user))
    return AXL_E_IO;
  s = commit(io, slot, old, &r);
  if (s)
    return s;
  reply->app_id = r.app_id;
  reply->version = r.version;
  reply->slot = slot;
  reply->bank = bank;
  reply->sequence = r.sequence;
  reply->committed = 1;
  return AXL_OK;
}
int32_t axl_control(const struct axl_io* io, const struct ax_api* api, uint32_t op, uint32_t arg,
                    struct axl_receipt* reply) {
  struct catalog c = {0};
  struct axl_record r;
  struct index_record old, next;
  uint32_t n;
  int slot;
  int32_t s, t;
  if (!reply || !axl_io_valid(io))
    return AXL_E_ARGUMENT;
  axl_zero(reply, sizeof(*reply));
  if (op == AXL_BEGIN) {
    if (arg) {
      s = AXL_E_ARGUMENT;
      goto done;
    }
    s = stage_record(io, &old);
    if (s && s != AXL_E_NOFILE)
      goto done;
    next = old;
    next.value = 1u - old.value;
    next.extra = 0;
    s = axl_file_replace(io, stage_file(next.value), 0, 0);
    if (s)
      goto done;
    s = commit_index(io, AXL_STAGE_JOURNAL0, STAGE_MAGIC, &old, &next);
    goto done;
  }
  if (op == AXL_STAGE_SIZE) {
    if (arg) {
      s = AXL_E_ARGUMENT;
      goto done;
    }
    s = stage_record(io, &old);
    if (s)
      goto done;
    s = file_size(io, stage_file(old.value), &n);
    if (!s && n != old.extra)
      s = AXL_E_STATE;
    if (!s)
      reply->staged_bytes = n;
    goto done;
  }
  s = catalog_read(io, &c);
  if (s)
    goto done;
  if (op == AXL_SEAL) {
    s = arg ? AXL_E_ARGUMENT : seal(io, api, &c, reply);
    goto done;
  }
  slot = find(&c, arg);
  if (slot < 0) {
    s = AXL_E_NOTFOUND;
    goto done;
  }
  r = c.records[slot];
  reply->app_id = r.app_id;
  reply->version = r.version;
  reply->slot = (uint32_t)slot;
  reply->bank = r.bank;
  reply->sequence = r.sequence;
  if (op == AXL_INSPECT) {
    s = r.state == DISABLED ? AXL_E_DISABLED : AXL_OK;
    goto done;
  }
  if (op == AXL_REMOVE) {
    r.state = REMOVED;
    r.content_crc = 0;
    r.file_bytes = 0;
  } else if (op == AXL_DISABLE)
    r.state = DISABLED;
  else if (op == AXL_ENABLE)
    r.state = ACTIVE;
  else {
    s = AXL_E_ARGUMENT;
    goto done;
  }
  s = commit(io, (uint32_t)slot, &c.records[slot], &r);
  if (s)
    goto done;
  reply->sequence = r.sequence;
  reply->committed = 1;
  if (op == AXL_REMOVE) {
    s = axl_file_replace(io, bank_file((uint32_t)slot, 0), 0, 0);
    t = axl_file_replace(io, bank_file((uint32_t)slot, 1), 0, 0);
    if (!s)
      s = t;
  }
done:
  catalog_free(io, &c);
  reply->status = s;
  return s;
}
