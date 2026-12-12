#include "protocol.h"

static uint32_t get32(const uint8_t* p) {
  return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static void put32(uint8_t* p, uint32_t value) {
  for (unsigned i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (8 * i));
}
static void zero(uint8_t* p, size_t bytes) {
  while (bytes--)
    *p++ = 0;
}

uint32_t anr_crc32(const uint8_t* data, size_t bytes) {
  uint32_t crc = 0xffffffffu;
  while (bytes--) {
    crc ^= *data++;
    for (unsigned bit = 0; bit < 8; ++bit)
      crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
  }
  return ~crc;
}

void anr_reader_init(struct anr_reader* reader, const struct anr_backend* backend,
                     const uint8_t build_id[16]) {
  zero((uint8_t*)reader, sizeof(*reader));
  reader->backend = backend;
  for (unsigned i = 0; i < 16; ++i)
    reader->build_id[i] = build_id[i];
}

static int identify(struct anr_reader* reader, uint8_t* payload) {
  reader->known_geometry = 0;
  zero(reader->id, sizeof(reader->id));
  if (reader->backend->read_id(reader->backend->context, reader->id))
    return ANR_IO;
  /* Reviewed read-only profiles. The Hynix H27U1G8F2B ID repeats after four
   * bytes; require the complete observed eight-byte signature. Both profiles
   * have 2 KiB + 64-byte pages, 64 pages/block and 1024 blocks. See NAND_PROFILES.md.
   * No generic manufacturer/capacity decode is allowed to enable reads. */
  static const uint8_t samsung[5] = {0xec, 0xf1, 0x00, 0x95, 0x40};
  static const uint8_t hynix[8] = {0xad, 0xf1, 0x00, 0x1d, 0xad, 0xf1, 0x00, 0x1d};
  unsigned samsung_match = 1, hynix_match = 1;
  for (unsigned i = 0; i < 5; ++i)
    if (reader->id[i] != samsung[i])
      samsung_match = 0;
  for (unsigned i = 0; i < 8; ++i)
    if (reader->id[i] != hynix[i])
      hynix_match = 0;
  reader->known_geometry = (uint8_t)(samsung_match || hynix_match);
  for (unsigned i = 0; i < 8; ++i)
    payload[i] = reader->id[i];
  if (reader->known_geometry) {
    put32(payload + 8, ANR_MAIN_BYTES);
    put32(payload + 12, ANR_SPARE_BYTES);
    put32(payload + 16, ANR_PAGE_COUNT);
    put32(payload + 20, 64); /* physical pages per erase block */
  }
  put32(payload + 24, 1); /* raw bytes, ECC correction disabled */
  put32(payload + 28, reader->pages_read);
  for (unsigned i = 0; i < 16; ++i)
    payload[32 + i] = reader->build_id[i];
  put32(payload + 48, ANR_PAGE_BYTES);
#if defined(ANR_WINDOWS_FEATURE_V2)
  put32(payload + 52, ANR_RESPONSE_BYTES + 1u); /* fixed feature length incl. ID */
  put32(payload + 56, 2);                       /* symmetric zero-padded command transport */
#endif
#if defined(ANR_BOOT_CONFIG_INFO)
  put32(payload + 64, reader->boot_ocotp_ctrl);
  put32(payload + 68, reader->boot_ocotp_shadow);
  put32(payload + 72, reader->boot_chipid);
#endif
  return ANR_OK;
}

int anr_handle(struct anr_reader* reader, const uint8_t* request, size_t bytes,
               uint8_t response[ANR_RESPONSE_BYTES]) {
  uint32_t operation = 0, sequence = 0, page = 0, payload_bytes = 0;
  int status = ANR_BAD_FRAME;
  zero(response, ANR_RESPONSE_BYTES);
  if (!request || bytes != ANR_REQUEST_BYTES)
    goto done;
  operation = get32(request + 4);
  sequence = get32(request + 8);
  page = get32(request + 12);
  if (get32(request) != ANR_MAGIC || (operation >> 16) != ANR_VERSION || get32(request + 24) ||
      get32(request + 28) != anr_crc32(request, 28))
    goto done;
  if (reader->stopped) {
    status = ANR_STOPPED;
    goto done;
  }
  operation &= 0xffffu;
  switch (operation) {
  case ANR_INFO:
    if (page || get32(request + 16) || get32(request + 20)) {
      status = ANR_RANGE;
      break;
    }
    status = identify(reader, response + ANR_HEADER_BYTES);
    if (!status)
      payload_bytes = ANR_INFO_BYTES;
    break;
  case ANR_READ_PAGE:
#if defined(ANR_BOOT_CONFIG_INFO)
    status = ANR_BAD_OPERATION;
    break;
#else
    if (page >= ANR_PAGE_COUNT || get32(request + 16) || get32(request + 20) != ANR_PAGE_BYTES) {
      status = ANR_RANGE;
      break;
    }
    if (!reader->known_geometry) {
      status = ANR_UNKNOWN_NAND;
      break;
    }
    if (reader->backend->read_page(reader->backend->context, page, response + ANR_HEADER_BYTES)) {
      zero(response + ANR_HEADER_BYTES, ANR_PAGE_BYTES);
      status = ANR_IO;
      break;
    }
    ++reader->pages_read;
    payload_bytes = ANR_PAGE_BYTES;
    status = ANR_OK;
    break;
#endif
  case ANR_STOP:
    if (page || get32(request + 16) || get32(request + 20)) {
      status = ANR_RANGE;
      break;
    }
    reader->stopped = 1;
    status = ANR_OK;
    break;
  default:
    status = ANR_BAD_OPERATION;
    break;
  }
done:
  put32(response, ANR_MAGIC);
  put32(response + 4, (ANR_VERSION << 16) | (operation & 0xffffu));
  put32(response + 8, sequence);
  put32(response + 12, (uint32_t)status);
  put32(response + 16, page);
  put32(response + 20, payload_bytes);
  put32(response + 24, anr_crc32(response + ANR_HEADER_BYTES, payload_bytes));
  put32(response + 28, anr_crc32(response, 28));
  return status;
}
