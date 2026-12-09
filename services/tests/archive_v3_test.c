/* Synthetic consumer state fixture: no original OS, filesystem, or USB calls. */
#include "archive_v2.h"
#include <stdint.h>
#include <stdio.h>

_Static_assert(sizeof(struct ax_archive_binding_join) == 104, "bounded owned join context");
_Static_assert(sizeof(struct ax_archive_v2_writer) == 796, "archive validator RAM budget");
uint32_t fixture_writer_bytes(void) {
  return sizeof(struct ax_archive_v2_writer);
}
uint32_t fixture_join_bytes(void) {
  return sizeof(struct ax_archive_binding_join);
}
uint32_t fixture_identity_bytes(void) {
  return sizeof(struct ax_archive_v2_identity);
}
uint32_t fixture_pending(const struct ax_archive_v2_writer* state) {
  return state->binding.stage;
}
uint32_t fixture_bound_files(const struct ax_archive_v2_writer* state) {
  return state->bound_files;
}
uint32_t fixture_ended(const struct ax_archive_v2_writer* state) {
  return state->ended;
}

#if defined(AX_ARCHIVE_V3_TEST_MAIN)
int main(int argc, char** argv) {
  if (argc != 2)
    return 2;
  FILE* file = fopen(argv[1], "rb");
  if (!file)
    return 2;
  struct ax_msc_archive_begin begin;
  struct ax_uninstall_chunk frame;
  struct ax_archive_v2_writer state = {0};
  int status = 0;
  if (fread(&begin, 1, sizeof begin, file) != sizeof begin)
    status = 2;
  while (!status && !feof(file) && !ferror(file)) {
    size_t bytes = fread(&frame, 1, AX_MSC_ARCHIVE_FRAME_BYTES, file);
    if (!bytes)
      break;
    if (bytes != AX_MSC_ARCHIVE_FRAME_BYTES || frame.bytes > sizeof frame.data ||
        (frame.bytes && fread(frame.data, 1, frame.bytes, file) != frame.bytes) ||
        !ax_archive_v2_accept(&state, &begin, &frame))
      status = 1;
  }
  if (ferror(file))
    status = 2;
  if (fclose(file))
    status = 2;
  if (!state.ended || state.file_phase || state.binding.stage)
    status = 1;
  return status;
}
#endif
