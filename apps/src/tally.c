#include "aspex_sdk.h"
#include "aspex_text.h"
#include "aspex_display.h"

/* Private data follows the stable application ID across AXF moves/renames.
 * The public tally is an ordinary shared FAT file visible in the Shell. */
static ax_i32 open_tally(const struct ax_api* api, int shared, ax_u32 mode) {
  if (!shared)
    return api->file_open_named(api->context, "tally.dat", mode);
  return api->paths->open(api->context, "/Documents/tally.dat",
                          mode == AX_FILE_READ ? AX_PATH_READ
                                               : AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_TRUNCATE);
}
static int load_tally(const struct ax_api* api, int shared, ax_u32* value) {
  ax_i32 file = open_tally(api, shared, AX_FILE_READ);
  if (file < 0)
    return 0;
  ax_u32 record[2] = {0};
  ax_u8 tail;
  int ok = api->file_read(api->context, file, record, sizeof(record)) == sizeof(record) &&
           api->file_read(api->context, file, &tail, 1) == 0 && record[0] == 0x594C4154u;
  if (api->file_close(api->context, file) != AX_OK)
    ok = 0;
  if (ok)
    *value = record[1];
  return ok;
}
static int save_tally(const struct ax_api* api, int shared, ax_u32 value) {
  ax_i32 file = open_tally(api, shared, AX_FILE_WRITE);
  if (file < 0)
    return 0;
  const ax_u32 record[2] = {0x594C4154u, value};
  int ok = api->file_write(api->context, file, record, sizeof(record)) == sizeof(record);
  if (api->file_close(api->context, file) != AX_OK)
    ok = 0;
  return ok;
}
static void draw_number(const struct ax_api* api, void* surface, ax_i32 y, ax_u32 value) {
  char text[11];
  ax_u32 offset = 10;
  text[offset] = 0;
  do {
    text[--offset] = (char)('0' + value % 10u);
    value /= 10u;
  } while (value);
  aspex_draw_text(api, surface, 152, y, text + offset, 7);
}
static ax_status draw(const struct ax_api* api, void* surface, ax_u32 private_count,
                      ax_u32 public_count, const char* status) {
  for (ax_i32 y = 0; y < 127; ++y)
    api->line(surface, 0, y, 255, y, 0);
  aspex_draw_text(api, surface, 86, 9, "ASPEX TALLY", 7);
  api->line(surface, 10, 23, 245, 23, 7);
  aspex_draw_text(api, surface, 12, 37, "PRIVATE", 7);
  draw_number(api, surface, 37, private_count);
  aspex_draw_text(api, surface, 12, 55, "PUBLIC FILE", 7);
  draw_number(api, surface, 55, public_count);
  aspex_draw_text(api, surface, 12, 76, status, 7);
  aspex_draw_text(api, surface, 12, 94, "F1 PRIVATE  F2 PUBLIC", 7);
  aspex_draw_text(api, surface, 12, 110, "F5 SAVE     F6 SHELL", 7);
  ax_status status_code = aspex_display_present(api);
  return status_code == AX_E_UNAVAILABLE ? AX_OK : status_code;
}
int main(void) {
  const struct ax_api* api = aspex_api();
  if (!api || api->minor < 7 || api->size < AX_API_V1_6_BYTES ||
      !(api->capabilities & AX_CAP_PATH_FILES) || !api->paths)
    return 1;
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return 2;
  ax_u32 private_count = 0, public_count = 0;
  int private_loaded = load_tally(api, 0, &private_count);
  int public_loaded = load_tally(api, 1, &public_count);
  const char* status =
      private_loaded && public_loaded ? "SAVED COUNTS RESTORED" : "NEW OR UNREADABLE COUNTS";
  if (draw(api, surface, private_count, public_count, status))
    return 4;
  for (;;) {
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      break;
    if (key == AX_KEY_F1 || key == AX_KEY_F2) {
      ax_u32* value = key == AX_KEY_F1 ? &private_count : &public_count;
      if (*value != 0xFFFFFFFFu) {
        ++*value;
        status = "CHANGED   F5 TO SAVE";
      } else
        status = "COUNTER AT MAXIMUM";
    } else if (key == AX_KEY_F5) {
      /* Each file is independent. Report a partial failure rather than
       * claiming that the two namespaces form one atomic transaction. */
      int private_saved = save_tally(api, 0, private_count);
      int public_saved = save_tally(api, 1, public_count);
      status = private_saved && public_saved ? "BOTH COUNTS SAVED" : "SAVE FAILED   RETRY F5";
    } else
      continue;
    if (draw(api, surface, private_count, public_count, status))
      return 4;
  }
  return api->managed_redraw(api->context) == AX_OK ? 0 : 3;
}
