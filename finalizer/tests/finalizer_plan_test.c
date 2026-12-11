#include <stdio.h>
#include <stdlib.h>

/* Execute the production immutable parser and digest without entering any
 * firmware/FS operation. Unused entry paths are removed by section GC. */
#include "../transaction/finalizer_entry.c"

int main(int argc, char** argv) {
  if (argc != 2)
    return 2;
  FILE* input = fopen(argv[1], "rb");
  if (!input)
    return 3;
  uint8_t* data = malloc(65537u);
  if (!data) {
    (void)fclose(input);
    return 4;
  }
  size_t size = fread(data, 1, 65537u, input);
  int error = ferror(input);
  if (fclose(input) || error) {
    free(data);
    return 5;
  }
  int32_t status =
      size > 65536u ? AX_REMOVAL_E_RANGE : plan(&ax_finalizer_state, data, (uint32_t)size);
  printf("%d %u %u\n", (int)status, (unsigned)ax_finalizer_state.count,
         (unsigned)ax_finalizer_state.tree_count);
  free(data);
  return 0;
}
