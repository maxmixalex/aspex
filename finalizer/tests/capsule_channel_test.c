#include "ax_capsule_channel.h"
#include "ax_sha256.h"
#include "private.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void fill_bytes(void* destination, int value, uint32_t bytes) {
  uint8_t* output = destination;
  for (uint32_t i = 0; i < bytes; ++i)
    output[i] = (uint8_t)value;
}
struct fixture {
  struct ax_capsule_channel channel;
  uint8_t journal[512], ack[512], capsule[4096], nonce[16];
  uint32_t confirm_calls, confirmed, mutate;
};
static void sha(const void* bytes, uint32_t count, uint8_t output[32]) {
  struct ax_sha256 hash;
  ax_sha256_begin(&hash);
  ax_sha256_update(&hash, bytes, count);
  ax_sha256_end(&hash, output);
}
static void ack_crc(uint8_t ack[512]) {
  axl_w32(ack + 508, ~axl_crc(~0u, ack, 508));
}
static void setup(struct fixture* f) {
  fill_bytes(f, 0, sizeof *f);
  struct ax_removal_record record = {.generation = 12,
                                     .phase = AX_REMOVAL_DATA_VERIFIED,
                                     .operation = 1,
                                     .capture_sequence = 2,
                                     .boot_sequence = 3,
                                     .total = 12};
  fill_bytes(record.transaction, 0x31, 16);
  for (uint32_t i = 0; i <= AX_REMOVAL_PREVIOUS_RECORD; ++i)
    if (i != AX_REMOVAL_EXPECTED_CAPSULE)
      fill_bytes(record.hash[i], (int)i + 1, 32);
  fill_bytes(record.hash[AX_REMOVAL_TERMINAL_INVENTORY], 77, 32);
  assert(!ax_removal_encode(&record, f->journal));
  axl_copy(f->capsule, "AXUPURG1", 8);
  axl_w32(f->capsule + 8, 4096);
  axl_w32(f->capsule + 12, 12);
  axl_copy(f->capsule + 16, record.transaction, 16);
  const uint8_t indexes[] = {0, 1, 3, 4, 5, 6, 10};
  for (uint32_t i = 0; i < sizeof indexes; ++i)
    axl_copy(f->capsule + 32 + i * 32, record.hash[indexes[i]], 32);
  const char* names[] = {"AXRTSTG.bin", "AXRT0.bin",   "AXRT1.bin",   "AXRJ0.dat",
                         "AXRJ1.dat",   "AX3MIG0.DAT", "AX3MIG1.DAT", "AXMI0.dat",
                         "AXMI1.dat",   "AXMH0.axf",   "AXMH1.axf",   "ASPEXUSB.DAT"};
  for (uint32_t i = 0; i < 12; ++i) {
    uint8_t* a = f->capsule + 256 + i * 320;
    axl_copy(a, "AXPURGE1", 8);
    axl_w32(a + 8, i);
    axl_w32(a + 12, 32);
    axl_w32(a + 16, 100 + i);
    axl_w32(a + 20, 52);
    axl_w32(a + 24, (36 + i) * 32);
    axl_w32(a + 28, 2 + i);
    axl_copy(a + 32, "RESOURCEBIN", 11);
    a[33] = (uint8_t)('A' + i);
    a[43] = 0x20;
    a[58] = (uint8_t)(2 + i);
    axl_w32(a + 60, 32);
    fill_bytes(a + 64, 0x10 + (int)i, 32);
    fill_bytes(a + 96, 0x20 + (int)i, 32);
    fill_bytes(a + 128, 65 + (int)i, 32);
    fill_bytes(a + 160, 66 + (int)i, 32);
    uint32_t length = (uint32_t)strlen(names[i]);
    axl_w32(a + 192, length * 2);
    for (uint32_t n = 0; n < length; ++n)
      a[196 + n * 2] = (uint8_t)names[i][n];
  }
  fill_bytes(f->nonce, 0x73, 16);
  assert(!ax_capsule_channel_init(&f->channel, f->journal, f->nonce));
  assert(ax_capsule_channel_init(&f->channel, f->journal, f->nonce) == AX_REMOVAL_E_RECOVERY);
  axl_copy(f->ack, f->channel.hello, 512);
  axl_copy(f->ack, "AXFACK01", 8);
  sha(f->capsule, 4096, f->ack + 80);
  ack_crc(f->ack);
  assert(!ax_capsule_channel_begin(&f->channel));
}
static int32_t confirm(void* user, const struct ax_capsule_view* view) {
  struct fixture* f = user;
  ++f->confirm_calls;
  assert(!memcmp(view->journal, f->journal, 512));
  assert(!memcmp(view->ack, f->ack, 512));
  assert(!memcmp(view->capsule, f->capsule, 4096));
  struct ax_capsule_view output;
  assert(ax_capsule_channel_accept(&f->channel, confirm, f, &output) == AX_REMOVAL_E_BUSY);
  assert(ax_capsule_channel_write(&f->channel, 2, f->ack, 512, 512) == AX_REMOVAL_E_BUSY);
  assert(ax_capsule_channel_detached(&f->channel) == AX_REMOVAL_E_BUSY);
  if (f->mutate)
    f->channel.capsule[300] ^= 1;
  return f->confirmed ? 0 : AX_REMOVAL_E_RECOVERY;
}
static void transfer(struct fixture* f) {
  assert(!ax_capsule_channel_write(&f->channel, 2, f->ack, 512, 512));
  assert(!ax_capsule_channel_sync(&f->channel));
  assert(!f->channel.synchronized);
  assert(!ax_capsule_channel_write(&f->channel, 3, f->capsule, 2048, 2048));
  assert(!ax_capsule_channel_sync(&f->channel));
  assert(!f->channel.synchronized);
  assert(!ax_capsule_channel_write(&f->channel, 7, f->capsule + 2048, 2048, 2048));
  assert(!ax_capsule_channel_sync(&f->channel));
  assert(f->channel.synchronized);
}
static void no_accepted_output(struct fixture* f) {
  assert(f->channel.poisoned && f->channel.host_owned);
  assert(!ax_capsule_channel_detached(&f->channel));
  struct ax_capsule_view output = {0};
  assert(ax_capsule_channel_accept(&f->channel, confirm, f, &output) == AX_REMOVAL_E_RECOVERY);
  assert(!output.journal && !output.ack && !output.capsule && !f->confirm_calls);
}
static void successful_and_confirmation(void) {
  struct fixture f;
  setup(&f);
  uint8_t readback[4096];
  assert(!ax_capsule_channel_read(&f.channel, 0, readback, 1024));
  assert(!memcmp(readback, f.channel.hello, 512) && !memcmp(readback + 512, f.journal, 512));
  transfer(&f);
  struct ax_capsule_view output = {0};
  assert(ax_capsule_channel_accept(&f.channel, confirm, &f, &output) == AX_REMOVAL_E_BUSY);
  assert(!ax_capsule_channel_eject(&f.channel));
  assert(!ax_capsule_channel_detached(&f.channel));
  f.confirmed = 1;
  assert(!ax_capsule_channel_accept(&f.channel, confirm, &f, &output));
  assert(f.confirm_calls == 1 && f.channel.accepted && output.capsule == f.channel.capsule);
  assert(ax_capsule_channel_accept(&f.channel, confirm, &f, &output) == AX_REMOVAL_E_BUSY);
  assert(ax_capsule_channel_begin(&f.channel) == AX_REMOVAL_E_BUSY);

  setup(&f);
  transfer(&f);
  assert(!ax_capsule_channel_eject(&f.channel));
  assert(!ax_capsule_channel_detached(&f.channel));
  output = (struct ax_capsule_view){0};
  assert(ax_capsule_channel_accept(&f.channel, confirm, &f, &output) == AX_REMOVAL_E_RECOVERY);
  assert(f.confirm_calls == 1 && f.channel.poisoned && !output.capsule);
  f.confirmed = 1;
  assert(ax_capsule_channel_accept(&f.channel, confirm, &f, &output) == AX_REMOVAL_E_RECOVERY);
  assert(f.confirm_calls == 1);

  setup(&f);
  transfer(&f);
  assert(!ax_capsule_channel_eject(&f.channel));
  assert(!ax_capsule_channel_detached(&f.channel));
  f.confirmed = f.mutate = 1;
  assert(ax_capsule_channel_accept(&f.channel, confirm, &f, &output) == AX_REMOVAL_E_CONFLICT);
  assert(f.channel.poisoned && !f.channel.accepted);
}
static void invalid_ack(void) {
  const uint32_t offsets[] = {0,   8,   12,  16,  20,  24,  28,  32,  48,  112, 128,
                              160, 192, 224, 256, 288, 320, 352, 384, 416, 448, 507};
  for (uint32_t i = 0; i < sizeof offsets / sizeof offsets[0]; ++i) {
    struct fixture f;
    setup(&f);
    f.ack[offsets[i]] ^= 1;
    ack_crc(f.ack);
    assert(ax_capsule_channel_write(&f.channel, 2, f.ack, 512, 512) == AX_REMOVAL_E_CONFLICT);
    no_accepted_output(&f);
  }
  struct fixture f;
  setup(&f);
  f.ack[508] ^= 1;
  assert(ax_capsule_channel_write(&f.channel, 2, f.ack, 512, 512) == AX_REMOVAL_E_CONFLICT);
  no_accepted_output(&f);
}
static void ranges_lengths_order(void) {
  const uint32_t lbas[] = {0, 1, 3, 10, 11, UINT32_MAX};
  for (uint32_t i = 0; i < sizeof lbas / sizeof lbas[0]; ++i) {
    struct fixture f;
    setup(&f);
    assert(ax_capsule_channel_write(&f.channel, lbas[i], f.ack, 512, 512) == AX_REMOVAL_E_RANGE);
    no_accepted_output(&f);
  }
  const uint32_t expected[] = {0, 1, 513, 4608, 512, 512};
  const uint32_t actual[] = {0, 1, 513, 4608, 511, 513};
  for (uint32_t i = 0; i < sizeof expected / sizeof expected[0]; ++i) {
    struct fixture f;
    setup(&f);
    assert(ax_capsule_channel_write(&f.channel, 2, f.ack, expected[i], actual[i]) ==
           AX_REMOVAL_E_IO);
    no_accepted_output(&f);
  }
  for (uint32_t lba = 2; lba <= 4; lba += 2) {
    struct fixture f;
    setup(&f);
    assert(!ax_capsule_channel_write(&f.channel, 2, f.ack, 512, 512));
    assert(ax_capsule_channel_write(&f.channel, lba, f.capsule, 512, 512) == AX_REMOVAL_E_RANGE);
    no_accepted_output(&f);
  }
  struct fixture f;
  setup(&f);
  assert(!ax_capsule_channel_write(&f.channel, 2, f.ack, 512, 512));
  assert(!ax_capsule_channel_write(&f.channel, 3, f.capsule, 512, 512));
  assert(ax_capsule_channel_write(&f.channel, 3, f.capsule, 512, 512) == AX_REMOVAL_E_RANGE);
  no_accepted_output(&f);
  setup(&f);
  assert(!ax_capsule_channel_write(&f.channel, 2, f.ack, 512, 512));
  /* The missing byte is zero, so a hash of a stale zero tail could match. */
  assert(!f.capsule[4095]);
  assert(ax_capsule_channel_write(&f.channel, 3, f.capsule, 4096, 4095) == AX_REMOVAL_E_IO);
  no_accepted_output(&f);
  setup(&f);
  uint8_t buffer[512];
  assert(ax_capsule_channel_read(&f.channel, 11, buffer, 512) == AX_REMOVAL_E_RANGE);
  no_accepted_output(&f);
}
static void incomplete_and_tampered(void) {
  struct fixture f;
  struct ax_capsule_view output = {0};
  setup(&f);
  assert(ax_capsule_channel_eject(&f.channel) == AX_REMOVAL_E_RECOVERY);
  no_accepted_output(&f);
  setup(&f);
  assert(!ax_capsule_channel_write(&f.channel, 2, f.ack, 512, 512));
  assert(!ax_capsule_channel_write(&f.channel, 3, f.capsule, 4096, 4096));
  assert(ax_capsule_channel_eject(&f.channel) == AX_REMOVAL_E_RECOVERY);
  no_accepted_output(&f);
  setup(&f);
  transfer(&f);
  assert(!ax_capsule_channel_detached(&f.channel));
  assert(ax_capsule_channel_accept(&f.channel, confirm, &f, &output) == AX_REMOVAL_E_RECOVERY);
  assert(!f.confirm_calls);
  setup(&f);
  assert(!ax_capsule_channel_write(&f.channel, 2, f.ack, 512, 512));
  f.capsule[300] ^= 1;
  assert(ax_capsule_channel_write(&f.channel, 3, f.capsule, 4096, 4096) == AX_REMOVAL_E_CONFLICT);
  no_accepted_output(&f);
  setup(&f);
  f.capsule[256 + 160] ^= 1; /* Valid payload SHA cannot conceal a broken action chain. */
  sha(f.capsule, 4096, f.ack + 80);
  ack_crc(f.ack);
  assert(!ax_capsule_channel_write(&f.channel, 2, f.ack, 512, 512));
  assert(ax_capsule_channel_write(&f.channel, 3, f.capsule, 4096, 4096) == AX_REMOVAL_E_FORMAT);
  no_accepted_output(&f);
  setup(&f);
  transfer(&f);
  f.channel.journal[400] ^= 1;
  assert(ax_capsule_channel_sync(&f.channel) == AX_REMOVAL_E_STALE);
  no_accepted_output(&f);
}
int main(void) {
  successful_and_confirmation();
  invalid_ack();
  ranges_lengths_order();
  incomplete_and_tampered();
  puts("fixed ACK512/capsule4096 RAM protocol and owner rejection passed; no filesystem or USB "
       "hardware callbacks");
  return 0;
}
