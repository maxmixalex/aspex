#include "ax_exchange.h"

#include "ff.h"
#include "diskio.h"

#define HEADER_MAGIC 0x32535841u
#define HEADER_VERSION 1u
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
  ax_u32 generation;
  ax_u32 header_slot;
  ax_u32 dirty;
  ax_u32 mounted;
  ax_u32 registered;
  enum ax_exchange_owner owner;
};

/* FatFs exposes one disk callback namespace. A Runtime owns exactly one
 * exchange context; a second mount fails rather than redirecting live I/O. */
static struct ax_exchange* active;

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
  return load32(bytes) == HEADER_MAGIC && load32(bytes + 4) == HEADER_VERSION &&
         load32(bytes + 8) == 32 && !(load32(bytes + 20) & ~HEADER_DIRTY) &&
         valid_geometry(load32(bytes + 16), size) && crc32(bytes, 508) == load32(bytes + 508);
}
static ax_status write_header(struct ax_exchange* volume, ax_u32 dirty) {
  ax_u8 bytes[512] = {0};
  store32(bytes, HEADER_MAGIC);
  store32(bytes + 4, HEADER_VERSION);
  store32(bytes + 8, 32);
  store32(bytes + 12, volume->generation + 1);
  store32(bytes + 16, volume->sectors);
  store32(bytes + 20, dirty ? HEADER_DIRTY : 0);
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
  if (volume->owner == AX_EXCHANGE_OWNER_HOST || volume->owner == AX_EXCHANGE_OWNER_EJECTED)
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
  return active ? active->backend.allocate(bytes) : 0;
}
void ff_memfree(void* memory) {
  if (active)
    active->backend.release(memory);
}
DSTATUS disk_initialize(BYTE drive) {
  return disk_status(drive);
}
DSTATUS disk_status(BYTE drive) {
  if (drive || !active || active->owner == AX_EXCHANGE_OWNER_HOST ||
      active->owner == AX_EXCHANGE_OWNER_EJECTED)
    return STA_NOINIT;
  return active->owner == AX_EXCHANGE_OWNER_RECOVERY ? STA_PROTECT : 0;
}
static DRESULT sectors_io(int writing, BYTE drive, void* buffer, LBA_t lba, UINT count) {
  if (drive || !active || !count || !buffer || lba > active->sectors ||
      count > active->sectors - lba)
    return RES_PARERR;
  if (disk_status(drive) & STA_NOINIT)
    return RES_NOTRDY;
  if (writing && (disk_status(drive) & STA_PROTECT))
    return RES_WRPRT;
  ax_u32 offset = AX_EXCHANGE_HEADER_BYTES + lba * 512u;
  ax_status result =
      writing ? active->backend.write_at(active->backend.context, offset, buffer, count * 512u)
              : active->backend.read_at(active->backend.context, offset, buffer, count * 512u);
  return result == AX_OK ? RES_OK : RES_ERROR;
}
DRESULT disk_read(BYTE drive, BYTE* buffer, LBA_t lba, UINT count) {
  return sectors_io(0, drive, buffer, lba, count);
}
DRESULT disk_write(BYTE drive, const BYTE* buffer, LBA_t lba, UINT count) {
  return sectors_io(1, drive, (void*)buffer, lba, count);
}
DRESULT disk_ioctl(BYTE drive, BYTE command, void* output) {
  if (drive || !active || (disk_status(drive) & STA_NOINIT))
    return RES_NOTRDY;
  if (command == CTRL_SYNC)
    return active->backend.sync(active->backend.context) == AX_OK ? RES_OK : RES_ERROR;
  if (!output)
    return RES_PARERR;
  switch (command) {
  case GET_SECTOR_COUNT:
    *(LBA_t*)output = active->sectors;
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

ax_status ax_exchange_format(const struct ax_exchange_backend* backend, ax_u32 sectors) {
  if (!valid_backend(backend) || !valid_geometry(sectors, backend->size(backend->context)))
    return AX_E_ARGUMENT;
  if (active)
    return AX_EXCHANGE_E_BUSY;
  struct ax_exchange volume = {0};
  volume.backend = *backend;
  volume.sectors = sectors;
  volume.header_slot = 1;
  active = &volume;
  void* work = backend->allocate(4096);
  if (!work) {
    active = 0;
    return AX_E_RESOURCE;
  }
  /* A superfloppy FAT12/16 volume avoids an unnecessary nested partition
   * table. Windows/Linux/macOS support this removable-media layout. */
  MKFS_PARM parameters = {
      .fmt = FM_FAT | FM_SFD, .n_fat = 2, .align = 1, .n_root = 512, .au_size = 0};
  FRESULT formatted = f_mkfs("0:", &parameters, work, 4096);
  ax_status result = convert(formatted);
  backend->release(work);
  if (result == AX_OK)
    result = backend->sync(backend->context);
  if (result == AX_OK)
    result = write_header(&volume, 0);
  if (result == AX_OK)
    result = write_header(&volume, 0);
  active = 0;
  return result;
}
ax_status ax_exchange_open(const struct ax_exchange_backend* backend, struct ax_exchange** output) {
  if (!valid_backend(backend) || !output)
    return AX_E_ARGUMENT;
  *output = 0;
  if (active)
    return AX_EXCHANGE_E_BUSY;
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
  volume->generation = load32(headers[slot] + 12);
  volume->header_slot = slot;
  volume->dirty = !valid[0] || !valid[1] || load32(headers[slot] + 20);
  volume->owner = volume->dirty ? AX_EXCHANGE_OWNER_RECOVERY : AX_EXCHANGE_OWNER_DEVICE;
  active = volume;
  /* Defer mounting: a damaged FAT must still be exportable for host repair. */
  *output = volume;
  return AX_OK;
}
ax_status ax_exchange_close(struct ax_exchange* volume) {
  if (!volume || volume != active)
    return AX_E_HANDLE;
  if (volume->files || volume->directories || volume->owner == AX_EXCHANGE_OWNER_HOST)
    return AX_EXCHANGE_E_BUSY;
  ax_status result = volume->backend.sync(volume->backend.context);
  if (volume->registered) {
    FRESULT unmounted = f_mount(0, "0:", 0);
    if (result == AX_OK)
      result = convert(unmounted);
  }
  active = 0;
  volume->backend.release(volume);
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
ax_status ax_exchange_host_begin(struct ax_exchange* volume) {
  if (!volume || volume != active)
    return AX_E_HANDLE;
  if (volume->files || volume->directories || volume->owner == AX_EXCHANGE_OWNER_HOST)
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
  return result == AX_OK ? mutation_end(volume, f_mkdir(path)) : result;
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
