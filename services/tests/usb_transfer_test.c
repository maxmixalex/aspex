#include "ax_transfer.h"
#include "ax_storage_view.h"
#include "ax_usb_msc.h"
#include "stock_services.h"
#include <assert.h>
#include <stdio.h>

/* Real foreground transfer state machine; USB/stock hardware are explicit
 * fixtures. No interrupt callback is allowed to borrow the Shell presenter. */
static struct ax_service_scope scope;
static unsigned char surface, volume;
static unsigned started, stopped, redraws, draws, polls, keys_used, stop_used;
static int active;
static ax_status volume_result, start_result, create_allowed;
static ax_u32 dirty;
static struct ax_usb_msc_status states[8];
static ax_u32 keys[8], stop_force[8];
static ax_status stop_result[8];
static struct ax_storage_view views[16];

static struct ax_exchange* exchange(void) {
  return (struct ax_exchange*)&volume;
}
struct ax_service_scope* ax_resource_scope(void* context) {
  return context == &scope ? &scope : 0;
}
ax_status ax_exchange_scope_volume(struct ax_service_scope* current, struct ax_exchange** out) {
  assert(current == &scope);
  *out = exchange();
  return volume_result;
}
ax_status ax_exchange_get_status(struct ax_exchange* current, struct ax_exchange_status* out) {
  assert(current == exchange());
  *out = (struct ax_exchange_status){.sector_count = 65536, .dirty = dirty};
  return AX_OK;
}
void* ax_app_managed_surface(void* context) {
  assert(context == &scope);
  return &surface;
}
ax_status ax_app_managed_redraw(void* context) {
  assert(context == &scope && !active);
  ++redraws;
  return AX_OK;
}
ax_status ax_usb_msc_start(struct ax_exchange* current) {
  assert(current == exchange() && !active);
  ++started;
  active = start_result == AX_OK;
  return start_result;
}
void ax_usb_msc_status(struct ax_usb_msc_status* out) {
  assert(active && polls < 8u);
  *out = states[polls++];
}
ax_status ax_usb_msc_stop(ax_u32 force) {
  assert(active && stop_used < 8u && force == stop_force[stop_used]);
  ax_status result = stop_result[stop_used++];
  if (result != AX_EXCHANGE_E_BUSY) {
    active = 0;
    ++stopped;
  }
  return result;
}
static ax_u32 wait_key(ax_u32 timeout) {
  assert(timeout == 100u && active && keys_used < 8u);
  return keys[keys_used++];
}
static void pixel(void* target, ax_i32 x, ax_i32 y, ax_u32 shade) {
  assert(target == &surface && x >= 0 && x < 256 && y >= 0 && y < 127 && shade <= 7);
}
static void line(void* target, ax_i32 x1, ax_i32 y1, ax_i32 x2, ax_i32 y2, ax_u32 shade) {
  pixel(target, x1, y1, shade);
  pixel(target, x2, y2, shade);
}
const struct ax_api ax_services = {.pixel = pixel, .line = line, .key_wait = wait_key};
ax_status ax_services_volume_creation_check(struct ax_service_scope* current) {
  assert(current == &scope);
  return create_allowed;
}
ax_status ax_exchange_stock_open(ax_u32 sectors, struct ax_exchange** out) {
  assert(sectors == 65536u && !active);
  *out = exchange();
  return AX_OK;
}
ax_status ax_exchange_prepare_primary(struct ax_exchange* current) {
  assert(current == exchange() && !active);
  return AX_OK;
}
static void draw(void* context, const struct ax_storage_view* view) {
  assert(context == &scope && view && view->size == sizeof(*view) && draws < 16u);
  assert(view->phase == AX_STORAGE_VIEW_CREATE || active);
  views[draws++] = *view;
}
static const struct ax_storage_presenter presenter = {sizeof(presenter), &scope, draw};
static void reset(void) {
  assert(!active);
  scope = (struct ax_service_scope){0};
  started = stopped = redraws = draws = polls = keys_used = stop_used = 0;
  volume_result = start_result = create_allowed = AX_OK;
  dirty = 0;
  for (unsigned i = 0; i < 8u; ++i) {
    states[i] = (struct ax_usb_msc_status){.active = 1, .connected = 1};
    keys[i] = AX_KEY_NONE;
    stop_force[i] = 0;
    stop_result[i] = AX_OK;
  }
}
int main(void) {
  reset();
  assert(ax_storage_session(&scope, 0, 0) == AX_E_ARGUMENT && !started);
  struct ax_storage_presenter invalid = presenter;
  invalid.size--;
  assert(ax_storage_session(&scope, 0, &invalid) == AX_E_ARGUMENT && !started);
  invalid = presenter;
  invalid.draw = 0;
  assert(ax_storage_session(&scope, 0, &invalid) == AX_E_ARGUMENT && !started);
  scope.child_scopes = 1;
  assert(ax_storage_session(&scope, 0, &presenter) == AX_E_BUSY && !started && !draws);
  scope.child_scopes = 0;
  start_result = AX_E_RESOURCE;
  assert(ax_storage_session(&scope, 0, &presenter) == AX_E_RESOURCE && !draws && redraws == 1);

  reset();
  states[1].read_sectors = 1; /* No displayed KiB changes; do not redraw. */
  states[2].read_sectors = 2;
  states[3].read_sectors = 2;
  states[3].written_sectors = 2;
  states[4].ejected = 1;
  assert(ax_storage_session(&scope, 0, &presenter) == AX_OK);
  assert(started == 1 && stopped == 1 && redraws == 1 && draws == 4 && keys_used == 4);
  assert((views[0].flags & AX_STORAGE_VIEW_FULL) && views[0].phase == AX_STORAGE_VIEW_USB);
  assert(views[1].flags == (AX_STORAGE_VIEW_CONNECTED | AX_STORAGE_VIEW_READ) &&
         views[1].read_kib == 1);
  assert(views[2].flags == (AX_STORAGE_VIEW_CONNECTED | AX_STORAGE_VIEW_WRITTEN) &&
         views[2].written_kib == 1);
  assert(views[3].phase == AX_STORAGE_VIEW_FINISH);

  reset();
  keys[0] = AX_KEY_F6;
  keys[1] = AX_KEY_F1;
  keys[2] = keys[3] = AX_KEY_F6;
  stop_result[0] = stop_result[1] = stop_result[2] = AX_EXCHANGE_E_BUSY;
  stop_force[2] = stop_force[3] = 1;
  dirty = 1;
  assert(ax_storage_session(&scope, 0, &presenter) == AX_E_DIRTY);
  assert(started == 1 && stopped == 1 && stop_used == 4 && redraws == 1);
  assert(views[1].phase == AX_STORAGE_VIEW_CONFIRM && views[2].phase == AX_STORAGE_VIEW_USB &&
         (views[2].flags & AX_STORAGE_VIEW_FULL));
  assert(views[draws - 1].phase == AX_STORAGE_VIEW_FINISH);

  reset();
  states[1].connected = states[2].connected = 0;
  keys[1] = AX_KEY_F6;
  stop_force[0] = 1;
  stop_result[0] = AX_E_IO;
  assert(ax_storage_session(&scope, 0, &presenter) == AX_E_IO && redraws == 1);
  assert(views[1].phase == AX_STORAGE_VIEW_CONFIRM &&
         (views[1].flags & AX_STORAGE_VIEW_DISCONNECTED));
  assert(stopped == 1 && !active);

  reset();
  volume_result = AX_EXCHANGE_E_NOT_FOUND;
  create_allowed = AX_E_NO_SPACE;
  assert(ax_storage_session(&scope, 65536, &presenter) == AX_E_NO_SPACE && !draws);
  create_allowed = AX_OK;
  assert(ax_storage_session(&scope, 65536, &presenter) == AX_OK && draws == 1 && !started);
  assert(views[0].phase == AX_STORAGE_VIEW_CREATE && views[0].read_kib == 32768);
  assert(redraws == 1);
  puts("Synchronous storage presentation, admission, eject/cancel/unplug drain: PASS");
  return 0;
}
