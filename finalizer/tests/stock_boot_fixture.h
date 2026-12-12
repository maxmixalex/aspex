#ifndef ASPEX_STOCK_BOOT_FIXTURE_H
#define ASPEX_STOCK_BOOT_FIXTURE_H
#include "ax_stock_boot_quiet.h"
static struct ax_stock_boot_snapshot boot_ready_fixture(void) {
  struct ax_stock_boot_snapshot ready = {0};
  ready.count = 7;
  ready.head = 0x1bdccu;
  ready.current = ready.execute = 0xa3c4u;
  ready.worker_count = ready.msc_ready = 1;
  ready.worker_queue = 0x189fcu;
  ready.flags[3] = 0x44acu;
  ready.irq_slots[0] = ready.irq_slots[2] = 0x2ea91u;
  ready.event[0] = 1;
  ready.event[5] = ready.event[11] = 255;
  static const uint32_t identities[7][8] = {
      {0x1bdcc, 0x2814d, 0x4154494d, 0x1be68, 1024, 4, 3, 0},
      {0x181cc, 0x2ea73, 0x18194, 0x184e8, 1300, 5, 5, 0x18194},
      {0x18a34, 0x26ed1, 0x189fc, 0x18b10, 1024, 15, 5, 0x189fc},
      {0x1d014, 0x2aa79, 0, 0x1cae8, 512, 0, 5, 0x1cf40},
      {0x1cf78, 0x2ab91, 0, 0x1cd08, 512, 1, 5, 0x1cf08},
      {0x1f3f8, 0x3afec1, 0, 0x1f164, 512, 3, 5, 0x1f3c0},
      {0xa3c4, 0x13b10f, 0, 0xa460, 28672, 20, 0, 0},
  };
  for (uint32_t i = 0; i < 7; ++i) {
    const uint32_t* f = identities[i];
    struct ax_stock_boot_task* t = &ready.tasks[i];
    t->address = f[0];
    t->words[0] = 0x54485244u;
    t->words[18] = f[1];
    t->words[19] = f[2];
    t->words[3] = f[3];
    t->words[4] = f[3] + f[4] - 1u;
    t->words[5] = f[4];
    t->words[12] = t->words[16] = f[5];
    t->words[13] = f[6];
    t->words[28] = f[7];
    if (f[7]) {
      t->words[20] = 0xffffffffu;
      t->words[27] = 0x27ffdu;
      t->words[29] = t->words[30] = t->address;
    }
  }
  for (uint32_t i = 0; i < ready.count; ++i) {
    ready.tasks[i].words[36] = ready.tasks[(i + 1u) % ready.count].address;
    ready.tasks[i].words[37] = ready.tasks[(i + ready.count - 1u) % ready.count].address;
  }
  static const uint32_t geometry[5][4] = {
      {2, 80, 0x18268, 0x184e8}, {2, 8, 0x18ad0, 0x18b10}, {1, 8, 0x1d184, 0x1d1a4},
      {1, 8, 0x1cce8, 0x1cd08},  {4, 4, 0x1f364, 0x1f3a4},
  };
  for (uint32_t i = 0; i < 5; ++i) {
    uint32_t* q = ready.queues[i];
    q[0] = 0x51554555u;
    q[2] = geometry[i][0];
    q[3] = q[5] = geometry[i][1];
    q[6] = q[8] = q[9] = geometry[i][2];
    q[7] = geometry[i][3];
    q[10] = ready.tasks[i + 1u].address;
    q[11] = 1;
  }
  return ready;
}
#endif
