#ifndef ASPEX_SHA256_H
#define ASPEX_SHA256_H
#include <stdint.h>

/* FIPS 180-4 SHA-256; bounded streaming state, no allocation or global state.
 * This is an integrity hash, not a signature or an authorization mechanism. */
struct ax_sha256 {
  uint32_t state[8], total_low, total_high, used;
  uint8_t block[64];
};
void ax_sha256_begin(struct ax_sha256*);
void ax_sha256_update(struct ax_sha256*, const void*, uint32_t);
void ax_sha256_end(struct ax_sha256*, uint8_t[32]);
#endif
