/* Independent standard-C example. Its private text file survives new runs. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "aspex_sdk.h"
static int compare(const void* a, const void* b) {
  int x = *(const int*)a, y = *(const int*)b;
  return (x > y) - (x < y);
}
int main(void) {
  int* values = calloc(6, sizeof(*values));
  if (!values)
    return 1;
  for (int i = 0; i < 6; i++)
    values[i] = 6 - i;
  int* grown = realloc(values, 48 * sizeof(*values));
  if (!grown) {
    free(values);
    return 2;
  }
  qsort(grown, 6, sizeof(*grown), compare);
  int sum = 0;
  for (int i = 0; i < 6; i++)
    sum += grown[i];
  free(grown);
  char expected[64], actual[64];
  /* The destination bound and truncation are checked. newlib has no Annex K. */
  // NOLINTNEXTLINE(clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling)
  int length = snprintf(expected, sizeof(expected), "Aspex C: sorted sum=%d\n", sum);
  if (length < 0 || (size_t)length >= sizeof(expected))
    return 3;
  FILE* file = fopen("standard-c.txt", "w");
  if (!file)
    return 4;
  int written = fputs(expected, file), closed = fclose(file);
  if (written == EOF || closed)
    return 5;
  file = fopen("standard-c.txt", "r");
  if (!file)
    return 6;
  if (!fgets(actual, sizeof(actual), file)) {
    fclose(file);
    return 7;
  }
  if (fclose(file) || strcmp(expected, actual))
    return 8;
  /* Exercise the C exit path as well as normal entry/stdio finalization. */
  exit(sum);
}
