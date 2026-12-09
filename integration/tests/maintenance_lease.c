/* Core lease state machine with explicit loader/module boundaries. Real ARM
 * relocation/exports and original USB behavior have separate fixtures. */
#include "internal.h"
#include "ax_module_resource.h"
#include "ax_transfer.h"
#include "maintenance_module.h"
#include <assert.h>
#include <stdint.h>

static struct ax_service_scope scope, other;
static struct ax_boot_module_source parent = {.size = sizeof(parent),
                                              .version = ASPEX_MAINTENANCE_VERSION};
static struct ax_boot_api boot = {.abi_version = 0x10005,
                                  .bytes = sizeof(boot),
                                  .capabilities = AX_BOOT_CAP_SHELL_MODULE,
                                  .shell_module = &parent};
static uint32_t loads, unloads, operations, waits, retire_busy, archive_busy, active_archive;
static int source_failure, load_failure, entry_failure, invalid_table;
static struct ax_maintenance_exports exports;
const struct axl_io ax_stock_io = {0};
const struct ax_maintenance_host ax_core_maintenance_host = {0};

struct ax_service_scope* ax_resource_scope(void* context) {
  return context == &scope || context == &other ? context : 0;
}
static ax_u32 wait_key(ax_u32 delay) {
  assert(delay == 100 && loads == unloads + 1);
  assert(ax_maintenance_source_end() == AX_E_BUSY);
  assert(ax_maintenance_scope_end(&scope) == AX_E_BUSY);
  assert(ax_storage_transfer(&other) == AX_E_BUSY);
  ++waits;
  return 0;
}
const struct ax_api ax_services = {.key_wait = wait_key};
static ax_status create(void* context, ax_u32 sectors) {
  assert(context == &scope && sectors == 128 && loads == unloads + 1);
  ++operations;
  return AX_E_NO_SPACE;
}
static ax_status transfer(void* context) {
  assert(context == &scope && loads == unloads + 1);
  ++operations;
  return AX_OK;
}
static ax_status session(void* context, ax_u32 sectors,
                         const struct ax_storage_presenter* presenter) {
  assert(!presenter);
  return sectors ? create(context, sectors) : transfer(context);
}
static ax_status archive_context(struct ax_service_scope* context,
                                 const struct ax_boot_cold_context* cold,
                                 struct ax_diagnostic_context* output) {
  assert(context == &scope && cold && output && !active_archive);
  output->context = &scope;
  active_archive = 1;
  return AX_OK;
}
static ax_status archive_end(struct ax_diagnostic_context* context) {
  assert(context->context == &scope && active_archive && loads == unloads + 1);
  if (archive_busy) {
    --archive_busy;
    return AX_E_BUSY;
  }
  active_archive = 0;
  *context = (struct ax_diagnostic_context){0};
  return AX_E_IO; /* Terminal archive failure still releases every owner. */
}
static ax_status retire(void) {
  assert(loads == unloads + 1 && !active_archive);
  if (retire_busy) {
    --retire_busy;
    return AX_E_BUSY;
  }
  return AX_OK;
}
static ax_status entry(const struct ax_maintenance_host* host,
                       const struct ax_maintenance_exports** output) {
  assert(host == &ax_core_maintenance_host);
  if (entry_failure)
    return AX_E_ABI;
  *output = invalid_table == 1 ? 0 : &exports;
  return AX_OK;
}
int32_t ax_module_resource_open(const struct ax_boot_module_source* source,
                                struct ax_module_resource* resource) {
  assert(source == &parent);
  if (source_failure)
    return AXL_E_CRC;
  resource->parent = source;
  resource->source = *source;
  return AXL_OK;
}
int32_t ax_module_load(const struct axl_io* io, const struct ax_boot_module_source* source,
                       struct ax_module_image* image) {
  assert(io == &ax_stock_io && source->version == ASPEX_MAINTENANCE_VERSION && !image->allocation);
  if (load_failure)
    return AXL_E_RESOURCE;
  ++loads;
  exports = (struct ax_maintenance_exports){
      sizeof(exports), AX_MAINTENANCE_MODULE_ABI, create,      transfer,
      session,         archive_context,           archive_end, retire};
  /* This host fixture calls real C test functions, not executable heap bytes.
   * The exact relocated ARM fixture checks the actual initialized image span. */
  uintptr_t low = (uintptr_t)&exports, high = low + sizeof(exports);
  uintptr_t entries[] = {(uintptr_t)entry,   (uintptr_t)create,          (uintptr_t)transfer,
                         (uintptr_t)session, (uintptr_t)archive_context, (uintptr_t)archive_end,
                         (uintptr_t)retire};
  for (uint32_t i = 0; i < sizeof(entries) / sizeof(entries[0]); ++i) {
    if (entries[i] < low)
      low = entries[i];
    if (entries[i] + 4 > high)
      high = entries[i] + 4;
  }
  low &= ~(uintptr_t)7u;
  assert(high - low < UINT32_MAX);
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  *image = (struct ax_module_image){&exports, (uint8_t*)low, (uintptr_t)entry,
                                    (uint32_t)(high - low), (uint32_t)(high - low)};
  if (invalid_table == 2)
    exports.size--;
  if (invalid_table == 3)
    exports.abi++;
  if (invalid_table == 4)
    exports.transfer = 0;
  if (invalid_table == 5)
    image->image_bytes = 4; /* Export table lies outside the initialized image. */
  return AXL_OK;
}
void ax_module_unload(const struct axl_io* io, struct ax_module_image* image) {
  assert(io == &ax_stock_io && !active_archive && !retire_busy);
  if (image->allocation) {
    assert(loads == unloads + 1);
    ++unloads;
  }
  *image = (struct ax_module_image){0};
}
int main(void) {
  assert(ax_storage_transfer(&scope) == AX_E_UNAVAILABLE);
  assert(ax_maintenance_source_bind(0) == AX_E_ABI);
  parent.version--;
  assert(ax_maintenance_source_bind(&boot) == AX_E_ABI);
  parent.version++;
  assert(ax_maintenance_source_bind(&boot) == AX_OK);
  assert(ax_maintenance_source_bind(&boot) == AX_E_BUSY);
  assert(ax_storage_transfer(0) == AX_E_ARGUMENT);
  source_failure = 1;
  assert(ax_storage_transfer(&scope) == AX_E_ABI && !loads);
  source_failure = 0;
  load_failure = 1;
  assert(ax_storage_transfer(&scope) == AX_E_RESOURCE && !loads);
  load_failure = 0;
  entry_failure = 1;
  assert(ax_storage_transfer(&scope) == AX_E_ABI && loads == unloads);
  entry_failure = 0;
  for (invalid_table = 1; invalid_table <= 5; ++invalid_table) {
    assert(ax_storage_transfer(&scope) == AX_E_ABI && loads == unloads);
    assert(!operations);
  }
  invalid_table = 0;
  retire_busy = 3;
  assert(ax_storage_transfer(&scope) == AX_OK && waits == 3 && loads == unloads);
  assert(ax_storage_create(&scope, 128) == AX_E_NO_SPACE && loads == unloads);
  assert(ax_storage_session(&scope, 0, 0) == AX_OK && loads == unloads);
  struct ax_boot_cold_context cold = {0};
  struct ax_diagnostic_context context = {0};
  assert(ax_platform_archive_context(&scope, &cold, &context) == AX_OK);
  assert(loads == unloads + 1 && active_archive);
  assert(ax_storage_transfer(&scope) == AX_E_BUSY);
  assert(ax_maintenance_scope_end(&scope) == AX_E_BUSY);
  assert(ax_maintenance_scope_end(&other) == AX_OK);
  assert(ax_maintenance_source_end() == AX_E_BUSY);
  assert(ax_platform_archive_end(0) == AX_E_HANDLE);
  archive_busy = 2;
  for (unsigned i = 0; i < 2; ++i) {
    assert(ax_platform_archive_end(&context) == AX_E_BUSY && context.context == &scope);
    assert(loads == unloads + 1 && active_archive);
  }
  retire_busy = 2;
  assert(ax_platform_archive_end(&context) == AX_E_IO && !context.context);
  assert(waits == 5 && loads == unloads);
  assert(ax_maintenance_scope_end(&scope) == AX_OK);
  assert(ax_maintenance_source_end() == AX_OK);
  assert(ax_storage_transfer(&scope) == AX_E_UNAVAILABLE);
  assert(ax_maintenance_source_bind(&boot) == AX_OK);
  assert(ax_storage_transfer(&scope) == AX_OK && loads == unloads);
  assert(ax_maintenance_source_end() == AX_OK);
  return 0;
}
