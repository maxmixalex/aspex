#include "ax_transfer.h"
#include "stock_services.h"
#include "ax_exchange.h"
#include "ax_usb_msc.h"
#include "aspex_text.h"

static void clear_surface(void* surface) {
  for (ax_i32 y = 0; y < 127; ++y)
    ax_services.line(surface, 0, y, 255, y, 0);
}
static void text(void* surface, ax_i32 x, ax_i32 y, const char* value) {
  aspex_draw_text(&ax_services, surface, x, y, value, 7);
}
static void number(void* surface, ax_i32 x, ax_i32 y, ax_u32 value) {
  char digits[11] = {0};
  ax_u32 index = 10;
  do {
    digits[--index] = (char)('0' + value % 10u);
    value /= 10u;
  } while (value);
  text(surface, x, y, digits + index);
}
static void draw_status(void* surface, const struct ax_usb_msc_status* status, ax_u32 recovery) {
  clear_surface(surface);
  text(surface, 61, 8, "ASPEX USB TRANSFER");
  ax_services.line(surface, 8, 22, 247, 22, 7);
  text(surface, 10, 33,
       status->ejected     ? "FINISHING SAFE EJECT"
       : status->connected ? "CONNECTED TO COMPUTER"
                           : "CONNECT A USB CABLE");
  text(surface, 10, 49, "COPY AXF FILES TO ANY FOLDER");
  text(surface, 10, 66, "READ KB");
  number(surface, 112, 66, status->read_sectors / 2u);
  text(surface, 10, 81, "WRITTEN KB");
  number(surface, 112, 81, status->written_sectors / 2u);
  text(surface, 10, 97,
       status->last_error ? "TRANSFER ERROR  CHECK COMPUTER"
       : recovery         ? "CHECK AND REPAIR VOLUME ON PC"
                          : "EJECT DISK ON PC TO FINISH");
  text(surface, 10, 114, "F6 EXIT");
}
static void draw_confirmation(void* surface, int disconnected) {
  clear_surface(surface);
  text(surface, 22, 12, disconnected ? "USB CABLE DISCONNECTED" : "STOP WITHOUT SAFE EJECT");
  ax_services.line(surface, 8, 27, 247, 27, 7);
  text(surface, 16, 42, "UNFINISHED FILES MAY BE LOST");
  text(surface, 16, 58, "VOLUME WILL NEED CHECKING");
  text(surface, 16, 85, "F1 CONTINUE USB MODE");
  text(surface, 16, 108, "F6 STOP AND RETURN");
}
ax_status ax_storage_status(void* context, struct ax_storage_status* output) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope || !output)
    return AX_E_ARGUMENT;
  *output = (struct ax_storage_status){0};
  struct ax_exchange* volume;
  ax_status result = ax_exchange_scope_volume(scope, &volume);
  if (result != AX_OK)
    return result;
  struct ax_exchange_status status;
  result = ax_exchange_get_status(volume, &status);
  if (result == AX_OK) {
    output->sectors = status.sector_count;
    output->free_sectors = status.free_sectors;
    output->dirty = status.dirty;
    output->host_owned =
        status.owner == AX_EXCHANGE_OWNER_HOST || status.owner == AX_EXCHANGE_OWNER_EJECTED;
  }
  return result;
}
ax_status ax_storage_create(void* context, ax_u32 sectors) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_ARGUMENT;
  if (scope->path_parent || scope->files || scope->directories || scope->child_scopes)
    return AX_E_BUSY;
  if (!sectors)
    sectors = AX_EXCHANGE_DEFAULT_SECTORS;
  if (sectors < 128 || sectors > (0x7fffffffu - AX_EXCHANGE_HEADER_BYTES) / 512u)
    return AX_E_RANGE;
  struct ax_exchange* volume;
  ax_status existing = ax_exchange_scope_volume(scope, &volume);
  if (existing == AX_OK)
    return AX_E_EXISTS;
  if (existing != AX_EXCHANGE_E_NOT_FOUND)
    return existing;
  ax_status permitted = ax_services_volume_creation_check(scope);
  if (permitted != AX_OK)
    return permitted;
  void* surface = ax_app_managed_surface(scope);
  if (surface) {
    clear_surface(surface);
    text(surface, 40, 32, "PREPARING ASPEX FILESYSTEM");
    text(surface, 40, 57, "KEEP THE CALCULATOR ON");
    text(surface, 40, 82, "ALLOCATING KB");
    number(surface, 160, 82, sectors / 2u);
  }
  ax_status result = ax_exchange_stock_open(sectors, &volume);
  if (result == AX_OK) {
    scope->path_volume = volume;
    result = ax_exchange_prepare_primary(volume);
  }
  ax_app_managed_redraw(scope);
  return result;
}
ax_status ax_storage_transfer(void* context) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_ARGUMENT;
  /* Includes cleanup-only transient tokens whose underlying FAT stream has
   * already closed. Their pathname must not outlive a host ownership change. */
  if (scope->files || scope->directories || scope->child_scopes)
    return AX_E_BUSY;
  struct ax_exchange* volume;
  ax_status result = ax_exchange_scope_volume(scope, &volume);
  if (result != AX_OK)
    return result;
  struct ax_exchange_status volume_status;
  result = ax_exchange_get_status(volume, &volume_status);
  if (result != AX_OK)
    return result;
  void* surface = ax_app_managed_surface(scope);
  if (!surface)
    return AX_E_UNAVAILABLE;
  result = ax_usb_msc_start(volume);
  if (result != AX_OK) {
    ax_app_managed_redraw(scope);
    return result;
  }
  struct ax_usb_msc_status previous = {0};
  int first_frame = 1;
  int confirmation = 0;
  int saw_connection = 0;
  int force = 0;
  int stopping = 0;
  for (;;) {
    struct ax_usb_msc_status status;
    ax_usb_msc_status(&status);
    if (status.connected)
      saw_connection = 1;
    if (status.ejected && !stopping && !confirmation) {
      stopping = 1;
      force = 0;
    }
    if (saw_connection && !status.connected && !status.ejected && !confirmation && !stopping) {
      confirmation = 1;
      draw_confirmation(surface, 1);
    }
    if (stopping) {
      result = ax_usb_msc_stop((ax_u32)force);
      if (result != AX_EXCHANGE_E_BUSY)
        break;
    }
    if (!confirmation &&
        (first_frame || status.connected != previous.connected ||
         status.ejected != previous.ejected || status.read_sectors != previous.read_sectors ||
         status.written_sectors != previous.written_sectors ||
         status.last_error != previous.last_error)) {
      draw_status(surface, &status, volume_status.dirty);
      previous = status;
      first_frame = 0;
    }
    ax_u32 key = ax_services.key_wait(100);
    if (stopping) {
      if (!force && (key == AX_KEY_F6 || key == AX_KEY_ON_C)) {
        stopping = 0;
        confirmation = 1;
        draw_confirmation(surface, 0);
      }
      continue;
    }
    if (confirmation) {
      if (key == AX_KEY_F1) {
        confirmation = 0;
        saw_connection = status.connected != 0;
        first_frame = 1;
      } else if (key == AX_KEY_F6) {
        force = 1;
        stopping = 1;
        confirmation = 0;
        clear_surface(surface);
        text(surface, 37, 51, "STOPPING USB TRANSFERS");
        text(surface, 37, 72, "KEEP THE CALCULATOR ON");
      }
    } else if (key == AX_KEY_F6 || key == AX_KEY_ON_C) {
      /* Before any host command, normal stop safely cancels an unused mode.
       * An active host session always asks before interrupting writes. */
      result = ax_usb_msc_stop(0);
      if (result != AX_EXCHANGE_E_BUSY)
        break;
      confirmation = 1;
      draw_confirmation(surface, 0);
    }
  }
  /* stop only returns a terminal status after restoring HID and detaching
   * every Runtime callback. No return path above frees a live USB session. */
  ax_app_managed_redraw(scope);
  if (result != AX_OK)
    return result;
  result = ax_exchange_get_status(volume, &volume_status);
  if (result != AX_OK)
    return result;
  return volume_status.dirty ? AX_E_DIRTY : AX_OK;
}

ax_status ax_storage_resize(void* context, ax_u32 sectors) {
  struct ax_service_scope* scope = ax_resource_scope(context);
  if (!scope)
    return AX_E_ARGUMENT;
  if (scope->path_parent)
    return AX_E_BUSY;
  struct ax_exchange* volume;
  ax_status result = ax_exchange_scope_volume(scope, &volume);
  if (result)
    return result;
  result = ax_exchange_stock_resize(&volume, sectors);
  scope->path_volume = volume;
  return result;
}
ax_status ax_storage_original_space(void* context, struct ax_storage_space* output) {
  if (!ax_resource_scope(context) || !output)
    return AX_E_ARGUMENT;
  *output = (struct ax_storage_space){0};
  struct ax_exchange_stock_space space;
  ax_status result = ax_exchange_stock_space(&space);
  if (result)
    return result;
  if (space.total_sectors > 0xffffffffu / space.bytes_per_sector)
    return AX_E_RANGE;
  output->total_bytes = space.total_sectors * space.bytes_per_sector;
  output->free_bytes = space.free_bytes;
  output->allocation_unit = space.bytes_per_sector * space.sectors_per_cluster;
  return AX_OK;
}
