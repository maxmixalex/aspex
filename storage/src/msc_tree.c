#include "ax_msc_tree.h"

#include "ax_sha256.h"
#include "private.h"
#include "ff.h"

#define TREE_DIRECTORY 1u
#define TREE_FILE 2u
#define TREE_CONTROL 3u
#define TREE_RECORD_BYTES 64u
#define TREE_MAX_BYTES 0x7fffffffu
#define TREE_UTF8_BYTES (3u * AX_MSC_TREE_MAX_PATH_UNITS + 4u)

struct tree_frame {
  ax_u32 units, previous, children, seen;
  ax_u32 ordinal, parent, end, entered;
};
struct tree_counts {
  ax_u32 records, directories, files, controls, bytes, record_bytes, cardinality;
  ax_u32 root_children, slots;
};
struct tree_work {
  struct ax_msc_tree_request request;
  struct ax_exchange_read_access access;
  struct tree_frame frames[AX_MSC_TREE_MAX_DEPTH + 1u];
  ax_u16 path[AX_MSC_TREE_MAX_PATH_UNITS + 1u];
  char utf8[TREE_UTF8_BYTES];
  ax_u16 candidate[256], best[256];
  FILINFO details;
  DIR directory;
  FIL file;
  struct ax_sha256 body_hash, file_hash;
  ax_u8 buffer[512], record[TREE_RECORD_BYTES], header[192], slot_sha[32];
  ax_u32 best_units, best_size, best_kind, directory_count;
  ax_u32 steps, file_read_bytes, position, table_bytes;
  ax_u32 directory_open, file_open, observing;
};
_Static_assert(sizeof(struct tree_work) <= 32768u, "Bounded semantic-tree workspace");
_Static_assert(FF_MAX_LFN == 255 && FF_LFN_UNICODE == 2 && FF_LFN_BUF == 767,
               "Exact pinned FatFs UTF-8 LFN contract");
_Static_assert(sizeof(WCHAR) == sizeof(ax_u16), "UTF-16 LFN units");
_Static_assert(__BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__, "AXMSTRE2 target byte order");

static int equal(const void* left, const void* right, ax_u32 bytes) {
  const ax_u8* a = left;
  const ax_u8* b = right;
  for (ax_u32 i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static int zero(const ax_u8* bytes, ax_u32 count) {
  for (ax_u32 i = 0; i < count; ++i)
    if (bytes[i])
      return 0;
  return 1;
}
static void put16(ax_u8* bytes, ax_u32 value) {
  bytes[0] = (ax_u8)value;
  bytes[1] = (ax_u8)(value >> 8);
}
static ax_status converted(FRESULT result) {
  if (result == FR_OK)
    return AX_OK;
  if (result == FR_NOT_ENOUGH_CORE)
    return AX_E_RESOURCE;
  return result == FR_INVALID_NAME || result == FR_INVALID_OBJECT ? AX_E_TYPE : AX_E_IO;
}
static ax_status add(ax_u32* target, ax_u32 value) {
  if (*target > TREE_MAX_BYTES || value > TREE_MAX_BYTES - *target)
    return AX_E_RANGE;
  *target += value;
  return AX_OK;
}
static ax_u32 slot_name(const struct ax_msc_tree_request* request, ax_u32 index,
                        ax_u8 output[256]) {
  static const char prefix[] = "System/Maintenance/";
  static const char middle[] = "/control/";
  static const char* const roles[] = {"request", "authorization", "result"};
  static const char hex[] = "0123456789abcdef";
  ax_u32 at = 0;
  for (ax_u32 i = 0; prefix[i]; ++i) {
    put16(output + at, (ax_u8)prefix[i]);
    at += 2;
  }
  for (ax_u32 i = 0; i < 8; ++i) {
    put16(output + at, (ax_u8)hex[(request->context.sequence >> (28u - 4u * i)) & 15u]);
    at += 2;
  }
  put16(output + at, '-');
  at += 2;
  for (ax_u32 i = 0; i < 16; ++i) {
    put16(output + at, (ax_u8)hex[request->context.nonce[i] >> 4]);
    put16(output + at + 2, (ax_u8)hex[request->context.nonce[i] & 15u]);
    at += 4;
  }
  for (ax_u32 i = 0; middle[i]; ++i) {
    put16(output + at, (ax_u8)middle[i]);
    at += 2;
  }
  const char* role = roles[request->slots[index].role - 1u];
  for (ax_u32 i = 0; role[i]; ++i) {
    put16(output + at, (ax_u8)role[i]);
    at += 2;
  }
  put16(output + at, '0' + request->slots[index].bank);
  at += 2;
  static const char suffix[] = ".axc";
  for (ax_u32 i = 0; suffix[i]; ++i) {
    put16(output + at, (ax_u8)suffix[i]);
    at += 2;
  }
  return at;
}
static ax_u32 slot_prefix(const struct ax_msc_tree_slot* slot, ax_u32 name_bytes,
                          ax_u8 prefix[16]) {
  axl_zero(prefix, 16);
  put16(prefix, slot->role);
  put16(prefix + 2, slot->bank);
  axl_w32(prefix + 4, slot->bytes);
  put16(prefix + 8, name_bytes);
  return 16;
}
static ax_status validate(const struct ax_msc_tree_request* request, ax_u8 digest[32],
                          ax_u32* table_bytes) {
  const struct ax_msc_tree_context* context = &request->context;
  const ax_u8* header = request->expected;
  if (!context->sequence || !context->sectors ||
      context->sectors > (TREE_MAX_BYTES - 4096u) / 512u || zero(context->nonce, 16) ||
      zero(context->native_sha256, 32) || request->slot_count > 6 ||
      !equal(header, "AXMSTRE2", 8) || axl_u32(header + 8) != 2 || axl_u32(header + 12) != 192 ||
      axl_u32(header + 16) != 64 || axl_u32(header + 20) != 16 || axl_u32(header + 24) ||
      axl_u32(header + 52) || axl_u32(header + 184) ||
      axl_u32(header + 188) != ~axl_crc(~0u, header, 188) ||
      axl_u32(header + 28) != context->sequence || axl_u32(header + 32) != context->sectors ||
      !equal(header + 72, context->nonce, 16) || !equal(header + 88, context->native_sha256, 32) ||
      axl_u32(header + 48) != request->slot_count || axl_u32(header + 60) || axl_u32(header + 68))
    return AX_E_TYPE;
  ax_u32 count = axl_u32(header + 36), directories = axl_u32(header + 40);
  ax_u32 files = axl_u32(header + 44), controls = axl_u32(header + 48);
  if (!count || count > AX_MSC_TREE_MAX_RECORDS || !directories || directories > count ||
      files > count - directories || controls != count - directories - files ||
      axl_u32(header + 56) > context->sectors * 512u || axl_u32(header + 64) < 256u ||
      axl_u32(header + 64) > TREE_MAX_BYTES)
    return AX_E_RANGE;
  struct ax_sha256 hash;
  ax_u8 name[256], prefix[16];
  ax_sha256_begin(&hash);
  *table_bytes = 0;
  for (ax_u32 i = 0; i < request->slot_count; ++i) {
    const struct ax_msc_tree_slot* slot = request->slots + i;
    if (!slot->role || slot->role > 3 || slot->bank > 1 || slot->bytes < 512 ||
        slot->bytes > 65536 || (slot->bytes & 511u) ||
        (i && slot->role * 2u + slot->bank <=
                  request->slots[i - 1].role * 2u + request->slots[i - 1].bank))
      return AX_E_ARGUMENT;
    ax_u32 bytes = slot_name(request, i, name);
    slot_prefix(slot, bytes, prefix);
    ax_sha256_update(&hash, prefix, sizeof prefix);
    ax_sha256_update(&hash, name, bytes);
    *table_bytes += 16u + bytes;
  }
  for (ax_u32 i = request->slot_count; i < 6; ++i)
    if (request->slots[i].role || request->slots[i].bank || request->slots[i].bytes)
      return AX_E_ARGUMENT;
  ax_sha256_end(&hash, digest);
  return equal(digest, header + 120, 32) ? AX_OK : AX_E_TYPE;
}

static int forbidden(ax_u32 point) {
  return point < 32u || point == 0xfffeu || point == 0xffffu || point == '\\' || point == ':' ||
         point == '*' || point == '?' || point == '"' || point == '<' || point == '>' ||
         point == '|' || point == '/';
}
static ax_status decode_name(const char* bytes, ax_u16 output[256], ax_u32* units) {
  ax_u32 at = 0, count = 0;
  while (at < AX_EXCHANGE_NAME_BYTES && bytes[at]) {
    ax_u32 point = (ax_u8)bytes[at++], extra = 0, minimum = 0;
    if (point >= 0xc2u && point <= 0xdfu) {
      point &= 31u;
      extra = 1;
      minimum = 0x80u;
    } else if (point >= 0xe0u && point <= 0xefu) {
      point &= 15u;
      extra = 2;
      minimum = 0x800u;
    } else if (point >= 0xf0u && point <= 0xf4u) {
      point &= 7u;
      extra = 3;
      minimum = 0x10000u;
    } else if (point >= 0x80u) {
      return AX_E_TYPE;
    }
    for (ax_u32 i = 0; i < extra; ++i) {
      if (at >= AX_EXCHANGE_NAME_BYTES || ((ax_u8)bytes[at] & 0xc0u) != 0x80u)
        return AX_E_TYPE;
      point = (point << 6) | ((ax_u8)bytes[at++] & 63u);
    }
    if (point < minimum || point > 0x10ffffu || (point >= 0xd800u && point <= 0xdfffu) ||
        forbidden(point) || count + (point >= 0x10000u ? 2u : 1u) > 255u)
      return AX_E_TYPE;
    if (point >= 0x10000u) {
      point -= 0x10000u;
      output[count++] = (ax_u16)(0xd800u + (point >> 10));
      output[count++] = (ax_u16)(0xdc00u + (point & 1023u));
    } else {
      output[count++] = (ax_u16)point;
    }
  }
  if (at == AX_EXCHANGE_NAME_BYTES || !count || output[count - 1] == ' ' ||
      output[count - 1] == '.' || (count == 1 && output[0] == '.') ||
      (count == 2 && output[0] == '.' && output[1] == '.'))
    return AX_E_TYPE;
  output[count] = 0;
  *units = count;
  return AX_OK;
}
static int compare_name(const ax_u16* a, ax_u32 a_units, const ax_u16* b, ax_u32 b_units,
                        int fold) {
  ax_u32 count = a_units < b_units ? a_units : b_units;
  for (ax_u32 i = 0; i < count; ++i) {
    ax_u32 left = fold ? ff_wtoupper(a[i]) : a[i];
    ax_u32 right = fold ? ff_wtoupper(b[i]) : b[i];
    if (left != right)
      return left < right ? -1 : 1;
  }
  return a_units == b_units ? 0 : a_units < b_units ? -1 : 1;
}
static ax_status path_utf8(struct tree_work* work, ax_u32 units) {
  ax_u32 at = 3;
  work->utf8[0] = '0';
  work->utf8[1] = ':';
  work->utf8[2] = '/';
  for (ax_u32 i = 0; i < units; ++i) {
    ax_u32 point = work->path[i];
    if (point >= 0xd800u && point <= 0xdbffu) {
      if (++i >= units || work->path[i] < 0xdc00u || work->path[i] > 0xdfffu)
        return AX_E_TYPE;
      point = 0x10000u + ((point - 0xd800u) << 10) + work->path[i] - 0xdc00u;
    } else if (point >= 0xdc00u && point <= 0xdfffu) {
      return AX_E_TYPE;
    }
    if (point < 0x80u) {
      work->utf8[at++] = (char)point;
    } else if (point < 0x800u) {
      work->utf8[at++] = (char)(0xc0u | (point >> 6));
      work->utf8[at++] = (char)(0x80u | (point & 63u));
    } else if (point < 0x10000u) {
      work->utf8[at++] = (char)(0xe0u | (point >> 12));
      work->utf8[at++] = (char)(0x80u | ((point >> 6) & 63u));
      work->utf8[at++] = (char)(0x80u | (point & 63u));
    } else {
      work->utf8[at++] = (char)(0xf0u | (point >> 18));
      work->utf8[at++] = (char)(0x80u | ((point >> 12) & 63u));
      work->utf8[at++] = (char)(0x80u | ((point >> 6) & 63u));
      work->utf8[at++] = (char)(0x80u | (point & 63u));
    }
  }
  work->utf8[at] = 0;
  return AX_OK;
}
static ax_status read_item(struct tree_work* work, ax_u32* units) {
  if (work->steps >= AX_MSC_TREE_MAX_STEPS)
    return AX_E_RANGE;
  work->steps++;
  axl_zero(&work->details, sizeof work->details);
  FRESULT result = f_readdir(&work->directory, &work->details);
  if (result != FR_OK)
    return converted(result);
  *units = 0;
  if (!work->details.fname[0])
    return AX_OK;
  ax_status status = decode_name(work->details.fname, work->candidate, units);
  if (status)
    return status;
  /* Pinned f_readdir calls get_fileinfo before dir_next; dir_next leaves
   * blk_ofs unchanged. Our lease retains its returned LFN buffer past FREE. */
  if (work->directory.blk_ofs != 0xffffffffu) {
    if (!equal(work->candidate, work->access.lfn, (*units + 1u) * 2u))
      return AX_E_TYPE;
  } else {
    for (ax_u32 i = 0; i < 256; ++i)
      if (work->access.lfn[i])
        return AX_E_TYPE;
  }
  return AX_OK;
}
static ax_status close_directory(struct tree_work* work, ax_status status) {
  if (work->directory_open) {
    ax_status closed = converted(f_closedir(&work->directory));
    work->directory_open = 0;
    if (!status)
      status = closed;
  }
  return status;
}
static ax_status scan(struct tree_work* work, ax_u32 path_units, ax_u32 previous_units, int choose,
                      int check_alias) {
  ax_status status = path_utf8(work, path_units);
  if (status)
    return status;
  status = converted(f_opendir(&work->directory, work->utf8));
  if (status)
    return status;
  work->directory_open = 1;
  ax_u32 count = 0, aliases = 0;
  if (!check_alias)
    work->best_units = 0;
  for (;;) {
    ax_u32 units = 0;
    status = read_item(work, &units);
    if (status || !units)
      break;
    if (++count > AX_MSC_TREE_MAX_SIBLINGS) {
      status = AX_E_RANGE;
      break;
    }
    if (check_alias) {
      if (!compare_name(work->candidate, units, work->best, work->best_units, 1))
        aliases++;
    } else if (choose) {
      const ax_u16* previous = work->path + path_units + (path_units != 0);
      if (previous_units && compare_name(work->candidate, units, previous, previous_units, 0) <= 0)
        continue;
      if (!work->best_units ||
          compare_name(work->candidate, units, work->best, work->best_units, 0) < 0) {
        axl_copy(work->best, work->candidate, (units + 1u) * 2u);
        work->best_units = units;
        work->best_size = work->details.fsize;
        work->best_kind = (work->details.fattrib & AM_DIR) ? TREE_DIRECTORY : TREE_FILE;
      }
    }
  }
  status = close_directory(work, status);
  if (!status && check_alias && (aliases != 1 || count != work->directory_count))
    status = AX_E_TYPE;
  if (!check_alias)
    work->directory_count = count;
  return status;
}
static ax_status next_child(struct tree_work* work, struct tree_frame* frame) {
  ax_status status = scan(work, frame->units, frame->previous, 1, 0);
  if (!status && work->directory_count != frame->children)
    status = AX_E_TYPE;
  if (!status && work->best_units)
    status = scan(work, frame->units, frame->previous, 0, 1);
  if (!status && !work->best_units && frame->seen != frame->children)
    status = AX_E_TYPE;
  return status;
}
static ax_status append_name(struct tree_work* work, struct tree_frame* parent, ax_u32* units) {
  ax_u32 at = parent->units + (parent->units != 0);
  if (at > AX_MSC_TREE_MAX_PATH_UNITS || work->best_units > AX_MSC_TREE_MAX_PATH_UNITS - at)
    return AX_E_RANGE;
  if (parent->units)
    work->path[parent->units] = '/';
  axl_copy(work->path + at, work->best, work->best_units * 2u);
  parent->previous = work->best_units;
  parent->seen++;
  *units = at + work->best_units;
  return AX_OK;
}
static ax_status kind_for_path(struct tree_work* work, ax_u32 units, ax_u32 size, ax_u32* kind,
                               ax_u32* mask) {
  ax_u8 name[256];
  for (ax_u32 i = 0; i < work->request.slot_count; ++i) {
    ax_u32 bytes = slot_name(&work->request, i, name);
    if (bytes == units * 2u && equal(name, work->path, bytes)) {
      if (*kind != TREE_FILE || size != work->request.slots[i].bytes || (*mask & (1u << i)))
        return AX_E_TYPE;
      *mask |= 1u << i;
      *kind = TREE_CONTROL;
      break;
    }
  }
  return AX_OK;
}
static ax_status count_record(struct tree_work* work, struct tree_counts* counts, ax_u32 units,
                              ax_u32 kind, ax_u32 size) {
  if (counts->records == AX_MSC_TREE_MAX_RECORDS)
    return AX_E_RANGE;
  counts->records++;
  ax_status status = add(&counts->record_bytes, TREE_RECORD_BYTES + units * 2u);
  if (status)
    return status;
  if (kind == TREE_DIRECTORY) {
    counts->directories++;
    return AX_OK;
  }
  status = kind_for_path(work, units, size, &kind, &counts->slots);
  if (status)
    return status;
  if (kind == TREE_CONTROL)
    counts->controls++;
  else
    counts->files++;
  if (size > work->request.context.sectors * 512u - counts->bytes)
    return AX_E_RANGE;
  counts->bytes += size;
  return AX_OK;
}
static ax_status metadata(struct tree_work* work, ax_u32 base, ax_u32 units,
                          struct tree_counts* counts) {
  struct tree_frame saved = work->frames[base];
  work->frames[base] = (struct tree_frame){.units = units};
  *counts = (struct tree_counts){0};
  ax_u32 depth = base;
  ax_status status = AX_OK;
  while (!status) {
    struct tree_frame* frame = work->frames + depth;
    if (!frame->entered) {
      status = scan(work, frame->units, 0, 0, 0);
      if (status)
        break;
      frame->children = work->directory_count;
      frame->entered = 1;
      if (depth == base)
        counts->root_children = frame->children;
      ax_u32 charge = 2u * frame->children * (frame->children + 1u);
      if (charge > AX_MSC_TREE_MAX_STEPS - counts->cardinality) {
        status = AX_E_RANGE;
        break;
      }
      counts->cardinality += charge;
      status = count_record(work, counts, frame->units, TREE_DIRECTORY, 0);
      if (status)
        break;
    }
    status = next_child(work, frame);
    if (status)
      break;
    if (!work->best_units) {
      if (depth == base)
        break;
      depth--;
      continue;
    }
    ax_u32 child_units;
    status = append_name(work, frame, &child_units);
    if (status)
      break;
    if (depth == AX_MSC_TREE_MAX_DEPTH) {
      status = AX_E_RANGE;
      break;
    }
    if (work->best_kind == TREE_DIRECTORY) {
      depth++;
      work->frames[depth] = (struct tree_frame){.units = child_units};
    } else {
      status = count_record(work, counts, child_units, TREE_FILE, work->best_size);
    }
  }
  work->frames[base] = saved;
  return status;
}

static ax_status emit(struct tree_work* work, const void* bytes, ax_u32 count, int body) {
  if (count > TREE_MAX_BYTES - work->position)
    return AX_E_RANGE;
  if (body)
    ax_sha256_update(&work->body_hash, bytes, count);
  if (work->observing && work->request.observe) {
    const ax_u8* data = bytes;
    for (ax_u32 at = 0; at < count;) {
      ax_u32 piece = count - at;
      if (piece > 512)
        piece = 512;
      ax_status status = work->request.observe(work->request.observer_context, data + at, piece);
      if (status)
        return status;
      at += piece;
    }
  }
  work->position += count;
  return AX_OK;
}
static ax_status emit_table(struct tree_work* work) {
  ax_u8 prefix[16], name[256];
  for (ax_u32 i = 0; i < work->request.slot_count; ++i) {
    ax_u32 bytes = slot_name(&work->request, i, name);
    slot_prefix(work->request.slots + i, bytes, prefix);
    ax_status status = emit(work, prefix, sizeof prefix, 1);
    if (!status)
      status = emit(work, name, bytes, 1);
    if (status)
      return status;
  }
  return AX_OK;
}
static ax_status close_file(struct tree_work* work, ax_status status) {
  if (work->file_open) {
    ax_status closed = converted(f_close(&work->file));
    work->file_open = 0;
    if (!status)
      status = closed;
  }
  return status;
}
static ax_status file_hash(struct tree_work* work, ax_u32 units, ax_u32 size, ax_u32 kind) {
  ax_status status = path_utf8(work, units);
  if (status)
    return status;
  status = converted(f_open(&work->file, work->utf8, FA_READ));
  if (status)
    return status;
  work->file_open = 1;
  if (f_size(&work->file) != size)
    status = AX_E_TYPE;
  ax_sha256_begin(&work->file_hash);
  ax_u32 done = 0;
  while (!status && kind == TREE_FILE && done < size) {
    ax_u32 chunk = size - done;
    if (chunk > sizeof work->buffer)
      chunk = sizeof work->buffer;
    UINT read = 0;
    status = converted(f_read(&work->file, work->buffer, chunk, &read));
    if (!status && read != chunk)
      status = AX_E_IO;
    if (!status) {
      ax_sha256_update(&work->file_hash, work->buffer, read);
      done += read;
      work->file_read_bytes += read;
    }
  }
  status = close_file(work, status);
  if (!status) {
    status = converted(f_stat(work->utf8, &work->details));
    if (!status && (work->details.fsize != size || (work->details.fattrib & AM_DIR)))
      status = AX_E_TYPE;
  }
  if (!status && kind == TREE_FILE)
    ax_sha256_end(&work->file_hash, work->record + 24);
  return status;
}
static ax_status record(struct tree_work* work, ax_u32 ordinal, ax_u32 parent, ax_u32 depth,
                        ax_u32 units, ax_u32 kind, ax_u32 size, ax_u32 children, ax_u32 end) {
  axl_zero(work->record, sizeof work->record);
  axl_w32(work->record, ordinal);
  axl_w32(work->record + 4, parent);
  put16(work->record + 8, kind);
  put16(work->record + 10, depth);
  put16(work->record + 12, units * 2u);
  axl_w32(work->record + 16, size);
  axl_w32(work->record + 20, children);
  axl_w32(work->record + 56, end);
  ax_status status = kind == TREE_DIRECTORY ? AX_OK : file_hash(work, units, size, kind);
  if (!status)
    status = emit(work, work->record, sizeof work->record, 1);
  if (!status)
    status = emit(work, work->path, units * 2u, 1);
  return status;
}
static ax_status hash_tree(struct tree_work* work, const struct tree_counts* expected) {
  work->position = 0;
  ax_sha256_begin(&work->body_hash);
  ax_status status = emit(work, work->request.expected, 192, 0);
  if (!status)
    status = emit_table(work);
  ax_u32 depth = 0, ordinal = 0;
  struct tree_counts observed = {0};
  work->frames[0] = (struct tree_frame){.parent = 0xffffffffu};
  while (!status) {
    struct tree_frame* frame = work->frames + depth;
    if (!frame->entered) {
      struct tree_counts subtree = {0};
      status = metadata(work, depth, frame->units, &subtree);
      if (status)
        break;
      frame->children = subtree.root_children;
      frame->end = work->position;
      status = add(&frame->end, subtree.record_bytes);
      if (status || frame->end > axl_u32(work->request.expected + 64)) {
        status = AX_E_RANGE;
        break;
      }
      frame->ordinal = ordinal++;
      frame->entered = 1;
      status = count_record(work, &observed, frame->units, TREE_DIRECTORY, 0);
      if (!status)
        status = record(work, frame->ordinal, frame->parent, depth, frame->units, TREE_DIRECTORY, 0,
                        frame->children, frame->end);
      if (status)
        break;
    }
    status = next_child(work, frame);
    if (status)
      break;
    if (!work->best_units) {
      if (work->position != frame->end) {
        status = AX_E_TYPE;
        break;
      }
      if (!depth)
        break;
      depth--;
      continue;
    }
    ax_u32 units;
    status = append_name(work, frame, &units);
    if (status || depth == AX_MSC_TREE_MAX_DEPTH) {
      status = status ? status : AX_E_RANGE;
      break;
    }
    if (work->best_kind == TREE_DIRECTORY) {
      work->frames[++depth] = (struct tree_frame){.units = units, .parent = frame->ordinal};
    } else {
      ax_u32 kind = TREE_FILE, mask = 0, size = work->best_size;
      status = kind_for_path(work, units, size, &kind, &mask);
      if (!status)
        status = count_record(work, &observed, units, TREE_FILE, size);
      ax_u32 end = work->position;
      if (!status)
        status = add(&end, TREE_RECORD_BYTES + units * 2u);
      if (!status)
        status = record(work, ordinal++, frame->ordinal, depth + 1u, units, kind, size, 0, end);
    }
  }
  if (!status &&
      (observed.records != expected->records || observed.directories != expected->directories ||
       observed.files != expected->files || observed.controls != expected->controls ||
       observed.bytes != expected->bytes || observed.record_bytes != expected->record_bytes ||
       observed.slots != expected->slots || work->position != axl_u32(work->request.expected + 64)))
    status = AX_E_TYPE;
  if (!status) {
    axl_copy(work->header, work->request.expected, sizeof work->header);
    ax_sha256_end(&work->body_hash, work->header + 152);
    axl_w32(work->header + 188, ~axl_crc(~0u, work->header, 188));
    if (!equal(work->header, work->request.expected, sizeof work->header))
      status = AX_E_TYPE;
  }
  return status;
}
static ax_status match_counts(struct tree_work* work, const struct tree_counts* counts) {
  const ax_u8* header = work->request.expected;
  ax_u32 total = 192u + work->table_bytes;
  ax_status status = add(&total, counts->record_bytes);
  if (status)
    return status;
  return counts->records == axl_u32(header + 36) && counts->directories == axl_u32(header + 40) &&
                 counts->files == axl_u32(header + 44) &&
                 counts->controls == axl_u32(header + 48) &&
                 counts->bytes == axl_u32(header + 56) && total == axl_u32(header + 64) &&
                 counts->slots == (1u << work->request.slot_count) - 1u
             ? AX_OK
             : AX_E_TYPE;
}

ax_status ax_msc_tree_verify(struct ax_exchange* volume, const struct ax_msc_tree_request* input,
                             struct ax_msc_tree_report* report) {
  if (!volume || !input || !report)
    return AX_E_ARGUMENT;
  struct ax_msc_tree_request request = *input;
  *report = (struct ax_msc_tree_report){0};
  ax_u8 slot_sha[32];
  ax_u32 table_bytes = 0;
  ax_status status = validate(&request, slot_sha, &table_bytes);
  if (status)
    return status;
  struct ax_exchange_read_access access;
  status = ax_exchange_read_begin(volume, &access);
  if (status)
    return status;
  struct tree_work* work = access.allocate(sizeof *work);
  if (!work) {
    ax_exchange_read_end(volume, &access);
    return AX_E_RESOURCE;
  }
  axl_zero(work, sizeof *work);
  work->request = request;
  work->access = access;
  work->table_bytes = table_bytes;
  axl_copy(work->slot_sha, slot_sha, 32);
  if (access.sectors != request.context.sectors)
    status = AX_E_TYPE;
  struct tree_counts counts = {0};
  for (ax_u32 pass = 0; !status && pass < 2; ++pass) {
    status = metadata(work, 0, 0, &counts);
    if (!status)
      status = match_counts(work, &counts);
    work->observing = pass;
    if (!status)
      status = hash_tree(work, &counts);
  }
  status = close_file(work, close_directory(work, status));
  report->sector_reads = *access.sector_reads;
  ax_status ended = ax_exchange_read_end(volume, &access);
  if (!status)
    status = ended;
  report->workspace_bytes = sizeof *work;
  report->lfn_bytes = 512;
  report->directory_steps = work->steps;
  report->file_read_bytes = work->file_read_bytes;
  if (!status) {
    report->records = counts.records;
    report->directories = counts.directories;
    report->files = counts.files;
    report->controls = counts.controls;
    report->file_bytes = counts.bytes;
    report->total_bytes = work->position;
    report->cardinality_steps = counts.cardinality;
    axl_copy(report->header, work->header, sizeof report->header);
    ax_sha256_begin(&work->file_hash);
    ax_sha256_update(&work->file_hash, work->header, sizeof work->header);
    ax_sha256_end(&work->file_hash, report->semantic_sha256);
    report->complete = 1;
  }
  access.release(work);
  return status;
}
