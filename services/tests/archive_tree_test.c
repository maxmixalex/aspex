/* Pure tree consumer contract; no original services or storage authority. */
#include "archive_tree.h"
#include <stdint.h>
#include <stdio.h>
uint32_t fixture_writer_bytes(void) {
  return sizeof(struct ax_archive_tree_writer);
}
uint32_t fixture_ended(const struct ax_archive_tree_writer* s) {
  return s->ended;
}
#if defined(AX_ARCHIVE_TREE_TEST_MAIN)
int main(int argc, char** argv) {
  if (argc != 2)
    return 2;
  FILE* file = fopen(argv[1], "rb");
  if (!file)
    return 2;
  struct ax_msc_archive_begin begin;
  struct ax_uninstall_chunk frame;
  struct ax_archive_tree_writer state = {0};
  int status = 0;
  if (fread(&begin, 1, sizeof begin, file) != sizeof begin)
    status = 2;
  while (!status && !feof(file) && !ferror(file)) {
    size_t n = fread(&frame, 1, AX_MSC_ARCHIVE_FRAME_BYTES, file);
    if (!n)
      break;
    if (n != AX_MSC_ARCHIVE_FRAME_BYTES || frame.bytes > sizeof frame.data ||
        (frame.bytes && fread(frame.data, 1, frame.bytes, file) != frame.bytes) ||
        !ax_archive_tree_accept(&state, &begin, &frame))
      status = 1;
  }
  int read_failed = ferror(file);
  if (fclose(file) || read_failed)
    status = 2;
  if (!state.ended || state.depth || state.pending_bytes || state.file.file_phase ||
      state.file.binding.stage)
    status = 1;
  return status;
}
#endif
