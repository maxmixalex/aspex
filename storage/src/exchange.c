#include "ax_exchange.h"
#include "inspect_internal.h"

#include "ff.h"
#include "diskio.h"

#define HEADER_MAGIC 0x32535841u
#define HEADER_VERSION 2u
#define HEADER_GROWING 2u
#define RESERVED_FAT_SECTORS (128u * 2048u)
#define HEADER_DIRTY 1u
#define HEADER_STRIDE 2048u
#define UNKNOWN_FREE 0xffffffffu

struct ax_exchange_file {
  struct ax_exchange* volume;
  struct ax_exchange_file* next;
  FIL file;
  ax_u32 directory_sector;
  ax_u32 directory_offset;
  ax_u32 flags;
};
struct ax_exchange_dir {
  struct ax_exchange* volume;
  struct ax_exchange_dir* next;
  DIR directory;
};
struct ax_exchange {
  struct ax_exchange_backend backend;
  FATFS fs;
  struct ax_exchange_file* files;
  struct ax_exchange_dir* directories;
  ax_u32 sectors;
  ax_u32 allocation_limit;
  ax_u32 grow_target;
  ax_u32 boot_crc;
  ax_u32 format_sectors;
  ax_u32 generation;
  ax_u32 header_slot;
  ax_u32 dirty;
  ax_u32 mounted;
  ax_u32 registered;
  ax_u16* read_lfn;
  const struct ax_exchange_read_access* read_owner;
  ax_u32 read_lease;
  ax_u32 read_lfn_borrowed;
  ax_u32 read_sectors;
  ax_u32 readonly, inspection_busy;
  enum ax_exchange_owner owner;
};

/* FatFs exposes one disk callback namespace. A Runtime owns exactly one
 * exchange context; a second mount fails rather than redirecting live I/O. */
static struct ax_exchange* active;
/* Drive 1 exists only during a bounded, synchronous copied migration. */
static struct ax_exchange* staging;
static const void* inspection_owner;

int ax_exchange_inspection_available(void) {
  return !active && !staging && !inspection_owner;
}
ax_status ax_exchange_inspection_reserve(const void* owner) {
  if (!owner)
    return AX_E_ARGUMENT;
  if (!ax_exchange_inspection_available())
    return AX_E_BUSY;
  inspection_owner = owner;
  return AX_OK;
}
void ax_exchange_inspection_release(const void* owner) {
  if (owner && owner == inspection_owner)
    inspection_owner = 0;
}

static ax_u32 load32(const ax_u8* p) {
  return (ax_u32)p[0] | ((ax_u32)p[1] << 8) | ((ax_u32)p[2] << 16) | ((ax_u32)p[3] << 24);
}
static void store32(ax_u8* p, ax_u32 value) {
  for (ax_u32 i = 0; i < 4; ++i)
    p[i] = (ax_u8)(value >> (8 * i));
}
static ax_u32 crc32(const ax_u8* data, ax_u32 bytes) {
  ax_u32 result = 0xffffffffu;
  for (ax_u32 i = 0; i < bytes; ++i) {
    result ^= data[i];
    for (ax_u32 bit = 0; bit < 8; ++bit)
      result = (result >> 1) ^ (0xedb88320u & (0u - (result & 1u)));
  }
  return ~result;
}
static ax_status convert(FRESULT result) {
  switch (result) {
  case FR_OK:
    return AX_OK;
  case FR_NO_FILE:
  case FR_NO_PATH:
    return AX_EXCHANGE_E_NOT_FOUND;
  case FR_EXIST:
    return AX_EXCHANGE_E_EXISTS;
  case FR_NOT_ENOUGH_CORE:
  case FR_TOO_MANY_OPEN_FILES:
    return AX_E_RESOURCE;
  case FR_INVALID_NAME:
  case FR_INVALID_PARAMETER:
    return AX_E_ARGUMENT;
  case FR_INVALID_OBJECT:
    return AX_E_HANDLE;
  case FR_WRITE_PROTECTED:
  case FR_DENIED:
    return AX_EXCHANGE_E_READ_ONLY;
  case FR_LOCKED:
  case FR_TIMEOUT:
    return AX_EXCHANGE_E_BUSY;
  default:
    return AX_E_IO;
  }
}
static int valid_backend(const struct ax_exchange_backend* backend) {
  return backend && backend->read_at && backend->write_at && backend->sync && backend->size &&
         backend->allocate && backend->release;
}
static int valid_geometry(ax_u32 sectors, ax_u32 size) {
  /* Original seek uses signed 32-bit offsets. Validate before multiplication. */
  return sectors >= 128 && sectors <= (0x7fffffffu - AX_EXCHANGE_HEADER_BYTES) / 512u &&
         size == AX_EXCHANGE_HEADER_BYTES + sectors * 512u;
}
static int valid_header(ax_u8* bytes, ax_u32 size) {
  ax_u32 version = load32(bytes + 4), sectors = load32(bytes + 16);
  ax_u32 flags = load32(bytes + 20), limit = load32(bytes + 24);
  if (load32(bytes) != HEADER_MAGIC || (version != 1 && version != HEADER_VERSION) ||
      load32(bytes + 8) != 32 || crc32(bytes, 508) != load32(bytes + 508))
    return 0;
  if (version == 1)
    return !(flags & ~HEADER_DIRTY) && valid_geometry(sectors, size);
  if ((flags & ~(HEADER_DIRTY | HEADER_GROWING)) || limit < sectors ||
      !valid_geometry(sectors, AX_EXCHANGE_HEADER_BYTES + sectors * 512u) ||
      !valid_geometry(limit, AX_EXCHANGE_HEADER_BYTES + limit * 512u) ||
      size < AX_EXCHANGE_HEADER_BYTES + sectors * 512u ||
      size > AX_EXCHANGE_HEADER_BYTES + limit * 512u)
    return 0;
  return !(flags & HEADER_GROWING) || (!(flags & HEADER_DIRTY) && limit > sectors);
}
static ax_status write_header(struct ax_exchange* volume, ax_u32 dirty) {
  if (volume->readonly)
    return AX_E_READ_ONLY;
  ax_u8 bytes[512] = {0};
  store32(bytes, HEADER_MAGIC);
  store32(bytes + 4, HEADER_VERSION);
  store32(bytes + 8, 32);
  store32(bytes + 12, volume->generation + 1);
  store32(bytes + 16, volume->sectors);
  store32(bytes + 20, (dirty ? HEADER_DIRTY : 0) | (volume->grow_target ? HEADER_GROWING : 0));
  store32(bytes + 24, volume->allocation_limit ? volume->allocation_limit : volume->sectors);
  store32(bytes + 28, volume->boot_crc);
  store32(bytes + 508, crc32(bytes, 508));
  ax_u32 slot = volume->header_slot ^ 1u;
  ax_status result =
      volume->backend.write_at(volume->backend.context, slot * HEADER_STRIDE, bytes, sizeof bytes);
  if (result == AX_OK)
    result = volume->backend.sync(volume->backend.context);
  if (result != AX_OK) {
    volume->dirty = 1;
    if (volume->owner != AX_EXCHANGE_OWNER_HOST)
      volume->owner = AX_EXCHANGE_OWNER_RECOVERY;
    return result;
  }
  volume->header_slot = slot;
  volume->generation++;
  volume->dirty = dirty != 0;
  return AX_OK;
}
static ax_status device_access(struct ax_exchange* volume, int writing) {
  if (!volume || volume != active)
    return AX_E_HANDLE;
  if (volume->inspection_busy)
    return AX_E_BUSY;
  if (volume->readonly)
    return AX_E_READ_ONLY;
  if (volume->read_lease || volume->owner == AX_EXCHANGE_OWNER_HOST ||
      volume->owner == AX_EXCHANGE_OWNER_EJECTED || volume->grow_target)
    return AX_EXCHANGE_E_BUSY;
  if (writing && volume->owner == AX_EXCHANGE_OWNER_RECOVERY)
    return AX_EXCHANGE_E_DIRTY;
  return AX_OK;
}
static ax_status mount_volume(struct ax_exchange* volume) {
  if (volume->mounted)
    return AX_OK;
  FRESULT result = f_mount(&volume->fs, "0:", 1);
  /* f_mount registers its FATFS pointer even when immediate mounting fails.
   * Always unregister it before releasing this context or granting USB. */
  volume->registered = 1;
  if (result == FR_OK) {
    volume->mounted = 1;
  } else if (result == FR_NO_FILESYSTEM || result == FR_DISK_ERR) {
    if (!volume->dirty)
      write_header(volume, 1);
    volume->dirty = 1;
    volume->owner = AX_EXCHANGE_OWNER_RECOVERY;
  }
  return convert(result);
}
static ax_status mutation_begin(struct ax_exchange* volume) {
  ax_status result = device_access(volume, 1);
  if (result != AX_OK)
    return result;
  return write_header(volume, 1);
}
static ax_status mutation_end(struct ax_exchange* volume, FRESULT operation) {
  ax_status result = convert(operation);
  int unchanged = operation == FR_EXIST || operation == FR_NO_FILE || operation == FR_NO_PATH ||
                  operation == FR_INVALID_NAME || operation == FR_INVALID_PARAMETER;
  if (result != AX_OK && !unchanged) {
    volume->owner = AX_EXCHANGE_OWNER_RECOVERY;
    volume->dirty = 1;
    return result;
  }
  ax_status synced = volume->backend.sync(volume->backend.context);
  if (synced == AX_OK)
    synced = write_header(volume, 0);
  if (synced != AX_OK) {
    volume->owner = AX_EXCHANGE_OWNER_RECOVERY;
    volume->dirty = 1;
    return synced;
  }
  return result;
}
static ax_status path_access(struct ax_exchange* volume, const char* path, int writing) {
  ax_status result = device_access(volume, writing);
  if (result != AX_OK)
    return result;
  if (!path || path[0] != '/')
    return AX_E_ARGUMENT;
  /* Explicitly reject drive selection and dot traversal. FatFs performs UTF-8
   * decoding, component length and forbidden FAT character validation. */
  const char* component = path + 1;
  for (const char* p = path + 1;; ++p) {
    if (*p == ':' || *p == '\\' || (*p && (ax_u8)*p < 32))
      return AX_E_ARGUMENT;
    if (*p == '/' || !*p) {
      ax_u32 length = (ax_u32)(p - component);
      if ((length == 1 && component[0] == '.') ||
          (length == 2 && component[0] == '.' && component[1] == '.'))
        return AX_E_ARGUMENT;
      component = p + 1;
    }
    if (!*p)
      break;
  }
  return mount_volume(volume);
}
static void copy_info(struct ax_exchange_info* output, const FILINFO* input) {
  output->size = input->fsize;
  output->attributes = ((input->fattrib & AM_DIR) ? AX_EXCHANGE_ATTRIBUTE_DIRECTORY : 0) |
                       ((input->fattrib & AM_RDO) ? AX_EXCHANGE_ATTRIBUTE_READ_ONLY : 0);
  output->modified_date = input->fdate;
  output->modified_time = input->ftime;
}

void* ff_memalloc(UINT bytes) {
  if (active && active->read_lease) {
    if (bytes != (FF_MAX_LFN + 1u) * sizeof(WCHAR) || !active->read_lfn ||
        active->read_lfn_borrowed)
      return 0;
    active->read_lfn_borrowed = 1;
    for (ax_u32 i = 0; i <= FF_MAX_LFN; ++i)
      active->read_lfn[i] = 0;
    return active->read_lfn;
  }
  return active ? active->backend.allocate(bytes) : 0;
}
void ff_memfree(void* memory) {
  if (active && active->read_lease && memory == active->read_lfn) {
    active->read_lfn_borrowed = 0;
    return;
  }
  if (active)
    active->backend.release(memory);
}
DSTATUS disk_initialize(BYTE drive) {
  return disk_status(drive);
}
static struct ax_exchange* disk_volume(BYTE drive) {
  return drive == 0 ? active : drive == 1 ? staging : 0;
}
DSTATUS disk_status(BYTE drive) {
  struct ax_exchange* volume = disk_volume(drive);
  if (!volume || volume->owner == AX_EXCHANGE_OWNER_HOST ||
      volume->owner == AX_EXCHANGE_OWNER_EJECTED)
    return STA_NOINIT;
  return volume->readonly || volume->read_lease || volume->owner == AX_EXCHANGE_OWNER_RECOVERY
             ? STA_PROTECT
             : 0;
}
static DRESULT sectors_io(int writing, BYTE drive, void* buffer, LBA_t lba, UINT count) {
  struct ax_exchange* volume = disk_volume(drive);
  if (!volume || !count || !buffer || lba > volume->sectors || count > volume->sectors - lba)
    return RES_PARERR;
  if (disk_status(drive) & STA_NOINIT)
    return RES_NOTRDY;
  if (writing && (disk_status(drive) & STA_PROTECT))
    return RES_WRPRT;
  if (!writing && volume->read_lease) {
    if (count > AX_EXCHANGE_READ_SECTOR_LIMIT - volume->read_sectors)
      return RES_ERROR;
    volume->read_sectors += count;
  }
  ax_u32 offset = AX_EXCHANGE_HEADER_BYTES + lba * 512u;
  ax_status result =
      writing ? volume->backend.write_at(volume->backend.context, offset, buffer, count * 512u)
              : volume->backend.read_at(volume->backend.context, offset, buffer, count * 512u);
  return result == AX_OK ? RES_OK : RES_ERROR;
}
DRESULT disk_read(BYTE drive, BYTE* buffer, LBA_t lba, UINT count) {
  return sectors_io(0, drive, buffer, lba, count);
}
DRESULT disk_write(BYTE drive, const BYTE* buffer, LBA_t lba, UINT count) {
  return sectors_io(1, drive, (void*)buffer, lba, count);
}
DRESULT disk_ioctl(BYTE drive, BYTE command, void* output) {
  struct ax_exchange* volume = disk_volume(drive);
  if (!volume || (disk_status(drive) & STA_NOINIT))
    return RES_NOTRDY;
  if (command == CTRL_SYNC && (volume->read_lease || volume->readonly))
    return RES_WRPRT;
  if (command == CTRL_SYNC)
    return volume->backend.sync(volume->backend.context) == AX_OK ? RES_OK : RES_ERROR;
  if (!output)
    return RES_PARERR;
  switch (command) {
  case GET_SECTOR_COUNT:
    *(LBA_t*)output = volume->format_sectors ? volume->format_sectors : volume->sectors;
    return RES_OK;
  case GET_SECTOR_SIZE:
    *(WORD*)output = 512;
    return RES_OK;
  case GET_BLOCK_SIZE:
    *(DWORD*)output = 1; /* Original OS owns physical erase-block placement. */
    return RES_OK;
  default:
    return RES_PARERR;
  }
}

static void boot_sectors(ax_u8* boot, ax_u32 sectors) {
  boot[19] = sectors < 65536u ? (ax_u8)sectors : 0;
  boot[20] = sectors < 65536u ? (ax_u8)(sectors >> 8) : 0;
  store32(boot + 32, sectors < 65536u ? 0 : sectors);
}
static ax_status format_volume(struct ax_exchange* volume, const char* drive) {
  const struct ax_exchange_backend* backend = &volume->backend;
  void* work = backend->allocate(4096);
  if (!work)
    return AX_E_RESOURCE;
  /* Reserve FAT16 entries for future in-place growth to 128 MiB. Only
   * metadata is written at this size; physical I/O remains bounded by the
   * allocated file. Data clusters always begin at the same offset. */
  int reserve = volume->sectors >= 16u * 2048u && volume->sectors <= RESERVED_FAT_SECTORS;
  volume->format_sectors = reserve ? RESERVED_FAT_SECTORS : 0;
  MKFS_PARM parameters = {
      .fmt = FM_FAT | FM_SFD, .n_fat = 2, .align = 1, .n_root = 512, .au_size = reserve ? 2048 : 0};
  ax_status result = convert(f_mkfs(drive, &parameters, work, 4096));
  volume->format_sectors = 0;
  if (result == AX_OK && reserve) {
    result = backend->read_at(backend->context, AX_EXCHANGE_HEADER_BYTES, work, 512);
    if (!result) {
      boot_sectors(work, volume->sectors);
      result = backend->write_at(backend->context, AX_EXCHANGE_HEADER_BYTES, work, 512);
    }
  }
  backend->release(work);
  if (result == AX_OK)
    result = backend->sync(backend->context);
  if (result == AX_OK)
    result = write_header(volume, 0);
  if (result == AX_OK)
    result = write_header(volume, 0);
  return result;
}
ax_status ax_exchange_format(const struct ax_exchange_backend* backend, ax_u32 sectors) {
  if (!ax_exchange_inspection_available())
    return AX_EXCHANGE_E_BUSY;
  if (!valid_backend(backend) || !valid_geometry(sectors, backend->size(backend->context)))
    return AX_E_ARGUMENT;
  struct ax_exchange volume = {0};
  volume.backend = *backend;
  volume.sectors = volume.allocation_limit = sectors;
  volume.header_slot = 1;
  active = &volume;
  ax_status result = format_volume(&volume, "0:");
  active = 0;
  return result;
}
ax_status ax_exchange_open(const struct ax_exchange_backend* backend, struct ax_exchange** output) {
  if (!valid_backend(backend) || !output)
    return AX_E_ARGUMENT;
  if (!ax_exchange_inspection_available())
    return AX_EXCHANGE_E_BUSY;
  *output = 0;
  ax_u8 headers[2][512];
  ax_u32 size = backend->size(backend->context);
  int valid[2];
  for (ax_u32 i = 0; i < 2; ++i) {
    ax_status result = backend->read_at(backend->context, i * HEADER_STRIDE, headers[i], 512);
    if (result != AX_OK)
      return result;
    valid[i] = valid_header(headers[i], size);
  }
  if (!valid[0] && !valid[1])
    return AX_E_IO;
  ax_u32 slot = 0;
  if (!valid[0] || (valid[1] && (ax_i32)(load32(headers[1] + 12) - load32(headers[0] + 12)) > 0))
    slot = 1;
  struct ax_exchange* volume = backend->allocate(sizeof *volume);
  if (!volume)
    return AX_E_RESOURCE;
  *volume = (struct ax_exchange){0};
  volume->backend = *backend;
  volume->sectors = load32(headers[slot] + 16);
  volume->allocation_limit =
      load32(headers[slot] + 4) == 1 ? volume->sectors : load32(headers[slot] + 24);
  volume->grow_target =
      (load32(headers[slot] + 20) & HEADER_GROWING) ? volume->allocation_limit : 0;
  volume->boot_crc = load32(headers[slot] + 28);
  volume->generation = load32(headers[slot] + 12);
  volume->header_slot = slot;
  volume->dirty = !valid[0] || !valid[1] || (load32(headers[slot] + 20) & HEADER_DIRTY);
  volume->owner = volume->dirty ? AX_EXCHANGE_OWNER_RECOVERY : AX_EXCHANGE_OWNER_DEVICE;
  active = volume;
  if (volume->grow_target) {
    ax_status recovered = ax_exchange_resize_abort(volume);
    if (recovered != AX_OK) {
      active = 0;
      backend->release(volume);
      return recovered;
    }
  }
  /* Defer mounting: a damaged FAT must still be exportable for host repair. */
  *output = volume;
  return AX_OK;
}
static ax_status refuse_write(void* context, ax_u32 offset, const void* bytes, ax_u32 count) {
  (void)context;
  (void)offset;
  (void)bytes;
  (void)count;
  return AX_E_READ_ONLY;
}
ax_status ax_exchange_open_readonly_reserved(const struct ax_exchange_backend* source,
                                             struct ax_exchange_inspect_report* report,
                                             struct ax_exchange** output, const void* owner) {
  if (!source || !report || !output || !owner || inspection_owner != owner)
    return AX_E_ARGUMENT;
  if (active || staging) {
    report->reason = AX_INSPECT_BUSY;
    return AX_E_BUSY;
  }
  struct ax_exchange_backend backend = *source;
  backend.write_at = refuse_write;
  if (!valid_backend(&backend)) {
    report->reason = AX_INSPECT_ARGUMENT;
    return AX_E_ARGUMENT;
  }
  *output = 0;
  ax_u8 headers[2][512] = {{0}}, again[512];
  ax_u32 size = backend.size(backend.context);
  report->header =
      (struct ax_exchange_inspect_pair){.selected = 0xffffffffu, .backing_bytes = size};
  ax_status status = AX_OK;
  for (ax_u32 i = 0; i < 2 && !status; ++i) {
    status = backend.read_at(backend.context, i * HEADER_STRIDE, headers[i], 512);
    if (status) {
      report->header.slot[i].state = AX_INSPECT_SLOT_IO;
    } else {
      struct ax_exchange_inspect_pair partial;
      (void)ax_exchange_inspect_headers((const ax_u8(*)[512])headers, size, &partial);
      report->header.slot[i] = partial.slot[i];
    }
  }
  if (status) {
    report->reason = AX_INSPECT_IO;
    return status;
  }
  struct ax_exchange_inspect_pair parsed;
  status = ax_exchange_inspect_headers((const ax_u8(*)[512])headers, size, &parsed);
  report->header = parsed;
  if (status) {
    report->reason = report->header.reason;
    return status;
  }
  status = backend.sync(backend.context);
  if (!status && backend.size(backend.context) != size) {
    report->reason = AX_INSPECT_CHANGED;
    return AX_E_IO;
  }
  for (ax_u32 i = 0; i < 2 && !status; ++i) {
    status = backend.read_at(backend.context, i * HEADER_STRIDE, again, 512);
    if (status)
      report->header.slot[i].state = AX_INSPECT_SLOT_IO;
    if (!status)
      for (ax_u32 j = 0; j < 512; ++j)
        if (again[j] != headers[i][j]) {
          report->reason = AX_INSPECT_CHANGED;
          return AX_E_IO;
        }
  }
  if (status) {
    report->reason = AX_INSPECT_IO;
    return status;
  }
  struct ax_exchange* volume = backend.allocate(sizeof *volume);
  if (!volume) {
    report->reason = AX_INSPECT_MEMORY;
    return AX_E_RESOURCE;
  }
  *volume = (struct ax_exchange){.backend = backend,
                                 .sectors = parsed.sectors,
                                 .allocation_limit = parsed.limit,
                                 .generation = parsed.generation,
                                 .header_slot = parsed.selected,
                                 .readonly = 1,
                                 .owner = AX_EXCHANGE_OWNER_INSPECTION};
  active = volume;
  *output = volume;
  report->header = parsed;
  report->reason = AX_INSPECT_OK;
  return AX_OK;
}
ax_status ax_exchange_open_readonly(const struct ax_exchange_backend* source,
                                    struct ax_exchange_inspect_report* report,
                                    struct ax_exchange** output) {
  if (!source || !report || !output)
    return AX_E_ARGUMENT;
  ax_u32 owner = 0;
  ax_status status = ax_exchange_inspection_reserve(&owner);
  if (status) {
    report->reason = AX_INSPECT_BUSY;
    return status;
  }
  *report = (struct ax_exchange_inspect_report){0};
  report->selector.selected = report->header.selected = 0xffffffffu;
  status = ax_exchange_open_readonly_reserved(source, report, output, &owner);
  ax_exchange_inspection_release(&owner);
  return status;
}
ax_status ax_exchange_close(struct ax_exchange* volume) {
  if (!volume || volume != active)
    return AX_E_HANDLE;
  if (volume->inspection_busy || volume->read_lease || volume->files || volume->directories ||
      volume->owner == AX_EXCHANGE_OWNER_HOST || volume->owner == AX_EXCHANGE_OWNER_EJECTED)
    return AX_EXCHANGE_E_BUSY;
  volume->inspection_busy = volume->readonly;
  ax_u32 close_owner = 0;
  int own_guard = volume->readonly && !inspection_owner;
  if (own_guard)
    inspection_owner = &close_owner;
  ax_status result = AX_OK;
  if (volume->readonly && volume->registered) {
    result = convert(f_mount(0, "0:", 0));
    volume->registered = volume->mounted = 0;
  }
  ax_status synced = volume->backend.sync(volume->backend.context);
  if (result == AX_OK)
    result = synced;
  if (volume->registered) {
    FRESULT unmounted = f_mount(0, "0:", 0);
    if (result == AX_OK)
      result = convert(unmounted);
  }
  active = 0;
  volume->backend.release(volume);
  if (own_guard)
    ax_exchange_inspection_release(&close_owner);
  return result;
}
ax_status ax_exchange_get_status(struct ax_exchange* volume, struct ax_exchange_status* output) {
  if (!volume || volume != active || !output)
    return AX_E_ARGUMENT;
  *output = (struct ax_exchange_status){0};
  output->sector_count = volume->sectors;
  output->free_sectors = UNKNOWN_FREE;
  output->owner = volume->owner;
  output->dirty = volume->dirty;
  output->generation = volume->generation;
  for (struct ax_exchange_file* file = volume->files; file; file = file->next)
    output->open_files++;
  for (struct ax_exchange_dir* directory = volume->directories; directory;
       directory = directory->next)
    output->open_directories++;
  if (device_access(volume, 0) == AX_OK && mount_volume(volume) == AX_OK) {
    DWORD clusters;
    FATFS* filesystem;
    if (f_getfree("0:", &clusters, &filesystem) == FR_OK)
      output->free_sectors = clusters * filesystem->csize;
  }
  output->owner = volume->owner;
  output->dirty = volume->dirty;
  output->generation = volume->generation;
  return AX_OK;
}
ax_status ax_exchange_sync(struct ax_exchange* volume) {
  if (!volume || volume != active)
    return AX_E_HANDLE;
  if (volume->inspection_busy || volume->read_lease)
    return AX_E_BUSY;
  if (volume->readonly)
    return AX_E_READ_ONLY;
  if (volume->owner == AX_EXCHANGE_OWNER_DEVICE) {
    for (struct ax_exchange_file* file = volume->files; file; file = file->next) {
      FRESULT result = f_sync(&file->file);
      if (result != FR_OK) {
        volume->owner = AX_EXCHANGE_OWNER_RECOVERY;
        return convert(result);
      }
    }
  }
  return volume->backend.sync(volume->backend.context);
}
ax_status ax_exchange_read_begin(struct ax_exchange* volume,
                                 struct ax_exchange_read_access* access) {
  if (!volume || volume != active || !access)
    return AX_E_ARGUMENT;
  if (volume->inspection_busy || volume->read_lease || volume->files || volume->directories ||
      volume->grow_target || staging || volume->owner == AX_EXCHANGE_OWNER_HOST ||
      volume->owner == AX_EXCHANGE_OWNER_EJECTED)
    return AX_E_BUSY;
  if (volume->dirty || volume->owner == AX_EXCHANGE_OWNER_RECOVERY)
    return AX_E_DIRTY;
  *access = (struct ax_exchange_read_access){0};
  volume->read_lease = 1;
  volume->read_owner = access;
  volume->read_sectors = 0;
  volume->read_lfn = volume->backend.allocate((FF_MAX_LFN + 1u) * sizeof(WCHAR));
  ax_status result =
      volume->read_lfn ? volume->backend.sync(volume->backend.context) : AX_E_RESOURCE;
  if (result == AX_OK && !volume->mounted) {
    FRESULT mounted = f_mount(&volume->fs, "0:", 1);
    volume->registered = 1;
    if (mounted == FR_OK)
      volume->mounted = 1;
    else if (mounted == FR_NO_FILESYSTEM || mounted == FR_DISK_ERR) {
      volume->dirty = 1;
      volume->owner = AX_EXCHANGE_OWNER_RECOVERY;
    }
    result = convert(mounted);
  }
  if (result != AX_OK) {
    if (volume->read_lfn)
      volume->backend.release(volume->read_lfn);
    volume->read_lfn = 0;
    volume->read_owner = 0;
    volume->fs.lfnbuf = 0;
    volume->read_lease = volume->read_lfn_borrowed = 0;
    return result;
  }
  access->allocate = volume->backend.allocate;
  access->release = volume->backend.release;
  access->lfn = volume->read_lfn;
  access->sector_reads = &volume->read_sectors;
  access->sectors = volume->sectors;
  return AX_OK;
}
ax_status ax_exchange_read_end(struct ax_exchange* volume,
                               const struct ax_exchange_read_access* access) {
  if (!volume || volume != active || !volume->read_lease)
    return AX_E_HANDLE;
  if (!access || access != volume->read_owner || !access->allocate ||
      access->lfn != volume->read_lfn || volume->read_lfn_borrowed)
    return AX_E_BUSY;
  volume->read_owner = 0;
  ax_status result = volume->backend.sync(volume->backend.context);
  volume->backend.release(volume->read_lfn);
  volume->read_lfn = 0;
  volume->fs.lfnbuf = 0;
  volume->read_lease = 0;
  return result;
}
ax_status ax_exchange_host_begin(struct ax_exchange* volume) {
  if (!volume || volume != active)
    return AX_E_HANDLE;
  if (volume->inspection_busy)
    return AX_E_BUSY;
  if (volume->readonly)
    return AX_E_READ_ONLY;
  if (volume->read_lease || volume->files || volume->directories ||
      volume->owner == AX_EXCHANGE_OWNER_HOST || volume->owner == AX_EXCHANGE_OWNER_EJECTED ||
      volume->grow_target)
    return AX_EXCHANGE_E_BUSY;
  if (volume->registered) {
    ax_status result = convert(f_mount(0, "0:", 0));
    if (result != AX_OK)
      return result;
    volume->mounted = 0;
    volume->registered = 0;
  }
  ax_status result = write_header(volume, 1);
  if (result == AX_OK)
    volume->owner = AX_EXCHANGE_OWNER_HOST;
  return result;
}
static ax_status host_io(struct ax_exchange* volume, ax_u32 lba, void* bytes, ax_u32 count,
                         int writing) {
  if (!volume || volume != active || !bytes || !count)
    return AX_E_ARGUMENT;
  if (volume->owner != AX_EXCHANGE_OWNER_HOST)
    return AX_EXCHANGE_E_BUSY;
  if (lba > volume->sectors || count > volume->sectors - lba)
    return AX_EXCHANGE_E_RANGE;
  ax_u32 offset = AX_EXCHANGE_HEADER_BYTES + lba * 512u;
  return writing ? volume->backend.write_at(volume->backend.context, offset, bytes, count * 512u)
                 : volume->backend.read_at(volume->backend.context, offset, bytes, count * 512u);
}
ax_status ax_exchange_host_read(struct ax_exchange* volume, ax_u32 lba, void* bytes, ax_u32 count) {
  return host_io(volume, lba, bytes, count, 0);
}
ax_status ax_exchange_host_write(struct ax_exchange* volume, ax_u32 lba, const void* bytes,
                                 ax_u32 count) {
  return host_io(volume, lba, (void*)bytes, count, 1);
}
ax_status ax_exchange_host_eject(struct ax_exchange* volume) {
  if (!volume || volume != active || volume->owner != AX_EXCHANGE_OWNER_HOST)
    return AX_E_HANDLE;
  ax_status result = volume->backend.sync(volume->backend.context);
  if (result == AX_OK)
    result = write_header(volume, 0);
  if (result == AX_OK)
    volume->owner = AX_EXCHANGE_OWNER_EJECTED;
  return result;
}
ax_status ax_exchange_host_end(struct ax_exchange* volume) {
  if (!volume || volume != active)
    return AX_E_HANDLE;
  if (volume->owner != AX_EXCHANGE_OWNER_HOST && volume->owner != AX_EXCHANGE_OWNER_EJECTED)
    return AX_E_ARGUMENT;
  ax_status result = volume->backend.sync(volume->backend.context);
  volume->owner =
      (result == AX_OK && !volume->dirty) ? AX_EXCHANGE_OWNER_DEVICE : AX_EXCHANGE_OWNER_RECOVERY;
  return result;
}

ax_status ax_exchange_file_open(struct ax_exchange* volume, const char* path, ax_u32 flags,
                                struct ax_exchange_file** output) {
  if (!output || (flags & ~63u) || !(flags & 3u) ||
      ((flags & ~3u) && !(flags & AX_EXCHANGE_OPEN_WRITE)))
    return AX_E_ARGUMENT;
  *output = 0;
  int writing = (flags & AX_EXCHANGE_OPEN_WRITE) != 0;
  ax_status result = path_access(volume, path, writing);
  if (result != AX_OK)
    return result;
  struct ax_exchange_file* stream = volume->backend.allocate(sizeof *stream);
  if (!stream)
    return AX_E_RESOURCE;
  *stream = (struct ax_exchange_file){0};
  BYTE access = ((flags & AX_EXCHANGE_OPEN_READ) ? FA_READ : 0) | (writing ? FA_WRITE : 0);
  FRESULT opened = f_open(&stream->file, path, access | FA_OPEN_EXISTING);
  if (opened == FR_OK) {
    stream->directory_sector = stream->file.dir_sect;
    stream->directory_offset = (ax_u32)(stream->file.dir_ptr - volume->fs.win);
    if (flags & AX_EXCHANGE_OPEN_EXCLUSIVE)
      result = AX_EXCHANGE_E_EXISTS;
    for (struct ax_exchange_file* other = volume->files; other && result == AX_OK;
         other = other->next)
      if (other->directory_sector == stream->directory_sector &&
          other->directory_offset == stream->directory_offset &&
          (writing || (other->flags & AX_EXCHANGE_OPEN_WRITE)))
        result = AX_EXCHANGE_E_BUSY;
    if (result != AX_OK) {
      f_close(&stream->file);
      volume->backend.release(stream);
      return result;
    }
    if (flags & AX_EXCHANGE_OPEN_TRUNCATE) {
      result = mutation_begin(volume);
      if (result == AX_OK) {
        FRESULT operation = f_truncate(&stream->file);
        if (operation == FR_OK)
          operation = f_sync(&stream->file);
        result = mutation_end(volume, operation);
      }
    }
  } else if (opened == FR_NO_FILE && (flags & AX_EXCHANGE_OPEN_CREATE)) {
    result = mutation_begin(volume);
    if (result == AX_OK) {
      opened = f_open(&stream->file, path, access | FA_CREATE_NEW);
      FRESULT operation = opened;
      if (operation == FR_OK)
        operation = f_sync(&stream->file);
      result = mutation_end(volume, operation);
    }
    if (opened == FR_OK) {
      stream->directory_sector = stream->file.dir_sect;
      stream->directory_offset = (ax_u32)(stream->file.dir_ptr - volume->fs.win);
    }
  } else {
    result = convert(opened);
  }
  if (result == AX_OK && (flags & AX_EXCHANGE_OPEN_APPEND))
    result = convert(f_lseek(&stream->file, f_size(&stream->file)));
  if (result != AX_OK) {
    if (opened == FR_OK)
      f_close(&stream->file);
    volume->backend.release(stream);
    return result;
  }
  stream->flags = flags;
  stream->volume = volume;
  stream->next = volume->files;
  volume->files = stream;
  *output = stream;
  return AX_OK;
}
ax_status ax_exchange_file_read(struct ax_exchange_file* stream, void* buffer, ax_u32 length,
                                ax_u32* transferred) {
  if (!stream || !transferred || (length && !buffer) || !(stream->flags & AX_EXCHANGE_OPEN_READ))
    return AX_E_ARGUMENT;
  *transferred = 0;
  ax_status result = device_access(stream->volume, 0);
  if (result != AX_OK)
    return result;
  UINT count = 0;
  result = convert(f_read(&stream->file, buffer, length, &count));
  *transferred = count;
  return result;
}
ax_status ax_exchange_file_write(struct ax_exchange_file* stream, const void* buffer, ax_u32 length,
                                 ax_u32* transferred) {
  if (!stream || !transferred || (length && !buffer) || !(stream->flags & AX_EXCHANGE_OPEN_WRITE))
    return AX_E_ARGUMENT;
  *transferred = 0;
  ax_status result = mutation_begin(stream->volume);
  if (result != AX_OK)
    return result;
  if (stream->flags & AX_EXCHANGE_OPEN_APPEND) {
    FRESULT seek = f_lseek(&stream->file, f_size(&stream->file));
    if (seek != FR_OK)
      return mutation_end(stream->volume, seek);
  }
  UINT count = 0;
  FRESULT operation = f_write(&stream->file, buffer, length, &count);
  *transferred = count;
  if (operation == FR_OK)
    operation = f_sync(&stream->file);
  result = mutation_end(stream->volume, operation);
  /* FatFs reports a full medium with FR_OK and a short count. Preserve a
   * successfully committed partial write so stdio/write can report progress;
   * a subsequent nonempty write with no progress reports ENOSPC distinctly
   * from a failed memory allocation or an I/O/flush failure. */
  if (result == AX_OK && length && !count)
    result = AX_EXCHANGE_E_NO_SPACE;
  return result;
}
ax_status ax_exchange_file_seek(struct ax_exchange_file* stream, ax_i32 offset, ax_u32 origin,
                                ax_u32* position) {
  if (!stream || !position || origin > 2)
    return AX_E_ARGUMENT;
  ax_status result = device_access(stream->volume, 0);
  if (result != AX_OK)
    return result;
  ax_u32 base = origin == 0 ? 0 : (origin == 1 ? f_tell(&stream->file) : f_size(&stream->file));
  ax_u32 magnitude = offset < 0 ? 0u - (ax_u32)offset : (ax_u32)offset;
  if ((offset < 0 && magnitude > base) || (offset >= 0 && magnitude > 0xffffffffu - base))
    return AX_EXCHANGE_E_RANGE;
  ax_u32 target = offset < 0 ? base - magnitude : base + magnitude;
  if (target > f_size(&stream->file))
    return AX_EXCHANGE_E_RANGE;
  result = convert(f_lseek(&stream->file, target));
  if (result == AX_OK)
    *position = f_tell(&stream->file);
  return result;
}
ax_status ax_exchange_file_size(struct ax_exchange_file* stream, ax_u32* size) {
  if (!stream || !size)
    return AX_E_ARGUMENT;
  ax_status result = device_access(stream->volume, 0);
  if (result == AX_OK)
    *size = f_size(&stream->file);
  return result;
}
ax_status ax_exchange_file_close(struct ax_exchange_file* stream) {
  if (!stream)
    return AX_E_ARGUMENT;
  struct ax_exchange* volume = stream->volume;
  struct ax_exchange_file** link = &volume->files;
  while (*link && *link != stream)
    link = &(*link)->next;
  if (!*link)
    return AX_E_HANDLE;
  int writing = (stream->flags & AX_EXCHANGE_OPEN_WRITE) != 0;
  ax_status result = AX_OK;
  if (writing && volume->owner == AX_EXCHANGE_OWNER_DEVICE)
    result = mutation_begin(volume);
  FRESULT closed = f_close(&stream->file);
  *link = stream->next;
  volume->backend.release(stream);
  if (result == AX_OK && writing && volume->owner == AX_EXCHANGE_OWNER_DEVICE)
    result = mutation_end(volume, closed);
  else if (result == AX_OK)
    result = convert(closed);
  if (result == AX_OK)
    result = volume->backend.sync(volume->backend.context);
  if (result != AX_OK) {
    volume->owner = AX_EXCHANGE_OWNER_RECOVERY;
    volume->dirty = 1;
    /* Best effort only: an I/O failure cannot be turned into a successful
     * close, even if a subsequent dirty-marker commit succeeds. */
    write_header(volume, 1);
  }
  return result;
}
ax_status ax_exchange_stat(struct ax_exchange* volume, const char* path,
                           struct ax_exchange_info* info) {
  if (!info)
    return AX_E_ARGUMENT;
  ax_status result = path_access(volume, path, 0);
  if (result != AX_OK)
    return result;
  if (path[0] == '/' && !path[1]) {
    *info = (struct ax_exchange_info){.attributes = AX_EXCHANGE_ATTRIBUTE_DIRECTORY};
    return AX_OK;
  }
  FILINFO details = {0};
  result = convert(f_stat(path, &details));
  if (result == AX_OK)
    copy_info(info, &details);
  return result;
}
ax_status ax_exchange_dir_open(struct ax_exchange* volume, const char* path,
                               struct ax_exchange_dir** output) {
  if (!output)
    return AX_E_ARGUMENT;
  *output = 0;
  ax_status result = path_access(volume, path, 0);
  if (result != AX_OK)
    return result;
  struct ax_exchange_dir* directory = volume->backend.allocate(sizeof *directory);
  if (!directory)
    return AX_E_RESOURCE;
  *directory = (struct ax_exchange_dir){0};
  result = convert(f_opendir(&directory->directory, path));
  if (result != AX_OK) {
    volume->backend.release(directory);
    return result;
  }
  directory->volume = volume;
  directory->next = volume->directories;
  volume->directories = directory;
  *output = directory;
  return AX_OK;
}
ax_status ax_exchange_dir_read(struct ax_exchange_dir* directory, struct ax_exchange_entry* entry) {
  if (!directory || !entry)
    return AX_E_ARGUMENT;
  ax_status result = device_access(directory->volume, 0);
  if (result != AX_OK)
    return result;
  FILINFO details = {0};
  result = convert(f_readdir(&directory->directory, &details));
  if (result != AX_OK)
    return result;
  *entry = (struct ax_exchange_entry){0};
  copy_info(&entry->info, &details);
  _Static_assert(sizeof entry->name >= sizeof details.fname, "UTF-8 filename destination");
  for (ax_u32 i = 0; i < sizeof details.fname; ++i)
    entry->name[i] = details.fname[i];
  return AX_OK;
}
ax_status ax_exchange_dir_close(struct ax_exchange_dir* directory) {
  if (!directory)
    return AX_E_ARGUMENT;
  struct ax_exchange* volume = directory->volume;
  struct ax_exchange_dir** link = &volume->directories;
  while (*link && *link != directory)
    link = &(*link)->next;
  if (!*link)
    return AX_E_HANDLE;
  FRESULT result = f_closedir(&directory->directory);
  *link = directory->next;
  volume->backend.release(directory);
  return convert(result);
}
ax_status ax_exchange_mkdir(struct ax_exchange* volume, const char* path) {
  ax_status result = path_access(volume, path, 1);
  if (result != AX_OK)
    return result;
  result = mutation_begin(volume);
  if (result)
    return result;
  FRESULT operation = f_mkdir(path);
  result = mutation_end(volume, operation);
  /* f_mkdir uses FR_DENIED for an exhausted cluster or directory table.
   * Preserve separate write-protection and failed durability outcomes. */
  return operation == FR_DENIED && result == AX_EXCHANGE_E_READ_ONLY ? AX_EXCHANGE_E_NO_SPACE
                                                                     : result;
}
ax_status ax_exchange_unlink(struct ax_exchange* volume, const char* path) {
  ax_status result = path_access(volume, path, 1);
  if (result != AX_OK)
    return result;
  if (volume->files || volume->directories)
    return AX_EXCHANGE_E_BUSY;
  result = mutation_begin(volume);
  return result == AX_OK ? mutation_end(volume, f_unlink(path)) : result;
}
ax_status ax_exchange_rename(struct ax_exchange* volume, const char* source,
                             const char* destination) {
  ax_status result = path_access(volume, source, 1);
  if (result == AX_OK)
    result = path_access(volume, destination, 1);
  if (result != AX_OK)
    return result;
  if (volume->files || volume->directories)
    return AX_EXCHANGE_E_BUSY;
  result = mutation_begin(volume);
  return result == AX_OK ? mutation_end(volume, f_rename(source, destination)) : result;
}

ax_status ax_exchange_prepare_primary(struct ax_exchange* volume) {
  static const char* const paths[] = {"/Apps",      "/Data",   "/Resources",
                                      "/Documents", "/System", "/System/Updates"};
  ax_status result = device_access(volume, 1);
  if (result)
    return result;
  for (ax_u32 i = 0; i < sizeof paths / sizeof paths[0]; ++i) {
    struct ax_exchange_info info;
    result = ax_exchange_stat(volume, paths[i], &info);
    if (result == AX_EXCHANGE_E_NOT_FOUND)
      result = ax_exchange_mkdir(volume, paths[i]);
    else if (!result && !(info.attributes & AX_EXCHANGE_ATTRIBUTE_DIRECTORY))
      result = AX_EXCHANGE_E_NOT_DIR;
    if (result)
      return result;
  }
  return AX_OK;
}
static ax_u32 load16(const ax_u8* bytes) {
  return (ax_u32)bytes[0] | ((ax_u32)bytes[1] << 8);
}
static ax_status resize_geometry(const ax_u8* boot, ax_u32 previous, ax_u32 next) {
  ax_u32 total = load16(boot + 19);
  if (!total)
    total = load32(boot + 32);
  ax_u32 cluster = boot[13], fat = load16(boot + 22);
  ax_u32 root = load16(boot + 17), reserved = load16(boot + 14), copies = boot[16];
  if (boot[510] != 0x55 || boot[511] != 0xaa || load16(boot + 11) != 512 || !cluster ||
      (cluster & (cluster - 1u)) || !fat || !root || !reserved || copies != 2 || total != previous)
    return AX_E_UNAVAILABLE;
  ax_u32 data = reserved + copies * fat + (root * 32u + 511u) / 512u;
  if (data >= previous || next <= data)
    return AX_E_UNAVAILABLE;
  ax_u32 old_clusters = (previous - data) / cluster;
  ax_u32 new_clusters = (next - data) / cluster;
  /* The FAT type must remain FAT16, and existing reserved tables must cover
   * every newly addressable cluster. FAT12/32 use a copied migration. */
  return old_clusters >= 4085u && old_clusters < 65525u && new_clusters < 65525u &&
                 new_clusters + 2u <= fat * 256u
             ? AX_OK
             : AX_E_UNAVAILABLE;
}
static ax_status unmount_for_resize(struct ax_exchange* volume) {
  if (!volume->registered)
    return AX_OK;
  ax_status result = convert(f_mount(0, "0:", 0));
  if (!result)
    volume->registered = volume->mounted = 0;
  return result;
}
static ax_status resize_probe(struct ax_exchange* volume, ax_u32 sectors, ax_u8* boot) {
  ax_status result = device_access(volume, 0);
  if (result)
    return result;
  if (volume->files || volume->directories || volume->grow_target || staging)
    return AX_EXCHANGE_E_BUSY;
  if (sectors <= volume->sectors ||
      !valid_geometry(sectors, AX_EXCHANGE_HEADER_BYTES + sectors * 512u) ||
      volume->backend.size(volume->backend.context) > AX_EXCHANGE_HEADER_BYTES + sectors * 512u)
    return AX_EXCHANGE_E_RANGE;
  if (volume->dirty || volume->owner != AX_EXCHANGE_OWNER_DEVICE)
    return AX_EXCHANGE_E_DIRTY;
  result = volume->backend.read_at(volume->backend.context, AX_EXCHANGE_HEADER_BYTES, boot, 512);
  if (!result)
    result = resize_geometry(boot, volume->sectors, sectors);
  return result;
}
ax_status ax_exchange_resize_probe(struct ax_exchange* volume, ax_u32 sectors) {
  ax_u8 boot[512];
  return resize_probe(volume, sectors, boot);
}
ax_status ax_exchange_resize_prepare(struct ax_exchange* volume, ax_u32 sectors) {
  ax_status result = device_access(volume, 1);
  ax_u8 boot[512];
  if (!result)
    result = resize_probe(volume, sectors, boot);
  if (!result)
    result = unmount_for_resize(volume);
  /* Both rollback copies precede the intent record. A failed backup leaves
   * the mounted geometry untouched; a torn intent has the previous header. */
  for (ax_u32 copy = 0; !result && copy < 2; ++copy)
    result = volume->backend.write_at(volume->backend.context, 512u + copy * HEADER_STRIDE, boot,
                                      sizeof boot);
  if (!result)
    result = volume->backend.sync(volume->backend.context);
  if (result)
    return result;
  volume->allocation_limit = sectors;
  volume->grow_target = sectors;
  volume->boot_crc = crc32(boot, sizeof boot);
  result = write_header(volume, 0);
  if (!result)
    result = write_header(volume, 0);
  return result;
}
static ax_status rollback_boot(struct ax_exchange* volume, ax_u8* boot) {
  for (ax_u32 copy = 0; copy < 2; ++copy) {
    ax_status result =
        volume->backend.read_at(volume->backend.context, 512u + copy * HEADER_STRIDE, boot, 512);
    if (!result && crc32(boot, 512) == volume->boot_crc &&
        resize_geometry(boot, volume->sectors, volume->grow_target) == AX_OK)
      return AX_OK;
  }
  return AX_E_IO;
}
ax_status ax_exchange_resize_abort(struct ax_exchange* volume) {
  if (volume && volume == active && volume->readonly)
    return volume->inspection_busy ? AX_E_BUSY : AX_E_READ_ONLY;
  if (volume && volume == active && volume->read_lease)
    return AX_E_BUSY;
  if (!volume || volume != active || !volume->grow_target || volume->files || volume->directories)
    return AX_E_ARGUMENT;
  ax_u8 boot[512];
  ax_status result = rollback_boot(volume, boot);
  if (!result)
    result = volume->backend.write_at(volume->backend.context, AX_EXCHANGE_HEADER_BYTES, boot, 512);
  if (!result)
    result = volume->backend.sync(volume->backend.context);
  if (result)
    return result;
  volume->grow_target = volume->boot_crc = 0;
  volume->dirty = 0;
  volume->owner = AX_EXCHANGE_OWNER_DEVICE;
  result = write_header(volume, 0);
  if (!result)
    result = write_header(volume, 0);
  return result;
}
static ax_status clear_new_fat_entries(struct ax_exchange* volume, const ax_u8* boot,
                                       ax_u32 target) {
  ax_u32 fat = load16(boot + 22), reserved = load16(boot + 14);
  ax_u32 data = reserved + 2u * fat + (load16(boot + 17) * 32u + 511u) / 512u;
  ax_u32 begin = ((volume->sectors - data) / boot[13] + 2u) * 2u;
  ax_u32 end = ((target - data) / boot[13] + 2u) * 2u;
  ax_u8 sector[512];
  for (ax_u32 copy = 0; copy < 2; ++copy)
    for (ax_u32 at = begin; at < end;) {
      ax_u32 within = at % 512u;
      ax_u32 bytes = 512u - within;
      if (bytes > end - at)
        bytes = end - at;
      ax_u32 offset = AX_EXCHANGE_HEADER_BYTES + (reserved + copy * fat + at / 512u) * 512u;
      ax_status result = volume->backend.read_at(volume->backend.context, offset, sector, 512);
      if (result)
        return result;
      for (ax_u32 i = 0; i < bytes; ++i)
        sector[within + i] = 0;
      result = volume->backend.write_at(volume->backend.context, offset, sector, 512);
      if (result)
        return result;
      at += bytes;
    }
  return AX_OK;
}
ax_status ax_exchange_resize_commit(struct ax_exchange* volume) {
  if (volume && volume == active && volume->readonly)
    return volume->inspection_busy ? AX_E_BUSY : AX_E_READ_ONLY;
  if (volume && volume == active && volume->read_lease)
    return AX_E_BUSY;
  if (!volume || volume != active || !volume->grow_target || volume->files || volume->directories)
    return AX_E_ARGUMENT;
  ax_u32 target = volume->grow_target;
  if (volume->backend.size(volume->backend.context) != AX_EXCHANGE_HEADER_BYTES + target * 512u)
    return AX_EXCHANGE_E_NO_SPACE;
  ax_u8 boot[512];
  ax_status result = rollback_boot(volume, boot);
  if (!result)
    result = clear_new_fat_entries(volume, boot, target);
  if (!result)
    result = volume->backend.sync(volume->backend.context);
  if (!result) {
    boot_sectors(boot, target);
    result = volume->backend.write_at(volume->backend.context, AX_EXCHANGE_HEADER_BYTES, boot, 512);
  }
  if (!result)
    result = volume->backend.sync(volume->backend.context);
  if (result)
    return result;
  /* No new cluster is accessible until this record is durable. Older valid
   * intent records can always roll back the BPB if publication was torn. */
  volume->sectors = target;
  volume->grow_target = volume->boot_crc = 0;
  result = write_header(volume, 0);
  if (!result)
    result = write_header(volume, 0);
  return result;
}

struct copy_frame {
  struct copy_frame* parent;
  DIR directory;
  FILINFO metadata;
  char* path;
};
struct copy_work {
  FIL input, output;
  FILINFO entry;
  ax_u8 source[4096], destination[4096];
};
static char* joined_path(struct ax_exchange* source, const char* parent, const char* leaf) {
  ax_u32 a = 0, b = 0;
  while (parent[a])
    ++a;
  while (leaf[b])
    ++b;
  if (a > 0x7fffffffu - b - 2u)
    return 0;
  char* path = source->backend.allocate(a + b + 2u);
  if (!path)
    return 0;
  for (ax_u32 i = 0; i < a; ++i)
    path[i] = parent[i];
  path[a] = '/';
  for (ax_u32 i = 0; i <= b; ++i)
    path[a + i + 1] = leaf[i];
  return path;
}
static FRESULT copy_metadata(char* path, const FILINFO* info) {
  path[0] = '1';
  FRESULT result = f_utime(path, info);
  if (result == FR_OK)
    result = f_chmod(path, info->fattrib, AM_RDO | AM_HID | AM_SYS | AM_ARC);
  path[0] = '0';
  return result;
}
static FRESULT copy_one_file(struct copy_work* work, char* path) {
  FRESULT result = f_open(&work->input, path, FA_READ);
  if (result != FR_OK)
    return result;
  path[0] = '1';
  result = f_open(&work->output, path, FA_CREATE_NEW | FA_WRITE);
  path[0] = '0';
  if (result != FR_OK) {
    f_close(&work->input);
    return result;
  }
  while (result == FR_OK) {
    UINT read = 0, written = 0;
    result = f_read(&work->input, work->source, sizeof work->source, &read);
    if (result != FR_OK || !read)
      break;
    result = f_write(&work->output, work->source, read, &written);
    if (result == FR_OK && written != read)
      result = FR_DENIED;
  }
  FRESULT closed = f_close(&work->output);
  if (result == FR_OK)
    result = closed;
  if (result == FR_OK)
    result = f_lseek(&work->input, 0);
  if (result == FR_OK) {
    path[0] = '1';
    result = f_open(&work->output, path, FA_READ);
    path[0] = '0';
    if (result == FR_OK) {
      if (f_size(&work->input) != f_size(&work->output))
        result = FR_DISK_ERR;
      while (result == FR_OK) {
        UINT read = 0, verified = 0;
        result = f_read(&work->input, work->source, sizeof work->source, &read);
        if (result != FR_OK || !read)
          break;
        result = f_read(&work->output, work->destination, read, &verified);
        if (result == FR_OK && verified != read)
          result = FR_DISK_ERR;
        for (UINT i = 0; result == FR_OK && i < read; ++i)
          if (work->source[i] != work->destination[i])
            result = FR_DISK_ERR;
      }
      closed = f_close(&work->output);
      if (result == FR_OK)
        result = closed;
    }
  }
  closed = f_close(&work->input);
  return result == FR_OK ? closed : result;
}
ax_status ax_exchange_copy(struct ax_exchange* source, const struct ax_exchange_backend* backend,
                           ax_u32 sectors) {
  ax_status result = device_access(source, 1);
  if (result)
    return result;
  if (source->files || source->directories || staging)
    return AX_EXCHANGE_E_BUSY;
  if (!valid_backend(backend) || !valid_geometry(sectors, backend->size(backend->context)) ||
      sectors <= source->sectors || backend->context == source->backend.context)
    return AX_E_ARGUMENT;
  result = mount_volume(source);
  if (result)
    return result;
  struct ax_exchange* target = source->backend.allocate(sizeof *target);
  struct copy_work* work = source->backend.allocate(sizeof *work);
  if (!target || !work) {
    if (target)
      source->backend.release(target);
    if (work)
      source->backend.release(work);
    return AX_E_RESOURCE;
  }
  *target = (struct ax_exchange){
      .backend = *backend, .sectors = sectors, .allocation_limit = sectors, .header_slot = 1};
  staging = target;
  result = format_volume(target, "1:");
  if (!result)
    result = write_header(target, 1);
  int registered = 0;
  if (!result) {
    registered = 1;
    result = convert(f_mount(&target->fs, "1:", 1));
  }
  struct copy_frame* frame = 0;
  if (!result) {
    frame = source->backend.allocate(sizeof *frame);
    if (!frame)
      result = AX_E_RESOURCE;
    else {
      *frame = (struct copy_frame){0};
      frame->path = source->backend.allocate(3);
      if (!frame->path)
        result = AX_E_RESOURCE;
      else {
        frame->path[0] = '0';
        frame->path[1] = ':';
        frame->path[2] = 0;
        result = convert(f_opendir(&frame->directory, "0:/"));
      }
    }
  }
  while (!result && frame) {
    FRESULT operation = f_readdir(&frame->directory, &work->entry);
    if (operation != FR_OK) {
      result = convert(operation);
      break;
    }
    if (!work->entry.fname[0]) {
      operation = f_closedir(&frame->directory);
      if (operation == FR_OK && frame->parent)
        operation = copy_metadata(frame->path, &frame->metadata);
      result = convert(operation);
      struct copy_frame* previous = frame;
      frame = frame->parent;
      source->backend.release(previous->path);
      source->backend.release(previous);
      continue;
    }
    char* path = joined_path(source, frame->path, work->entry.fname);
    if (!path) {
      result = AX_E_RESOURCE;
      break;
    }
    if (work->entry.fattrib & AM_DIR) {
      path[0] = '1';
      operation = f_mkdir(path);
      path[0] = '0';
      struct copy_frame* child = operation == FR_OK ? source->backend.allocate(sizeof *child) : 0;
      if (!child) {
        source->backend.release(path);
        result = operation == FR_OK ? AX_E_RESOURCE : convert(operation);
        break;
      }
      *child = (struct copy_frame){.parent = frame, .path = path, .metadata = work->entry};
      operation = f_opendir(&child->directory, path);
      if (operation == FR_OK)
        frame = child;
      else {
        source->backend.release(path);
        source->backend.release(child);
        result = convert(operation);
      }
    } else {
      operation = copy_one_file(work, path);
      if (operation == FR_OK)
        operation = copy_metadata(path, &work->entry);
      source->backend.release(path);
      result = convert(operation);
    }
  }
  while (frame) {
    f_closedir(&frame->directory);
    struct copy_frame* previous = frame;
    frame = frame->parent;
    source->backend.release(previous->path);
    source->backend.release(previous);
  }
  if (registered) {
    ax_status unmounted = convert(f_mount(0, "1:", 0));
    if (!result)
      result = unmounted;
  }
  if (!result)
    result = backend->sync(backend->context);
  if (!result)
    result = write_header(target, 0);
  if (!result)
    result = write_header(target, 0);
  staging = 0;
  source->backend.release(work);
  source->backend.release(target);
  return result;
}
