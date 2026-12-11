/* SPDX-License-Identifier: GPL-2.0-or-later
 * Read-only block accounting without per-block Python callbacks. */
#include <stddef.h>
#include <stdint.h>
#include <unicorn/arm.h>
#include <unicorn/unicorn.h>
struct phase_record {
  uint64_t basic_blocks;
  int64_t stack_observed_bytes;
  uint32_t returned;
};
typedef uc_err (*read_register)(uc_engine*, int, void*);
typedef uc_err (*stop_emulation)(uc_engine*);
struct phase_sampler {
  uint64_t blocks, start_block;
  uint32_t min_sp, phase_min_sp, initial_sp, entry_pc, return_pc, active, count, capacity;
  int32_t error;
  read_register read;
  stop_emulation stop;
};
size_t cas_phase_sampler_bytes(uint32_t capacity) {
  return sizeof(struct phase_sampler) + (size_t)capacity * sizeof(struct phase_record);
}
void cas_phase_sampler_init(void* opaque, uint32_t initial_sp, uint32_t entry_pc, uint32_t capacity,
                            read_register read, stop_emulation stop) {
  struct phase_sampler* s = opaque;
  *s = (struct phase_sampler){.min_sp = initial_sp,
                              .initial_sp = initial_sp,
                              .entry_pc = entry_pc,
                              .capacity = capacity,
                              .read = read,
                              .stop = stop};
}
static int reg(uc_engine* uc, struct phase_sampler* s, int number, uint32_t* value) {
  uc_err status = s->read(uc, number, value);
  if (!status)
    return 1;
  s->error = (int32_t)status;
  s->stop(uc);
  return 0;
}
void cas_phase_sampler_block(uc_engine* uc, uint64_t address, uint32_t size, void* opaque) {
  (void)size;
  struct phase_sampler* s = opaque;
  ++s->blocks;
  uint32_t sp;
  if (!reg(uc, s, UC_ARM_REG_SP, &sp))
    return;
  if (sp < s->min_sp)
    s->min_sp = sp;
  if (s->active) {
    if (sp < s->phase_min_sp)
      s->phase_min_sp = sp;
    if (address == s->return_pc) {
      uint32_t value;
      if (!reg(uc, s, UC_ARM_REG_R0, &value))
        return;
      if (s->count == s->capacity) {
        s->error = -1;
        s->stop(uc);
        return;
      }
      struct phase_record* phases = (struct phase_record*)(s + 1);
      phases[s->count++] = (struct phase_record){s->blocks - s->start_block,
                                                 (int64_t)s->initial_sp - s->phase_min_sp, value};
      s->active = 0;
    }
  }
  if (address == s->entry_pc) {
    uint32_t lr;
    if (!reg(uc, s, UC_ARM_REG_LR, &lr))
      return;
    s->active = 1;
    s->start_block = s->blocks;
    s->phase_min_sp = sp;
    s->return_pc = lr & ~1u;
  }
}
