#include "aspex_sdk.h"
#include "aspex_text.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Independent SDK application; Apps Catalog remains the application launcher. */
static const struct ax_api* services;
static void* screen;
static void line(ax_i32 y, const char* text) {
  aspex_draw_text(services, screen, 6, y, text, 7);
}
static void clear(void) {
  for (ax_i32 y = 0; y < 127; ++y)
    services->line(screen, 0, y, 255, y, 0);
}
static ax_u32 key(void) {
  ax_u32 value;
  do {
    value = services->key_wait(100);
  } while (value == AX_KEY_NONE || value == AX_KEY_INTERNAL);
  return value;
}
static char* number(char* out, ax_u32 value) {
  char reverse[10];
  ax_u32 count = 0;
  do {
    reverse[count++] = (char)('0' + value % 10);
    value /= 10;
  } while (value);
  while (count)
    *out++ = reverse[--count];
  *out = 0;
  return out;
}
static void field(ax_i32 y, const char* label, ax_u32 value) {
  char text[42];
  ax_u32 used = 0;
  while (*label && used < 28)
    text[used++] = *label++;
  number(text + used, value);
  line(y, text);
}
static void version(ax_i32 y, const char* label, ax_u32 value, int abi) {
  char text[42];
  ax_u32 used = 0;
  while (*label && used < 24)
    text[used++] = *label++;
  char* at = number(text + used, value >> 16);
  *at++ = '.';
  at = number(at, abi ? value & 65535u : (value >> 8) & 255u);
  if (!abi) {
    *at++ = '.';
    number(at, value & 255u);
  }
  line(y, text);
}
static void short_line(ax_i32 y, const char* text) {
  char shown[40];
  ax_u32 index = 0;
  /* Every caller supplies a terminated string. The analyzer forgets the
   * owned path's terminator across the const directory-service callback. */
  // NOLINTNEXTLINE(clang-analyzer-security.ArrayBound)
  while (index < sizeof(shown) - 1 && text[index]) {
    shown[index] = text[index];
    ++index;
  }
  shown[index] = 0;
  line(y, shown);
}
static const char* error_message(ax_status status) {
  switch (status) {
  case AX_E_RESOURCE:
    return "NOT ENOUGH FREE MEMORY";
  case AX_E_NO_SPACE:
    return "DISK FULL - FREE SOME SPACE";
  case AX_E_NOT_FOUND:
    return "FILE OR VOLUME NOT FOUND";
  case AX_E_BUSY:
    return "CLOSE FILES AND EJECT USB FIRST";
  case AX_E_DIRTY:
    return "CHECK AND REPAIR DISK ON PC";
  case AX_E_READ_ONLY:
    return "FILE OR VOLUME IS READ ONLY";
  case AX_E_EXISTS:
    return "ALREADY EXISTS - DATA RETAINED";
  case AX_E_TYPE:
    return "INVALID OR INCOMPATIBLE PACKAGE";
  case AX_E_UNAVAILABLE:
  case AX_E_ABI:
    return "COMPATIBLE RUNTIME REQUIRED";
  case AX_E_RANGE:
    return "NAME OR FILE EXCEEDS FORMAT LIMIT";
  default:
    return "OPERATION COULD NOT BE COMPLETED";
  }
}
static void back(void) {
  ax_u32 value;
  do {
    value = key();
  } while (value != AX_KEY_F6 && value != AX_KEY_ON_C);
}
static void dismiss(const char* title, ax_status status, ax_i32 detail) {
  clear();
  line(8, title);
  if (status) {
    line(31, error_message(status));
    field(52, "ERROR ", (ax_u32)-status);
  }
  if (detail)
    field(68, "DETAIL ", (ax_u32)-detail);
  line(108, "F6 OR ON TO RETURN");
  back();
}
static int confirm(const char* title, const char* description) {
  clear();
  line(12, title);
  short_line(42, description);
  line(106, "F1 CONFIRM    F6 CANCEL");
  for (;;) {
    ax_u32 value = key();
    if (value == AX_KEY_F1)
      return 1;
    if (value == AX_KEY_F6 || value == AX_KEY_ON_C)
      return 0;
  }
}
static char upper(char value) {
  return value >= 'a' && value <= 'z' ? (char)(value - 'a' + 'A') : value;
}
static int suffix(const char* name, const char* extension) {
  size_t length = strlen(name), bytes = strlen(extension);
  if (length < bytes)
    return 0;
  name += length - bytes;
  while (*extension)
    if (upper(*name++) != *extension++)
      return 0;
  return 1;
}
static int package_name(const char* name) {
  return suffix(name, ".AXF") || suffix(name, ".AXRT") || suffix(name, ".HPAPP") ||
         suffix(name, ".AXAPP");
}
static void progress(void* context, ax_u32 phase, ax_u32 done, ax_u32 total) {
  (void)context;
  clear();
  const char* title = phase == AX_INSTALL_CHECKING     ? "CHECKING PACKAGE"
                      : phase == AX_INSTALL_COPYING    ? "COPYING PACKAGE"
                      : phase == AX_INSTALL_COMMITTING ? "COMMITTING INSTALLATION"
                      : phase == AX_INSTALL_CATALOG    ? "UPDATING APPS CATALOG"
                                                       : "INSTALL COMPLETE";
  line(22, title);
  if (total) {
    field(48, "PERCENT ", (ax_u32)((uint64_t)done * 100u / total));
    field(65, "BYTES ", done);
  }
  line(103, "PLEASE KEEP THE CALCULATOR ON");
}
static void package_details(const char* path, const char* name) {
  for (;;) {
    struct ax_package_info description = {.size = sizeof(description)};
    struct ax_install_info* info = &description.package;
    clear();
    line(35, "CHECKING PACKAGE");
    ax_status status =
        services->storage->size >= AX_STORAGE_DESCRIPTION_BYTES && services->storage->describe
            ? services->storage->describe(services->context, path, &description)
            : services->storage->inspect(services->context, path, info);
    if (status && status != AX_E_ABI) {
      dismiss("PACKAGE CHECK FAILED", status, info->detail);
      return;
    }
    clear();
    line(6, info->kind == AX_INSTALL_AXRT    ? "ASPEX RUNTIME"
            : info->kind >= AX_INSTALL_HPAPP ? "APP WORKSPACE PACKAGE"
                                             : "APPLICATION PACKAGE");
    short_line(24, description.name[0] ? description.name : name);
    if (info->version)
      version(42, "VERSION ", info->version, 0);
    else
      line(42, "INCOMPATIBLE PACKAGE");
    if (description.minimum_abi)
      version(58, "REQUIRES ABI ", description.minimum_abi, 1);
    else if (description.minimum_bootstrap)
      version(58, "REQUIRES BOOTSTRAP ", description.minimum_bootstrap, 1);
    if (description.installed_version)
      version(74, "INSTALLED ", description.installed_version, 0);
    else
      field(74, "PACKAGE BYTES ", info->file_bytes);
    line(92, status ? "F2 DECLARED REQUIREMENTS" : "F1 INSTALL   F2 REQUIREMENTS");
    line(108, "F6 OR ON TO RETURN");
    ax_u32 value = key();
    if (value == AX_KEY_F6 || value == AX_KEY_ON_C)
      return;
    if (value == AX_KEY_F2) {
      clear();
      line(8, "PACKAGE REQUIREMENTS");
      if (description.minimum_abi)
        version(29, "APPLICATION ABI ", description.minimum_abi, 1);
      if (description.minimum_core)
        version(45, "MINIMUM CORE ", description.minimum_core, 1);
      if (description.minimum_bootstrap)
        version(61, "BOOTSTRAP ABI ", description.minimum_bootstrap, 1);
      if (!description.minimum_abi && !description.minimum_core && !description.minimum_bootstrap)
        line(42, "REQUIREMENTS COULD NOT BE READ");
      line(80, status ? "NOT COMPATIBLE - INSTALL BLOCKED" : "VALIDATED FOR THIS RUNTIME");
      line(108, "F6 OR ON TO RETURN");
      back();
      continue;
    }
    if (status || value != AX_KEY_F1 ||
        !confirm(info->kind == AX_INSTALL_AXRT ? "UPDATE ASPEX RUNTIME?" : "INSTALL THIS PACKAGE?",
                 "EXISTING APP DATA WILL BE RETAINED"))
      continue;
    if (services->storage->size >= AX_STORAGE_PROGRESS_BYTES && services->storage->install_progress)
      status = services->storage->install_progress(services->context, path, info, progress, 0);
    else {
      progress(0, AX_INSTALL_COMMITTING, 0, 0);
      status = services->storage->install(services->context, path, info);
    }
    if (status) {
      dismiss("INSTALL NEEDS RETRY", status, info->detail);
      continue;
    }
    clear();
    line(19, "INSTALLED SUCCESSFULLY");
    line(43, info->kind == AX_INSTALL_AXRT ? "REOPEN APPS TO USE NEW RUNTIME"
                                           : "OPEN THE APP FROM APPS CATALOG");
    line(107, "F6 OR ON TO RETURN");
    back();
    return;
  }
}
static char* join_path(const char* parent, const char* name) {
  size_t left = strlen(parent), right = strlen(name);
  int separator = left && parent[left - 1] != '/' && right && name[0] != '/';
  if (right > SIZE_MAX - 2 || left > SIZE_MAX - right - 2)
    return 0;
  char* result = malloc(left + right + (size_t)separator + 1);
  if (!result)
    return 0;
  for (size_t index = 0; index < left; ++index)
    result[index] = parent[index];
  if (separator)
    result[left++] = '/';
  for (size_t index = 0; index < right; ++index)
    result[left + index] = name[index];
  result[left + right] = 0;
  return result;
}
static void preview(const char* path, const char* name, ax_u32 bytes) {
  char* full = join_path("exchange:", path);
  if (!full) {
    dismiss("CANNOT OPEN FILE", AX_E_RESOURCE, 0);
    return;
  }
  FILE* file = fopen(full, "rb");
  free(full);
  if (!file) {
    dismiss("CANNOT OPEN FILE", AX_E_IO, 0);
    return;
  }
  ax_u32 offset = 0;
  for (;;) {
    unsigned char buffer[195];
    if (fseek(file, (long)offset, SEEK_SET)) {
      dismiss("CANNOT SEEK FILE", AX_E_IO, 0);
      break;
    }
    size_t count = fread(buffer, 1, sizeof(buffer), file);
    if (ferror(file)) {
      dismiss("CANNOT READ FILE", AX_E_IO, 0);
      break;
    }
    clear();
    short_line(4, name);
    field(18, "OFFSET ", offset);
    for (ax_u32 row = 0; row < 5; ++row) {
      char text[40];
      ax_u32 used = 0;
      while (used < 39 && row * 39 + used < count) {
        unsigned char c = buffer[row * 39 + used];
        text[used++] = c >= 32 && c < 127 ? (char)c : '.';
      }
      text[used] = 0;
      line(35 + (ax_i32)row * 12, text);
    }
    line(105, "LEFT RIGHT PAGE   F6 BACK");
    ax_u32 value = key();
    if (value == AX_KEY_F6 || value == AX_KEY_ON_C)
      break;
    if (value == AX_KEY_RIGHT && bytes > sizeof(buffer) && offset < bytes - sizeof(buffer))
      offset += sizeof(buffer);
    if (value == AX_KEY_LEFT)
      offset = offset >= sizeof(buffer) ? offset - sizeof(buffer) : 0;
  }
  if (fclose(file))
    dismiss("FILE CLOSE FAILED", AX_E_IO, 0);
}
#define PAGE_ROWS 5u
struct directory_page {
  ax_u32 count, first;
  struct ax_directory_entry entries[PAGE_ROWS];
};
static ax_status scan(const char* path, ax_u32 selected, struct directory_page* page) {
  *page = (struct directory_page){.first = selected / PAGE_ROWS * PAGE_ROWS};
  ax_i32 directory = services->paths->dir_open(services->context, path);
  if (directory < 0)
    return directory;
  struct ax_directory_entry entry;
  ax_status status = AX_OK;
  for (;;) {
    ax_i32 result = services->paths->dir_read(services->context, directory, &entry);
    if (result <= 0) {
      status = result;
      break;
    }
    if (page->count >= page->first && page->count - page->first < PAGE_ROWS)
      page->entries[page->count - page->first] = entry;
    ++page->count;
  }
  ax_status closed = services->paths->dir_close(services->context, directory);
  return status ? status : closed;
}
static void browse(const char* initial) {
  char* path = join_path(initial, "");
  struct directory_page* page = malloc(sizeof(*page));
  if (!path || !page) {
    free(path);
    free(page);
    dismiss("CANNOT OPEN BROWSER", AX_E_RESOURCE, 0);
    return;
  }
  ax_u32 selected = 0;
  int refresh = 1;
  for (;;) {
    if (refresh) {
      ax_status status = scan(path, selected, page);
      if (status) {
        dismiss("CANNOT READ DIRECTORY", status, 0);
        break;
      }
      if (selected >= page->count && page->count) {
        selected = page->count - 1;
        continue;
      }
      refresh = 0;
    }
    clear();
    line(3, "ASPEX FILES");
    short_line(17, path);
    if (!page->count)
      line(47, "THIS DIRECTORY IS EMPTY");
    for (ax_u32 row = 0; row < PAGE_ROWS && page->first + row < page->count; ++row) {
      char text[40];
      text[0] = page->first + row == selected ? '>' : ' ';
      text[1] = page->entries[row].info.attributes & AX_PATH_DIRECTORY ? '/' : ' ';
      ax_u32 used = 0;
      while (used < 36 && page->entries[row].name[used]) {
        text[used + 2] = page->entries[row].name[used];
        ++used;
      }
      text[used + 2] = 0;
      line(34 + (ax_i32)row * 12, text);
    }
    line(99, "F1 OPEN F3 DELETE  LEFT PARENT");
    line(112, "UP DOWN SELECT    F6 RETURN");
    ax_u32 value = key();
    if (value == AX_KEY_F6 || value == AX_KEY_ON_C)
      break;
    if (value == AX_KEY_LEFT) {
      size_t length = strlen(path);
      while (length > 1 && path[length - 1] == '/')
        path[--length] = 0;
      while (length > 1 && path[length - 1] != '/')
        path[--length] = 0;
      selected = 0;
      refresh = 1;
      continue;
    }
    if (value == AX_KEY_UP && selected)
      --selected;
    if (value == AX_KEY_DOWN && selected + 1 < page->count)
      ++selected;
    if (selected / PAGE_ROWS * PAGE_ROWS != page->first) {
      refresh = 1;
      continue;
    }
    if (!page->count || (value != AX_KEY_F1 && value != AX_KEY_RIGHT && value != AX_KEY_F3))
      continue;
    struct ax_directory_entry* entry = &page->entries[selected - page->first];
    char* selected_path = join_path(path, entry->name);
    if (!selected_path) {
      dismiss("PATH NOT AVAILABLE", AX_E_RESOURCE, 0);
      continue;
    }
    if (value == AX_KEY_F3) {
      if (confirm("DELETE THIS FILE OR EMPTY FOLDER?", entry->name)) {
        ax_status status = services->paths->unlink(services->context, selected_path);
        if (status)
          dismiss("DELETE FAILED", status, 0);
        refresh = 1;
      }
    } else if (entry->info.attributes & AX_PATH_DIRECTORY) {
      free(path);
      path = selected_path;
      selected_path = 0;
      selected = 0;
      refresh = 1;
    } else if (package_name(entry->name)) {
      package_details(selected_path, entry->name);
      refresh = 1;
    } else
      preview(selected_path, entry->name, entry->info.bytes);
    free(selected_path);
  }
  free(page);
  free(path);
}
int main(void) {
  const struct ax_api* api = aspex_api();
  if (!api || api->major != 1 || api->minor < 6 || api->size < AX_API_V1_6_BYTES ||
      !(api->capabilities & AX_CAP_STORAGE_MANAGEMENT) || !api->storage || !api->paths ||
      api->storage->size < AX_STORAGE_V1_BYTES)
    return AX_E_ABI;
  services = api;
  for (;;) {
    screen = api->managed_surface(api->context);
    if (!screen)
      return AX_E_UNAVAILABLE;
    clear();
    line(7, "ASPEX FILES");
    struct ax_storage_status storage;
    ax_status status = api->storage->status(api->context, &storage);
    if (!status) {
      field(25, "VOLUME KIB ", storage.sectors / 2);
      if (storage.free_sectors == AX_STORAGE_UNKNOWN_FREE)
        line(40, "FREE SPACE NOT AVAILABLE");
      else
        field(40, "FREE KIB ", storage.free_sectors / 2);
      if (storage.dirty)
        line(55, "CHECK AND REPAIR DISK ON PC");
    } else
      line(33,
           status == AX_E_NOT_FOUND ? "CREATE A VOLUME BEFORE FIRST USE" : error_message(status));
    line(76, "F1 USB TRANSFER   F2 INBOX");
    line(91, "F3 BROWSE FILES   F4 CREATE");
    line(108, "F6 OR ON EXIT");
    ax_u32 value = key();
    if (value == AX_KEY_F6 || value == AX_KEY_ON_C)
      break;
    if (value == AX_KEY_F1) {
      status = api->storage->transfer(api->context);
      screen = api->managed_surface(api->context);
      if (!screen)
        return AX_E_UNAVAILABLE;
      if (status)
        dismiss("USB TRANSFER ENDED", status, 0);
    } else if (value == AX_KEY_F2)
      browse("/Inbox");
    else if (value == AX_KEY_F3)
      browse("/");
    else if (value == AX_KEY_F4 &&
             confirm("CREATE EXCHANGE VOLUME?", "ALLOCATE 4096 KIB OF FREE SPACE")) {
      clear();
      line(40, "CREATING PLEASE WAIT");
      status = api->storage->create(api->context, 8192);
      screen = api->managed_surface(api->context);
      if (!screen)
        return AX_E_UNAVAILABLE;
      dismiss(status ? "VOLUME NOT CREATED" : "VOLUME READY", status, 0);
    }
  }
  return api->managed_redraw(api->context);
}
