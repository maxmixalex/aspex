#ifndef ASPEX_STOCK_CATALOG_H
#define ASPEX_STOCK_CATALOG_H
#include <stdint.h>
#include <stddef.h>

/* Rev 19148's original application-object ABI. None of these structures
 * contains a pointer into an independently loaded Runtime image. */
#define AX_CATALOG_TYPE 15u
#define AX_CATALOG_SCHEMA 1u
#define AX_CATALOG_MAGIC 0x41435841u /* AXCA, little endian */
#define AX_CATALOG_NAME_UNITS 31u
#define AX_CATALOG_ENABLED 1u
#define AX_CATALOG_GUI 1u
#define AX_CATALOG_WORKSPACE_TLV 0xA501u
#define AX_CATALOG_DISTRIBUTION_TLV 0xA502u

/* These volatile slots belong to the identity-checked Rev 19148 firmware.
 * Accessing them is the original OS adapter's contract, not heap ownership. */
static inline uint8_t* ax_catalog_stock_manager(void) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
  return *(uint8_t* volatile*)0x91A4u;
}
static inline void* ax_catalog_stock_surface(void) {
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
  return *(void* volatile*)0x91A8u;
}

struct ax_catalog_body {
  uint32_t magic, schema, bytes, app_id;
  uint32_t app_version, state, entry_kind, metadata_bytes;
  /* AXF v2 metadata followed by Catalog-owned workspace TLVs. The body
   * owns no pointers; the original SAVE/SEND serializer copies all bytes. */
};
struct ax_stock_app;
struct ax_stock_app_meta;
struct ax_stock_app_class {
  uint32_t type, localized_name, icon;
  int (*activate)(struct ax_stock_app*);
  void (*leave)(struct ax_stock_app*);
  int (*read)(uint32_t, void*, uint32_t, struct ax_stock_app_meta*);
  int (*write)(uint32_t*, void**, uint32_t, struct ax_stock_app_meta*);
  uint32_t view_count;
  const void* views;
  uint32_t command_count;
  const void* commands;
  uint32_t secondary_count;
  const void* secondary;
  void (*cleanup)(struct ax_stock_app*);
  uint32_t workspace;
  const void* name_resolver;
};
struct ax_stock_app_meta {
  uint32_t type, version, angle, format, digits, complex_mode;
  struct ax_catalog_body* body;
  void* note;
  const struct ax_stock_app_class* class_descriptor;
};
struct ax_stock_app {
  uint16_t name[32];
  uint32_t flags;
  int32_t cached_size;
  struct ax_stock_app_meta meta;
  uint8_t program[96];
};

/* These symbols and their callbacks belong to the permanent shim. The builder
 * verifies the class-table literals, class bounds and dedicated Catalog UI
 * callback literals before replacing them. The original initialization loop
 * still creates exactly 15 built-in apps. */
extern const struct ax_stock_app_class ax_catalog_class;
extern const struct ax_stock_app_meta ax_catalog_template;
extern const struct ax_stock_app_meta* const ax_catalog_templates[16];
int ax_catalog_class_activate(struct ax_stock_app*);
int ax_catalog_class_read(uint32_t, void*, uint32_t, struct ax_stock_app_meta*);
int ax_catalog_class_write(uint32_t*, void**, uint32_t, struct ax_stock_app_meta*);
struct ax_catalog_body* ax_catalog_load_body(struct ax_stock_app*);
void ax_catalog_message(const char*, int32_t);
void ax_catalog_delete_confirm(void*, uint32_t);
void ax_catalog_clear_confirm(void*, uint32_t);
void ax_catalog_invalidate_view(void);
void ax_catalog_refresh_view(void);
int32_t ax_platform_entry_ensure(void);
int ax_catalog_draw_row(void*, uint32_t, uintptr_t, uintptr_t, void*, int32_t, int32_t, int32_t,
                        int32_t*, uint32_t);
static inline int ax_catalog_body_valid(const struct ax_catalog_body* body, uint32_t bytes) {
  return body && bytes >= sizeof(*body) && body->magic == AX_CATALOG_MAGIC &&
         body->schema == AX_CATALOG_SCHEMA && body->bytes == bytes &&
         body->metadata_bytes == bytes - sizeof(*body) && body->entry_kind <= AX_CATALOG_GUI;
}

/* External Runtime code: copy borrowed metadata, serialize .hpapp through
 * the original typed-file API, verify its bytes, then register the original
 * App object. Names use the same 31 UTF-16-unit bound as stock Save As. */
struct ax_catalog_info {
  uint32_t app_id, version, state, entry_kind;
  const char* display_name;
  uint32_t display_name_bytes;
  const uint8_t* metadata;
  uint32_t metadata_bytes;
};
struct ax_catalog_result {
  uint32_t app_id, version, created, updated, removed;
  int32_t status;
};
struct ax_catalog_parts {
  const uint8_t* note;
  uint32_t note_bytes;
  const uint8_t* program;
  uint32_t program_bytes;
};
enum ax_catalog_error {
  AX_CATALOG_OK = 0,
  AX_CATALOG_LAST_COPY = 1, /* no deletion: caller must uninstall the package */
  AX_CATALOG_ARGUMENT = -1,
  AX_CATALOG_MEMORY = -2,
  AX_CATALOG_IO = -3,
  AX_CATALOG_CONFLICT = -4,
  AX_CATALOG_STATE = -5,
  AX_CATALOG_NOT_FOUND = -6
};
int32_t ax_catalog_upsert(const struct ax_catalog_info*, struct ax_catalog_result*);
/* Explicit file import never chooses a collision suffix or overwrites an
 * unrelated original object. The Runtime validates executable bytes first. */
int ax_catalog_name_valid(const uint16_t*);
struct ax_stock_app* ax_catalog_find_name(const uint16_t*);
int32_t ax_catalog_create_distribution(const uint16_t*, const struct ax_catalog_body*,
                                       const struct ax_stock_app_meta*,
                                       const struct ax_catalog_info*,
                                       const struct ax_catalog_parts*);
/* Borrow an arbitrarily aligned serialized body. Persist and verify it before
 * registering a lazy original object; no body-sized temporary copy is made. */
int32_t ax_catalog_create_distribution_bytes(const uint16_t*, const void*, uint32_t,
                                             const struct ax_stock_app_meta*,
                                             const struct ax_catalog_info*,
                                             const struct ax_catalog_parts*);
int32_t ax_catalog_remove(uint32_t app_id, struct ax_catalog_result*);
int32_t ax_catalog_remove_copy(struct ax_stock_app*, uint32_t app_id, struct ax_catalog_result*);
struct ax_stock_app* ax_catalog_find(uint32_t app_id);
uint32_t ax_catalog_native_count(void);
uint32_t ax_catalog_stock_count(void);
struct ax_stock_app* ax_catalog_stock_at(uint32_t);
uint32_t ax_catalog_stock_id(struct ax_stock_app*);
uint32_t ax_catalog_name_utf16(uint16_t out[32], const char*, uint32_t);
/* Workspace data belongs to this exact original App object. read borrows a
 * slice until the next mutation; replace commits a new owned body on success. */
int32_t ax_catalog_workspace_read(struct ax_stock_app*, const char*, const void**, uint32_t*);
int32_t ax_catalog_workspace_replace(struct ax_stock_app*, const char*, const void*, uint32_t);
/* Validate original directory membership before following a borrowed App. */
uint32_t ax_catalog_workspace_id(struct ax_stock_app*);
/* A distribution is one unchanged AXF in a Catalog-only TLV. Pending objects
 * survive reconciliation until the independent package journal is durable.
 * payload borrows the original object's body; 1 means present, 0 absent. */
int32_t ax_catalog_distribution(struct ax_stock_app*, const uint8_t**, uint32_t*);
/* Validate an aligned, explicitly bounded serialized body without directory
 * membership. Used before the original receiver owns an incoming App. */
int32_t ax_catalog_body_distribution(const struct ax_catalog_body*, uint32_t, const uint8_t**,
                                     uint32_t*);
/* Copy only the fixed header; validate and borrow the bounded byte stream. */
int32_t ax_catalog_parse_distribution(const void*, uint32_t, struct ax_catalog_body*,
                                      const uint8_t**, uint32_t*);
/* After package and alias reconciliation succeeds, publish installed metadata
 * and remove the target's distribution record in one verified, synced write.
 * Failure retains the old executable-bearing body for a later retry. */
int32_t ax_catalog_distribution_resolved(struct ax_stock_app*, const struct ax_catalog_info*);
/* Remove stale projections while retaining incoming, uninstalled packages. */
int32_t ax_catalog_remove_resolved(uint32_t app_id, struct ax_catalog_result*);
/* Borrow current (including unsaved) original Note and Program source. */
int32_t ax_catalog_transfer_parts(struct ax_stock_app*, const uint8_t** note, uint32_t* note_bytes,
                                  const uint8_t** program, uint32_t* program_bytes);

#if UINTPTR_MAX == UINT32_MAX
_Static_assert(sizeof(struct ax_stock_app_class) == 64, "stock class layout");
_Static_assert(sizeof(struct ax_stock_app_meta) == 36, "stock template layout");
_Static_assert(sizeof(struct ax_stock_app) == 204, "stock app layout");
_Static_assert(offsetof(struct ax_stock_app, meta.body) == 0x60, "stock body offset");
_Static_assert(offsetof(struct ax_stock_app, program) == 0x6c, "stock Program offset");
#endif
_Static_assert(sizeof(struct ax_catalog_body) == 32, "pointer-free catalog body");
#endif
