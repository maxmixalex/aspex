#include "ax_loader.h"
#include <assert.h>

static unsigned kind, bad_register, bad_stack;
static int app_status;
static ax_status negotiate(ax_u32 major, ax_u32 minor, ax_u32 revision, ax_u32 capabilities) {
  assert(major == 1 && minor == 8 && revision == AX_REV19148 && !capabilities);
  return AX_OK;
}
int32_t axl_native_call(uintptr_t address, const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* output, uintptr_t stack, struct axl_trace* trace) {
  assert(address && api && call && stack);
  output->kind = kind;
  output->value.input = "1/2";
  trace->expected_sp = stack;
  trace->returned_sp = stack + bad_stack;
  trace->after[3] = bad_register;
  return app_status;
}
int main(void) {
  uint32_t stack[12] = {0x5A17C0DEu, 0xA6E83F21u};
  stack[10] = 0x5A17C0DEu;
  stack[11] = 0xA6E83F21u;
  struct axl_image image = {.h = {.abi = 0x10008u, .entry_kind = AXL_ENTRY_GUI},
                            .base = (uint8_t*)stack,
                            .stack_bottom = (uint8_t*)&stack[2],
                            .stack_top = (uint8_t*)&stack[8],
                            .loaded = 0x36444C41u};
  struct ax_api api = {.negotiate = negotiate};
  const struct ax_call call = {0};
  struct ax_result result;
  struct axl_trace trace;
  kind = AX_RESULT_HOME_INPUT;
  assert(axl_invoke(&image, &api, &call, &result, &trace) == AXL_E_RETURN);
  api.capabilities = AX_CAP_HOME_INPUT;
#if defined(ASPEX_EXPERIMENTAL_HOME_INPUT)
  assert(axl_invoke(&image, &api, &call, &result, &trace) == AXL_OK);
#else
  assert(axl_invoke(&image, &api, &call, &result, &trace) == AXL_E_RETURN);
#endif
  bad_register = 1;
  assert(axl_invoke(&image, &api, &call, &result, &trace) == AXL_E_RETURN);
  bad_register = 0;
  bad_stack = 4;
  assert(axl_invoke(&image, &api, &call, &result, &trace) == AXL_E_RETURN);
  bad_stack = 0;
  app_status = AX_E_IO;
  assert(axl_invoke(&image, &api, &call, &result, &trace) == AXL_E_APP);
  app_status = 0;
  kind = 999;
  assert(axl_invoke(&image, &api, &call, &result, &trace) == AXL_E_RETURN);
  kind = AX_RESULT_U32;
  assert(axl_invoke(&image, &api, &call, &result, &trace) == AXL_OK);
  kind = AX_RESULT_OBJECT;
  assert(axl_invoke(&image, &api, &call, &result, &trace) == AXL_OK);
  return 0;
}
