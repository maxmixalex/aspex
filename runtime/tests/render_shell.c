/* Production Shell renderer with host file fixtures and the SDK ASCII font.
 * These frames are layout fixtures, not original-OS or physical-LCD evidence. */
#define main shell_regression_main
#include "test_shell.c"
#undef main

static const char* output_directory;
static const char* pending_frame;
static void save_frame(const char* name) {
  char path[4096];
  fixture_format(path, sizeof(path), "%s/%s.pgm", output_directory, name);
  FILE* file = fopen(path, "wb");
  assert(file);
  const char header[] = "P5\n256 127\n255\n";
  assert(fwrite(header, 1, sizeof(header) - 1u, file) == sizeof(header) - 1u);
  for (unsigned y = 0; y < 127; ++y)
    for (unsigned x = 0; x < 256; ++x) {
      unsigned shade = screens[screen_index][y][x];
      /* Panel decoding, including the third pixel's 2-bit field. The mock
       * rejects reserved first/second-pixel codes instead of hiding stripes
       * behind a synthetic eight-level ramp. */
      unsigned level = x % 3 == 2 ? shade >> 1 : shade == 7 ? 3 : shade / 2;
      assert(fputc(255 - level * 85, file) != EOF);
    }
  assert(!fclose(file));
}
static ax_u32 capture_key(ax_u32 timeout) {
  assert(timeout == 100 && pending_frame && !display_pending);
  save_frame(pending_frame);
  pending_frame = 0;
  return AX_KEY_ON_C;
}
int main(int argc, char** argv) {
  assert(argc == 2);
  output_directory = argv[1];
  setup(argv[1], "files");
  assert(!mock_mkdir(0, "/Apps/Games"));
  assert(!mock_mkdir(0, "/Apps/Notes"));
  file_data("/Apps/Graphpad.AXF", "app", 3);
  file_data("/Apps/Notebook.AXF", "app", 3);
  file_data("/Apps/Readme.txt", "Useful notes", 12);
  file_data("/Apps/Sample.csv", "1,2,3", 5);
  file_data("/Apps/Tally.AXF", "app", 3);
  file_data("/Apps/Update.AXRT", "update", 6);
  struct shell* s = shell_new();
  s->selected = 2;
  draw(s, 0);
  save_frame("01-files");
  s->preferences.status = AX_SHELL_STATUS_DUAL_BARS;
  draw(s, 0);
  save_frame("07-dual-volumes");
  s->disk.free_sectors = AX_STORAGE_UNKNOWN_FREE;
  s->original_space_status = AX_E_UNAVAILABLE;
  draw(s, 0);
  save_frame("08-dual-unknown");
  invalidate_capacity(s);
  refresh(s, 0, 1);
  draw(s, 1);
  save_frame("09-tree-volumes");
  s->preferences.status = AX_SHELL_STATUS_REMAINING;
  refresh(s, 0, 0);
  s->selected = 2;
  mark(s);
  ++s->selected;
  mark(s);
  draw(s, 0);
  save_frame("02-selection");
  assert(!mock_mkdir(0, "/Apps/Notes/Mathematics"));
  assert(!mock_mkdir(0, "/Apps/Notes/Mathematics/Linear algebra"));
  file_data("/Apps/Notes/Mathematics/Linear algebra/Matrix notes.txt", "notes", 5);
  change_path(s, duplicate(s, "/Apps/Notes/Mathematics/Linear algebra"), 0);
  draw(s, 0);
  save_frame("03-path");
  struct ax_api capture_api = api;
  capture_api.key_wait = capture_key;
  s->api = &capture_api;
  pending_frame = "04-settings";
  settings_page(s);
  capacity(s, 1);
  disk_information_frame(s, 0);
  save_frame("05-container");
  s->usage = (struct ax_shell_storage_usage){sizeof(s->usage), 15,        32u << 20,
                                             16u << 20,        20u << 20, 4u << 20};
  disk_information_frame(s, 1);
  save_frame("06-original");
  shell_free(s);
  puts("Rendered nine production Shell layout fixtures (host ASCII fallback).");
  return 0;
}
