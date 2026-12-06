#include "internal.h"

static const uint16_t run_name[] = {'A', 'S', 'P', 'E', 'X', 0};
static const uint16_t ctl_name[] = {'A', 'S', 'P', 'E', 'X', 'C', 'T', 'L', 0};
static const uint16_t put_name[] = {'A', 'S', 'P', 'E', 'X', 'P', 'U', 'T', 0};
static const uint16_t rt_name[] = {'A', 'S', 'P', 'E', 'X', 'R', 'T', 0};
static const struct ax_boot_gateway gateways[] = {
    {{run_name, aspex_command_entry, 0, 0x70303, 0, 1, 0, 0, 0x6000B}, AX_BOOT_RUN},
    {{ctl_name, aspex_command_entry, 0, 0x30202, 0, 1, 0, 0, 0x6000B}, AX_BOOT_CONTROL},
    {{put_name, aspex_command_entry, 0, 0x30202, 0, 1, 0, 0, 0x6000B}, AX_BOOT_PUT},
    {{rt_name, aspex_command_entry, 0, 0x70303, 0, 1, 0, 0, 0x6000B}, 4}};
static const struct ax_boot_descriptor* lookup(const uint16_t* s) {
  for (uint32_t j = 0; j < sizeof(gateways) / sizeof(gateways[0]); j++) {
    const uint16_t* n = gateways[j].descriptor.name;
    for (uint32_t i = 0; i < 16 && s[i] == n[i]; i++)
      if (!n[i])
        return &gateways[j].descriptor;
  }
  return 0;
}
const struct ax_boot_descriptor* aspex_identifier_lookup(const uint8_t* id) {
  const struct ax_boot_descriptor* p = lookup((const uint16_t*)(id + 8 + 2 * id[3]));
  return p ? p : original_identifier_prologue(id);
}
const struct ax_boot_descriptor* aspex_rebind_lookup(const uint16_t* s) {
  const struct ax_boot_descriptor* p = lookup(s);
  return p ? p : original_rebind_prologue(s);
}
int32_t ax_boot_read_u31(const void* value, uint32_t* out) {
  _Alignas(8) uint32_t pair[2] = {0, 0};
  if (!((int (*)(const void*, uint32_t*, uint32_t))0x137005u)(value, pair, 0) || pair[1] ||
      pair[0] > 0x7FFFFFFFu)
    return AX_BOOT_E_ARGUMENT;
  *out = pair[0];
  return AX_BOOT_OK;
}
__attribute__((noinline)) void* aspex_command(const struct ax_boot_descriptor* self, void** argv,
                                              uint32_t argc) {
  const struct ax_boot_gateway* gateway = (const struct ax_boot_gateway*)self;
  if (gateway->kind == 4) {
    uint32_t op, offset, result = 0;
    if (argc != 3 || ax_boot_read_u31(argv[0], &op) || ax_boot_read_u31(argv[1], &offset) ||
        ax_boot_manage(op, offset, argv[2], &result))
      return (void*)0x3E0134u;
    return ((void* (*)(uint32_t, uint32_t))0x1360BBu)(result, 0);
  }
  const struct ax_boot_request request = {
      AX_BOOT_COMMAND, gateway->kind, argc, 0, argv, 0, self, 0};
  /* The versioned bridge returns either an object address or an integer status
   * according to request.kind; this command path returns the stock object. */
  // NOLINTNEXTLINE(performance-no-int-to-ptr)
  return (void*)ax_boot_dispatch(&request);
}
uintptr_t ax_boot_catalog_activate(void* app, uint32_t app_id) {
  const struct ax_boot_request request = {AX_BOOT_APP_ACTIVATE, 0, 0, app_id, 0, app, 0, 0};
  return ax_boot_dispatch(&request);
}
uintptr_t ax_boot_catalog_manage(void* app, uint32_t app_id, uint32_t op) {
  const struct ax_boot_request request = {AX_BOOT_APP_MANAGE, op, 0, app_id, 0, app, 0, 0};
  return ax_boot_dispatch(&request);
}
uintptr_t ax_boot_catalog_export(void* app, uint32_t app_id, void** output) {
  if (!output)
    return (uintptr_t)AX_BOOT_E_ARGUMENT;
  *output = 0;
  const struct ax_boot_request request = {AX_BOOT_APP_EXPORT, 0, 1, app_id, output, app, 0, 0};
  return ax_boot_dispatch(&request);
}
uintptr_t ax_boot_catalog_receive(void* existing, uint32_t app_id, const void* typed_body,
                                  uint32_t bytes) {
  if (!typed_body || !bytes || !app_id)
    return (uintptr_t)AX_BOOT_E_ARGUMENT;
  void* borrowed = (void*)typed_body;
  const struct ax_boot_request request = {AX_BOOT_APP_RECEIVE, bytes,    1, app_id,
                                          &borrowed,           existing, 0, 0};
  return ax_boot_dispatch(&request);
}
