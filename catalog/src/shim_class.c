#include "stock_profile.h"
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
  ((void (*)(void*))AX_STOCK(RELEASE))(payload);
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
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_00),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_01),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_02),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_03),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_04),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_05),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_06),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_07),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_08),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_09),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_10),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_11),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_12),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_13),
    (const struct ax_stock_app_meta*)AX_STOCK(CATALOG_TEMPLATE_14),
    &ax_catalog_template};
