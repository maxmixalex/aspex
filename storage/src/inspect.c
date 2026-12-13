#include "ax_exchange_inspect.h"

static ax_u32 word(const ax_u8* p) {
  return p[0] | ((ax_u32)p[1] << 8) | ((ax_u32)p[2] << 16) | ((ax_u32)p[3] << 24);
}
static int zero(const ax_u8* p, ax_u32 count) {
  ax_u32 value = 0;
  while (count--)
    value |= *p++;
  return value == 0;
}
static ax_u32 crc(const ax_u8* p) {
  ax_u32 value = 0xffffffffu;
  for (ax_u32 i = 0; i < 508; ++i) {
    value ^= p[i];
    for (ax_u32 bit = 0; bit < 8; ++bit)
      value = (value >> 1) ^ ((0u - (value & 1u)) & 0xedb88320u);
  }
  return ~value;
}
static ax_status reject(struct ax_exchange_inspect_pair* out, ax_u32 reason) {
  out->reason = reason;
  return reason == AX_INSPECT_DIRTY || reason == AX_INSPECT_GROWING ? AX_E_DIRTY : AX_E_TYPE;
}
static ax_status select_pair(struct ax_exchange_inspect_pair* p) {
  ax_u32 valid =
      (p->slot[0].state == AX_INSPECT_SLOT_VALID) + (p->slot[1].state == AX_INSPECT_SLOT_VALID);
  if (valid != 2)
    return reject(p, valid == 1 ? AX_INSPECT_SINGLE_RECORD : AX_INSPECT_BAD_RECORD);
  ax_u32 a = p->slot[0].generation, b = p->slot[1].generation;
  if (!a || !b || a == b || (a > b ? a - b : b - a) != 1)
    return reject(p, AX_INSPECT_GENERATION);
  p->selected = a > b ? 0u : 1u;
  p->generation = p->slot[p->selected].generation;
  return AX_OK;
}
ax_status ax_exchange_inspect_selectors(const ax_u8 bytes[2][512],
                                        struct ax_exchange_inspect_pair* out) {
  if (!bytes || !out)
    return AX_E_ARGUMENT;
  *out = (struct ax_exchange_inspect_pair){.selected = 0xffffffffu};
  for (ax_u32 i = 0; i < 2; ++i) {
    const ax_u8* b = bytes[i];
    struct ax_exchange_inspect_slot* s = &out->slot[i];
    s->generation = word(b + 8);
    s->bank = word(b + 12);
    s->version = word(b + 4);
    s->state = zero(b, 512) ? AX_INSPECT_SLOT_ZERO : AX_INSPECT_SLOT_INVALID;
    if (word(b) == 0x33534c41u && s->version == 1 && s->bank <= 1 && zero(b + 16, 492) &&
        word(b + 508) == crc(b))
      s->state = AX_INSPECT_SLOT_VALID;
  }
  if (out->slot[0].state == AX_INSPECT_SLOT_ZERO && out->slot[1].state == AX_INSPECT_SLOT_ZERO) {
    out->legacy_zero = 1;
    return AX_OK;
  }
  ax_status status = select_pair(out);
  if (status)
    return status;
  out->bank = out->slot[out->selected].bank;
  if (out->slot[0].bank != out->slot[1].bank)
    return reject(out, AX_INSPECT_BANK_CONFLICT);
  return AX_OK;
}
static int header(const ax_u8* b, ax_u32 size, struct ax_exchange_inspect_slot* s) {
  s->state = AX_INSPECT_SLOT_INVALID;
  s->version = word(b + 4);
  s->generation = word(b + 12);
  s->sectors = word(b + 16);
  s->flags = word(b + 20);
  s->limit = s->version == 1 ? s->sectors : word(b + 24);
  s->boot_crc = word(b + 28);
  if (word(b) != 0x32535841u || (s->version != 1 && s->version != 2) || word(b + 8) != 32 ||
      !zero(b + 32, 476) || word(b + 508) != crc(b) || s->sectors < 128 || s->limit < s->sectors ||
      s->limit > (0x7fffffffu - 4096u) / 512u || size < 4096u + s->sectors * 512u ||
      size > 4096u + s->limit * 512u || (size - 4096u) % 512u)
    return 0;
  if (s->version == 1) {
    if ((s->flags & ~1u) || word(b + 24) || s->boot_crc || size != 4096u + s->sectors * 512u)
      return 0;
  } else if ((s->flags & ~3u) || ((s->flags & 2u) && ((s->flags & 1u) || s->limit <= s->sectors)) ||
             (!(s->flags & 2u) && s->boot_crc)) {
    return 0;
  }
  s->state = AX_INSPECT_SLOT_VALID;
  return 1;
}
ax_status ax_exchange_inspect_headers(const ax_u8 bytes[2][512], ax_u32 size,
                                      struct ax_exchange_inspect_pair* out) {
  if (!bytes || !out)
    return AX_E_ARGUMENT;
  *out = (struct ax_exchange_inspect_pair){.selected = 0xffffffffu, .backing_bytes = size};
  for (ax_u32 i = 0; i < 2; ++i)
    (void)header(bytes[i], size, &out->slot[i]);
  ax_status status = select_pair(out);
  if (status)
    return status;
  const struct ax_exchange_inspect_slot *a = &out->slot[0], *b = &out->slot[1];
  const struct ax_exchange_inspect_slot* selected = &out->slot[out->selected];
  out->sectors = selected->sectors;
  out->limit = selected->limit;
  if (selected->flags & 1u)
    return reject(out, AX_INSPECT_DIRTY);
  if (selected->flags & 2u)
    return reject(out, AX_INSPECT_GROWING);
  if (a->version != b->version || a->sectors != b->sectors || a->limit != b->limit ||
      a->boot_crc != b->boot_crc || ((a->flags ^ b->flags) & 2u))
    return reject(out, AX_INSPECT_GEOMETRY_CONFLICT);
  return AX_OK;
}
