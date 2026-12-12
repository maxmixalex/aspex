/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "eigen_cas.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
int main(int argc, char** argv) {
  static char output[65536];
  size_t budget = getenv("EIGEN_BUDGET") ? strtoul(getenv("EIGEN_BUDGET"), NULL, 10) : 512u * 1024u;
  eigen_configure(budget, 1000000u);
  int failed = 0;
  for (int i = 1; i < argc; ++i) {
    int rc = eigen_eval(argv[i], output, sizeof(output));
    struct eigen_stats st = eigen_statistics();
    printf("EXPR %s\nSTATUS %d\n%s", argv[i], rc, output);
    if (rc) {
      printf("ERROR %s\n", eigen_error());
      failed = 1;
    }
    printf("STATS live=%zu peak=%zu allocations=%zu polls=%zu\n", st.live_bytes, st.peak_bytes,
           st.allocations, st.poll_count);
  }
  eigen_reset();
  return failed;
}
