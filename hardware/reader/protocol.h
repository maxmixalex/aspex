#ifndef ASPEX_NAND_READER_PROTOCOL_H
#define ASPEX_NAND_READER_PROTOCOL_H

#include <stddef.h>
#include <stdint.h>

/* RAM-only acquisition protocol. No address, register, or NAND-command field. */
#define ANR_MAGIC 0x31524e41u
#if defined(ANR_WINDOWS_FEATURE_V2)
#if ANR_WINDOWS_FEATURE_V2 != 1
#error Unsupported reader transport profile
#endif
#define ANR_VERSION 2u
#else
#define ANR_VERSION 1u
#endif
#define ANR_REQUEST_BYTES 32u
#define ANR_HEADER_BYTES 32u
#define ANR_MAIN_BYTES 2048u
#define ANR_SPARE_BYTES 64u
#define ANR_PAGE_BYTES (ANR_MAIN_BYTES + ANR_SPARE_BYTES)
#define ANR_PAGE_COUNT 65536u
#if defined(ASPEX_FINALIZER_OUTPUT)
/* Separate read-only terminal transport. Never link protocol.c/gpmi.c with
 * this profile; it uses no NAND geometry or NAND operation dispatcher. */
#if ASPEX_FINALIZER_OUTPUT != 1 || !defined(ANR_WINDOWS_FEATURE_V2)
#error Unsupported finalizer output transport profile
#endif
#define ANR_RESPONSE_BYTES (ANR_HEADER_BYTES + 1024u)
#else
#define ANR_RESPONSE_BYTES (ANR_HEADER_BYTES + ANR_PAGE_BYTES)
#endif
#if defined(ANR_BOOT_CONFIG_INFO)
#if ANR_BOOT_CONFIG_INFO != 1 || !defined(ANR_WINDOWS_FEATURE_V2) || defined(ASPEX_FINALIZER_OUTPUT)
#error Unsupported fixed boot-configuration INFO profile
#endif
#define ANR_INFO_BYTES 76u
#else
#define ANR_INFO_BYTES 64u
#endif

enum anr_operation { ANR_INFO = 1, ANR_READ_PAGE = 2, ANR_STOP = 3 };
enum anr_status {
  ANR_OK = 0,
  ANR_BAD_FRAME = -1,
  ANR_BAD_OPERATION = -2,
  ANR_RANGE = -3,
  ANR_UNKNOWN_NAND = -4,
  ANR_IO = -5,
  ANR_STOPPED = -6
};

struct anr_backend {
  void* context;
  int (*read_id)(void* context, uint8_t id[8]);
  int (*read_page)(void* context, uint32_t page, uint8_t raw[ANR_PAGE_BYTES]);
};

#if defined(ASPEX_FINALIZER_OUTPUT)
struct anr_reader {
  void* context;
  uint8_t stopped;
};
#else
struct anr_reader {
  const struct anr_backend* backend;
  uint32_t pages_read;
  uint8_t stopped;
  uint8_t known_geometry;
  uint8_t id[8];
  uint8_t build_id[16];
#if defined(ANR_BOOT_CONFIG_INFO)
  uint32_t boot_ocotp_ctrl, boot_ocotp_shadow, boot_chipid;
#endif
};
#endif

uint32_t anr_crc32(const uint8_t* data, size_t bytes);
void anr_reader_init(struct anr_reader* reader, const struct anr_backend* backend,
                     const uint8_t build_id[16]);
/* Always writes a fully initialized fixed-size response; lengths are untrusted. */
int anr_handle(struct anr_reader* reader, const uint8_t* request, size_t bytes,
               uint8_t response[ANR_RESPONSE_BYTES]);

#endif
