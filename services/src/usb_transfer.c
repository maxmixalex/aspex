#include "ax_transfer.h"
#include "stock_services.h"
#include "ax_exchange.h"
#include "ax_usb_msc.h"
#include "aspex_text.h"
#include "ax_storage_view.h"
#if defined(ASPEX_MAINTENANCE_MODULE)
#include "maintenance_imports.h"
#endif

#if !defined(ASPEX_SPLIT_MAINTENANCE) || defined(ASPEX_MAINTENANCE_MODULE)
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
/* The archive/recovery entry can run without a Shell module. Its small
 * resident fallback uses no original font/pager calls during USB ownership.
 * The complete bilingual renderer belongs to the unloadable Shell. */
static void draw_view(void* surface, const struct ax_storage_presenter* presenter, ax_u32 phase,
                      ax_u32 flags, ax_u32 read_kib, ax_u32 written_kib) {
  struct ax_storage_view view = {sizeof(view), phase, flags, read_kib, written_kib};
  if (presenter) {
    presenter->draw(presenter->context, &view);
    return;
  }
  clear_surface(surface);
  text(surface, 8, 8, "Aspex storage");
  if (phase == AX_STORAGE_VIEW_USB) {
    text(surface, 8, 32, flags & AX_STORAGE_VIEW_CONNECTED ? "USB connected" : "Connect USB cable");
    text(surface, 8, 50,
         flags & AX_STORAGE_VIEW_ERROR   ? "Transfer error; check host"
         : flags & AX_STORAGE_VIEW_DIRTY ? "Repair disk on computer"
                                         : "Eject disk on computer");
    text(surface, 8, 72, "Read / write KiB");
    number(surface, 8, 90, read_kib);
    number(surface, 140, 90, written_kib);
    text(surface, 8, 114, "F6 Exit");
  } else if (phase == AX_STORAGE_VIEW_CONFIRM) {
    text(surface, 8, 32, "Unsaved files may be lost.");
    text(surface, 8, 50, "Disk check required.");
    text(surface, 8, 94, "F1 Resume");
    text(surface, 8, 114, "F6 Stop");
  } else {
    text(surface, 8, 32, phase == AX_STORAGE_VIEW_CREATE ? "Creating disk" : "Finishing transfer");
    text(surface, 8, 52, "Keep power on.");
  }
}
#endif
#if !defined(ASPEX_MAINTENANCE_MODULE)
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
#endif
#if !defined(ASPEX_SPLIT_MAINTENANCE) || defined(ASPEX_MAINTENANCE_MODULE)
static ax_status storage_create(void* context, ax_u32 sectors,
                                const struct ax_storage_presenter* presenter) {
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
    draw_view(surface, presenter, AX_STORAGE_VIEW_CREATE, AX_STORAGE_VIEW_FULL, sectors / 2u, 0);
  }
  ax_status result = ax_exchange_stock_open(sectors, &volume);
  if (result == AX_OK) {
    scope->path_volume = volume;
    result = ax_exchange_prepare_primary(volume);
  }
  ax_app_managed_redraw(scope);
  return result;
}
static ax_status storage_transfer(void* context, const struct ax_storage_presenter* presenter) {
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
      draw_view(surface, presenter, AX_STORAGE_VIEW_FINISH, AX_STORAGE_VIEW_FULL, 0, 0);
    }
    if (saw_connection && !status.connected && !status.ejected && !confirmation && !stopping) {
      confirmation = 1;
      draw_view(surface, presenter, AX_STORAGE_VIEW_CONFIRM,
                AX_STORAGE_VIEW_FULL | AX_STORAGE_VIEW_DISCONNECTED, 0, 0);
    }
    if (stopping) {
      result = ax_usb_msc_stop((ax_u32)force);
      if (result != AX_EXCHANGE_E_BUSY)
        break;
    }
    if (!confirmation && !stopping &&
        (first_frame || status.connected != previous.connected ||
         status.ejected != previous.ejected ||
         status.read_sectors / 2u != previous.read_sectors / 2u ||
         status.written_sectors / 2u != previous.written_sectors / 2u ||
         status.last_error != previous.last_error)) {
      ax_u32 flags =
          (first_frame || status.connected != previous.connected ||
                   status.ejected != previous.ejected || status.last_error != previous.last_error
               ? AX_STORAGE_VIEW_FULL
               : 0) |
          (status.connected ? AX_STORAGE_VIEW_CONNECTED : 0) |
          (status.last_error ? AX_STORAGE_VIEW_ERROR : 0) |
          (volume_status.dirty ? AX_STORAGE_VIEW_DIRTY : 0) |
          (status.read_sectors / 2u != previous.read_sectors / 2u ? AX_STORAGE_VIEW_READ : 0) |
          (status.written_sectors / 2u != previous.written_sectors / 2u ? AX_STORAGE_VIEW_WRITTEN
                                                                        : 0);
      draw_view(surface, presenter, AX_STORAGE_VIEW_USB, flags, status.read_sectors / 2u,
                status.written_sectors / 2u);
      previous = status;
      first_frame = 0;
    }
    ax_u32 key = ax_services.key_wait(100);
    if (stopping) {
      if (!force && (key == AX_KEY_F6 || key == AX_KEY_ON_C)) {
        stopping = 0;
        confirmation = 1;
        draw_view(surface, presenter, AX_STORAGE_VIEW_CONFIRM, AX_STORAGE_VIEW_FULL, 0, 0);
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
        draw_view(surface, presenter, AX_STORAGE_VIEW_FINISH, AX_STORAGE_VIEW_FULL, 0, 0);
      }
    } else if (key == AX_KEY_F6 || key == AX_KEY_ON_C) {
      /* Before any host command, normal stop safely cancels an unused mode.
       * An active host session always asks before interrupting writes. */
      result = ax_usb_msc_stop(0);
      if (result != AX_EXCHANGE_E_BUSY)
        break;
      confirmation = 1;
      draw_view(surface, presenter, AX_STORAGE_VIEW_CONFIRM, AX_STORAGE_VIEW_FULL, 0, 0);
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

ax_status ax_storage_create(void* context, ax_u32 sectors) {
  return storage_create(context, sectors, 0);
}
ax_status ax_storage_transfer(void* context) {
  return storage_transfer(context, 0);
}
ax_status ax_storage_session(void* context, ax_u32 sectors,
                             const struct ax_storage_presenter* presenter) {
  if (!presenter || presenter->size < sizeof(*presenter) || !presenter->draw)
    return AX_E_ARGUMENT;
  return sectors ? storage_create(context, sectors, presenter)
                 : storage_transfer(context, presenter);
}
#endif

#if !defined(ASPEX_MAINTENANCE_MODULE)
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
#endif
