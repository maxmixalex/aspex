#include "ax_exchange.h"
#include "inspect_internal.h"
#include "stock_services.h"
#include "stock_memory.h"
#include "stock_storage.h"

struct stock_exchange {
  ax_i32 descriptor;
  ax_u32 length;
};
static struct stock_exchange stock = {-1, 0};
static struct ax_exchange* stock_volume;
static ax_u32 selected_bank;
static ax_u32 selection_generation;
static ax_u32 selection_record;
static struct ax_exchange_read_access usage_access;
static ax_u32 usage_close_uncertain;
static const ax_u16 alternate_name[] = {'A', 'S', 'P', 'E', 'X', 'A', 'L',
                                        'T', '.', 'D', 'A', 'T', 0};
static const ax_u16 backing_name[] = {'A', 'S', 'P', 'E', 'X', 'U', 'S',
                                      'B', '.', 'D', 'A', 'T', 0};

/* The original FSInit receives the static drive-table buffer at 0x1A6B4.
 * Its cached count is updated by the original FAT allocation/deletion paths.
 * Checking the lock instructions and table identity avoids calling an
 * unchecked service or the allocating/throwing full FAT rescan. */
static ax_u32 stock_word(ax_u32 address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(const volatile ax_u32*)address;
}
static ax_u8 stock_byte(ax_u32 address) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference,performance-no-int-to-ptr)
  return *(const volatile ax_u8*)address;
}
ax_status ax_exchange_stock_space(struct ax_exchange_stock_space* output) {
  if (!output)
    return AX_E_ARGUMENT;
  *output = (struct ax_exchange_stock_space){0};
  if (stock_word(0x29038) != 0x4c06b510 || stock_word(0x29078) != 0x4903b500 ||
      stock_word(0x1f884) != 0x1a6b4 || stock_word(0x24064) != 1 || stock_word(0x1f878) != 0x1f84c)
    return AX_E_FIRMWARE;
  ((void (*)(void))0x29039)();
  ax_u32 initialized = stock_byte(0x1a6b4 + 68);
  ax_u32 kind = stock_byte(0x1a6b4 + 44);
  struct ax_exchange_stock_space space = {stock_word(0x1a6b4), stock_byte(0x1a6b4 + 4),
                                          stock_word(0x1a6b4 + 16), stock_word(0x1a6b4 + 32), 0};
  ((void (*)(void))0x29079)();
  if (!initialized || kind < 1 || kind > 3 || space.bytes_per_sector < 512 ||
      space.bytes_per_sector > 4096 || (space.bytes_per_sector & (space.bytes_per_sector - 1u)) ||
      !space.sectors_per_cluster || space.sectors_per_cluster > 128 ||
      (space.sectors_per_cluster & (space.sectors_per_cluster - 1u)) ||
      space.free_clusters > space.total_sectors / space.sectors_per_cluster)
    return AX_E_IO;
  ax_u32 cluster_bytes = space.bytes_per_sector * space.sectors_per_cluster;
  if (space.free_clusters > 0xffffffffu / cluster_bytes)
    return AX_E_RANGE;
  space.free_bytes = space.free_clusters * cluster_bytes;
  *output = space;
  return AX_OK;
}

static ax_status transfer_at(struct stock_exchange* backend, ax_u32 offset, void* bytes,
                             ax_u32 length, int writing) {
  if (!backend || backend->descriptor < 0 || (length && !bytes) || offset > backend->length ||
      length > backend->length - offset || offset > 0x7fffffffu)
    return AX_E_ARGUMENT;
  if (ax_stock_file_seek(backend->descriptor, (ax_i32)offset, 0) != 0)
    return AX_E_IO;
  if (!length)
    return AX_OK;
  ax_i32 count = writing ? ax_stock_file_write(backend->descriptor, bytes, length)
                         : ax_stock_file_read(backend->descriptor, bytes, length);
  return count >= 0 && (ax_u32)count == length ? AX_OK : AX_E_IO;
}
static ax_status read_at(void* context, ax_u32 offset, void* bytes, ax_u32 length) {
  return transfer_at(context, offset, bytes, length, 0);
}
static ax_status write_at(void* context, ax_u32 offset, const void* bytes, ax_u32 length) {
  return transfer_at(context, offset, (void*)bytes, length, 1);
}
static ax_status sync_storage(void* context) {
  (void)context;
  return ax_stock_storage_sync() == 0 ? AX_OK : AX_E_IO;
}
static ax_u32 backing_size(void* context) {
  return ((struct stock_exchange*)context)->length;
}
static struct ax_exchange_backend backend_for(struct stock_exchange* context) {
  return (struct ax_exchange_backend){
      context, read_at, write_at, sync_storage, backing_size, ax_stock_allocate, ax_stock_release};
}
static ax_status close_backing(struct stock_exchange* file) {
  if (file->descriptor < 0)
    return AX_OK;
  ax_i32 closed = ax_stock_file_close(file->descriptor);
  file->descriptor = -1;
  file->length = 0;
  ax_status synced = sync_storage(0);
  return closed == 0 ? synced : AX_E_IO;
}
static ax_u32 get32(const ax_u8* p) {
  return (ax_u32)p[0] | ((ax_u32)p[1] << 8) | ((ax_u32)p[2] << 16) | ((ax_u32)p[3] << 24);
}
static void put32(ax_u8* p, ax_u32 value) {
  for (ax_u32 i = 0; i < 4; ++i)
    p[i] = (ax_u8)(value >> (i * 8));
}
static ax_u32 record_crc(const ax_u8* data) {
  ax_u32 value = 0xffffffffu;
  for (ax_u32 i = 0; i < 508; ++i) {
    value ^= data[i];
    for (ax_u32 bit = 0; bit < 8; ++bit)
      value = (value >> 1) ^ (0xedb88320u & (0u - (value & 1u)));
  }
  return ~value;
}
/* The original container permanently anchors two selector records in unused
 * integrity-area sectors. It is retained after a copied migration. No stock
 * rename/delete primitive or third control file is assumed. */
static ax_status publish_selection(struct stock_exchange*, ax_u32);
static ax_status read_selection(struct stock_exchange* anchor) {
  ax_u8 records[2][512];
  int valid[2] = {0, 0}, nonzero[2] = {0, 0};
  for (ax_u32 i = 0; i < 2; ++i) {
    ax_status result = read_at(anchor, 1024u + i * 2048u, records[i], 512);
    if (result)
      return result;
    for (ax_u32 j = 0; j < 512; ++j)
      nonzero[i] |= records[i][j];
    valid[i] = get32(records[i]) == 0x33534c41u && get32(records[i] + 4) == 1 &&
               get32(records[i] + 12) <= 1 && record_crc(records[i]) == get32(records[i] + 508);
  }
  selected_bank = selection_generation = selection_record = 0;
  if (!valid[0] && !valid[1]) {
    /* A still-zero slot proves no complete two-record publication occurred.
     * This covers a torn very first selector while retaining the old bank. */
    if (!nonzero[0] || !nonzero[1])
      return (!nonzero[0] && !nonzero[1]) ? AX_OK : publish_selection(anchor, 0);
    return AX_E_IO;
  }
  ax_u32 slot =
      !valid[0] || (valid[1] && (ax_i32)(get32(records[1] + 8) - get32(records[0] + 8)) > 0) ? 1
                                                                                             : 0;
  selected_bank = get32(records[slot] + 12);
  selection_generation = get32(records[slot] + 8);
  selection_record = slot;
  /* Do not expose a newly selected bank until both records agree. Therefore
   * a later torn selector cannot revive a pre-migration bank after user writes. */
  if (!valid[0] || !valid[1] || get32(records[0] + 12) != get32(records[1] + 12))
    return publish_selection(anchor, selected_bank);
  return AX_OK;
}
static ax_status publish_selection(struct stock_exchange* anchor, ax_u32 bank) {
  for (ax_u32 copy = 0; copy < 2; ++copy) {
    ax_u8 record[512] = {0};
    put32(record, 0x33534c41u);
    put32(record + 4, 1);
    put32(record + 8, selection_generation + 1u);
    put32(record + 12, bank);
    put32(record + 508, record_crc(record));
    ax_u32 slot = selection_record ^ 1u;
    ax_status result = write_at(anchor, 1024u + slot * 2048u, record, 512);
    if (!result)
      result = sync_storage(anchor);
    if (result)
      return result;
    selection_record = slot;
    selection_generation++;
    selected_bank = bank;
  }
  return AX_OK;
}
static ax_status open_backing(struct stock_exchange* file, const ax_u16* name) {
  file->descriptor = ax_stock_file_open(name, "r+");
  if (file->descriptor < 0)
    return (ax_u32)file->descriptor == 0xF030500Cu ? AX_EXCHANGE_E_NOT_FOUND : AX_E_IO;
  ax_i32 size = ax_stock_file_size(file->descriptor);
  if (size < 0) {
    close_backing(file);
    return AX_E_IO;
  }
  file->length = (ax_u32)size;
  return AX_OK;
}
static ax_status check_allocation(ax_u32 existing, ax_u32 required) {
  struct ax_exchange_stock_space space;
  ax_status result = ax_exchange_stock_space(&space);
  if (result)
    return result;
  ax_u32 cluster = space.bytes_per_sector * space.sectors_per_cluster;
  ax_u32 before = existing / cluster + (existing % cluster != 0);
  ax_u32 after = required / cluster + (required % cluster != 0);
  ax_u32 reserve = AX_EXCHANGE_ORIGINAL_RESERVE_BYTES / cluster +
                   (AX_EXCHANGE_ORIGINAL_RESERVE_BYTES % cluster != 0);
  return after >= before && space.free_clusters >= reserve &&
                 after - before <= space.free_clusters - reserve
             ? AX_OK
             : AX_EXCHANGE_E_NO_SPACE;
}
static ax_status append_allocation(struct stock_exchange* file, ax_u32 length) {
  if (file->length > length || ax_stock_file_seek(file->descriptor, (ax_i32)file->length, 0))
    return AX_E_IO;
  ax_u8* zeros = ax_stock_allocate(4096);
  if (!zeros)
    return AX_E_RESOURCE;
  for (ax_u32 i = 0; i < 4096; ++i)
    zeros[i] = 0;
  ax_status result = AX_OK;
  while (file->length < length) {
    ax_u32 bytes = length - file->length;
    if (bytes > 4096)
      bytes = 4096;
    ax_i32 written = ax_stock_file_write(file->descriptor, zeros, bytes);
    if (written > (ax_i32)bytes) {
      result = AX_E_IO;
      break;
    }
    if (written > 0)
      file->length += (ax_u32)written;
    if (written < 0 || (ax_u32)written != bytes) {
      result = written < 0 ? AX_E_IO : AX_EXCHANGE_E_NO_SPACE;
      break;
    }
  }
  ax_stock_release(zeros);
  ax_status synced = sync_storage(file);
  return result ? result : synced;
}
static ax_status allocate_new(const ax_u16* name, ax_u32 sectors, struct stock_exchange* file) {
  if (sectors < 128 || sectors > (0x7fffffffu - AX_EXCHANGE_HEADER_BYTES) / 512u)
    return AX_E_RANGE;
  ax_u32 length = AX_EXCHANGE_HEADER_BYTES + sectors * 512u;
  /* Query real original free clusters before creating the file. Allocation
   * still checks every write because another original task may use space. */
  ax_status result = check_allocation(0, length);
  if (result)
    return result;
  file->descriptor = ax_stock_file_open(name, "a+");
  if (file->descriptor < 0)
    return AX_E_IO;
  ax_i32 current = ax_stock_file_size(file->descriptor);
  if (current != 0) {
    close_backing(file);
    return current < 0 ? AX_E_IO : AX_EXCHANGE_E_EXISTS;
  }
  file->length = 0;
  result = append_allocation(file, length);
  ax_status closed = close_backing(file);
  if (!result)
    result = closed;
  if (!result)
    result = open_backing(file, name);
  return result;
}
ax_status ax_exchange_stock_open(ax_u32 create_sectors, struct ax_exchange** output) {
  if (!output)
    return AX_E_ARGUMENT;
  if (stock_volume || stock.descriptor >= 0 || !ax_exchange_inspection_available())
    return AX_EXCHANGE_E_BUSY;
  *output = 0;
  int created = 0;
  ax_status result = open_backing(&stock, backing_name);
  if (result == AX_EXCHANGE_E_NOT_FOUND && create_sectors) {
    result = allocate_new(backing_name, create_sectors, &stock);
    created = result == AX_OK;
  }
  if (result)
    return result;
  if (stock.length < AX_EXCHANGE_HEADER_BYTES) {
    close_backing(&stock);
    return AX_E_IO;
  }
  result = read_selection(&stock);
  if (!result && selected_bank) {
    result = close_backing(&stock);
    if (!result)
      result = open_backing(&stock, alternate_name);
  }
  struct ax_exchange_backend backend = backend_for(&stock);
  if (!result && created)
    result = ax_exchange_format(&backend, create_sectors);
  if (!result)
    result = ax_exchange_open(&backend, output);
  if (result) {
    close_backing(&stock);
    return result;
  }
  stock_volume = *output;
  return AX_OK;
}

/* Separate inspection lifetime; ordinary selection/growth recovery above is
 * intentionally not reused. An unknown close result retains this namespace
 * reservation until restart, instead of guessing whether a handle survived. */
struct stock_inspection {
  struct stock_exchange file;
  struct ax_exchange* volume;
  ax_u32 bank, uncertain, busy;
};
static struct stock_inspection inspection = {.file = {-1, 0}};
static ax_status inspection_close_file(void) {
  if (inspection.uncertain)
    return AX_E_IO;
  if (inspection.file.descriptor < 0)
    return AX_OK;
  if (ax_stock_file_close(inspection.file.descriptor)) {
    inspection.uncertain = 1;
    return AX_E_IO;
  }
  inspection.file.descriptor = -1;
  return AX_OK;
}
static ax_status inspection_open_file(void) {
  if (inspection.uncertain || inspection.file.descriptor >= 0)
    return AX_E_BUSY;
  inspection.file.descriptor =
      ax_stock_file_open(inspection.bank ? alternate_name : backing_name, "r");
  if (inspection.file.descriptor < 0)
    return (ax_u32)inspection.file.descriptor == 0xF030500Cu ? AX_E_NOT_FOUND : AX_E_IO;
  ax_i32 size = ax_stock_file_size(inspection.file.descriptor);
  if (size < 0)
    return AX_E_IO;
  inspection.file.length = (ax_u32)size;
  return AX_OK;
}
static ax_status inspection_read(void* context, ax_u32 offset, void* bytes, ax_u32 count) {
  (void)context;
  return inspection.uncertain ? AX_E_IO : transfer_at(&inspection.file, offset, bytes, count, 0);
}
static ax_status inspection_write(void* context, ax_u32 offset, const void* bytes, ax_u32 count) {
  (void)context;
  (void)offset;
  (void)bytes;
  (void)count;
  return AX_E_READ_ONLY;
}
static ax_u32 inspection_size(void* context) {
  (void)context;
  return inspection.uncertain ? 0 : inspection.file.length;
}
static ax_status inspection_sync(void* context) {
  (void)context;
  if (inspection.uncertain)
    return AX_E_IO;
  ax_u32 size = inspection.file.length;
  ax_status result = sync_storage(0);
  if (!result)
    result = inspection_close_file();
  if (!result)
    result = inspection_open_file();
  if (!result && inspection.file.length != size)
    result = AX_E_IO;
  return result;
}
static ax_status inspection_cleanup(struct ax_exchange_inspect_report* report, ax_status result) {
  ax_status closed = inspection_close_file();
  if (inspection.uncertain) {
    report->close_uncertain = 1;
    report->reason = AX_INSPECT_CLOSE_UNCERTAIN;
    return AX_E_IO;
  }
  ax_status synced = sync_storage(0);
  ax_exchange_inspection_release(&inspection);
  if (closed || synced) {
    report->reason = AX_INSPECT_IO;
    return AX_E_IO;
  }
  return result;
}
ax_status ax_exchange_stock_open_readonly(struct ax_exchange_inspect_report* report,
                                          struct ax_exchange** output) {
  if (!report || !output)
    return AX_E_ARGUMENT;
  if (inspection.uncertain) {
    report->reason = AX_INSPECT_CLOSE_UNCERTAIN;
    report->close_uncertain = 1;
    return AX_E_IO;
  }
  if (inspection.busy || inspection.volume || inspection.file.descriptor >= 0 || stock_volume ||
      stock.descriptor >= 0) {
    report->reason = AX_INSPECT_BUSY;
    return AX_E_BUSY;
  }
  ax_status result = ax_exchange_inspection_reserve(&inspection);
  if (result) {
    report->reason = AX_INSPECT_BUSY;
    return result;
  }
  inspection.busy = 1;
  inspection.bank = 0;
  *output = 0;
  *report = (struct ax_exchange_inspect_report){0};
  result = inspection_open_file();
  ax_u8 selectors[2][512] = {{0}}, again[512];
  report->selector.selected = report->header.selected = 0xffffffffu;
  struct ax_exchange_inspect_pair selected = {0};
  for (ax_u32 i = 0; i < 2 && !result; ++i) {
    result = inspection_read(0, 1024u + i * 2048u, selectors[i], 512);
    if (result) {
      report->selector.slot[i].state = AX_INSPECT_SLOT_IO;
    } else {
      struct ax_exchange_inspect_pair partial;
      (void)ax_exchange_inspect_selectors((const ax_u8(*)[512])selectors, &partial);
      report->selector.slot[i] = partial.slot[i];
    }
  }
  if (result)
    report->reason = result == AX_E_NOT_FOUND ? AX_INSPECT_MISSING : AX_INSPECT_IO;
  if (!result) {
    result = ax_exchange_inspect_selectors((const ax_u8(*)[512])selectors, &selected);
    report->selector = selected;
    report->reason = selected.reason;
  }
  if (!result)
    result = inspection_sync(0);
  for (ax_u32 i = 0; i < 2 && !result; ++i) {
    result = inspection_read(0, 1024u + i * 2048u, again, 512);
    if (result)
      report->selector.slot[i].state = AX_INSPECT_SLOT_IO;
    if (!result)
      for (ax_u32 j = 0; j < 512; ++j)
        if (again[j] != selectors[i][j]) {
          report->reason = AX_INSPECT_CHANGED;
          result = AX_E_IO;
          break;
        }
  }
  if (!result && selected.bank) {
    result = inspection_close_file();
    if (!result) {
      inspection.bank = selected.bank;
      result = inspection_open_file();
    }
  }
  if (!result) {
    const struct ax_exchange_backend backend = {&inspection,     inspection_read, inspection_write,
                                                inspection_sync, inspection_size, ax_stock_allocate,
                                                ax_stock_release};
    result = ax_exchange_open_readonly_reserved(&backend, report, &inspection.volume, &inspection);
  }
  if (result) {
    if (!report->reason)
      report->reason = result == AX_E_NOT_FOUND ? AX_INSPECT_MISSING : AX_INSPECT_IO;
    result = inspection_cleanup(report, result);
  } else {
    report->selector = selected;
    *output = inspection.volume;
  }
  inspection.busy = 0;
  return result;
}
ax_status ax_exchange_stock_close_readonly(struct ax_exchange* volume,
                                           struct ax_exchange_inspect_report* report) {
  if (!report || !volume || volume != inspection.volume)
    return AX_E_HANDLE;
  if (inspection.busy)
    return AX_E_BUSY;
  inspection.busy = 1;
  ax_status result = ax_exchange_close(volume);
  if (result != AX_E_BUSY) {
    inspection.volume = 0;
    if (result)
      report->reason = AX_INSPECT_IO;
    result = inspection_cleanup(report, result);
  }
  inspection.busy = 0;
  return result;
}
ax_status ax_exchange_stock_close(struct ax_exchange* volume) {
  if (!volume || volume != stock_volume)
    return AX_E_HANDLE;
  ax_status result = ax_exchange_close(volume);
  if (result == AX_EXCHANGE_E_BUSY)
    return result;
  stock_volume = 0;
  ax_status closed = close_backing(&stock);
  return result == AX_OK ? closed : result;
}
ax_status ax_exchange_stock_identity(struct ax_exchange* volume,
                                     struct ax_exchange_stock_identity* out) {
  if (!out)
    return AX_E_ARGUMENT;
  *out = (struct ax_exchange_stock_identity){0};
  if (!volume || volume != stock_volume || stock.descriptor < 0 || selected_bank > 1)
    return AX_E_HANDLE;
  struct ax_exchange_status status;
  ax_status result = ax_exchange_get_status(volume, &status);
  if (result)
    return result;
  if (status.owner != AX_EXCHANGE_OWNER_DEVICE || status.dirty)
    return AX_E_DIRTY;
  if (status.open_files || status.open_directories)
    return AX_E_BUSY;
  ax_i32 size = ax_stock_file_size(stock.descriptor);
  if (size < 0 || (ax_u32)size != stock.length)
    return AX_E_IO;
  if (!status.sector_count ||
      status.sector_count > (0x7fffffffu - AX_EXCHANGE_HEADER_BYTES) / 512u ||
      stock.length < AX_EXCHANGE_HEADER_BYTES + status.sector_count * 512u ||
      (stock.length - AX_EXCHANGE_HEADER_BYTES) % 512u)
    return AX_E_RANGE;
  out->backing_bytes = stock.length;
  out->sector_count = status.sector_count;
  out->volume_generation = status.generation;
  out->selector_generation = selection_generation;
  out->bank = selected_bank;
  const ax_u16* name = selected_bank ? alternate_name : backing_name;
  for (ax_u32 i = 0; name[i]; ++i)
    out->name[i] = name[i];
  return AX_OK;
}
ax_status ax_exchange_stock_usage(struct ax_exchange* volume,
                                  struct ax_exchange_stock_usage* output) {
  if (!output)
    return AX_E_ARGUMENT;
  *output = (struct ax_exchange_stock_usage){0};
  if (usage_close_uncertain)
    return AX_E_IO;
  struct ax_exchange_stock_identity identity;
  ax_status result = ax_exchange_stock_identity(volume, &identity);
  if (result)
    return result;
  struct ax_exchange_stock_space space;
  result = ax_exchange_stock_space(&space);
  if (result)
    return result;
  if (space.total_sectors > 0xffffffffu / space.bytes_per_sector)
    return AX_E_RANGE;
  ax_u32 retained = 0;
  const ax_u16* other = identity.bank ? backing_name : alternate_name;
  /* A retained-bank descriptor is outside the inner FAT namespace. Keep a
   * volume read lease until its close is certain, so an error cannot falsely
   * authorize USB ownership or unload the Runtime holding this responsibility.
   * An uncertain original close is never retried on a possibly recycled fd. */
  result = ax_exchange_read_begin(volume, &usage_access);
  if (result)
    return result;
  ax_i32 descriptor = ax_stock_file_open(other, "r");
  if (descriptor >= 0) {
    ax_i32 bytes = ax_stock_file_size(descriptor);
    ax_i32 closed = ax_stock_file_close(descriptor);
    if (closed) {
      usage_close_uncertain = 1;
      return AX_E_IO;
    }
    if (bytes < 0)
      result = AX_E_IO;
    else
      retained = (ax_u32)bytes;
  } else if ((ax_u32)descriptor != 0xF030500Cu) {
    result = AX_E_IO;
  }
  ax_status ended = ax_exchange_read_end(volume, &usage_access);
  if (result || ended)
    return result ? result : ended;
  struct ax_exchange_stock_space after;
  result = ax_exchange_stock_space(&after);
  if (result)
    return result;
  if (after.bytes_per_sector != space.bytes_per_sector ||
      after.sectors_per_cluster != space.sectors_per_cluster ||
      after.total_sectors != space.total_sectors || after.free_clusters != space.free_clusters)
    return AX_E_BUSY;
  ax_u32 cluster = space.bytes_per_sector * space.sectors_per_cluster;
  ax_u32 active = identity.backing_bytes;
  if (active > 0xffffffffu - (cluster - 1u) || retained > 0xffffffffu - (cluster - 1u))
    return AX_E_RANGE;
  active = (active + cluster - 1u) / cluster * cluster;
  retained = (retained + cluster - 1u) / cluster * cluster;
  ax_u32 total = space.total_sectors * space.bytes_per_sector;
  if (space.free_bytes > total || active > total - space.free_bytes ||
      retained > total - space.free_bytes - active)
    return AX_E_IO;
  *output = (struct ax_exchange_stock_usage){total,
                                             space.free_bytes,
                                             cluster,
                                             active,
                                             retained,
                                             total - space.free_bytes - active - retained,
                                             space.free_bytes < AX_EXCHANGE_ORIGINAL_RESERVE_BYTES
                                                 ? space.free_bytes
                                                 : AX_EXCHANGE_ORIGINAL_RESERVE_BYTES};
  return AX_OK;
}
static ax_status reopen_selected(struct ax_exchange** volume, ax_status operation) {
  ax_status closed = ax_exchange_stock_close(*volume);
  *volume = 0;
  ax_status opened = ax_exchange_stock_open(0, volume);
  return operation ? operation : closed ? closed : opened;
}
ax_status ax_exchange_stock_plan(struct ax_exchange* volume, ax_u32 sectors, int grow,
                                 struct ax_exchange_stock_plan* output) {
  if (!output)
    return AX_E_ARGUMENT;
  *output = (struct ax_exchange_stock_plan){0};
  if (sectors < 128u || sectors > (0x7fffffffu - AX_EXCHANGE_HEADER_BYTES) / 512u)
    return AX_E_RANGE;
  struct ax_exchange_stock_space space;
  ax_status status = ax_exchange_stock_space(&space);
  if (status)
    return status;
  ax_u32 existing = 0;
  if (grow) {
    struct ax_exchange_stock_identity identity;
    status = ax_exchange_stock_identity(volume, &identity);
    if (status)
      return status;
    status = ax_exchange_resize_probe(volume, sectors);
    if (!status)
      existing = identity.backing_bytes;
    else if (status != AX_E_UNAVAILABLE || identity.bank)
      return status;
    /* Copied migration retains the source, so the full target needs new
     * clusters. The actual operation still checks target-name availability. */
  } else if (volume || stock_volume || stock.descriptor >= 0) {
    return AX_E_BUSY;
  }
  ax_u32 cluster = space.bytes_per_sector * space.sectors_per_cluster;
  ax_u32 required = AX_EXCHANGE_HEADER_BYTES + sectors * 512u;
  ax_u32 after = (required / cluster + (required % cluster != 0)) * cluster;
  ax_u32 before = (existing / cluster + (existing % cluster != 0)) * cluster;
  if (after < before || after - before > space.free_bytes ||
      space.free_bytes - (after - before) < AX_EXCHANGE_ORIGINAL_RESERVE_BYTES)
    return AX_EXCHANGE_E_NO_SPACE;
  *output =
      (struct ax_exchange_stock_plan){after, after - before, space.free_bytes - (after - before),
                                      AX_EXCHANGE_ORIGINAL_RESERVE_BYTES};
  return AX_OK;
}
ax_status ax_exchange_stock_resize(struct ax_exchange** volume, ax_u32 sectors) {
  if (!volume || !*volume || *volume != stock_volume)
    return AX_E_HANDLE;
  struct ax_exchange_status state;
  ax_status result = ax_exchange_get_status(*volume, &state);
  if (result)
    return result;
  if (state.open_files || state.open_directories || state.owner == AX_EXCHANGE_OWNER_HOST ||
      state.owner == AX_EXCHANGE_OWNER_EJECTED)
    return AX_EXCHANGE_E_BUSY;
  if (state.owner != AX_EXCHANGE_OWNER_DEVICE || state.dirty)
    return AX_EXCHANGE_E_DIRTY;
  if (sectors <= state.sector_count || sectors > (0x7fffffffu - AX_EXCHANGE_HEADER_BYTES) / 512u)
    return AX_EXCHANGE_E_RANGE;
  ax_u32 length = AX_EXCHANGE_HEADER_BYTES + sectors * 512u;
  result = check_allocation(stock.length, length);
  if (result)
    return result;
  result = ax_exchange_resize_prepare(*volume, sectors);
  if (result == AX_E_UNAVAILABLE) {
    /* Legacy FAT12 and incompatible external FAT geometries need a verified
     * full copy. The anchor remains as a backup; only one such migration is
     * needed for legacy4MiB -> primary16/32/64MiB. Subsequent supported growth
     * is in place. Never overwrite a prior alternate or an uncertain file. */
    if (selected_bank)
      return AX_E_UNAVAILABLE;
    struct stock_exchange candidate = {-1, 0};
    result = allocate_new(alternate_name, sectors, &candidate);
    if (result)
      return result;
    struct ax_exchange_backend backend = backend_for(&candidate);
    result = ax_exchange_copy(*volume, &backend, sectors);
    ax_status closed = close_backing(&candidate);
    if (!result)
      result = closed;
    if (result)
      return result;
    result = publish_selection(&stock, 1);
    return reopen_selected(volume, result);
  }
  if (result)
    return reopen_selected(volume, result);
  result = append_allocation(&stock, length);
  if (!result)
    result = ax_exchange_resize_commit(*volume);
  return reopen_selected(volume, result);
}
