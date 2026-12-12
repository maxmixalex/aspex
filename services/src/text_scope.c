#include "system_services.h"
#include "text19148.h"
#include <stddef.h>

struct text_call {
  /* backend.context points to this first member for existing glyph callbacks. */
  struct ax_text19148_context target;
  struct ax_service_scope* scope;
  ax_status (*begin)(void*);
};

static ax_status begin(void* opaque) {
  struct text_call* call = opaque;
  if (!ax_resource_scope(call->scope))
    return AX_E_HANDLE;
  if (call->scope->child_scopes)
    return AX_E_BUSY;
  call->target.surface = ax_services_graphics_surface(call->scope);
  if (!call->target.surface)
    return AX_E_UNAVAILABLE;
  return call->begin(&call->target);
}

static ax_status prepare(void* context, struct text_call* call) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_HANDLE;
  ax_status status = ax_text19148_target(&call->target, NULL);
  if (status != AX_OK)
    return status;
  call->scope = scope;
  call->begin = call->target.backend.begin;
  call->target.backend.begin = begin;
  return AX_OK;
}

static ax_status font_info(void* context, ax_u32 font, struct ax_text_font_info* output) {
  struct text_call call;
  ax_status status = prepare(context, &call);
  return status == AX_OK ? ax_text_font_info(&call.target.backend, font, output) : status;
}

static ax_status measure(void* context, const char* text, ax_u32 bytes,
                         const struct ax_text_style* style, ax_u32 width,
                         struct ax_text_metrics* output) {
  struct text_call call;
  ax_status status = prepare(context, &call);
  return status == AX_OK ? ax_text_measure(&call.target.backend, text, bytes, style, width, output)
                         : status;
}

static ax_status draw(void* context, const char* text, ax_u32 bytes,
                      const struct ax_text_style* style, const struct ax_text_rect* rect,
                      struct ax_text_metrics* output) {
  struct text_call call;
  ax_status status = prepare(context, &call);
  return status == AX_OK ? ax_text_draw(&call.target.backend, text, bytes, style, rect, output)
                         : status;
}

static ax_status current_language(void* context, struct ax_text_language_info* output) {
  if (!output || output->size < sizeof(*output))
    return AX_E_ARGUMENT;
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_HANDLE;
  if (scope->child_scopes)
    return AX_E_BUSY;
  ax_u32 id = 0;
  ax_status status = ax_services_stock_language(scope, &id);
  if (status)
    return status;
  if (!id || id > 7u)
    return AX_E_UNAVAILABLE;
  static const char tags[7][8] = {"en", "zh-Hans", "fr", "de", "es", "nl", "it"};
  struct ax_text_language_info result = {.size = sizeof(result)};
  for (ax_u32 i = 0; i < sizeof(result.tag); ++i)
    result.tag[i] = tags[id - 1u][i];
  *output = result;
  return AX_OK;
}

const struct ax_text_service ax_scoped_text = {
    sizeof(struct ax_text_service), AX_TEXT_VERSION, font_info, measure, draw, current_language};
