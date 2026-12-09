#include "stock_services.h"
#include <stddef.h>
#ifdef ASPEX_EXPERIMENTAL_OBJECTS
#include "objects.h"
#include "ax_transfer.h"
#endif
#ifdef ASPEX_EXPERIMENTAL_THREADS
#include "threads.h"
#endif
#define SCOPE_MAGIC 0x34534341u
/* external FAT handles never use raw. This tag distinguishes a larger private
 * transient descriptor without changing the ordinary descriptor/RAM layout. */
#define TRANSIENT_RAW (-2147483647)
#define TRANSIENT_RETIRED_RAW (-2147483646)
#define OBJECT_BACKING_MODE 0x80000001u
#ifdef ASPEX_EXPERIMENTAL_OBJECTS
struct object_file {
  struct ax_scope_file file;
  struct ax_object_identity identity;
};
#ifdef __arm__
_Static_assert(sizeof(struct object_file) == 56, "read-only backing owner");
#endif
#endif
struct transient_file {
  struct ax_scope_file file;
  ax_status close_error;
  ax_u32 deleted;
  char path[40];
};

struct ax_service_scope* ax_resource_scope_any(void* context) {
  struct ax_service_scope* s = context;
  return s && s->magic == SCOPE_MAGIC ? s : (void*)0;
}
static struct ax_service_scope* scope(void* context) {
  struct ax_service_scope* s = ax_resource_scope_any(context);
#ifdef ASPEX_EXPERIMENTAL_THREADS
  if (s && s->thread_backend && s->thread_backend->current() != s->foreground_thread)
    return (void*)0;
#endif
  return s;
}
struct ax_service_scope* ax_resource_scope(void* context) {
  return scope(context);
}
ax_status ax_services_volume_creation_check(struct ax_service_scope* s) {
  if (!scope(s) || !s->backend || !s->backend->open || !s->backend->close)
    return AX_E_ARGUMENT;
  if (s->path_parent || s->child_scopes || s->files || s->directories)
    return AX_E_BUSY;
  if (s->path_volume)
    return AX_E_EXISTS;
  static const char* const protected_names[] = {"ASPEXUSB.DAT", "ASPEXALT.DAT", "AX3MIG0.DAT",
                                                "AX3MIG1.DAT",  "AX3RET0.DAT",  "AX3RET1.DAT"};
  for (ax_u32 i = 0; i < sizeof(protected_names) / sizeof(protected_names[0]); ++i) {
    ax_u16 name[16];
    ax_u32 n = 0;
    do {
      name[n] = (ax_u8)protected_names[i][n];
    } while (name[n++]);
    ax_i32 handle = s->backend->open(name, "r");
    if (handle >= 0)
      return s->backend->close(handle) ? AX_E_IO : AX_E_DIRTY;
    if ((ax_u32)handle != 0xf030500cu)
      return AX_E_IO;
  }
  return AX_OK;
}
void ax_resource_scope_begin(struct ax_service_scope* s, ax_u32 app_id,
                             const struct ax_resource_backend* backend) {
  ax_u8* p = (ax_u8*)s;
  for (ax_u32 i = 0; i < sizeof(*s); ++i)
    p[i] = 0;
  s->magic = SCOPE_MAGIC;
  s->app_id = app_id;
  s->backend = backend;
  s->next_token = 1;
}
void ax_services_workspace(struct ax_service_scope* s, struct ax_api* api, void* workspace,
                           const struct ax_workspace_backend* backend) {
  if (!scope(s) || !api || api->context != s || !workspace || !backend || !backend->read ||
      !backend->replace)
    return;
  s->workspace = workspace;
  s->workspace_backend = backend;
  api->capabilities |= AX_CAP_WORKSPACE_FILES;
}
ax_status ax_services_share_volume(struct ax_service_scope* child,
                                   struct ax_service_scope* parent) {
  if (!scope(child) || !scope(parent) || child == parent || child->path_volume ||
      child->path_parent || child->files || child->directories || !parent->paths)
    return AX_E_ARGUMENT;
  /* Synchronous nesting only; a session outlives all its children. */
  for (struct ax_service_scope* at = parent; at; at = at->path_parent)
    if (at == child)
      return AX_E_ARGUMENT;
  if (parent->child_scopes == 0xffffffffu)
    return AX_E_RESOURCE;
  parent->child_scopes++;
  child->paths = parent->paths;
  child->path_parent = parent;
  child->session_tokens = parent->session_tokens ? parent->session_tokens : &parent->next_token;
  return AX_OK;
}
static ax_u32* tokens(struct ax_service_scope* s) {
  return s->session_tokens ? s->session_tokens : &s->next_token;
}
static ax_i32 path_open(void*, const char*, ax_u32);
static ax_i32 private_open(struct ax_service_scope*, const char*, ax_u32);
static struct ax_scope_file* file(struct ax_service_scope* s, ax_i32 token) {
  if (!s || token <= 0)
    return (void*)0;
  for (struct ax_scope_file* f = s->files; f; f = f->next)
    if (f->token == token && f->raw != TRANSIENT_RETIRED_RAW &&
        !(f->raw == TRANSIENT_RAW && !f->external))
      return f;
  return (void*)0;
}
static int readable(ax_u32 mode) {
  return mode == AX_FILE_READ || mode == AX_FILE_UPDATE || mode == AX_FILE_REPLACE ||
         mode == AX_FILE_APPEND_READ || mode == OBJECT_BACKING_MODE;
}
static int writable(ax_u32 mode) {
  return mode >= AX_FILE_WRITE && mode <= AX_FILE_APPEND_READ;
}
static int append_mode(ax_u32 mode) {
  return mode == AX_FILE_APPEND || mode == AX_FILE_APPEND_READ;
}
static ax_i32 stream_size(struct ax_service_scope* s, struct ax_scope_file* f) {
  if (f->external)
    return s->paths->size(f->external);
  if (!s->backend->size)
    return AX_E_UNAVAILABLE;
#ifdef ASPEX_EXPERIMENTAL_OBJECTS
  if (f->mode == OBJECT_BACKING_MODE) {
    if (s->child_scopes)
      return AX_E_BUSY;
    if (f->write_error)
      return f->write_error;
    const struct ax_object_identity* identity = &((const struct object_file*)f)->identity;
    ax_status status = ax_objects_identity_check(identity);
    ax_i32 size = status ? status : s->backend->size(f->raw);
    if (!status)
      status = ax_objects_identity_check(identity);
    if (!status && size < 0)
      status = AX_E_IO;
    if (!status && (ax_u32)size != f->length)
      status = AX_E_DIRTY;
    if (status)
      f->write_error = status;
    return status ? status : size;
  }
#endif
  ax_i32 size = s->backend->size(f->raw);
  return size < 0 ? AX_E_IO : size;
}
static ax_status stream_seek(struct ax_service_scope* s, struct ax_scope_file* f, ax_u32 position) {
  if (f->external) {
    ax_i32 result = s->paths->seek(f->external, (ax_i32)position, AX_SEEK_SET);
    return result < 0 ? result : (ax_u32)result == position ? AX_OK : AX_E_IO;
  }
  if (!s->backend->seek)
    return AX_E_UNAVAILABLE;
  return s->backend->seek(f->raw, (ax_i32)position, AX_SEEK_SET) ? AX_E_IO : AX_OK;
}
static ax_i32 stream_write(struct ax_service_scope* s, struct ax_scope_file* f, const void* data,
                           ax_u32 count) {
  ax_i32 result = f->external ? s->paths->write(f->external, data, count)
                              : s->backend->write(f->raw, data, count);
  if (!f->external && result < 0)
    return AX_E_IO;
  return result >= 0 && (ax_u32)result > count ? AX_E_IO : result;
}
static ax_i32 open_named(struct ax_service_scope* s, const ax_u16* name, ax_u32 mode) {
  static const char* const modes[] = {"r", "w", "r+", "w+", "a", "a+"};
  if (mode < AX_FILE_READ || mode > AX_FILE_APPEND_READ)
    return AX_E_ARGUMENT;
  if (mode > AX_FILE_WRITE && (!s->backend->seek || !s->backend->size))
    return AX_E_UNAVAILABLE;
  /* Tokens are never reused within a scope, including failed opens. */
  if (*tokens(s) > 0x7FFFFFFFu)
    return AX_E_RESOURCE;
  struct ax_scope_file* f = s->backend->allocate((ax_u32)sizeof(*f));
  if (!f)
    return AX_E_RESOURCE;
  *f = (struct ax_scope_file){.token = (ax_i32)(*tokens(s))++};
  f->raw = s->backend->open(name, modes[mode - 1]);
  if (f->raw < 0) {
    s->backend->release(f);
    return AX_E_IO;
  }
  if (append_mode(mode)) {
    ax_i32 size = s->backend->size(f->raw);
    if (size < 0) {
      s->backend->close(f->raw);
      s->backend->release(f);
      return AX_E_IO;
    }
    f->position = (ax_u32)size;
  }
  f->mode = mode;
  f->next = s->files;
  s->files = f;
  return f->token;
}
#ifdef ASPEX_EXPERIMENTAL_OBJECTS
ax_i32 ax_resource_object_open(struct ax_service_scope* s,
                               const struct ax_object_identity* identity, ax_u32* bytes) {
  if (!scope(s) || !identity || !bytes || identity->root < AX_OBJECT_ROOT_LIST ||
      identity->root >= AX_OBJECT_ROOT_ANS)
    return AX_E_ARGUMENT;
  if (!s->backend || !s->backend->allocate || !s->backend->release || !s->backend->open ||
      !s->backend->close || !s->backend->read || !s->backend->seek || !s->backend->size)
    return AX_E_UNAVAILABLE;
  if (*tokens(s) > 0x7fffffffu)
    return AX_E_RESOURCE;
  if (s->path_volume || s->path_parent) {
    struct ax_storage_status storage;
    ax_status status = ax_storage_status(s, &storage);
    if (status || storage.host_owned)
      return status ? status : AX_E_BUSY;
  }
  struct object_file* owner = s->backend->allocate(sizeof(*owner));
  if (!owner)
    return AX_E_RESOURCE;
  *owner = (struct object_file){.identity = *identity};
  struct ax_scope_file* f = &owner->file;
  f->token = (ax_i32)(*tokens(s))++;
  /* Rev19148 stores typed objects directly in drive A's root. Its legacy
     directory-setup string does not establish a separate data directory. */
  ax_u16 name[] = {'A', ':', '/', 'L', '0', '.', 'h', 'p', 'l', 'i', 's', 't', 0};
  name[4] = (ax_u16)('0' + identity->root - AX_OBJECT_ROOT_LIST);
  f->raw = s->backend->open(name, "r");
  if (f->raw < 0) {
    s->backend->release(owner);
    return AX_E_IO;
  }
  f->mode = OBJECT_BACKING_MODE;
  f->next = s->files;
  s->files = f;
  ax_i32 length = s->backend->size(f->raw);
  if (length >= 8) {
    f->length = (ax_u32)length;
    length = stream_size(s, f);
  } else
    length = AX_E_IO;
  if (length < 0) {
    ax_status closed = ax_app_file_close(s, f->token);
    if (closed && !s->cleanup_error)
      s->cleanup_error = closed;
    return length;
  }
  *bytes = (ax_u32)length;
  return f->token;
}
#endif
static void hex8(ax_u16* out, ax_u32 value) {
  static const char hex[] = "0123456789ABCDEF";
  for (ax_u32 j = 0; j < 8; ++j)
    out[j] = (ax_u8)hex[(value >> (28 - j * 4)) & 15u];
}
ax_i32 ax_app_file_open(void* context, ax_u32 slot, ax_u32 mode) {
  struct ax_service_scope* s = scope(context);
  ax_u16 name[24];
  ax_u32 n;
  static const char hex[] = "0123456789ABCDEF";
  if (!s)
    return AX_E_UNAVAILABLE;
  if (s->paths) {
    char leaf[] = "slot-00000000.dat";
    for (ax_u32 i = 0; i < 8; ++i)
      leaf[5 + i] = hex[(slot >> (28 - i * 4)) & 15u];
    return private_open(s, leaf, mode);
  }
  name[0] = 'D';
  hex8(name + 1, s->app_id);
  if (slot <= 255u) {
    /* Preserve the published ABI 1.3 data namespace exactly. */
    name[9] = (ax_u8)hex[slot >> 4];
    name[10] = (ax_u8)hex[slot & 15u];
    n = 11;
  } else {
    name[9] = '_';
    hex8(name + 10, slot);
    n = 18;
  }
  name[n++] = '.';
  name[n++] = 'd';
  name[n++] = 'a';
  name[n++] = 't';
  name[n] = 0;
  return open_named(s, name, mode);
}
/* Strict UTF-8 conversion. Names are leaves, not paths; no traversal or
 * separators can escape the per-application namespace. Length is limited
 * only by representable allocation size and the original filesystem. */
static ax_status utf8_leaf(const char* text, ax_u16* out, ax_u32* units) {
  const ax_u8* p = (const ax_u8*)text;
  ax_u32 n = 0;
  if (!p || !*p)
    return AX_E_ARGUMENT;
  while (*p) {
    ax_u32 c = *p++, more = 0, minimum = 0;
    if (c >= 0xC2u && c <= 0xDFu) {
      c &= 31u;
      more = 1;
      minimum = 0x80;
    } else if (c >= 0xE0u && c <= 0xEFu) {
      c &= 15u;
      more = 2;
      minimum = 0x800;
    } else if (c >= 0xF0u && c <= 0xF4u) {
      c &= 7u;
      more = 3;
      minimum = 0x10000;
    } else if (c >= 0x80u)
      return AX_E_ARGUMENT;
    while (more--) {
      if ((*p & 0xC0u) != 0x80u)
        return AX_E_ARGUMENT;
      c = (c << 6) | (*p++ & 63u);
    }
    if (c < minimum || c > 0x10FFFFu || (c >= 0xD800u && c <= 0xDFFFu) || c < 32u || c == '/' ||
        c == '\\' || c == ':' || c == '*' || c == '?' || c == '"' || c == '<' || c == '>' ||
        c == '|')
      return AX_E_ARGUMENT;
    if (n > 0x7FFFFFF0u)
      return AX_E_RESOURCE;
    if (c >= 0x10000u) {
      c -= 0x10000u;
      if (out)
        out[n] = (ax_u16)(0xD800u + (c >> 10));
      ++n;
      if (out)
        out[n] = (ax_u16)(0xDC00u + (c & 1023u));
      ++n;
    } else {
      if (out)
        out[n] = (ax_u16)c;
      ++n;
    }
  }
  if ((n == 1 && text[0] == '.') || (n == 2 && text[0] == '.' && text[1] == '.'))
    return AX_E_ARGUMENT;
  *units = n;
  return AX_OK;
}
/* All normal Runtime private streams are ordinary FAT files under one stable
 * app ID, independent of the AXF path or a former original-OS workspace. */
static ax_status ensure_private_directory(struct ax_service_scope* s, const char* path) {
  struct ax_path_info info;
  ax_status status = s->paths->stat(s, path, &info);
  if (status == AX_E_NOT_FOUND)
    return s->paths->mkdir(s, path);
  if (status)
    return status;
  return info.attributes & AX_PATH_DIRECTORY ? AX_OK : AX_E_NOT_DIR;
}
static ax_i32 private_open(struct ax_service_scope* s, const char* leaf, ax_u32 mode) {
  if (!s->app_id || !s->paths)
    return AX_E_UNAVAILABLE;
  if (mode < AX_FILE_READ || mode > AX_FILE_APPEND_READ)
    return AX_E_ARGUMENT;
  ax_u32 units = 0, bytes = 0;
  ax_status status = utf8_leaf(leaf, 0, &units);
  if (status)
    return status;
  if (units > 255u)
    return AX_E_RANGE;
  while (leaf[bytes])
    ++bytes;
  char* path = s->backend->allocate(bytes + 17u);
  if (!path)
    return AX_E_RESOURCE;
  static const char prefix[] = "/Data/";
  static const char digits[] = "0123456789ABCDEF";
  for (ax_u32 i = 0; i < 6; ++i)
    path[i] = prefix[i];
  for (ax_u32 i = 0; i < 8; ++i)
    path[6 + i] = digits[(s->app_id >> (28 - i * 4)) & 15u];
  path[14] = 0;
  if (writable(mode)) {
    status = ensure_private_directory(s, "/Data");
    if (!status)
      status = ensure_private_directory(s, path);
  }
  if (!status) {
    path[14] = '/';
    for (ax_u32 i = 0; i <= bytes; ++i)
      path[15 + i] = leaf[i];
    static const ax_u32 flags[] = {AX_PATH_READ,
                                   AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_TRUNCATE,
                                   AX_PATH_READ | AX_PATH_WRITE,
                                   AX_PATH_READ | AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_TRUNCATE,
                                   AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_APPEND,
                                   AX_PATH_READ | AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_APPEND};
    status = path_open(s, path, flags[mode - 1]);
  }
  s->backend->release(path);
  return status;
}
ax_i32 ax_app_file_open_named(void* context, const char* leaf, ax_u32 mode) {
  struct ax_service_scope* s = scope(context);
  ax_u32 n;
  ax_status rc;
  if (!s)
    return AX_E_UNAVAILABLE;
  if (mode < AX_FILE_READ || mode > AX_FILE_APPEND_READ)
    return AX_E_ARGUMENT;
  if (s->paths)
    return private_open(s, leaf, mode);
  rc = utf8_leaf(leaf, 0, &n);
  if (rc)
    return rc;
  ax_u16* name = s->backend->allocate((n + 11u) * 2u);
  if (!name)
    return AX_E_RESOURCE;
  name[0] = 'U';
  hex8(name + 1, s->app_id);
  name[9] = '_';
  rc = utf8_leaf(leaf, name + 10, &n);
  if (rc == AX_OK) {
    name[10 + n] = 0;
    rc = open_named(s, name, mode);
  }
  s->backend->release(name);
  return rc;
}
ax_i32 ax_app_file_open_workspace(void* context, const char* leaf, ax_u32 mode) {
  struct ax_service_scope* s = scope(context);
  if (s && s->paths)
    return private_open(s, leaf, mode);
  if (!s || !s->workspace || !s->workspace_backend)
    return AX_E_UNAVAILABLE;
  if (mode < AX_FILE_READ || mode > AX_FILE_APPEND_READ)
    return AX_E_ARGUMENT;
  ax_u32 units, name_bytes = 0;
  ax_status status = utf8_leaf(leaf, 0, &units);
  if (status)
    return status;
  while (leaf[name_bytes]) {
    if (name_bytes == 0xFFFFFFFEu)
      return AX_E_RESOURCE;
    ++name_bytes;
  }
  if (*tokens(s) > 0x7FFFFFFFu)
    return AX_E_RESOURCE;
  struct ax_scope_file* f = s->backend->allocate((ax_u32)sizeof(*f));
  if (!f)
    return AX_E_RESOURCE;
  *f = (struct ax_scope_file){.token = (ax_i32)(*tokens(s))++, .mode = mode};
  f->workspace_name = s->backend->allocate(name_bytes + 1);
  if (!f->workspace_name) {
    s->backend->release(f);
    return AX_E_RESOURCE;
  }
  for (ax_u32 i = 0; i <= name_bytes; ++i)
    f->workspace_name[i] = leaf[i];
  if (mode != AX_FILE_WRITE && mode != AX_FILE_REPLACE) {
    const void* source = 0;
    status = s->workspace_backend->read(s->workspace, leaf, &source, &f->length);
    if (status == AX_E_NOT_FOUND && append_mode(mode)) {
      status = AX_OK;
      source = 0;
      f->length = 0;
    }
    if (status || f->length > 0x7FFFFFFFu || (!source && f->length)) {
      status = status == AX_E_NOT_FOUND ? status : AX_E_IO;
      goto failed;
    }
    if (f->length) {
      f->data = s->backend->allocate(f->length);
      if (!f->data) {
        status = AX_E_RESOURCE;
        goto failed;
      }
      for (ax_u32 i = 0; i < f->length; ++i)
        f->data[i] = ((const ax_u8*)source)[i];
    }
    f->capacity = f->length;
    if (append_mode(mode))
      f->position = f->length;
  }
  f->next = s->files;
  s->files = f;
  return f->token;
failed:
  s->backend->release(f->workspace_name);
  s->backend->release(f);
  return status;
}
ax_i32 ax_app_file_read(void* context, ax_i32 token, void* buffer, ax_u32 count) {
  struct ax_service_scope* s = scope(context);
  struct ax_scope_file* f = file(s, token);
  if (!f || !readable(f->mode))
    return AX_E_HANDLE;
  if ((!buffer && count) || count > 0x7FFFFFFFu)
    return AX_E_ARGUMENT;
  if (!count) {
    ax_i32 size = f->mode == OBJECT_BACKING_MODE ? stream_size(s, f) : 0;
    return size < 0 ? size : 0;
  }
  if (f->workspace_name) {
    if (f->position >= f->length)
      return 0;
    if (count > f->length - f->position)
      count = f->length - f->position;
    for (ax_u32 i = 0; i < count; ++i)
      ((ax_u8*)buffer)[i] = f->data[f->position + i];
    f->position += count;
    return (ax_i32)count;
  }
  if (f->external || s->backend->size) {
    ax_i32 size = stream_size(s, f);
    if (size < 0)
      return size;
    if (f->position >= (ax_u32)size)
      return 0;
  }
  if (count > 0x7FFFFFFFu - f->position)
    count = 0x7FFFFFFFu - f->position;
  ax_i32 n = f->external ? s->paths->read(f->external, buffer, count)
                         : s->backend->read(f->raw, buffer, count);
  if (f->external && n < 0)
    return n;
  if (n < 0 || (ax_u32)n > count)
    return AX_E_IO;
  if (f->mode == OBJECT_BACKING_MODE) {
    ax_i32 size = stream_size(s, f);
    if (size < 0)
      return size;
  }
  f->position += (ax_u32)n;
  return n;
}
ax_i32 ax_app_file_write(void* context, ax_i32 token, const void* buffer, ax_u32 count) {
  struct ax_service_scope* s = scope(context);
  struct ax_scope_file* f = file(s, token);
  if (!f || !writable(f->mode))
    return AX_E_HANDLE;
  if ((!buffer && count) || count > 0x7FFFFFFFu) {
    if (f->workspace_name)
      f->write_error = AX_E_ARGUMENT;
    return AX_E_ARGUMENT;
  }
  if (!count)
    return 0;
  if (f->workspace_name) {
    if (f->write_error)
      return f->write_error;
    if (append_mode(f->mode))
      f->position = f->length;
    if (count > 0x7FFFFFFFu - f->position) {
      f->write_error = AX_E_RESOURCE;
      return f->write_error;
    }
    ax_u32 needed = f->position + count;
    if (needed > f->capacity) {
      ax_u32 capacity = f->capacity > 0x3FFFFFFFu ? needed : f->capacity * 2u;
      if (capacity < needed)
        capacity = needed;
      ax_u8* data = s->backend->allocate(capacity);
      if (!data) {
        f->write_error = AX_E_RESOURCE;
        return f->write_error;
      }
      for (ax_u32 i = 0; i < f->length; ++i)
        data[i] = f->data[i];
      if (f->data)
        s->backend->release(f->data);
      f->data = data;
      f->capacity = capacity;
    }
    for (ax_u32 i = f->length; i < f->position; ++i)
      f->data[i] = 0;
    for (ax_u32 i = 0; i < count; ++i)
      f->data[f->position + i] = ((const ax_u8*)buffer)[i];
    f->position = needed;
    if (needed > f->length)
      f->length = needed;
    return (ax_i32)count;
  }
  if (f->external || s->backend->size) {
    ax_i32 size = stream_size(s, f);
    if (size < 0)
      return size;
    if (append_mode(f->mode)) {
      ax_status status = stream_seek(s, f, (ax_u32)size);
      if (status)
        return status;
      f->position = (ax_u32)size;
    }
    if (count > 0x7FFFFFFFu - f->position)
      return AX_E_RESOURCE;
    if (f->position > (ax_u32)size) {
      ax_status status = stream_seek(s, f, (ax_u32)size);
      if (status)
        return status;
      const ax_u8 zero[256] = {0};
      ax_u32 filled = (ax_u32)size;
      while (filled < f->position) {
        ax_u32 gap = f->position - filled;
        if (gap > sizeof(zero))
          gap = sizeof(zero);
        ax_i32 written = stream_write(s, f, zero, gap);
        if (written < 0)
          return written;
        if (!written || (ax_u32)written > gap)
          return AX_E_IO;
        filled += (ax_u32)written;
      }
    }
  }
  if (count > 0x7FFFFFFFu - f->position)
    return AX_E_RESOURCE;
  ax_i32 n = stream_write(s, f, buffer, count);
  if (n < 0)
    return n;
  f->position += (ax_u32)n;
  return n;
}
ax_i32 ax_app_file_size(void* context, ax_i32 token) {
  struct ax_service_scope* s = scope(context);
  struct ax_scope_file* f = file(s, token);
  if (!f)
    return AX_E_HANDLE;
  if (f->workspace_name)
    return (ax_i32)f->length;
  return stream_size(s, f);
}
ax_i32 ax_app_file_seek(void* context, ax_i32 token, ax_i32 offset, ax_u32 origin) {
  struct ax_service_scope* s = scope(context);
  struct ax_scope_file* f = file(s, token);
  if (!f)
    return AX_E_HANDLE;
  if (origin > AX_SEEK_END)
    return AX_E_ARGUMENT;
  ax_i32 size = ax_app_file_size(context, token);
  if (size < 0)
    return size;
  ax_u32 position = origin == AX_SEEK_SET ? 0 : origin == AX_SEEK_CUR ? f->position : (ax_u32)size;
  if (offset < 0) {
    ax_u32 backward = 0u - (ax_u32)offset;
    if (backward > position)
      return AX_E_ARGUMENT;
    position -= backward;
  } else {
    if ((ax_u32)offset > 0x7FFFFFFFu - position)
      return AX_E_ARGUMENT;
    position += (ax_u32)offset;
  }
  if (!f->workspace_name) {
    ax_u32 target = position < (ax_u32)size ? position : (ax_u32)size;
    ax_status status = stream_seek(s, f, target);
    if (status)
      return status;
    if (f->mode == OBJECT_BACKING_MODE) {
      ax_i32 current_size = stream_size(s, f);
      if (current_size < 0)
        return current_size;
    }
  }
  f->position = position;
  return (ax_i32)position;
}
ax_status ax_app_file_close(void* context, ax_i32 token) {
  struct ax_service_scope* s = scope(context);
  if (!s || token <= 0)
    return AX_E_HANDLE;
  struct ax_scope_file** link = &s->files;
  while (*link && (*link)->token != token)
    link = &(*link)->next;
  if (!*link)
    return AX_E_HANDLE;
  struct ax_scope_file* f = *link;
  if (f->raw == TRANSIENT_RETIRED_RAW)
    return AX_E_HANDLE;
  if (f->raw == TRANSIENT_RAW) {
    struct transient_file* temporary = (struct transient_file*)f;
    if (f->external) {
      /* The path backend always consumes close's stream, even on failure.
       * Never invoke close twice on that released external object. */
      temporary->close_error = s->paths->close(f->external);
      f->external = 0;
    }
    ax_status removed = AX_OK;
    if (!temporary->deleted) {
      removed = s->paths->unlink(s, temporary->path);
      if (removed == AX_OK || removed == AX_E_NOT_FOUND) {
        temporary->deleted = 1;
        removed = AX_OK;
      }
    }
    /* Report the original close error once, even if deletion succeeded.
     * The token then remains cleanup-only until one explicit retry succeeds. */
    ax_status status = temporary->close_error ? temporary->close_error : removed;
    temporary->close_error = AX_OK;
    if (status)
      return status;
    *link = f->next;
    s->backend->release(f);
    return AX_OK;
  }
  *link = f->next;
  if (f->workspace_name) {
    ax_status status = f->write_error;
    if (!status && writable(f->mode) &&
        s->workspace_backend->replace(s->workspace, f->workspace_name, f->data, f->length))
      status = AX_E_IO;
    if (f->data)
      s->backend->release(f->data);
    s->backend->release(f->workspace_name);
    s->backend->release(f);
    return status;
  }
  if (f->external) {
    ax_status status = s->paths->close(f->external);
    s->backend->release(f);
    return status;
  }
  ax_i32 result = s->backend->close(f->raw);
  /* Opening with "w" truncates even without a write call. A failed close
   * can also have changed persistent state, so still attempt the barrier
   * and retain the close error. Read-only closes never request a flush. */
  ax_i32 sync_result = writable(f->mode) && s->backend->sync ? s->backend->sync() : 0;
  s->backend->release(f);
  return result == 0 && sync_result == 0 ? AX_OK : AX_E_IO;
}
ax_i32 ax_app_transient_open(void* context) {
  struct ax_service_scope* s = scope(context);
  if (!s || !s->paths || !s->paths->open || !s->paths->close || !s->paths->unlink ||
      !s->paths->mkdir || !s->paths->stat)
    return AX_E_UNAVAILABLE;
  ax_status status = AX_OK;
  static const char* const directories[] = {"/System", "/System/Temp"};
  for (ax_u32 i = 0; i < 2 && !status; ++i) {
    status = s->paths->mkdir(s, directories[i]);
    if (status == AX_E_EXISTS) {
      struct ax_path_info info;
      status = s->paths->stat(s, directories[i], &info);
      if (!status && !(info.attributes & AX_PATH_DIRECTORY))
        status = AX_E_NOT_DIR;
    }
  }
  if (status)
    return status;
  struct transient_file* temporary = s->backend->allocate(sizeof(*temporary));
  if (!temporary)
    return AX_E_RESOURCE;
  *temporary = (struct transient_file){0};
  struct ax_scope_file* f = &temporary->file;
  f->raw = TRANSIENT_RAW;
  f->mode = AX_FILE_UPDATE;
  static const char prefix[] = "/System/Temp/A";
  static const char hex[] = "0123456789ABCDEF";
  for (ax_u32 attempt = 0; attempt < 64u; ++attempt) {
    if (*tokens(s) > 0x7fffffffu) {
      status = AX_E_RESOURCE;
      break;
    }
    f->token = (ax_i32)(*tokens(s))++;
    ax_u32 n = 0;
    while (prefix[n]) {
      temporary->path[n] = prefix[n];
      ++n;
    }
    for (ax_u32 i = 0; i < 8; ++i)
      temporary->path[n++] = hex[(s->app_id >> (28u - 4u * i)) & 15u];
    temporary->path[n++] = '-';
    for (ax_u32 i = 0; i < 8; ++i)
      temporary->path[n++] = hex[((ax_u32)f->token >> (28u - 4u * i)) & 15u];
    static const char suffix[] = ".TMP";
    for (ax_u32 i = 0; i < sizeof(suffix); ++i)
      temporary->path[n++] = suffix[i];
    status = s->paths->open(s, temporary->path,
                            AX_PATH_READ | AX_PATH_WRITE | AX_PATH_CREATE | AX_PATH_EXCLUSIVE,
                            &f->external);
    if (status != AX_E_EXISTS)
      break;
  }
  if (status) {
    s->backend->release(f);
    return status;
  }
  f->next = s->files;
  s->files = f;
  return f->token;
}
static ax_i32 path_open(void* context, const char* path, ax_u32 flags) {
  struct ax_service_scope* s = scope(context);
  if (!s || !s->paths)
    return AX_E_UNAVAILABLE;
  if (!path || !*path || !(flags & (AX_PATH_READ | AX_PATH_WRITE)) || (flags & ~63u))
    return AX_E_ARGUMENT;
  if (*tokens(s) > 0x7FFFFFFFu)
    return AX_E_RESOURCE;
  struct ax_scope_file* f = s->backend->allocate(sizeof(*f));
  if (!f)
    return AX_E_RESOURCE;
  *f = (struct ax_scope_file){.token = (ax_i32)(*tokens(s))++};
  ax_status status = s->paths->open(s, path, flags, &f->external);
  if (status) {
    s->backend->release(f);
    return status;
  }
  f->mode = !(flags & AX_PATH_WRITE) ? AX_FILE_READ
            : flags & AX_PATH_READ   ? AX_FILE_UPDATE
                                     : AX_FILE_WRITE;
  if (flags & AX_PATH_APPEND) {
    f->mode = flags & AX_PATH_READ ? AX_FILE_APPEND_READ : AX_FILE_APPEND;
    ax_i32 size = stream_size(s, f);
    if (size < 0) {
      s->paths->close(f->external);
      s->backend->release(f);
      return size;
    }
    f->position = (ax_u32)size;
  }
  f->next = s->files;
  s->files = f;
  return f->token;
}
static ax_status path_stat(void* context, const char* path, struct ax_path_info* info) {
  struct ax_service_scope* s = scope(context);
  if (!s || !s->paths)
    return AX_E_UNAVAILABLE;
  return path && info ? s->paths->stat(s, path, info) : AX_E_ARGUMENT;
}
static ax_i32 directory_open(void* context, const char* path) {
  struct ax_service_scope* s = scope(context);
  if (!s || !s->paths)
    return AX_E_UNAVAILABLE;
  if (!path)
    return AX_E_ARGUMENT;
  if (*tokens(s) > 0x7FFFFFFFu)
    return AX_E_RESOURCE;
  struct ax_scope_directory* d = s->backend->allocate(sizeof(*d));
  if (!d)
    return AX_E_RESOURCE;
  *d = (struct ax_scope_directory){.token = (ax_i32)(*tokens(s))++};
  ax_status status = s->paths->dir_open(s, path, &d->external);
  if (status) {
    s->backend->release(d);
    return status;
  }
  d->next = s->directories;
  s->directories = d;
  return d->token;
}
static ax_i32 directory_read(void* context, ax_i32 token, struct ax_directory_entry* entry) {
  struct ax_service_scope* s = scope(context);
  if (!s || token <= 0)
    return AX_E_HANDLE;
  if (!entry)
    return AX_E_ARGUMENT;
  for (struct ax_scope_directory* d = s->directories; d; d = d->next)
    if (d->token == token)
      return s->paths->dir_read(d->external, entry);
  return AX_E_HANDLE;
}
static ax_status directory_close(void* context, ax_i32 token) {
  struct ax_service_scope* s = scope(context);
  if (!s || token <= 0)
    return AX_E_HANDLE;
  struct ax_scope_directory** link = &s->directories;
  while (*link && (*link)->token != token)
    link = &(*link)->next;
  if (!*link)
    return AX_E_HANDLE;
  struct ax_scope_directory* d = *link;
  *link = d->next;
  ax_status status = s->paths->dir_close(d->external);
  s->backend->release(d);
  return status;
}
static ax_status path_mkdir(void* context, const char* path) {
  struct ax_service_scope* s = scope(context);
  if (!s || !s->paths)
    return AX_E_UNAVAILABLE;
  return path ? s->paths->mkdir(s, path) : AX_E_ARGUMENT;
}
static ax_status path_unlink(void* context, const char* path) {
  struct ax_service_scope* s = scope(context);
  if (!s || !s->paths)
    return AX_E_UNAVAILABLE;
  return path ? s->paths->unlink(s, path) : AX_E_ARGUMENT;
}
static ax_status path_rename(void* context, const char* old_path, const char* new_path) {
  struct ax_service_scope* s = scope(context);
  if (!s || !s->paths)
    return AX_E_UNAVAILABLE;
  return old_path && new_path ? s->paths->rename(s, old_path, new_path) : AX_E_ARGUMENT;
}
const struct ax_path_api ax_path_services = {sizeof(struct ax_path_api),
                                             path_open,
                                             path_stat,
                                             directory_open,
                                             directory_read,
                                             directory_close,
                                             path_mkdir,
                                             path_unlink,
                                             path_rename};
void* ax_app_mem_alloc(void* context, ax_u32 bytes) {
  struct ax_service_scope* s = scope(context);
  const ax_u32 overhead = (ax_u32)offsetof(struct ax_scope_block, data);
  if (!s || !bytes || bytes > 0xFFFFFFFFu - overhead || bytes > 0xFFFFFFFFu - s->bytes)
    return (void*)0;
  struct ax_scope_block* b = s->backend->allocate(overhead + bytes);
  if (!b)
    return (void*)0;
  b->bytes = bytes;
  b->next = s->blocks;
  s->blocks = b;
  s->bytes += bytes;
  for (ax_u32 j = 0; j < bytes; ++j)
    b->data[j] = 0;
  return b->data;
}
ax_status ax_resource_owned_memory(void* context, const void* pointer, ax_u32 bytes) {
  struct ax_service_scope* s = scope(context);
  if (!s)
    return AX_E_HANDLE;
  if (!pointer || !bytes || (uintptr_t)pointer > UINTPTR_MAX - bytes)
    return AX_E_ARGUMENT;
  for (const struct ax_scope_block* b = s->blocks; b; b = b->next) {
    uintptr_t start = (uintptr_t)b->data;
    uintptr_t address = (uintptr_t)pointer;
    if (address >= start && address - start <= b->bytes && bytes <= b->bytes - (address - start))
      return AX_OK;
  }
  return AX_E_HANDLE;
}
ax_status ax_app_mem_free(void* context, void* pointer) {
  struct ax_service_scope* s = scope(context);
  if (!s)
    return AX_E_UNAVAILABLE;
  if (!pointer)
    return AX_OK;
  struct ax_scope_block** link = &s->blocks;
  while (*link && (*link)->data != pointer)
    link = &(*link)->next;
  if (!*link)
    return AX_E_HANDLE;
  struct ax_scope_block* b = *link;
  *link = b->next;
  s->bytes -= b->bytes;
  s->backend->release(b);
  return AX_OK;
}
void* ax_app_mem_realloc(void* context, void* pointer, ax_u32 bytes) {
  struct ax_service_scope* s = scope(context);
  if (!pointer)
    return ax_app_mem_alloc(context, bytes);
  if (!s)
    return (void*)0;
  struct ax_scope_block* b = s->blocks;
  while (b && b->data != pointer)
    b = b->next;
  if (!b)
    return (void*)0;
  if (!bytes) {
    ax_app_mem_free(s, pointer);
    return (void*)0;
  }
  if (bytes == b->bytes)
    return pointer;
  void* p = ax_app_mem_alloc(s, bytes);
  if (!p)
    return p;
  ax_u32 copied = bytes < b->bytes ? bytes : b->bytes;
  for (ax_u32 i = 0; i < copied; ++i)
    ((ax_u8*)p)[i] = b->data[i];
  ax_app_mem_free(s, pointer);
  return p;
}
void* ax_app_managed_surface(void* context) {
  struct ax_service_scope* s = scope(context);
  if (!s)
    return (void*)0;
  if (!s->surface)
    s->surface = s->backend->surface();
  return s->surface;
}
ax_status ax_app_managed_redraw(void* context) {
  struct ax_service_scope* s = scope(context);
  if (!s)
    return AX_E_UNAVAILABLE;
  if (s->child_scopes)
    return AX_E_BUSY;
  if (s->surface) {
    void* surface = s->surface;
    s->surface = 0;
    s->backend->redraw(surface);
  }
  return AX_OK;
}
static ax_status end_scope(struct ax_service_scope* s, struct ax_display_restore* restore) {
  if (!scope(s))
    return AX_OK;
  ax_status result = s->cleanup_error;
  if (restore && (restore->surface || restore->redraw))
    return AX_E_BUSY; /* A pending ticket belongs to its existing owner. */
  if (s->child_scopes)
    return AX_E_BUSY;
#ifdef ASPEX_EXPERIMENTAL_THREADS
  if (ax_threads_end(s) != AX_OK)
    return AX_E_BUSY; /* Original tasks retain the AXF, stack and every resource. */
#endif
  struct ax_scope_file** link = &s->files;
  while (*link) {
    struct ax_scope_file* f = *link;
    if (f->raw == TRANSIENT_RETIRED_RAW) {
      s->cleanup_error = result = AX_E_IO;
      link = &f->next;
      continue;
    }
    int transient = f->raw == TRANSIENT_RAW;
    ax_status closed = ax_app_file_close(s, f->token);
    if (closed != AX_OK)
      s->cleanup_error = result = AX_E_IO;
    if (transient && closed != AX_OK) {
      if (f->external)
        return AX_E_BUSY; /* Genuinely live ownership cannot be retired. */
      /* The stream is provably consumed. Permanent media failure may leave
       * /System/Temp/A<app>-<token>.TMP for explicit recovery. Forget the
       * pathname now, including an unexpected host-owned BUSY: never delete
       * a host replacement after ownership changes. No retry spin. */
      f->raw = TRANSIENT_RETIRED_RAW;
      ((struct transient_file*)f)->path[0] = 0;
      /* Keep only this error marker across a later volume-end BUSY. It has
       * no pathname action and cannot delete a host replacement on retry. */
      link = &f->next;
    }
  }
  while (s->directories)
    if (directory_close(s, s->directories->token) != AX_OK)
      s->cleanup_error = result = AX_E_IO;
  if (s->paths) {
    ax_status ended = s->paths->end(s);
    if (ended == AX_E_BUSY)
      return ended; /* Retain the scope and owner until a later safe retry. */
    if (ended != AX_OK)
      s->cleanup_error = result = AX_E_IO;
  }
  while (s->files) {
    struct ax_scope_file* retired = s->files;
    s->files = retired->next;
    s->backend->release(retired);
  }
  while (s->blocks)
    ax_app_mem_free(s, s->blocks->data);
  /* The original UI restore can allocate and page in code. Release every
   * retired stream and application block first; a BUSY owner must retain
   * the display together with its scope and execution image until drained. */
  if (restore) {
    if (s->surface) {
      restore->surface = s->surface;
      restore->redraw = s->backend->redraw;
      s->surface = 0;
    }
  } else
    ax_app_managed_redraw(s);
  if (s->path_parent && scope(s->path_parent) && s->path_parent->child_scopes)
    s->path_parent->child_scopes--;
  s->magic = 0;
  return result;
}
ax_status ax_services_end(struct ax_service_scope* s) {
  return end_scope(s, 0);
}
ax_status ax_services_end_deferred(struct ax_service_scope* s, struct ax_display_restore* restore) {
  if (!restore)
    return AX_E_ARGUMENT;
  return end_scope(s, restore);
}
void ax_services_restore_display(struct ax_display_restore* restore) {
  if (!restore)
    return;
  void* surface = restore->surface;
  void (*redraw)(void*) = restore->redraw;
  /* No scope/backend pointer survives cleanup. Clear ownership before the
   * original callback, which may allocate, page or reenter its own UI. */
  restore->surface = 0;
  restore->redraw = 0;
  if (surface && redraw)
    redraw(surface);
}
