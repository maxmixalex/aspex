#include "internal.h"
#include "ax_catalog.h"
#include "ax_sha256.h"
#include "stock19148_profile.h"
#include "stock_storage.h"

#define INTENT_MAGIC 0x31494D41u /* AMI1 */
#define INTENT_BYTES 160u
#define MISSING_FILE 0xF030500Cu
#define CHUNK_BYTES 512u
static const char* const names[4] = {"AXMI0.dat", "AXMI1.dat", "AXMH0.axf", "AXMH1.axf"};
struct intent {
  uint32_t magic, format, bytes, sequence;
  uint32_t phase, mode, revision, helper_bytes;
  uint32_t helper_version, helper_bank, runtime_min, flags;
  uint8_t nonce[16], sha256[32], expected_manifest[32];
  int32_t status;
  uint32_t reserved[6], checksum;
};
struct intents {
  struct intent record[2];
  uint32_t valid, damaged;
  int newest;
};
_Static_assert(sizeof(struct intent) == INTENT_BYTES, "maintenance intent");

static void clear(void* p, uint32_t bytes) {
  uint8_t* out = p;
  while (bytes--)
    *out++ = 0;
}
static void copy(void* out, const void* in, uint32_t bytes) {
  uint8_t* d = out;
  const uint8_t* s = in;
  while (bytes--)
    *d++ = *s++;
}
static int equal(const void* a, const void* b, uint32_t bytes) {
  const uint8_t *x = a, *y = b;
  uint32_t different = 0;
  while (bytes--)
    different |= *x++ ^ *y++;
  return !different;
}
static int nonzero(const uint8_t* p, uint32_t bytes) {
  uint32_t value = 0;
  while (bytes--)
    value |= *p++;
  return value != 0;
}
static uint32_t checksum(const struct intent* record) {
  const uint8_t* p = (const uint8_t*)record;
  uint32_t crc = ~0u;
  for (uint32_t i = 0; i < offsetof(struct intent, checksum); ++i) {
    crc ^= p[i];
    for (uint32_t bit = 0; bit < 8; ++bit)
      crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
  }
  return ~crc;
}
static int32_t open_file(uint32_t index, int write) {
  uint16_t name[16];
  if (index >= 4)
    return AX_BOOT_E_ARGUMENT;
  uint32_t i = 0;
  do {
    name[i] = (uint8_t)names[index][i];
  } while (name[i++] && i < 16);
  return ((int32_t (*)(const uint16_t*, const char*))AX19148_FILE_OPEN)(name, write ? "w" : "r");
}
static int32_t read_file(int32_t fd, void* out, uint32_t bytes) {
  return ((int32_t (*)(int32_t, void*, uint32_t))AX19148_FILE_READ)(fd, out, bytes);
}
static int32_t write_file(int32_t fd, const void* in, uint32_t bytes) {
  return ((int32_t (*)(int32_t, const void*, uint32_t))AX19148_FILE_WRITE)(fd, in, bytes);
}
static int32_t close_file(int32_t fd) {
  return ((int32_t (*)(int32_t))AX19148_FILE_CLOSE)(fd);
}
static int valid(const struct intent* r) {
  if (r->magic != INTENT_MAGIC || r->format != 1 || r->bytes != INTENT_BYTES || !r->sequence ||
      r->phase < AX_BOOT_MAINTENANCE_ARMED || r->phase > AX_BOOT_MAINTENANCE_PREPARING ||
      r->mode != AX_BOOT_MAINTENANCE_ARCHIVE_ONLY || r->revision != AX_BOOT_REVISION ||
      r->helper_bank > 1 || r->helper_bytes < 128 || r->helper_bytes > INT32_MAX ||
      r->helper_version < 0x30000u || r->helper_version > INT32_MAX ||
      r->runtime_min != AX_BOOT_MIN_RUNTIME || r->flags || !nonzero(r->nonce, sizeof(r->nonce)) ||
      !nonzero(r->sha256, sizeof(r->sha256)) ||
      nonzero(r->expected_manifest, sizeof(r->expected_manifest)) || r->checksum != checksum(r))
    return 0;
  for (uint32_t i = 0; i < 6; ++i)
    if (r->reserved[i])
      return 0;
  return 1;
}
static int32_t read_record(uint32_t slot, struct intent* record) {
  int32_t fd = open_file(slot, 0);
  if (fd < 0)
    return (uint32_t)fd == MISSING_FILE ? AX_BOOT_E_ABSENT : AX_BOOT_E_IO;
  int32_t status = AX_BOOT_E_FORMAT;
  int32_t count = read_file(fd, record, sizeof(*record));
  uint8_t extra;
  if (count == (int32_t)sizeof(*record)) {
    int32_t end = read_file(fd, &extra, 1);
    status = end < 0 ? AX_BOOT_E_IO : !end && valid(record) ? AX_BOOT_OK : AX_BOOT_E_FORMAT;
  } else if (count < 0)
    status = AX_BOOT_E_IO;
  if (close_file(fd))
    status = AX_BOOT_E_IO;
  return status;
}
static int32_t read_intents_raw(struct intents* j) {
  clear(j, sizeof(*j));
  j->newest = -1;
  for (uint32_t i = 0; i < 2; ++i) {
    int32_t status = read_record(i, &j->record[i]);
    if (status == AX_BOOT_E_IO)
      return status;
    if (status == AX_BOOT_E_ABSENT)
      continue;
    if (status) {
      j->damaged |= 1u << i;
      continue;
    }
    j->valid |= 1u << i;
    if (j->newest < 0 || j->record[i].sequence > j->record[j->newest].sequence)
      j->newest = (int)i;
  }
  if (j->valid == 3 && j->record[0].sequence == j->record[1].sequence &&
      !equal(&j->record[0], &j->record[1], sizeof(struct intent)))
    return AX_BOOT_E_STATE;
  return j->newest < 0 && j->damaged ? AX_BOOT_E_FORMAT : AX_BOOT_OK;
}
static int32_t read_intents(struct intents* j) {
  int32_t status = read_intents_raw(j);
  if (status || j->newest < 0)
    return status;
  /* A same-session cached record can come from a publication whose flush
   * failed. Never grant ownership, cancellation or entry from that read.
   * The successful barrier and independent reopened read are both required. */
  if (ax_stock_storage_sync())
    return AX_BOOT_E_IO;
  struct intents checked;
  status = read_intents_raw(&checked);
  if (!status && !equal(j, &checked, sizeof(checked)))
    status = AX_BOOT_E_STATE;
  return status;
}
static int32_t publish(struct intents* j, struct intent* next) {
  uint32_t previous = j->newest < 0 ? 0 : j->record[j->newest].sequence;
  if (previous == UINT32_MAX)
    return AX_BOOT_E_STATE;
  next->magic = INTENT_MAGIC;
  next->format = 1;
  next->bytes = sizeof(*next);
  next->sequence = previous + 1;
  next->checksum = checksum(next);
  uint32_t slot = j->newest < 0 ? 0 : (uint32_t)j->newest ^ 1u;
  int32_t fd = open_file(slot, 1);
  if (fd < 0)
    return AX_BOOT_E_IO;
  int32_t status =
      write_file(fd, next, sizeof(*next)) == (int32_t)sizeof(*next) ? AX_BOOT_OK : AX_BOOT_E_IO;
  if (close_file(fd))
    status = AX_BOOT_E_IO;
  struct intent checked;
  if (!status)
    status = read_record(slot, &checked);
  if (!status && !equal(next, &checked, sizeof(checked)))
    status = AX_BOOT_E_CRC;
  if (!status && ax_stock_storage_sync())
    status = AX_BOOT_E_IO;
  if (!status)
    status = read_record(slot, &checked);
  if (!status && !equal(next, &checked, sizeof(checked)))
    status = AX_BOOT_E_CRC;
  if (!status) {
    j->record[slot] = *next;
    j->valid |= 1u << slot;
    j->damaged &= ~(1u << slot);
    j->newest = (int)slot;
  }
  return status;
}
static uint32_t u32(const uint8_t* p) {
  return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
/* This is the permanent bank identity/size gate. The Runtime subsequently
 * performs the complete existing AXF metadata, CRC, capability and relocation
 * validation before allocating/executing it. SHA binds these exact bytes. */
static int helper_header(const uint8_t h[128], const struct intent* r) {
  static const uint8_t magic[8] = {'A', 'X', 'F', '5', 'A', 'P', 'P', 0};
  uint32_t image = u32(h + 40), metadata = u32(h + 120), relocations = u32(h + 64);
  if (!equal(h, magic, 8) || u32(h + 8) != 0x00800002u || u32(h + 12) != 0x00050926u ||
      u32(h + 20) != 0x36435841u || u32(h + 28) != AX_BOOT_MAINTENANCE_APP_ID ||
      u32(h + 32) != r->helper_version || u32(h + 124) != 1 || metadata > r->helper_bytes - 128 ||
      image > r->helper_bytes - 128 - metadata ||
      relocations > (r->helper_bytes - 128 - metadata - image) / 4 ||
      128 + metadata + image + 4 * relocations != r->helper_bytes)
    return 0;
  return 1;
}
static int32_t verify_helper(const struct intent* r) {
  int32_t fd = open_file(r->helper_bank + 2, 0);
  if (fd < 0)
    return (uint32_t)fd == MISSING_FILE ? AX_BOOT_E_ABSENT : AX_BOOT_E_IO;
  uint8_t buffer[CHUNK_BYTES], digest[32];
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  int32_t status = AX_BOOT_OK;
  for (uint32_t at = 0; at < r->helper_bytes;) {
    uint32_t count = r->helper_bytes - at;
    if (count > sizeof(buffer))
      count = sizeof(buffer);
    if (read_file(fd, buffer, count) != (int32_t)count) {
      status = AX_BOOT_E_IO;
      break;
    }
    if (!at && !helper_header(buffer, r)) {
      status = AX_BOOT_E_FORMAT;
      break;
    }
    ax_sha256_update(&hash, buffer, count);
    at += count;
  }
  uint8_t extra;
  if (!status) {
    int32_t end = read_file(fd, &extra, 1);
    if (end)
      status = end < 0 ? AX_BOOT_E_IO : AX_BOOT_E_FORMAT;
  }
  if (close_file(fd))
    status = AX_BOOT_E_IO;
  if (!status) {
    ax_sha256_end(&hash, digest);
    if (!equal(digest, r->sha256, sizeof(digest)))
      status = AX_BOOT_E_CRC;
  }
  return status;
}
int32_t ax_boot_maintenance_arm(const struct ax_boot_maintenance_source* source) {
  if (!source || !source->read || source->bytes < 128 || source->bytes > INT32_MAX ||
      source->version < 0x30000u || source->version > INT32_MAX ||
      !nonzero(source->nonce, sizeof(source->nonce)) ||
      !nonzero(source->sha256, sizeof(source->sha256)))
    return AX_BOOT_E_ARGUMENT;
  struct intents j;
  int32_t status = read_intents(&j);
  if (status)
    return status;
  struct intent next;
  clear(&next, sizeof(next));
  next.phase = AX_BOOT_MAINTENANCE_PREPARING;
  next.mode = AX_BOOT_MAINTENANCE_ARCHIVE_ONLY;
  next.revision = AX_BOOT_REVISION;
  next.helper_bytes = source->bytes;
  next.helper_version = source->version;
  next.runtime_min = AX_BOOT_MIN_RUNTIME;
  if (j.newest >= 0) {
    const struct intent* prior = &j.record[j.newest];
    next.helper_bank =
        prior->helper_bank ^ (prior->phase == AX_BOOT_MAINTENANCE_PREPARING ? 0u : 1u);
  } else {
    /* Without any valid ownership journal, pre-existing fixed-name files
     * may be unrelated. Never truncate them merely because of their name. */
    for (uint32_t bank = 0; bank < 2; ++bank) {
      int32_t existing = open_file(bank + 2, 0);
      if (existing >= 0) {
        close_file(existing);
        return AX_BOOT_E_STATE;
      }
      if ((uint32_t)existing != MISSING_FILE)
        return AX_BOOT_E_IO;
    }
  }
  copy(next.nonce, source->nonce, sizeof(next.nonce));
  copy(next.sha256, source->sha256, sizeof(next.sha256));
  uint8_t buffer[CHUNK_BYTES];
  if (source->read(source->context, 0, buffer, 128) != 128)
    return AX_BOOT_E_IO;
  if (!helper_header(buffer, &next))
    return AX_BOOT_E_FORMAT;
  /* PREPARING gives interrupted staging an auditable owner, while never
   * authorizing execution. The preceding valid helper bank stays intact. */
  status = publish(&j, &next);
  if (status)
    return status;
  int32_t fd = open_file(next.helper_bank + 2, 1);
  if (fd < 0)
    return AX_BOOT_E_IO;
  for (uint32_t at = 0; !status && at < source->bytes;) {
    uint32_t count = source->bytes - at;
    if (count > sizeof(buffer))
      count = sizeof(buffer);
    if (source->read(source->context, at, buffer, count) != (int32_t)count ||
        write_file(fd, buffer, count) != (int32_t)count)
      status = AX_BOOT_E_IO;
    at += count;
  }
  if (close_file(fd))
    status = AX_BOOT_E_IO;
  if (!status)
    status = verify_helper(&next);
  if (!status && ax_stock_storage_sync())
    status = AX_BOOT_E_IO;
  if (!status)
    status = verify_helper(&next);
  if (status)
    return status;
  /* A source callback cannot cause a stale arming operation to publish over
   * a later cancel/rearm. Re-read and compare the complete staging receipt. */
  struct intents current;
  status = read_intents(&current);
  if (!status &&
      (current.newest < 0 || !equal(&current.record[current.newest], &next, sizeof(next))))
    status = AX_BOOT_E_STATE;
  if (status)
    return status;
  next.phase = AX_BOOT_MAINTENANCE_ARMED;
  return publish(&current, &next);
}
int32_t ax_boot_maintenance_cancel(void) {
  struct intents j;
  int32_t status = read_intents(&j);
  if (status || j.newest < 0)
    return status;
  struct intent next = j.record[j.newest];
  if (next.phase == AX_BOOT_MAINTENANCE_CANCELLED && !j.damaged)
    return AX_BOOT_OK;
  next.phase = AX_BOOT_MAINTENANCE_CANCELLED;
  next.status = 0;
  return publish(&j, &next);
}
int32_t ax_boot_maintenance_read(const struct ax_boot_cold_context* c, uint32_t offset, void* out,
                                 uint32_t bytes) {
  if (!c || c->magic != AX_BOOT_COLD_CONTEXT_MAGIC || c->bytes != sizeof(*c) || c->format != 1 ||
      c->origin != AX_BOOT_ORIGIN_PRIMARY_RESTORE || c->mode != AX_BOOT_MAINTENANCE_ARCHIVE_ONLY ||
      c->intent_phase != AX_BOOT_MAINTENANCE_ENTERED || c->reserved || c->helper_bank > 1 ||
      c->helper_bytes < 128 || c->helper_bytes > INT32_MAX || !c->sequence ||
      offset > c->helper_bytes || bytes > c->helper_bytes - offset || (bytes && !out))
    return AX_BOOT_E_ARGUMENT;
  int32_t fd = open_file(c->helper_bank + 2, 0);
  if (fd < 0)
    return AX_BOOT_E_IO;
  int32_t status =
      ((int32_t (*)(int32_t, int32_t, uint32_t))AX19148_FILE_SEEK)(fd, (int32_t)offset, 0);
  if (!status)
    status = read_file(fd, out, bytes) == (int32_t)bytes ? AX_BOOT_OK : AX_BOOT_E_IO;
  if (close_file(fd))
    status = AX_BOOT_E_IO;
  return status ? AX_BOOT_E_IO : (int32_t)bytes;
}
static void maintenance(uint32_t reason) {
  struct intents j;
  int32_t status = read_intents(&j);
  if (!status && j.newest < 0)
    return;
  if (status || j.damaged) {
    ax_catalog_message("Maintenance intent is damaged.\nNo diagnostic tool was started.",
                       status ? status : AX_BOOT_E_FORMAT);
    return;
  }
  struct intent next = j.record[j.newest];
  if (next.phase == AX_BOOT_MAINTENANCE_CANCELLED || next.phase == AX_BOOT_MAINTENANCE_COMPLETE)
    return;
  if (next.phase != AX_BOOT_MAINTENANCE_ARMED) {
    ax_catalog_message("Previous maintenance was interrupted.\nRe-arm diagnostics in Aspex.",
                       next.status);
    return;
  }
  status = verify_helper(&next);
  if (status) {
    ax_catalog_message("Diagnostic tool is absent or damaged.\nOriginal data was retained.",
                       status);
    return;
  }
  next.phase = AX_BOOT_MAINTENANCE_ENTERED;
  status = publish(&j, &next);
  if (status) {
    ax_catalog_message("Maintenance could not be consumed.\nNo diagnostic tool was started.",
                       status);
    return;
  }
  struct ax_boot_cold_context context;
  clear(&context, sizeof(context));
  context.magic = AX_BOOT_COLD_CONTEXT_MAGIC;
  context.bytes = sizeof(context);
  context.format = 1;
  context.origin = AX_BOOT_ORIGIN_PRIMARY_RESTORE;
  context.mode = AX_BOOT_MAINTENANCE_ARCHIVE_ONLY;
  context.restore_reason = reason;
  context.sequence = next.sequence;
  context.helper_bank = next.helper_bank;
  context.helper_bytes = next.helper_bytes;
  context.helper_version = next.helper_version;
  context.intent_phase = AX_BOOT_MAINTENANCE_ENTERED;
  copy(context.nonce, next.nonce, sizeof(context.nonce));
  copy(context.helper_sha256, next.sha256, sizeof(context.helper_sha256));
  int32_t result = 0;
  status = ax_boot_dispatch_maintenance(&context, &result);
  next.status = status ? status : result;
  next.phase = status                     ? AX_BOOT_MAINTENANCE_FAILED
               : result == AX_E_CANCELLED ? AX_BOOT_MAINTENANCE_CANCELLED
               : result                   ? AX_BOOT_MAINTENANCE_FAILED
                                          : AX_BOOT_MAINTENANCE_COMPLETE;
  int32_t saved = publish(&j, &next);
  if (saved || status || (result && result != AX_E_CANCELLED))
    ax_catalog_message("Diagnostic maintenance stopped.\nOriginal data was retained.",
                       saved    ? saved
                       : status ? status
                                : result);
}
void ax_boot_startup_gate(void* queue, int (*handler)(void*), uint32_t reason, void* manager) {
  /* The only firmware patch calling this function is the primary restore
   * continuation. A warm Shell dispatch never carries this capability. */
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
  void* expected_queue = *(void* volatile*)0x91ACu;
  if (queue && queue == expected_queue && manager && manager == ax_catalog_stock_manager() &&
      ax_catalog_stock_surface())
    maintenance(reason);
  ((void (*)(void*, int (*)(void*)))0x1A79AFu)(queue, handler);
}
