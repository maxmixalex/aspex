#include <stdio.h>
#include <stdlib.h>

/* Execute the production immutable parser and digest without entering any
 * firmware/FS operation. Unused entry paths are removed by section GC. */
#include "../transaction/finalizer_entry.c"

int main(int argc, char** argv) {
  if (argc != 2 && argc != 3)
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
  uint32_t mode = argc == 3 ? (uint32_t)strtoul(argv[2], NULL, 10) : 0;
  if (mode == 2)
    ax_finalizer_state.purge.busy = 1;
  int32_t status =
      size > 65536u ? AX_REMOVAL_E_RANGE : plan(&ax_finalizer_state, data, (uint32_t)size);
  printf("%d %u %u", (int)status, (unsigned)ax_finalizer_state.count,
         (unsigned)ax_finalizer_state.tree_count);
  if (mode) {
    struct ax_finalizer_state* s = &ax_finalizer_state;
    uint32_t dirty = 0;
    for (uint32_t i = 0; i < sizeof s->purge.inventory.chain.visited; ++i)
      dirty |= s->purge.inventory.chain.visited[i];
    static uint8_t capsule[AX_REMOVAL_PURGE_CAPSULE_HEADER];
    int32_t initialized = AX_REMOVAL_E_ARGUMENT;
    if (!status)
      initialized =
          s->tree_count
              ? ax_stock_purge_init_tree(&s->purge, &s->journal, &s->producer, &s->worker,
                                         s->members, s->count, s->absent, sizeof s->absent, capsule,
                                         sizeof capsule, s->tree, s->tree_count)
              : ax_stock_purge_init(&s->purge, &s->journal, &s->producer, &s->worker, s->members,
                                    s->count, s->absent, sizeof s->absent, capsule, sizeof capsule);
    printf(" %d %u %u", (int)initialized, (unsigned)dirty, (unsigned)s->purge.busy);
  }
  putchar('\n');
  free(data);
  return 0;
}
