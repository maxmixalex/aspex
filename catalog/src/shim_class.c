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

int ax_catalog_class_activate(struct ax_stock_app* app) {
  (void)app;
  ax_boot_open_shell();
  /* The permanent entry returns through the normal stock activation flow. */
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
