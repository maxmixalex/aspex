#ifndef ASPEX_FINALIZER_FENCE_H
#define ASPEX_FINALIZER_FENCE_H

#include <stdint.h>

/* Internal immutable diagnostic target, not an application SDK ABI. */
#define AX_FENCE_MAGIC UINT32_C(0x314e4641)
#define AX_FENCE_READY UINT32_C(1)
#define AX_FENCE_KEY_NONE UINT32_MAX
#define AX_FENCE_WAIT UINT32_C(20)
#define AX_FENCE_OK INT32_C(0)
#define AX_FENCE_E_ARGUMENT (-INT32_C(1))
#define AX_FENCE_E_STATE (-INT32_C(2))
#define AX_FENCE_E_UNAVAILABLE (-INT32_C(6))
#define AX_FENCE_FS_READY UINT32_C(1)
#define AX_FENCE_CWD_READY UINT32_C(2)
#define AX_FENCE_SURFACE_READY UINT32_C(4)
#define AX_FENCE_DISPLAY_REQUESTED UINT32_C(8)
#define AX_FENCE_QUEUE_READY UINT32_C(1)
#define AX_FENCE_TIMER_READY UINT32_C(2)
#define AX_FENCE_SCANNER_REQUESTED UINT32_C(4)
#define AX_FENCE_STACK_BYTES UINT32_C(16384)
#define AX_FENCE_ARENA_PREFIX UINT32_C(4096)
#define AX_FENCE_ARENA_BYTES (AX_FENCE_ARENA_PREFIX + AX_FENCE_STACK_BYTES)
#define AX_FENCE_STACK_CANARY UINT32_C(0x464e4341)
#define AX_FENCE_DIRECTORY_END UINT32_C(0xf030501f)
#define AX_FENCE_MAX_ENTRIES UINT32_C(65536)

struct ax_fence_state {
  uint32_t magic;
  uint32_t phase;
  uint32_t flags;
  int32_t fs_status;
  int32_t cwd_status;
  int32_t surface_status;
  int32_t display_status;
  int32_t keyboard_status;
  uint32_t keyboard_flags;
  int32_t reason_status;
  uint32_t reason;
  uint32_t last_key;
  uint32_t key_count;
  uint32_t incoming_sp;
  uint32_t incoming_lr;
};

struct ax_fence_ops {
  uint32_t size;
  void* context;
  int32_t (*cwd)(void* context);
  int32_t (*surface)(void* context);
  int32_t (*display)(void* context);
  int32_t (*keyboard)(void* context, uint32_t* flags);
  int32_t (*reason)(void* context, uint32_t* value);
  uint32_t (*key_wait)(void* context, uint32_t timeout);
  void (*paint)(void* context, const struct ax_fence_state* state);
};

/* Readiness errors remain inside diagnostics. No operation grants filesystem
 * mutation, ordinary object restoration, or return to the original OS. */
int32_t ax_fence_prepare(struct ax_fence_state* state, const struct ax_fence_ops* ops,
                         int32_t fs_status, uint32_t incoming_sp, uint32_t incoming_lr);
int32_t ax_fence_poll(struct ax_fence_state* state, const struct ax_fence_ops* ops);
/* The primary entry stack is used only for allocation and final raw release.
 * The guarded arena owns its prefix and a separate 16 KiB descending stack.
 * A zero run result retains the entire arena and parks on its owned stack. */
void* ax_fence_allocate(uint32_t incoming_sp);
uint32_t ax_fence_run(int32_t fs_status, uint32_t incoming_sp, uint32_t incoming_lr, void* arena);

struct ax_fence_directory_entry {
  uint8_t attributes, padding[3];
  uint32_t size, opaque, next;
  uint8_t alias[16];
  uint32_t location[2];
};
struct ax_fence_inventory {
  int32_t first_status, next_status, close_status, status, handle;
  uint32_t seen, owns_handle, directory_end_observed;
};
struct ax_fence_inventory_ops {
  int32_t (*first)(struct ax_fence_directory_entry*, const char*);
  int32_t (*next)(int32_t, struct ax_fence_directory_entry*);
  int32_t (*close)(int32_t);
  void (*record)(const struct ax_fence_inventory*, const struct ax_fence_directory_entry*);
};
/* Raw original root-directory traversal; its record callback may perform the
 * separate strict read-only file probe. No LongName, content capture, repair,
 * writes or permission to mutate. Every successful
 * first() transfers exactly one handle; even a failed traversal closes once.
 * A close failure retains ownership uncertainty and never permits release. */
void ax_fence_inventory(struct ax_fence_inventory*, const struct ax_fence_inventory_ops*,
                        struct ax_fence_directory_entry*);
void ax_fence_probe_record(const struct ax_fence_inventory*,
                           const struct ax_fence_directory_entry*);

struct ax_fence_file_probe {
  int32_t open_status, close_status, status, handle;
  uint32_t attempted, opened, closed, owns_handle;
};
struct ax_fence_file_ops {
  int32_t (*open)(const uint16_t*, const char*);
  int32_t (*close)(int32_t);
  void (*record)(const struct ax_fence_file_probe*, const struct ax_fence_directory_entry*);
  int32_t (*capture)(int32_t, const struct ax_fence_directory_entry*);
};
/* Strict SFN-only synchronous open("r")/close. No read, create, repair or write.
 * The first error stops further file attempts. An uncertain close keeps its
 * owner live, preventing arena release even after the directory is closed. */
void ax_fence_check_file(struct ax_fence_file_probe*, const struct ax_fence_file_ops*,
                         const struct ax_fence_directory_entry*);
void ax_fence_file_record(const struct ax_fence_file_probe*,
                          const struct ax_fence_directory_entry*);

#define AX_FENCE_CONTENT_BYTES 3072u
#define AX_FENCE_MAX_FILE_BYTES (64u * 1024u * 1024u)
struct ax_fence_content {
  uint32_t pass, ordinal, size, offset, requested;
  int32_t result, status;
  uint32_t eof;
};
struct ax_fence_content_ops {
  int32_t (*read)(int32_t, void*, uint32_t);
  void (*record)(const struct ax_fence_content*, const uint8_t*);
};
/* Read only an already owned original handle, including an independent EOF
 * request. The caller retains that handle and must close it on every outcome.
 * pass/ordinal identify the current scan; this function never changes them. */
int32_t ax_fence_read_file(struct ax_fence_content*, const struct ax_fence_content_ops*, int32_t,
                           uint32_t, uint8_t[AX_FENCE_CONTENT_BYTES]);
void ax_fence_content_record(const struct ax_fence_content*, const uint8_t*);
void ax_fence_pass_record(uint32_t);

_Static_assert(sizeof(struct ax_fence_state) == 60, "fence diagnostic layout");
_Static_assert(sizeof(struct ax_fence_directory_entry) == 40, "original directory entry");
_Static_assert(sizeof(struct ax_fence_inventory) == 32, "read-only inventory diagnostics");
_Static_assert(sizeof(struct ax_fence_file_probe) == 32, "read-only file owner diagnostics");
_Static_assert(sizeof(struct ax_fence_content) == 32, "bounded content-read observation");
#endif
