#include "ax_catalog.h"
#include "aspex_boot.h"

void ax_catalog_original_send(const uint16_t*, uint32_t, uintptr_t, uint32_t);
int ax_catalog_original_receive(void*, const uint8_t*, const void*, uint32_t, uint32_t);

static uint32_t little_endian(const uint8_t* data) {
  return data[0] | ((uint32_t)data[1] << 8) | ((uint32_t)data[2] << 16) | ((uint32_t)data[3] << 24);
}
static uint32_t big_endian(const uint8_t* data) {
  return ((uint32_t)data[0] << 24) | ((uint32_t)data[1] << 16) | ((uint32_t)data[2] << 8) | data[3];
}
static int section(const uint8_t* message, uint32_t total, uint32_t* cursor, const uint8_t** data,
                   uint32_t* bytes) {
  if (*cursor > total || total - *cursor < 4u)
    return 0;
  uint32_t size = big_endian(message + *cursor);
  *cursor += 4u;
  if (size > total - *cursor)
    return 0;
  *data = message + *cursor;
  *bytes = size;
  *cursor += size;
  return 1;
}
static int app_name(uint16_t name[32], const uint8_t* encoded, uint32_t bytes) {
  uint32_t units = bytes / 2u;
  if (!units || units > AX_CATALOG_NAME_UNITS || bytes != 2u * units)
    return 0;
  for (uint32_t i = 0; i < units; ++i) {
    uint16_t unit = (uint16_t)(encoded[2u * i] | ((uint16_t)encoded[2u * i + 1u] << 8));
    if (unit < 32u || unit == '/' || unit == '\\' || unit == ':' || unit == '*' || unit == '?' ||
        unit == '"' || unit == '<' || unit == '>' || unit == '|')
      return 0;
    if (unit >= 0xDC00u && unit <= 0xDFFFu &&
        (!i || name[i - 1u] < 0xD800u || name[i - 1u] > 0xDBFFu))
      return 0;
    if (i && name[i - 1u] >= 0xD800u && name[i - 1u] <= 0xDBFFu &&
        (unit < 0xDC00u || unit > 0xDFFFu))
      return 0;
    name[i] = unit;
  }
  if ((name[units - 1u] >= 0xD800u && name[units - 1u] <= 0xDBFFu) ||
      (name[0] == '.' && (units == 1u || (units == 2u && name[1] == '.'))))
    return 0;
  name[units] = 0;
  return 1;
}
static int rejected(const char* message, int32_t status) {
  ax_catalog_message(message, status);
  return 0;
}

static int new_name_available(const uint16_t* name) {
  /* The stock F7 receiver writes three typed files after creating its object.
   * An absent directory row does not authorize replacing orphaned user data.
   * Only the original filesystem's confirmed-not-found result is absence. */
  static const uint32_t kinds[] = {2, 7, 8};
  for (uint32_t index = 0; index < 3; ++index) {
    int32_t handle = -1;
    int opened = ((int (*)(uint32_t, const uint16_t*, int32_t*, int))0x165711u)(kinds[index], name,
                                                                                &handle, 0);
    if (opened) {
      ((int32_t (*)(int32_t))0x28F59u)(handle);
      return 0;
    }
    if ((uint32_t)handle != 0xF030500Cu)
      return 0;
  }
  return 1;
}

/* The original F7 App branch deletes an existing directory object before
 * writing its replacement. Intercept native names before that point: a code
 * update retains every receiving workspace and its linked original objects. */
int ax_catalog_receive(void* context, const uint8_t* message, const void* payload,
                       uint32_t payload_bytes, uint32_t timeout) {
  if (!message || payload_bytes < 4u || message[6] != 2u)
    return ax_catalog_original_receive(context, message, payload, payload_bytes, timeout);
  if (payload_bytes > INT32_MAX - 6u || message[0] != 0xF7u || message[1] != 1u ||
      big_endian(message + 2) != payload_bytes || message[8])
    return rejected("Invalid App transfer.", 0);
  uint32_t total = payload_bytes + 6u;
  uint32_t name_bytes = message[7];
  uint16_t name[32];
  if (name_bytes > total - 10u || !app_name(name, message + 10, name_bytes))
    return rejected("Invalid App transfer name.", 0);
  uint32_t cursor = 10u + name_bytes;
  const uint8_t *typed, *note, *program;
  uint32_t typed_bytes, note_bytes, program_bytes;
  if (!section(message, total, &cursor, &typed, &typed_bytes) || typed_bytes < 28u ||
      !section(message, total, &cursor, &note, &note_bytes) || (note_bytes & 1u) ||
      !section(message, total, &cursor, &program, &program_bytes) || (program_bytes & 1u) ||
      cursor != total)
    return rejected("Incomplete App transfer.", 0);
  uint8_t* manager = ax_catalog_stock_manager();
  if (!manager)
    return rejected("App manager unavailable.", 0);
  struct ax_stock_app* existing =
      ((struct ax_stock_app * (*)(void*, const uint16_t*))0x10B64Fu)(manager, name);
  uint32_t native = little_endian(typed) == AX_CATALOG_TYPE;
  if (!native) {
    if (existing && existing->meta.type == AX_CATALOG_TYPE)
      return rejected("An Aspex workspace already uses this name.", 0);
    return ax_catalog_original_receive(context, message, payload, payload_bytes, timeout);
  }
  uint32_t units = name_bytes / 2u;
  if (name[0] == '&' || name[units - 1u] == ' ' || name[units - 1u] == '.')
    return rejected("Invalid Aspex App name.", 0);
  if (typed_bytes < 28u + sizeof(struct ax_catalog_body))
    return rejected("Incomplete Aspex App body.", 0);
  uint32_t id = little_endian(typed + 40u);
  if (existing) {
    struct ax_catalog_body* body =
        existing->meta.type == AX_CATALOG_TYPE ? ax_catalog_load_body(existing) : 0;
    if (!body || !id || body->app_id != id)
      return rejected("Another App already uses this name.", 0);
  } else if (!new_name_available(name))
    return rejected("App files already exist or cannot be checked.", 0);
  int32_t status = (int32_t)ax_boot_catalog_receive(existing, id, typed, typed_bytes);
  if (status)
    return rejected("Aspex App transfer was not installed.", status);
  if (!existing)
    return ax_catalog_original_receive(context, message, payload, payload_bytes, timeout);
  /* Same completion signal as the original receiver. The existing App and
   * all its original view objects remain valid; only package metadata changed. */
  // NOLINTNEXTLINE(clang-analyzer-core.FixedAddressDereference)
  *(volatile uint8_t*)0x4600u = 1;
  ax_catalog_invalidate_view();
  void* surface = ax_catalog_stock_surface();
  if (surface)
    ((void (*)(void*, int))0x1A7163u)(surface, 0);
  return 1;
}

/* The original SEND/F8 sender reads a stored .hpapp file directly; it does
 * not call the App class writer. Keep normal SAVE/OFF bodies deduplicated and
 * reconstruct the executable only at this synchronous transfer boundary. */
void ax_catalog_send(const uint16_t* name, uint32_t kind, uintptr_t context, uint32_t flags) {
  uint8_t* manager = ax_catalog_stock_manager();
  if (kind != 2u || !manager || !name) {
    ax_catalog_original_send(name, kind, context, flags);
    return;
  }
  struct ax_stock_app* app =
      ((struct ax_stock_app * (*)(void*, const uint16_t*))0x10B64Fu)(manager, name);
  if (!app || app->meta.type != AX_CATALOG_TYPE) {
    ax_catalog_original_send(name, kind, context, flags);
    return;
  }
  struct ax_catalog_body* body = ax_catalog_load_body(app);
  if (!body || !body->app_id) {
    ax_catalog_message("Invalid Aspex app metadata.", 0);
    return;
  }
  void* message = 0;
  int32_t bytes = (int32_t)ax_boot_catalog_export(app, body->app_id, &message);
  if (bytes <= 0 || !message) {
    if (message)
      ((void (*)(void*))0xEF3FBu)(message);
    ax_catalog_message("App sharing needs a compatible Aspex Runtime.", bytes);
    return;
  }
  ((void (*)(const void*, uint32_t, uintptr_t, uint32_t))0x13B6A7u)(message, (uint32_t)bytes,
                                                                    context, flags & 255u);
  ((void (*)(void*))0xEF3FBu)(message);
}
