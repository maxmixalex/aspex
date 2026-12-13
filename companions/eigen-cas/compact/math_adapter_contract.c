/* SPDX-License-Identifier: GPL-2.0-or-later
 * Host-only adapter for the real SDK to generated-engine product contract. */
#include "ax_mathedit.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void* allocate(void* context, size_t bytes) {
  (void)context;
  return malloc(bytes);
}
static void release(void* context, void* pointer) {
  (void)context;
  free(pointer);
}
int main(int argc, char** argv) {
  assert(argc >= 2 && argc <= 4);
  struct axme_allocator allocator = {NULL, allocate, release};
  struct axme_editor editor;
  assert(!axme_init(&editor, &allocator, 32, 256));
  assert(axme_load(&editor, argv[1], strlen(argv[1]), 0) >= 0);
  char output[4096] = "unchanged";
  assert(!axme_export(&editor, AXME_SOURCE, output, sizeof(output), NULL));
  assert(!strcmp(output, argv[1]));
  if (argc == 4) {
    assert(!axme_solve(&editor));
    const char* name = argv[3];
    while (*name) {
      const char* end = strchr(name, ',');
      size_t bytes = end ? (size_t)(end - name) : strlen(name);
      assert(bytes && !axme_insert(&editor, name, bytes));
      if (!end)
        break;
      assert(!axme_move(&editor, AXM_RIGHT));
      name = end + 1;
    }
  }
  strcpy(output, "unchanged");
  int status = axme_export(&editor, argc > 2 ? AXME_ASPEX_EIGENMATH : AXME_EIGENMATH, output,
                           sizeof(output), NULL);
  printf("%d\n%s", status, output);
  if (status)
    assert(!strcmp(output, "unchanged"));
  axme_destroy(&editor);
  return 0;
}
