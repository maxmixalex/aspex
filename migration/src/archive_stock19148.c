#include "stock_assembly_profile.h"
#define AX_STRING_LITERAL_INNER(value) #value
#define AX_STRING_LITERAL(value) AX_STRING_LITERAL_INNER(value)
#include "stock_profile.h"
#ifndef AX_ARCHIVE_TREE
#define AX_ARCHIVE_TREE 0
#endif
#if AX_ARCHIVE_TREE && (!AX_ARCHIVE_CACHED_USB || !AX_ARCHIVE_HANDLE_BINDING)
#error "Tree export requires the checked cached-USB archive helper"
#endif
/* Archive-only Rev19148 producer. Raw slots use one owned original directory
 * handle. No LongName, file-write, delete or apply ABI is linked. These records
 * are observations; the opt-in v3 producer also captures the actual read-only
 * handle under a checked original FS owner. Neither proves raw directory EOF. */
#include "aspex.h"
#include "aspex_display.h"
#include "ax_ui.h"
#include "aspex_boot.h"
#include "ax_archive_v2.h"
#include "ax_diagnostic.h"
#include "ax_msc_archive.h"
#include "ax_uninstall.h"
#include <stdint.h>
#if AX_ARCHIVE_CACHED_USB
#include "ax_archive_usb_ui.h"
#include "text19148.h"
static struct ax_archive_usb_ui usb_ui;
#if AX_ARCHIVE_TREE
#define ARCHIVE_HELPER_VERSION 0x30004u
#elif AX_ARCHIVE_HANDLE_BINDING
#define ARCHIVE_HELPER_VERSION 0x30003u
#else
#define ARCHIVE_HELPER_VERSION 0x30002u
#endif
#define ARCHIVE_CONTEXT_BYTES sizeof(struct ax_diagnostic_context)
#else
#define ARCHIVE_HELPER_VERSION 0x30001u
#define ARCHIVE_CONTEXT_BYTES AX_DIAGNOSTIC_CONTEXT_V1_BYTES
#endif
#if AX_ARCHIVE_HANDLE_BINDING
#include "ax_archive_fs_owner.h"
#if AX_ARCHIVE_TREE
#define ARCHIVE_DISK_FORMAT 4u
#define ARCHIVE_BEGIN_MAGIC "AXMSCAP4"
#define ARCHIVE_FRAME_MAGIC 0x34434d41u
#else
#define ARCHIVE_DISK_FORMAT 3u
#define ARCHIVE_BEGIN_MAGIC "AXMSCAP3"
#define ARCHIVE_FRAME_MAGIC 0x33434d41u
#endif
static uint8_t identity_wire[AX_ARCHIVE_V2_MAX_IDENTITY];
static uint8_t binding_wire[AX_ARCHIVE_BINDING_BYTES];
#if AX_ARCHIVE_TREE
static int tree_encode_binding(const struct ax_archive_binding_snapshot*, uint32_t, uint32_t*);
#endif
static uint32_t identity_wire_bytes;
static struct ax_archive_fs_owner file_owner;
static volatile int32_t owner_fault;

/* Unknown original ownership is not a normal error return. Keep this owned
 * image and the real descriptors alive without calling an original service,
 * the transport or Core teardown. A separate recovery path must handle it. */
__attribute__((noinline, noreturn)) void ax_archive_owner_uncertain(int32_t status) {
  owner_fault = status;
  for (;;)
    __asm__ volatile("" ::: "memory");
}
#else
#define ARCHIVE_DISK_FORMAT 2u
#define ARCHIVE_BEGIN_MAGIC "AXMSCAP2"
#define ARCHIVE_FRAME_MAGIC 0x32434d41u
#endif

struct original_entry {
  uint8_t attributes, padding[3];
  uint32_t size, opaque, next;
  uint8_t alias[16];
  uint32_t location[2];
};
_Static_assert(sizeof(struct original_entry) == 40, "original directory entry");
static struct ax_uninstall_chunk frame;
static struct ax_archive_v2_slot slots[AX_ARCHIVE_V2_MAX_SLOTS];
static struct ax_archive_v2_identity identity;
#if !AX_ARCHIVE_TREE
static struct ax_archive_v2_scope directory_scope;
#endif
static const struct ax_diagnostic_context* transport;
static const struct ax_msc_archive_begin* backing;
static uint32_t crc_table[256];
static uint32_t captured_identity_bytes;
static volatile uint32_t delivered;
static int close_uncertain;

#if AX_ARCHIVE_TREE
#include "ax_archive_tree.h"
#include "ax_archive_empty.h"
#include "ax_archive_directory_native.h"
struct tree_producer_node {
  struct ax_archive_tree_scope scope;
  struct ax_archive_tree_digest before, after;
  struct original_entry entry;
  uint8_t initial_handle[44], identity[AX_ARCHIVE_V2_MAX_IDENTITY];
  char path[AX_ARCHIVE_DIRECTORY_PATH_BYTES];
  uint32_t identity_bytes, members, last_slot, live;
};
static struct tree_producer_node tree_nodes[AX_ARCHIVE_TREE_MAX_DEPTH + 1u];
static struct ax_archive_directory_state tree_before_open;
static uint8_t tree_file_handle[44];
static uint32_t tree_depth, tree_ordinal, tree_excluded;
static int tree_file = -1;
static int tree_read_slot(int, uint32_t, struct ax_archive_v2_slot*);
static int tree_read_file(int, void*, uint32_t);
static int tree_close(int);
static void tree_before_file_open(int);
static void tree_after_file_open(int);
static void tree_root(void);
#endif

static void clear(void* output, uint32_t bytes) {
  uint8_t* data = output;
  while (bytes--)
    *data++ = 0;
}
static int equal(const void* left, const void* right, uint32_t bytes) {
  const uint8_t *a = left, *b = right;
  for (uint32_t i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static uint32_t crc_byte(uint32_t value, uint8_t byte) {
  value ^= byte;
  for (uint32_t bit = 0; bit < 8; ++bit)
    value = (value >> 1) ^ (0xedb88320u & (0u - (value & 1u)));
  return value;
}
static uint32_t crc_update(uint32_t value, const uint8_t* bytes, uint32_t count) {
  for (uint32_t i = 0; i < count; ++i)
    value = (value >> 8) ^ crc_table[(value ^ bytes[i]) & 255u];
  return value;
}
__attribute__((noinline)) void ax_uninstall_chunk(const struct ax_uninstall_chunk* observation) {
  __asm__ volatile("" : : "r"(observation) : "memory");
  ++delivered;
}
__attribute__((naked, noinline)) int ax_uninstall_findfirst(void* entry __attribute__((unused)),
                                                            const char* pattern
                                                            __attribute__((unused))) {
  __asm__ volatile("push {r4,lr}\nldr r3,=" AX_STRING_LITERAL(
      AX_ASM_FILE_FIND_FIRST) "\nblx r3\n"
                              ".global ax_uninstall_directory_return\n"
                              "ax_uninstall_directory_return:\npop {r4,pc}\n");
}
static int emit(uint32_t kind, uint32_t ordinal, uint32_t size, uint32_t offset, uint32_t bytes,
                uint32_t attributes) {
  frame.magic = ARCHIVE_FRAME_MAGIC;
  frame.type = kind;
  frame.index = ordinal;
  frame.size = size;
  frame.offset = offset;
  frame.bytes = bytes;
  frame.attributes = attributes;
  frame.sequence = delivered;
  ax_uninstall_chunk(&frame);
  return transport->emit(transport->context, &frame);
}
static int close_original(int descriptor) {
#if AX_ARCHIVE_TREE
  return tree_close(descriptor);
#else
  int status = ((int (*)(int))AX_STOCK(FILE_CLOSE))(descriptor);
  if (status)
    close_uncertain = 1;
  return status;
#endif
}
static int read_slot_original(int descriptor, uint32_t index, struct ax_archive_v2_slot* output) {
  if (descriptor < 0 || index > AX_ARCHIVE_V2_MAX_SLOT || !output)
    return AX_E_ARGUMENT;
  uint8_t first[32], second[32];
  for (uint32_t i = 0; i < 32; ++i) {
    first[i] = 0xa5;
    second[i] = 0x5a;
  }
  /* AAPCS uint64_t return preserves both original result registers r1:r0.
   * Neither result is a count; high-word negativity is an original error. */
  uint64_t a =
      ((uint64_t (*)(int, uint32_t, void*))AX_STOCK(RAW_DIRECTORY_SLOT))(descriptor, index, first);
  if ((uint32_t)(a >> 32) & 0x80000000u)
    return (int32_t)a < 0 ? (int32_t)a : AX_E_IO;
  uint64_t b =
      ((uint64_t (*)(int, uint32_t, void*))AX_STOCK(RAW_DIRECTORY_SLOT))(descriptor, index, second);
  if ((uint32_t)(b >> 32) & 0x80000000u)
    return (int32_t)b < 0 ? (int32_t)b : AX_E_IO;
  if (a != b || !equal(first, second, 32))
    return AX_E_IO;
  output->index = index;
  output->token_low = (uint32_t)a;
  output->token_high = (uint32_t)(a >> 32);
  for (uint32_t i = 0; i < 32; ++i)
    output->raw[i] = first[i];
  return AX_OK;
}
static int read_slot(int descriptor, uint32_t index, struct ax_archive_v2_slot* output) {
#if AX_ARCHIVE_TREE
  return tree_read_slot(descriptor, index, output);
#else
  return read_slot_original(descriptor, index, output);
#endif
}
static int source_read(int descriptor, void* data, uint32_t count) {
#if AX_ARCHIVE_TREE
  return tree_read_file(descriptor, data, count);
#else
  return ((int (*)(int, void*, uint32_t))AX_STOCK(FILE_READ))(descriptor, data, count);
#endif
}
static int capture_identity_data(int directory, const struct original_entry* entry,
                                 uint32_t ordinal) {
  if (!entry->next || entry->next - 1u > AX_ARCHIVE_V2_MAX_SLOT)
    return AX_E_RANGE;
  uint32_t index = entry->next - 1u, count = 1, lfn = 0;
  uint32_t boundary = AX_ARCHIVE_V2_DIRECTORY_START;
  clear(slots, sizeof(slots));
  slots[0].role = AX_ARCHIVE_V2_SFN;
  int status = read_slot(directory, index, &slots[0]);
  while (!status && index) {
    --index;
    if (count >= AX_ARCHIVE_V2_MAX_SLOTS)
      return AX_E_RANGE;
    struct ax_archive_v2_slot* slot = &slots[count];
    status = read_slot(directory, index, slot);
    if (status)
      break;
    ++count;
    if (slot->raw[11] != 0x0f) {
      slot->role = AX_ARCHIVE_V2_OUTER;
      boundary = AX_ARCHIVE_V2_OUTER_BOUNDARY;
      break;
    }
    if (lfn == AX_ARCHIVE_V2_MAX_LFN_SLOTS)
      return AX_E_RANGE;
    ++lfn;
    slot->role = AX_ARCHIVE_V2_LFN;
  }
  uint32_t bytes = 0;
  if (!status) {
#if AX_ARCHIVE_TREE
    if (entry->attributes & 0x10u)
      status =
          ax_archive_directory_identity_encode(ordinal, (const uint8_t*)entry, slots, count,
                                               boundary, frame.data, sizeof frame.data, &bytes);
    else
#endif
      status = ax_archive_v2_identity_encode(ordinal, (const uint8_t*)entry, slots, count, boundary,
                                             frame.data, sizeof(frame.data), &bytes);
  }
  if (!status) {
#if AX_ARCHIVE_TREE
    if (entry->attributes & 0x10u)
      status = ax_archive_directory_identity_decode(frame.data, bytes, &identity);
    else
#endif
      status = ax_archive_v2_identity_decode(frame.data, bytes, &identity);
  }
  if (status)
    return status;
#if AX_ARCHIVE_HANDLE_BINDING
  if (bytes > sizeof(identity_wire))
    return AX_E_RANGE;
  for (uint32_t i = 0; i < bytes; ++i)
    identity_wire[i] = frame.data[i];
  identity_wire_bytes = bytes;
#endif
  captured_identity_bytes = bytes;
  return 0;
}
static int capture_identity(int directory, const struct original_entry* entry, uint32_t ordinal) {
  int status = capture_identity_data(directory, entry, ordinal);
  if (status)
    return status;
#if AX_ARCHIVE_TREE
  uint32_t kind = identity.attributes & 0x10u ? 14u : 9u;
#else
  uint32_t kind = 9;
#endif
  uint32_t bytes = captured_identity_bytes;
  return emit(kind, ordinal, identity.size, 0, bytes, identity.attributes);
}
static int post_check(int directory) {
  for (uint32_t i = 0; i < identity.slot_count; ++i) {
    struct ax_archive_v2_slot observed;
    int status = read_slot(directory, slots[i].index, &observed);
    if (status)
      return status;
    if (observed.token_low != slots[i].token_low || observed.token_high != slots[i].token_high ||
        !equal(observed.raw, slots[i].raw, 32))
      return AX_E_IO;
  }
  return AX_OK;
}
static int folded(const uint8_t* name, uint32_t bytes) {
  if (bytes != backing->name_bytes)
    return 0;
  for (uint32_t i = 0; i < bytes / 2; ++i) {
    uint32_t a = name[2 * i] | ((uint32_t)name[2 * i + 1] << 8);
    uint32_t b = backing->backing_name[i];
    if (a >= 'a' && a <= 'z')
      a -= 'a' - 'A';
    if (b >= 'a' && b <= 'z')
      b -= 'a' - 'A';
    if (a != b)
      return 0;
  }
  return 1;
}
static int open_component(const uint8_t* bytes, uint32_t count) {
  if (!ax_archive_v2_component(bytes, count))
    return AX_E_TYPE;
  uint16_t name[256];
  for (uint32_t i = 0; i < count / 2; ++i)
    name[i] = (uint16_t)(bytes[2 * i] | ((uint32_t)bytes[2 * i + 1] << 8));
  name[count / 2] = 0;
  return ((int (*)(const uint16_t*, const char*))AX_STOCK(FILE_OPEN))(name, "r");
}
static int open_observed(struct ax_archive_v2_open* observation) {
  clear(observation, sizeof(*observation));
  if (identity.chain_status == AX_ARCHIVE_V2_VALID_LFN) {
    observation->long_attempted = 1;
    observation->long_result = open_component(identity.long_name, identity.long_bytes);
    if (observation->long_result >= 0) {
      observation->selected_kind = 1;
      return observation->long_result;
    }
    if ((uint32_t)observation->long_result != AX_ARCHIVE_V2_NOT_FOUND)
      return observation->long_result;
  }
  observation->alias_attempted = 1;
  observation->alias_result = open_component(identity.alias_name, identity.alias_bytes);
  if (observation->alias_result >= 0)
    observation->selected_kind = 2;
  return observation->alias_result;
}
#if AX_ARCHIVE_HANDLE_BINDING
static int open_bound(int directory, int* file, uint32_t* open_bytes) {
  clear(&file_owner, sizeof(file_owner));
  *file = -1;
  *open_bytes = 0;
  int status = ax_archive_fs_acquire(&file_owner);
  if (ax_archive_fs_uncertain(&file_owner))
    ax_archive_owner_uncertain(status);
  if (status)
    return status;
#if AX_ARCHIVE_TREE
  tree_before_file_open(directory);
#endif
  struct ax_archive_v2_open observation;
  *file = open_observed(&observation);
#if AX_ARCHIVE_TREE
  tree_after_file_open(*file);
#endif
  if (*file < 0)
    status = *file;
  if (!status)
    status = ax_archive_v2_open_encode(&identity, &observation, frame.data, sizeof(frame.data),
                                       open_bytes);
  struct ax_archive_binding_snapshot captured;
  if (!status)
    status = ax_archive_fs_capture(&file_owner, directory, identity.sfn_slot, *file, &captured);
  if (ax_archive_fs_uncertain(&file_owner))
    ax_archive_owner_uncertain(status);
  uint32_t written = 0;
  if (!status) {
#if AX_ARCHIVE_TREE
    status = tree_encode_binding(&captured, *open_bytes, &written);
#else
    status = ax_archive_binding_encode(identity_wire, identity_wire_bytes, frame.data, *open_bytes,
                                       &captured, binding_wire, sizeof(binding_wire), &written);
#endif
  }
  if (!status && written != sizeof(binding_wire))
    status = AX_E_TYPE;
#if AX_ARCHIVE_TREE
  tree_root();
#endif
  int released = ax_archive_fs_release(&file_owner);
  if (ax_archive_fs_uncertain(&file_owner))
    ax_archive_owner_uncertain(released);
  /* Preserve an earlier capture failure; a healthy release never changes
   * whether the successful file open still needs its one real close. */
  return status ? status : released;
}
#endif
static int capture_content(int directory, uint32_t* exclusions) {
  uint32_t bytes = 0, offset = 0, crc = 0xffffffffu;
  uint32_t excluded = folded(identity.alias_name, identity.alias_bytes) ||
                      folded(identity.long_name, identity.long_bytes);
  int status;
#if AX_ARCHIVE_TREE
  excluded &= !tree_depth;
#endif
  if (excluded) {
    if (*exclusions || identity.alias_bytes != backing->name_bytes ||
        !equal(identity.alias_name, backing->backing_name, backing->name_bytes) ||
        identity.size != backing->backing_bytes ||
        !(identity.chain_status == AX_ARCHIVE_V2_SFN_ONLY ||
          (identity.long_bytes == backing->name_bytes &&
           equal(identity.long_name, backing->backing_name, backing->name_bytes))))
      return AX_E_TYPE;
    status = emit(8, identity.ordinal, identity.size, 0, 0, identity.attributes);
  } else {
#if AX_ARCHIVE_HANDLE_BINDING
    int file;
    status = open_bound(directory, &file, &bytes);
    if (file < 0)
      return status;
#else
    struct ax_archive_v2_open observation;
    int file = open_observed(&observation);
    if (file < 0)
      return file;
    status =
        ax_archive_v2_open_encode(&identity, &observation, frame.data, sizeof(frame.data), &bytes);
#endif
    if (!status)
      status = emit(10, identity.ordinal, identity.size, 0, bytes, identity.attributes);
#if AX_ARCHIVE_HANDLE_BINDING
    if (!status) {
      for (uint32_t i = 0; i < sizeof(binding_wire); ++i)
        frame.data[i] = binding_wire[i];
      status =
          emit(13, identity.ordinal, identity.size, 0, sizeof(binding_wire), identity.attributes);
    }
#endif
    do {
      uint32_t count = identity.size - offset;
      if (count > sizeof(frame.data))
        count = sizeof(frame.data);
      uint32_t read = 0;
      while (!status && read < count) {
        int got = source_read(file, frame.data + read, count - read);
        if (got <= 0 || (uint32_t)got > count - read)
          status = got < 0 ? got : AX_E_IO;
        else
          read += (uint32_t)got;
      }
      if (status)
        break;
      crc = crc_update(crc, frame.data, count);
      status = emit(1, identity.ordinal, identity.size, offset, count, identity.attributes);
      offset += count;
    } while (!status && offset < identity.size);
    if (!status) {
      uint8_t tail;
      int eof = source_read(file, &tail, 1);
      if (eof)
        status = eof < 0 ? eof : AX_E_IO;
    }
    int closed = close_original(file);
    if (!status)
      status = closed;
  }
  if (!status)
    status = post_check(directory);
  if (!status)
    status = ax_archive_v2_seal_encode(&identity, offset, ~crc, excluded, frame.data,
                                       sizeof(frame.data), &bytes);
  if (!status)
    status = emit(11, identity.ordinal, identity.size, offset, bytes, identity.attributes);
  if (!status)
    *exclusions += excluded;
  return status;
}
#if AX_ARCHIVE_TREE
#include "archive_tree_producer.h"
#endif
static int export_files(void) {
#if AX_ARCHIVE_TREE
  return export_tree_files();
#else
  struct original_entry entry;
  clear(&entry, sizeof(entry));
  int directory = ax_uninstall_findfirst(&entry, "*.*");
  if (directory < 0)
    return directory;
  for (uint32_t i = 0; i < 400; ++i)
    // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
    frame.data[i] = ((const uint8_t*)AX_STOCK(FUNCTION_DEFAULTS))[i];
  int status = emit(6, 0, 400, 0, 400, 2);
  if (!status) {
    const uint8_t* startup = (const uint8_t*)transport->startup;
    for (uint32_t i = 0; i < 96; ++i)
      frame.data[i] = startup[i];
    status = emit(7, 0, 96, 0, 96, 1);
  }
  uint32_t bytes = 0;
  if (!status)
    status = ax_archive_v2_scope_encode(directory, frame.data, sizeof(frame.data), &bytes);
  if (!status)
    status = ax_archive_v2_scope_decode(frame.data, bytes, &directory_scope);
  if (!status)
    status = emit(12, 0, bytes, 0, bytes, 1);
  uint32_t ordinal = 0, exclusions = 0, last_slot = 0;
  while (!status) {
    if (ordinal >= AX_ARCHIVE_V2_MAX_FILES) {
      status = AX_E_RANGE;
      break;
    }
    status = capture_identity(directory, &entry, ordinal);
    if (!status && ordinal && identity.sfn_slot <= last_slot)
      status = AX_E_TYPE;
    if (!status)
      status = capture_content(directory, &exclusions);
    if (status)
      break;
    last_slot = identity.sfn_slot;
    ++ordinal;
    clear(&entry, sizeof(entry));
    int next = ((int (*)(int, void*))AX_STOCK(FILE_FIND_NEXT))(directory, &entry);
    if ((uint32_t)next == AX_ARCHIVE_V2_DIRECTORY_END)
      break;
    if (next)
      status = next;
  }
  int closed = close_original(directory);
  if (!status)
    status = closed;
  if (!status && exclusions != 1)
    status = AX_E_TYPE;
  if (!status)
    status = ax_archive_v2_end_encode(&directory_scope, ordinal, last_slot, frame.data,
                                      sizeof(frame.data), &bytes);
  return status ? status : emit(2, ordinal, bytes, 0, bytes, 0);
#endif
}
static int startup_context(const struct ax_call* call) {
  if (!call->context)
    return AX_E_ABI;
  const struct ax_diagnostic_context* selected = call->context;
  if (selected->magic != AX_DIAGNOSTIC_CONTEXT_MAGIC || selected->bytes != ARCHIVE_CONTEXT_BYTES ||
      selected->format != ARCHIVE_DISK_FORMAT || selected->reserved || !selected->startup ||
      !selected->context || !selected->begin || !selected->emit || !selected->finish ||
      !selected->transfer)
    return AX_E_ABI;
#if AX_ARCHIVE_CACHED_USB
  if (!selected->transfer_view)
    return AX_E_ABI;
#endif
  const struct ax_boot_cold_context* cold = selected->startup;
  if (cold->magic != AX_BOOT_COLD_CONTEXT_MAGIC || cold->bytes != sizeof(*cold) ||
      cold->format != 1 || cold->origin != AX_BOOT_ORIGIN_PRIMARY_RESTORE ||
      cold->mode != AX_BOOT_MAINTENANCE_ARCHIVE_ONLY ||
      cold->intent_phase != AX_BOOT_MAINTENANCE_ENTERED || cold->reserved || !cold->sequence ||
      cold->helper_bank > 1 || cold->helper_bytes < 128 || cold->helper_bytes > 0x7fffffffu ||
      cold->helper_version != ARCHIVE_HELPER_VERSION)
    return AX_E_ARGUMENT;
  uint8_t nonce = 0, hash = 0;
  for (uint32_t i = 0; i < 16; ++i)
    nonce |= cold->nonce[i];
  for (uint32_t i = 0; i < 32; ++i)
    hash |= cold->helper_sha256[i];
  if (!nonce || !hash)
    return AX_E_ARGUMENT;
  transport = selected;
  return AX_OK;
}
static void status_text(char* text, const char* label, uint32_t status) {
  while (*label)
    *text++ = *label++;
  for (int i = 7; i >= 0; --i)
    *text++ = "0123456789ABCDEF"[(status >> (i * 4)) & 15];
  *text = 0;
}
enum archive_page { ARCHIVE_INTRO, ARCHIVE_WORKING, ARCHIVE_RESULT, ARCHIVE_USB };

static void screen(struct axui* ui, enum archive_page page, int status) {
  /* Draw only between original file operations. Source close attempts finish
   * before the result/USB pages; uncertainty still retains all owners. A quiet USB
   * lease is not an outer NAND mutex; text uses the ordinary scoped service. */
  if (close_uncertain) {
    /* Keep the uncertain-close path entirely in this owned image. */
    ui->text = 0;
    ui->line_height = 7;
  }
  ui->status = AX_OK;
  axui_begin(ui, axui_label(ui, "Back up original data", "备份原厂数据"));
  const char* keys[6] = {"", "", "", "", "", ""};
  if (page == ARCHIVE_INTRO) {
    axui_text(ui, 5, 25, 246,
              axui_label(ui, "Back up the calculator files.", "保存计算器内的原厂文件。"), 7);
    axui_text(ui, 5, 44, 246,
              axui_label(ui, "Then copy the backup to your computer.",
                         "完成后通过 USB 将备份复制到电脑。"),
              7);
    axui_text(ui, 5, 80, 246, axui_label(ui, "Original files are kept.", "原厂文件保持不变。"), 7);
    keys[1] = axui_label(ui, "Back up", "备份");
    keys[5] = axui_label(ui, "Back", "返回");
  } else if (page == ARCHIVE_WORKING) {
    axui_text(ui, 5, 32, 246, axui_label(ui, "Saving the backup...", "正在保存备份…"), 7);
    axui_text(ui, 5, 64, 246,
              axui_label(ui, "Keep the calculator switched on.", "请保持计算器开启。"), 7);
  } else if (close_uncertain) {
    axui_text(ui, 5, 25, 246, axui_label(ui, "Backup needs recovery", "备份需要恢复处理"), 7);
    axui_text(ui, 5, 46, 246,
              axui_label(ui, "A source file could not be closed.", "未能确认原厂文件已正常关闭。"),
              7);
    axui_text(ui, 5, 67, 246,
              axui_label(ui, "Restart with the recovery instructions.", "请按照恢复说明重新启动。"),
              7);
  } else if (status) {
    axui_text(ui, 5, 25, 246,
              axui_label(
                  ui, page == ARCHIVE_USB ? "USB transfer did not finish" : "Backup did not finish",
                  page == ARCHIVE_USB ? "USB 传输未完成" : "备份未完成"),
              7);
    axui_text(ui, 5, 46, 246,
              axui_label(ui,
                         page == ARCHIVE_USB ? "The saved backup is kept."
                                             : "Partial backup files are kept.",
                         page == ARCHIVE_USB ? "已保存的备份仍保留。" : "已写入的备份文件仍保留。"),
              7);
    char text[20];
    status_text(text, axui_label(ui, "Code ", "错误 "), (uint32_t)status);
    axui_text(ui, 5, 82, 246, text, 7);
    if (page == ARCHIVE_USB)
      keys[0] = axui_label(ui, "Retry", "重试");
    keys[5] = axui_label(ui, "Back", "返回");
  } else {
    axui_text(ui, 5, 25, 246,
              axui_label(ui, page == ARCHIVE_USB ? "USB session ended" : "Backup saved",
                         page == ARCHIVE_USB ? "USB 会话已结束" : "备份已保存"),
              7);
    axui_text(ui, 5, 46, 246,
              axui_label(ui, "Copy the backup to your computer.", "将备份复制到电脑并保留。"), 7);
    axui_text(ui, 5, 67, 246,
              axui_label(ui, "Verify the copy before removing Aspex.",
                         "卸载 Aspex 前，请先校验电脑上的备份。"),
              7);
    keys[0] = "USB";
    keys[5] = axui_label(ui, "Back", "返回");
  }
  axui_softkeys(ui, keys);
  if (ui->status && ui->text) {
    /* An optional font failure must not leave clipped instructions or release
     * a busy archive owner. Repaint once with the shared resident ASCII path. */
    ui->text = 0;
    ui->line_height = 7;
    screen(ui, page, status);
    return;
  }
  /* Older callers retain the legacy automatic G0 refresh. Never use redraw:
   * it would reconstruct the original UI while the helper owns this surface. */
  if (!ui->status && !close_uncertain)
    (void)aspex_display_present(ui->api);
}
ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* result) {
  if (!api || !call || !result || call->argc || api->magic != AX_API_MAGIC || api->major != 1 ||
      api->minor < 7 || api->firmware_revision != AX_TARGET_REVISION || !api->managed_surface ||
      !api->pixel || !api->line || !api->key_wait)
    return AX_E_ARGUMENT;
  int status = startup_context(call);
  if (status)
    return status;
  clear(&frame, sizeof(frame));
  delivered = 0;
  close_uncertain = 0;
  for (uint32_t i = 0; i < 256; ++i)
    crc_table[i] = crc_byte(0, (uint8_t)i);
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return AX_E_RESOURCE;
  struct axui ui;
  status = axui_init(&ui, api, surface);
  if (status)
    return status;
#if AX_ARCHIVE_CACHED_USB
  /* Every font byte is copied before archive/quiet ownership. The temporary
   * source backend is discarded; the USB callback only reads this image/RAM. */
  struct ax_text19148_context font_source;
  const struct ax_text_backend* source = 0;
  if (ui.text && !ax_text19148_target(&font_source, 0))
    source = &font_source.backend;
  status = ax_archive_usb_prepare(&usb_ui, api, surface, ui.language, source);
  if (status)
    return status;
#endif
  /* startup_context requires the resident archive transport. Its caller owns
   * the borrowed display until archive/quiet cleanup and helper unload finish;
   * returning here must not reconstruct the original UI under that lease. */
  screen(&ui, ARCHIVE_INTRO, AX_OK);
  uint32_t key;
  do {
    key = api->key_wait(100);
  } while (key != AX_KEY_F2 && key != AX_KEY_F6 && key != AX_KEY_ON_C);
  if (key != AX_KEY_F2)
    return AX_E_CANCELLED;
  screen(&ui, ARCHIVE_WORKING, AX_OK);
  backing = 0;
  status = transport->begin(transport->context, &backing);
  if (!status &&
      (!backing || !equal(backing->magic, ARCHIVE_BEGIN_MAGIC, 8) ||
       backing->format != ARCHIVE_DISK_FORMAT || backing->bytes != AX_MSC_ARCHIVE_BEGIN_BYTES ||
       backing->frame_header_bytes != AX_MSC_ARCHIVE_FRAME_BYTES ||
       backing->max_payload != AX_MSC_ARCHIVE_PAYLOAD_BYTES ||
       backing->flags != AX_MSC_ARCHIVE_ONLY || backing->revision != AX_TARGET_REVISION ||
       backing->exclude_reason != AX_MSC_ARCHIVE_EXCLUDE_ACTIVE || !backing->name_bytes ||
       backing->name_bytes > 64 || (backing->name_bytes & 1u) ||
       !equal(&backing->context, transport->startup, 96) ||
       backing->crc32 != ~crc_update(~0u, (const uint8_t*)backing, 252)))
    status = AX_E_ARGUMENT;
  if (!status)
    status = export_files();
  int finished = transport->finish(transport->context, status);
  if (!status)
    status = finished;
  screen(&ui, ARCHIVE_RESULT, status);
  for (;;) {
    key = api->key_wait(100);
    /* Failed close lacks a proved consuming-close contract. Retain this image,
     * its scope and quiet lease; do not double-close or restore ordinary UI
     * while a source handle's ownership remains uncertain. */
    if (close_uncertain)
      continue;
    if (key == AX_KEY_F1 && !status) {
#if AX_ARCHIVE_CACHED_USB
      const struct ax_storage_presenter presenter = {sizeof(presenter), &usb_ui,
                                                     ax_archive_usb_draw};
      int transferred = transport->transfer_view(transport->context, &presenter);
#else
      int transferred = transport->transfer(transport->context);
#endif
      screen(&ui, ARCHIVE_USB, transferred);
    }
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      return status ? status : AX_E_CANCELLED;
  }
}
