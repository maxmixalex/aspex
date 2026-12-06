#include "ax_exchange.h"
#include "stock_services.h"
#include "stock_memory.h"
#include "stock_storage.h"

struct stock_exchange {
  ax_i32 descriptor;
  ax_u32 length;
};
static struct stock_exchange stock = {-1, 0};
static struct ax_exchange* stock_volume;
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
static ax_status close_descriptor(void) {
  ax_i32 closed = ax_stock_file_close(stock.descriptor);
  stock.descriptor = -1;
  stock.length = 0;
  ax_status synced = sync_storage(0);
  return closed == 0 ? synced : AX_E_IO;
}
static ax_status allocate_backing(ax_u32 sectors, int* created) {
  *created = 0;
  if (sectors < 128 || sectors > (0x7fffffffu - AX_EXCHANGE_HEADER_BYTES) / 512u)
    return AX_E_ARGUMENT;
  /* a+ creates a missing file without truncating an existing one. The stock
   * fopen lookup folds I/O failures into its missing-file result, so an r+
   * failure is never used as permission to overwrite with w+. */
  stock.descriptor = ax_stock_file_open(backing_name, "a+");
  if (stock.descriptor < 0)
    return AX_E_IO;
  ax_i32 size = ax_stock_file_size(stock.descriptor);
  if (size < 0) {
    close_descriptor();
    return AX_E_IO;
  }
  if (size != 0)
    return close_descriptor(); /* Existing volume: reopen and validate below. */
  struct ax_exchange_stock_space space;
  ax_status available = ax_exchange_stock_space(&space);
  if (available != AX_OK || space.free_bytes < AX_EXCHANGE_HEADER_BYTES + sectors * 512u) {
    close_descriptor();
    return available == AX_OK ? AX_EXCHANGE_E_NO_SPACE : available;
  }
  ax_u8* zeros = ax_stock_allocate(4096);
  if (!zeros) {
    close_descriptor();
    return AX_E_RESOURCE;
  }
  for (ax_u32 i = 0; i < 4096; ++i)
    zeros[i] = 0;
  ax_u32 remaining = AX_EXCHANGE_HEADER_BYTES + sectors * 512u;
  ax_status result = AX_OK;
  while (remaining) {
    ax_u32 bytes = remaining < 4096 ? remaining : 4096;
    ax_i32 written = ax_stock_file_write(stock.descriptor, zeros, bytes);
    if (written < 0 || (ax_u32)written != bytes) {
      result = written < 0 ? AX_E_IO : AX_EXCHANGE_E_NO_SPACE;
      break;
    }
    remaining -= bytes;
  }
  ax_stock_release(zeros);
  ax_status closed = close_descriptor();
  if (result == AX_OK)
    result = closed;
  /* On failure, keep the explicitly named incomplete file. Never delete or
   * reuse an uncertain original object, and never touch another stock path. */
  if (result == AX_OK)
    *created = 1;
  return result;
}
ax_status ax_exchange_stock_open(ax_u32 create_sectors, struct ax_exchange** output) {
  if (!output)
    return AX_E_ARGUMENT;
  *output = 0;
  if (stock_volume || stock.descriptor >= 0)
    return AX_EXCHANGE_E_BUSY;
  int created = 0;
  if (create_sectors) {
    ax_status result = allocate_backing(create_sectors, &created);
    if (result != AX_OK)
      return result;
  }
  stock.descriptor = ax_stock_file_open(backing_name, "r+");
  if (stock.descriptor < 0)
    return AX_EXCHANGE_E_NOT_FOUND;
  ax_i32 size = ax_stock_file_size(stock.descriptor);
  if (size < 0) {
    close_descriptor();
    return AX_E_IO;
  }
  stock.length = (ax_u32)size;
  struct ax_exchange_backend backend = {
      &stock, read_at, write_at, sync_storage, backing_size, ax_stock_allocate, ax_stock_release};
  ax_status result = ax_exchange_open(&backend, output);
  if (result != AX_OK && created &&
      stock.length == AX_EXCHANGE_HEADER_BYTES + create_sectors * 512u) {
    /* Only all-zero header sectors from an explicit fresh allocation allow
     * formatting. Nonzero/corrupt headers require recovery, never reformat. */
    ax_u8 header[512];
    for (ax_u32 slot = 0; slot < 2 && created; ++slot) {
      if (read_at(&stock, slot * 2048u, header, sizeof header) != AX_OK) {
        created = 0;
        break;
      }
      for (ax_u32 i = 0; i < sizeof header; ++i)
        if (header[i])
          created = 0;
    }
    if (created) {
      result = ax_exchange_format(&backend, create_sectors);
      if (result == AX_OK)
        result = ax_exchange_open(&backend, output);
    }
  }
  if (result != AX_OK) {
    close_descriptor();
    return result;
  }
  stock_volume = *output;
  return AX_OK;
}
ax_status ax_exchange_stock_close(struct ax_exchange* volume) {
  if (!volume || volume != stock_volume)
    return AX_E_HANDLE;
  ax_status result = ax_exchange_close(volume);
  if (result == AX_EXCHANGE_E_BUSY)
    return result;
  stock_volume = 0;
  ax_status closed = close_descriptor();
  return result == AX_OK ? closed : result;
}
