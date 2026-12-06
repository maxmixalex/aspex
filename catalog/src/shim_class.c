#include "ax_catalog.h"
#include "aspex_boot.h"

static const struct ax_catalog_body empty_body = {AX_CATALOG_MAGIC,
                                                  AX_CATALOG_SCHEMA,
                                                  sizeof(struct ax_catalog_body),
                                                  0,
                                                  0,
                                                  0,
                                                  AX_CATALOG_GUI,
                                                  0};

int ax_catalog_class_read(uint32_t index, void* payload, uint32_t bytes,
                          struct ax_stock_app_meta* meta) {
  if (!index && ax_catalog_body_valid(payload, bytes)) {
    meta->body = payload;
    return 1;
  }
  /* The stock typed reader allocates each payload before this callback;
   * it does not free rejected or extra records. Its first-record wrapper
   * has already assigned meta->body, so clear that alias before freeing. */
  if (!index)
    meta->body = 0;
  ((void (*)(void*))0xEF3FBu)(payload);
  return 0;
}

int ax_catalog_class_write(uint32_t* bytes, void** payload, uint32_t index,
                           struct ax_stock_app_meta* meta) {
  if (index || !meta->body || !ax_catalog_body_valid(meta->body, meta->body->bytes))
    return 0;
  *bytes = meta->body->bytes;
  *payload = meta->body;
  return 1; /* borrowed: stock writer must not free this App-owned body */
}

static int pending_distribution(const struct ax_catalog_body* body) {
  const uint8_t* metadata = (const uint8_t*)(body + 1);
  uint32_t at = 0;
  while (at < body->metadata_bytes) {
    if (body->metadata_bytes - at < 8u)
      return 0;
    const uint8_t* field = metadata + at;
    uint32_t bytes = field[4] | ((uint32_t)field[5] << 8) | ((uint32_t)field[6] << 16) |
                     ((uint32_t)field[7] << 24);
    if (field[2] || field[3] || bytes > UINT32_MAX - 3u ||
        ((bytes + 3u) & ~3u) > body->metadata_bytes - at - 8u)
      return 0;
    if ((field[0] | ((uint32_t)field[1] << 8)) == AX_CATALOG_DISTRIBUTION_TLV)
      return 1;
    at += 8u + ((bytes + 3u) & ~3u);
  }
  return 0;
}

int ax_catalog_class_activate(struct ax_stock_app* app) {
  struct ax_catalog_body* body = ax_catalog_load_body(app);
  /* Same original view transition used by stock app activation, with its
   * normal widget ownership. Do this even when the module is unavailable. */
  void* manager = ax_catalog_stock_manager();
  if (manager)
    ((int (*)(void*, const void*))0x10B5AFu)(manager, 0);
  if (!body || !body->app_id)
    ax_catalog_message("Invalid Aspex app metadata.", 0);
  /* An imported OFF workspace still needs its first installation. The shared
   * package manager preserves an existing receiver's enabled/disabled policy;
   * a newly installed package follows the ordinary enabled default. */
  else if (!(body->state & AX_CATALOG_ENABLED) && !pending_distribution(body))
    ax_catalog_message("This Aspex app is disabled.", 0);
  else if (body->entry_kind != AX_CATALOG_GUI)
    ax_catalog_message("This native function has no START view.", 0);
  else {
    int32_t status = (int32_t)ax_boot_catalog_activate(app, body->app_id);
    if (status) {
      if (ax_boot_catalog_state() != AX_BOOT_ACTIVE)
        ax_catalog_message("Aspex Runtime unavailable.\nInstall or restore the Runtime.", status);
      else
        ax_catalog_message("The Aspex app could not start.", status);
    }
  }
  /* Suppress the class's default view. The Runtime returns to a normal
   * stock view; the App manager then performs its ordinary START lookup. */
  return 0;
}

const struct ax_stock_app_class ax_catalog_class = {AX_CATALOG_TYPE,
                                                    203,
                                                    3,
                                                    ax_catalog_class_activate,
                                                    0,
                                                    ax_catalog_class_read,
                                                    ax_catalog_class_write,
                                                    0,
                                                    0,
                                                    0,
                                                    0,
                                                    0,
                                                    0,
                                                    0,
                                                    sizeof(struct ax_catalog_body),
                                                    0};
const struct ax_stock_app_meta ax_catalog_template = {
    AX_CATALOG_TYPE,  AX_CATALOG_SCHEMA, 0, 0, 4, 0, (struct ax_catalog_body*)&empty_body, 0,
    &ax_catalog_class};
const struct ax_stock_app_meta* const ax_catalog_templates[16] = {
    (const struct ax_stock_app_meta*)0x457E1Cu, (const struct ax_stock_app_meta*)0x45803Cu,
    (const struct ax_stock_app_meta*)0x4587A4u, (const struct ax_stock_app_meta*)0x458110u,
    (const struct ax_stock_app_meta*)0x4579CCu, (const struct ax_stock_app_meta*)0x457E64u,
    (const struct ax_stock_app_meta*)0x457E40u, (const struct ax_stock_app_meta*)0x457E88u,
    (const struct ax_stock_app_meta*)0x457930u, (const struct ax_stock_app_meta*)0x457C04u,
    (const struct ax_stock_app_meta*)0x457D60u, (const struct ax_stock_app_meta*)0x457CA0u,
    (const struct ax_stock_app_meta*)0x457D3Cu, (const struct ax_stock_app_meta*)0x457884u,
    (const struct ax_stock_app_meta*)0x459128u, &ax_catalog_template};
