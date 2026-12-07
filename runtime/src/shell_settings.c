#include "ax_shell_settings.h"

#define SETTINGS_MAGIC 0x31535841u
static const char* const slots[] = {"/System/Settings/shell.a", "/System/Settings/shell.b"};

static ax_u32 le32(const ax_u8* p) {
  return (ax_u32)p[0] | ((ax_u32)p[1] << 8) | ((ax_u32)p[2] << 16) | ((ax_u32)p[3] << 24);
}
static void put32(ax_u8* p, ax_u32 value) {
  for (ax_u32 i = 0; i < 4u; ++i)
    p[i] = (ax_u8)(value >> (8u * i));
}
static ax_u32 checksum(const ax_u8* p) {
  ax_u32 crc = 0xFFFFFFFFu;
  for (ax_u32 i = 0; i < 28u; ++i) {
    crc ^= p[i];
    for (ax_u32 bit = 0; bit < 8u; ++bit)
      crc = (crc >> 1) ^ ((0u - (crc & 1u)) & 0xEDB88320u);
  }
  return ~crc;
}
static int valid(const struct ax_shell_preferences* p) {
  return p && p->language <= AX_SHELL_LANGUAGE_CHINESE && p->status <= AX_SHELL_STATUS_HIDDEN &&
         p->sort <= 3u;
}
static int equal(const struct ax_shell_preferences* a, const struct ax_shell_preferences* b) {
  return a->language == b->language && a->status == b->status && a->sort == b->sort;
}
void ax_shell_settings_defaults(struct ax_shell_settings* state) {
  if (state)
    *state =
        (struct ax_shell_settings){.values = {AX_SHELL_LANGUAGE_AUTO, AX_SHELL_STATUS_REMAINING, 0},
                                   .active_slot = AX_SHELL_SETTINGS_NO_SLOT};
}
ax_status ax_shell_settings_encode(const struct ax_shell_preferences* values, ax_u32 generation,
                                   ax_u8 out[AX_SHELL_SETTINGS_BYTES]) {
  if (!valid(values) || !out)
    return AX_E_ARGUMENT;
  put32(out, SETTINGS_MAGIC);
  put32(out + 4, (1u << 16) | AX_SHELL_SETTINGS_BYTES);
  put32(out + 8, generation);
  put32(out + 12, values->language);
  put32(out + 16, values->status);
  put32(out + 20, values->sort);
  put32(out + 24, 0);
  put32(out + 28, checksum(out));
  return AX_OK;
}
ax_status ax_shell_settings_decode(const ax_u8* data, ax_u32 bytes,
                                   struct ax_shell_preferences* values, ax_u32* generation) {
  if (!data || !values || !generation)
    return AX_E_ARGUMENT;
  if (bytes < 8u || le32(data) != SETTINGS_MAGIC)
    return AX_E_TYPE;
  if ((le32(data + 4) >> 16) != 1u)
    return AX_E_ABI;
  if (bytes != AX_SHELL_SETTINGS_BYTES || (le32(data + 4) & 0xFFFFu) != bytes || le32(data + 24) ||
      le32(data + 28) != checksum(data))
    return AX_E_TYPE;
  struct ax_shell_preferences candidate = {le32(data + 12), le32(data + 16), le32(data + 20)};
  if (!valid(&candidate))
    return AX_E_TYPE;
  *values = candidate;
  *generation = le32(data + 8);
  return AX_OK;
}

static int read_api(const struct ax_api* api) {
  return api && api->paths && api->paths->open && api->file_read && api->file_close;
}
static ax_status read_slot(const struct ax_api* api, ax_u32 slot,
                           struct ax_shell_preferences* values, ax_u32* generation) {
  ax_i32 handle = api->paths->open(api->context, slots[slot], AX_PATH_READ);
  if (handle < 0)
    return handle;
  ax_u8 record[AX_SHELL_SETTINGS_BYTES + 1u];
  ax_u32 used = 0;
  ax_status status = AX_OK;
  while (used < sizeof(record)) {
    ax_i32 got = api->file_read(api->context, handle, record + used, sizeof(record) - used);
    if (got < 0 || (ax_u32)got > sizeof(record) - used) {
      status = got < 0 ? got : AX_E_IO;
      break;
    }
    if (!got)
      break;
    used += (ax_u32)got;
  }
  ax_status closed = api->file_close(api->context, handle);
  if (!status)
    status = closed;
  return status ? status : ax_shell_settings_decode(record, used, values, generation);
}
static ax_status load_error(ax_status status) {
  return status == AX_OK || status == AX_E_NOT_FOUND || status == AX_E_TYPE ? AX_OK : status;
}
ax_status ax_shell_settings_load(const struct ax_api* api, struct ax_shell_settings* state) {
  if (!state)
    return AX_E_ARGUMENT;
  ax_shell_settings_defaults(state);
  if (!read_api(api)) {
    state->blocked = AX_E_UNAVAILABLE;
    return state->blocked;
  }
  struct ax_shell_preferences values[2];
  ax_u32 generation[2];
  ax_status status[2];
  for (ax_u32 i = 0; i < 2u; ++i) {
    status[i] = read_slot(api, i, &values[i], &generation[i]);
    if (!status[i])
      state->valid_slots |= 1u << i;
    ax_status error = load_error(status[i]);
    if (error && !state->blocked)
      state->blocked = error;
  }
  ax_u32 selected = state->valid_slots & 1u ? 0u : 1u;
  if (state->valid_slots == 3u) {
    ax_u32 difference = generation[1] - generation[0];
    if ((!difference && !equal(&values[0], &values[1])) || difference == 0x80000000u) {
      state->blocked = AX_E_DIRTY;
      return state->blocked;
    }
    if (difference && difference < 0x80000000u)
      selected = 1;
  }
  if (state->valid_slots) {
    state->values = values[selected];
    state->generation = generation[selected];
    state->active_slot = selected;
  }
  if (state->blocked)
    return state->blocked;
  return !state->valid_slots && (status[0] == AX_E_TYPE || status[1] == AX_E_TYPE) ? AX_E_DIRTY
                                                                                   : AX_OK;
}

static ax_status directory(const struct ax_api* api, const char* path) {
  ax_status status = api->paths->mkdir(api->context, path);
  if (status != AX_E_EXISTS)
    return status;
  struct ax_path_info info;
  status = api->paths->stat(api->context, path, &info);
  return status ? status : (info.attributes & AX_PATH_DIRECTORY) ? AX_OK : AX_E_NOT_DIR;
}
ax_status ax_shell_settings_save(const struct ax_api* api, struct ax_shell_settings* state,
                                 const struct ax_shell_preferences* values) {
  if (!state || !valid(values) || state->active_slot > AX_SHELL_SETTINGS_NO_SLOT)
    return AX_E_ARGUMENT;
  if (state->blocked)
    return state->blocked;
  if (!read_api(api) || !api->file_write || !api->paths->mkdir || !api->paths->stat)
    return AX_E_UNAVAILABLE;
  /* A launched child or host session can have replaced the settings since
   * this page opened. Do not overwrite a newer or future-version record. */
  struct ax_shell_settings observed;
  ax_status status = ax_shell_settings_load(api, &observed);
  if (observed.blocked || (status && status != AX_E_DIRTY))
    return status;
  if (observed.active_slot != state->active_slot || observed.generation != state->generation ||
      !equal(&observed.values, &state->values))
    return AX_E_BUSY;
  status = directory(api, "/System");
  if (!status)
    status = directory(api, "/System/Settings");
  if (status)
    return status;
  ax_u32 target = state->active_slot == AX_SHELL_SETTINGS_NO_SLOT ? 0u : state->active_slot ^ 1u;
  ax_u32 generation = state->generation + 1u;
  ax_u8 record[AX_SHELL_SETTINGS_BYTES];
  status = ax_shell_settings_encode(values, generation, record);
  if (status)
    return status;
  ax_i32 handle = api->paths->open(api->context, slots[target],
                                   AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_TRUNCATE);
  if (handle < 0)
    return handle;
  ax_u32 used = 0;
  while (used < sizeof(record)) {
    ax_i32 wrote = api->file_write(api->context, handle, record + used, sizeof(record) - used);
    if (wrote <= 0 || (ax_u32)wrote > sizeof(record) - used) {
      status = wrote < 0 ? wrote : AX_E_IO;
      break;
    }
    used += (ax_u32)wrote;
  }
  ax_status closed = api->file_close(api->context, handle);
  if (!status)
    status = closed;
  if (status)
    return status;
  struct ax_shell_preferences verified;
  ax_u32 verified_generation;
  status = read_slot(api, target, &verified, &verified_generation);
  if (status)
    return status;
  if (!equal(values, &verified) || verified_generation != generation)
    return AX_E_IO;
  state->values = verified;
  state->generation = generation;
  state->active_slot = target;
  state->valid_slots |= 1u << target;
  return AX_OK;
}
