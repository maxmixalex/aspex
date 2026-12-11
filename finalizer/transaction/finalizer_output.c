#include "ax_finalizer_output.h"
#include "ax_sha256.h"
#include "aspex_boot.h"

static uint32_t get(const uint8_t* p) {
  return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static void put(uint8_t* p, uint32_t value) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(value >> (8u * i));
}
static int same(const void* left, const void* right, uint32_t bytes) {
  const uint8_t *a = left, *b = right;
  for (uint32_t i = 0; i < bytes; ++i)
    if (a[i] != b[i])
      return 0;
  return 1;
}
static void copy(void* destination, const void* source, uint32_t bytes) {
  uint8_t* d = destination;
  const uint8_t* s = source;
  for (uint32_t i = 0; i < bytes; ++i)
    d[i] = s[i];
}
static int overlap(const void* a, size_t an, const void* b, size_t bn) {
  uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
  return !x || !y || an > UINTPTR_MAX - x || bn > UINTPTR_MAX - y || (x < y + bn && y < x + an);
}
static void hash(const void* data, uint32_t bytes, uint8_t out[32]) {
  struct ax_sha256 state;
  ax_sha256_begin(&state);
  ax_sha256_update(&state, data, bytes);
  ax_sha256_end(&state, out);
}
uint32_t anr_crc32(const uint8_t* data, size_t bytes) {
  uint32_t crc = 0xffffffffu;
  while (bytes--) {
    crc ^= *data++;
    for (uint32_t bit = 0; bit < 8; ++bit)
      crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
  }
  return ~crc;
}
int ax_finalizer_output_stop_complete(const struct ax_finalizer_output* out,
                                      const struct anr_usb* usb) {
  if (!out || !usb || usb->reader != &out->reader || !out->reader.stopped || !out->stop_requested ||
      !usb->response_delivered || usb->response[0] != 2)
    return 0;
  const uint8_t* response = usb->response + 1;
  return get(response) == AX_FINALIZER_OUTPUT_MAGIC && get(response + 4) == 0x10003u &&
         get(response + 8) == out->stop_requested && !get(response + 12) && !get(response + 16) &&
         !get(response + 20) && !get(response + 24) &&
         get(response + 28) == anr_crc32(response, 28);
}
int32_t ax_finalizer_output_init(struct ax_finalizer_output* out,
                                 const struct ax_finalizer_admission* admission,
                                 const struct ax_finalizer_terminal_report* report,
                                 const uint8_t* proof) {
  if (!out || !admission || !report || overlap(out, sizeof *out, report, sizeof *report) ||
      ax_finalizer_admission_overlap(admission, out, sizeof *out) ||
      (proof && overlap(out, sizeof *out, proof, 1024)))
    return AX_REMOVAL_E_ARGUMENT;
  const uint8_t* fresh = (const uint8_t*)out;
  for (uint32_t i = 0; i < sizeof *out; ++i)
    if (fresh[i])
      return AX_REMOVAL_E_RECOVERY;
  int32_t status = ax_finalizer_admission_terminal(admission, report->sealed_record);
  if (status)
    return status;
  if (!same(report->magic, "AXFTERM2", 8) || report->version != 2 || report->bytes != 1024 ||
      (report->stage != 7 && report->stage != 9) || report->status || report->fs_owned != 1 ||
      report->producer_owned != 1 || report->worker_owned != 1 || report->poisoned ||
      report->unknown_owners || !report->member_count)
    return AX_REMOVAL_E_CONFLICT;
  uint32_t continuation = get(admission->package + AX_FINALIZER_ADMISSION_MODE_OFFSET);
  if ((report->stage == 9) != !!continuation ||
      (continuation ? (report->removed_controls != 2 || report->absent_controls != 2 ||
                       report->freed_control_clusters != 2)
                    : (report->removed_controls || report->absent_controls ||
                       report->freed_control_clusters)))
    return AX_REMOVAL_E_CONFLICT;
  uint8_t digest[32];
  status = ax_finalizer_admission_digest(admission, digest);
  if (status)
    return status;
  if (!same(digest, report->admission_sha256, 32))
    return AX_REMOVAL_E_CONFLICT;
  struct ax_removal_record sealed;
  status = ax_removal_decode(report->sealed_record, 512, &sealed);
  if (status || !same(report->code_sha256, sealed.hash[AX_REMOVAL_FINALIZER_IMAGE], 32) ||
      !same(report->plan_sha256, sealed.hash[AX_REMOVAL_PLAN], 32) ||
      !same(report->capsule_sha256, sealed.hash[AX_REMOVAL_EXPECTED_CAPSULE], 32) ||
      !same(report->inventory_sha256, sealed.hash[AX_REMOVAL_TERMINAL_INVENTORY], 32))
    return AX_REMOVAL_E_CONFLICT;
  const uint8_t* expected = 0;
  if (continuation && ax_finalizer_admission_control_proof(admission, &expected))
    return AX_REMOVAL_E_CONFLICT;
  if (!proof || (expected && proof != expected) || !same(proof, "AXFCTL01", 8) ||
      get(proof + 8) != 1 || get(proof + 12) != 1024 || !same(proof + 16, sealed.transaction, 16) ||
      !same(proof + 64, report->sealed_record, 512))
    return AX_REMOVAL_E_CONFLICT;
  hash(report->sealed_record, 512, digest);
  if (!same(proof + 32, digest, 32))
    return AX_REMOVAL_E_CONFLICT;
  out->report = report;
  out->proof = proof;
  copy(out->info, "AXFOUT01", 8);
  put(out->info + 8, 1);
  put(out->info + 12, AX_FINALIZER_OUTPUT_INFO_BYTES);
  put(out->info + 16, AX_BOOT_REVISION);
  put(out->info + 20, report->stage);
  put(out->info + 24, 1024);
  put(out->info + 28, 1024);
  copy(out->info + 32, sealed.transaction, 16);
  copy(out->info + 48, report->admission_sha256, 32);
  copy(out->info + 80, report->code_sha256, 32);
  hash(report, 1024, out->info + 112);
  hash(proof, 1024, out->info + 144);
  put(out->info + 176, 1); /* read-only; never an apply authorization */
  put(out->info + 180, 1024);
  put(out->info + 184, ANR_USB_RESPONSE_BYTES);
  out->reader.context = out;
  out->initialized = 1;
  return 0;
}
int anr_handle(struct anr_reader* reader, const uint8_t* request, size_t bytes,
               uint8_t response[ANR_RESPONSE_BYTES]) {
  for (uint32_t i = 0; i < ANR_RESPONSE_BYTES; ++i)
    response[i] = 0;
  uint32_t operation = 0, sequence = 0, selection = 0, payload = 0;
  int32_t status = ANR_BAD_FRAME;
  if (!reader || !reader->context || !request || bytes != 32)
    goto done;
  struct ax_finalizer_output* out = reader->context;
  if (!out->initialized || &out->reader != reader)
    goto done;
  operation = get(request + 4);
  sequence = get(request + 8);
  selection = get(request + 12);
  if (get(request) != AX_FINALIZER_OUTPUT_MAGIC || operation >> 16 != 1 || !sequence ||
      get(request + 24) || get(request + 28) != anr_crc32(request, 28))
    goto done;
  operation &= 0xffffu;
  if (reader->stopped) {
    status = ANR_STOPPED;
    goto done;
  }
  status = ANR_RANGE;
  if (get(request + 16))
    goto done;
  if (operation == AX_OUTPUT_INFO && !selection && !get(request + 20)) {
    copy(response + 32, out->info, AX_FINALIZER_OUTPUT_INFO_BYTES);
    payload = AX_FINALIZER_OUTPUT_INFO_BYTES;
    out->identified = 1;
  } else if (operation == AX_OUTPUT_READ && out->identified && selection <= 1 &&
             get(request + 20) == 1024) {
    const void* source = selection ? out->proof : (const void*)out->report;
    uint8_t digest[32];
    hash(source, 1024, digest);
    if (!same(digest, out->info + 112u + 32u * selection, 32)) {
      reader->stopped = 1;
      status = ANR_IO;
      goto done;
    }
    copy(response + 32, source, 1024);
    payload = 1024;
    ++out->reads;
  } else if (operation == AX_OUTPUT_STOP && !selection && !get(request + 20)) {
    reader->stopped = 1;
    out->stop_requested = sequence;
  } else {
    if (operation < AX_OUTPUT_INFO || operation > AX_OUTPUT_STOP)
      status = ANR_BAD_OPERATION;
    goto done;
  }
  status = ANR_OK;
done:
  put(response, AX_FINALIZER_OUTPUT_MAGIC);
  put(response + 4, (1u << 16) | (operation & 0xffffu));
  put(response + 8, sequence);
  put(response + 12, (uint32_t)status);
  put(response + 16, selection);
  put(response + 20, payload);
  put(response + 24, anr_crc32(response + 32, payload));
  put(response + 28, anr_crc32(response, 28));
  return status;
}
