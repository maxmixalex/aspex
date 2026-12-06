#include "aspex_sdk.h"
#include "aspex_text.h"

/* A shared tally follows the installed package. A workspace tally follows
 * this original App, including a snapshot made with the stock SAVE action. */
static ax_i32 open_tally(const struct ax_api* api, int workspace, ax_u32 mode) {
  return workspace ? api->file_open_workspace(api->context, "tally.dat", mode)
                   : api->file_open_named(api->context, "tally.dat", mode);
}
static int load_tally(const struct ax_api* api, int workspace, ax_u32* value) {
  ax_i32 file = open_tally(api, workspace, AX_FILE_READ);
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
static int save_tally(const struct ax_api* api, int workspace, ax_u32 value) {
  ax_i32 file = open_tally(api, workspace, AX_FILE_WRITE);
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
static void draw(const struct ax_api* api, void* surface, ax_u32 shared, ax_u32 workspace,
                 const char* status) {
  for (ax_i32 y = 0; y < 127; ++y)
    api->line(surface, 0, y, 255, y, 0);
  aspex_draw_text(api, surface, 86, 9, "ASPEX TALLY", 7);
  api->line(surface, 10, 23, 245, 23, 7);
  aspex_draw_text(api, surface, 12, 37, "SHARED", 7);
  draw_number(api, surface, 37, shared);
  aspex_draw_text(api, surface, 12, 55, "THIS WORKSPACE", 7);
  draw_number(api, surface, 55, workspace);
  aspex_draw_text(api, surface, 12, 76, status, 7);
  aspex_draw_text(api, surface, 12, 94, "F1 SHARED   F2 WORKSPACE", 7);
  aspex_draw_text(api, surface, 12, 110, "F5 SAVE     F6 EXIT", 7);
}
int main(void) {
  const struct ax_api* api = aspex_api();
  if (api->minor < 5 || api->size < AX_API_V1_5_BYTES ||
      !(api->capabilities & AX_CAP_WORKSPACE_FILES) || !api->file_open_workspace)
    return 1;
  void* surface = api->managed_surface(api->context);
  if (!surface)
    return 2;
  ax_u32 shared = 0, workspace = 0;
  int shared_loaded = load_tally(api, 0, &shared);
  int workspace_loaded = load_tally(api, 1, &workspace);
  const char* status =
      shared_loaded && workspace_loaded ? "SAVED COUNTS RESTORED" : "NEW OR UNREADABLE COUNTS";
  draw(api, surface, shared, workspace, status);
  for (;;) {
    ax_u32 key = api->key_wait(100);
    if (key == AX_KEY_F6 || key == AX_KEY_ON_C)
      break;
    if (key == AX_KEY_F1 || key == AX_KEY_F2) {
      ax_u32* value = key == AX_KEY_F1 ? &shared : &workspace;
      if (*value != 0xFFFFFFFFu) {
        ++*value;
        status = "CHANGED   F5 TO SAVE";
      } else
        status = "COUNTER AT MAXIMUM";
    } else if (key == AX_KEY_F5) {
      /* Each file is independent. Report a partial failure rather than
       * claiming that the two namespaces form one atomic transaction. */
      int shared_saved = save_tally(api, 0, shared);
      int workspace_saved = save_tally(api, 1, workspace);
      status = shared_saved && workspace_saved ? "BOTH COUNTS SAVED" : "SAVE FAILED   RETRY F5";
    } else
      continue;
    draw(api, surface, shared, workspace, status);
  }
  return api->managed_redraw(api->context) == AX_OK ? 0 : 3;
}
