#include "stock_services.h"
#include <stddef.h>
#define SCOPE_MAGIC 0x34534341u

static struct ax_service_scope* scope(void* context) {
  struct ax_service_scope* s = context;
  return s && s->magic == SCOPE_MAGIC ? s : (void*)0;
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
static struct ax_scope_file* file(struct ax_service_scope* s, ax_i32 token) {
  if (!s || token <= 0)
    return (void*)0;
  for (struct ax_scope_file* f = s->files; f; f = f->next)
    if (f->token == token)
      return f;
  return (void*)0;
}
static ax_i32 open_named(struct ax_service_scope* s, const ax_u16* name, ax_u32 mode) {
  if (mode != AX_FILE_READ && mode != AX_FILE_WRITE)
    return AX_E_ARGUMENT;
  /* Tokens are never reused within a scope, including failed opens. */
  if (s->next_token > 0x7FFFFFFFu)
    return AX_E_RESOURCE;
  struct ax_scope_file* f = s->backend->allocate((ax_u32)sizeof(*f));
  if (!f)
    return AX_E_RESOURCE;
  *f = (struct ax_scope_file){.token = (ax_i32)s->next_token++};
  f->raw = s->backend->open(name, mode == AX_FILE_READ ? "r" : "w");
  if (f->raw < 0) {
    s->backend->release(f);
    return AX_E_IO;
  }
  f->mode = mode;
  f->next = s->files;
  s->files = f;
  return f->token;
}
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
ax_i32 ax_app_file_open_named(void* context, const char* leaf, ax_u32 mode) {
  struct ax_service_scope* s = scope(context);
  ax_u32 n;
  ax_status rc;
  if (!s)
    return AX_E_UNAVAILABLE;
  if (mode != AX_FILE_READ && mode != AX_FILE_WRITE)
    return AX_E_ARGUMENT;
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
  if (!s || !s->workspace || !s->workspace_backend)
    return AX_E_UNAVAILABLE;
  if (mode != AX_FILE_READ && mode != AX_FILE_WRITE)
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
  if (s->next_token > 0x7FFFFFFFu)
    return AX_E_RESOURCE;
  struct ax_scope_file* f = s->backend->allocate((ax_u32)sizeof(*f));
  if (!f)
    return AX_E_RESOURCE;
  *f = (struct ax_scope_file){.token = (ax_i32)s->next_token++, .mode = mode};
  f->workspace_name = s->backend->allocate(name_bytes + 1);
  if (!f->workspace_name) {
    s->backend->release(f);
    return AX_E_RESOURCE;
  }
  for (ax_u32 i = 0; i <= name_bytes; ++i)
    f->workspace_name[i] = leaf[i];
  if (mode == AX_FILE_READ) {
    const void* source = 0;
    status = s->workspace_backend->read(s->workspace, leaf, &source, &f->length);
    if (status || f->length > 0x7FFFFFFFu || (!source && f->length)) {
      status = AX_E_IO;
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
  struct ax_scope_file* f = file(scope(context), token);
  if (!f || f->mode != AX_FILE_READ)
    return AX_E_HANDLE;
  if ((!buffer && count) || count > 0x7FFFFFFFu)
    return AX_E_ARGUMENT;
  if (!count)
    return 0;
  if (f->workspace_name) {
    if (count > f->length - f->position)
      count = f->length - f->position;
    for (ax_u32 i = 0; i < count; ++i)
      ((ax_u8*)buffer)[i] = f->data[f->position + i];
    f->position += count;
    return (ax_i32)count;
  }
  ax_i32 n = scope(context)->backend->read(f->raw, buffer, count);
  return n < 0 || (ax_u32)n > count ? AX_E_IO : n;
}
ax_i32 ax_app_file_write(void* context, ax_i32 token, const void* buffer, ax_u32 count) {
  struct ax_service_scope* s = scope(context);
  struct ax_scope_file* f = file(s, token);
  if (!f || f->mode != AX_FILE_WRITE)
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
    for (ax_u32 i = 0; i < count; ++i)
      f->data[f->position + i] = ((const ax_u8*)buffer)[i];
    f->position = needed;
    f->length = needed;
    return (ax_i32)count;
  }
  ax_i32 n = s->backend->write(f->raw, buffer, count);
  return n < 0 || (ax_u32)n > count ? AX_E_IO : n;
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
  *link = f->next;
  if (f->workspace_name) {
    ax_status status = f->write_error;
    if (!status && f->mode == AX_FILE_WRITE &&
        s->workspace_backend->replace(s->workspace, f->workspace_name, f->data, f->length))
      status = AX_E_IO;
    if (f->data)
      s->backend->release(f->data);
    s->backend->release(f->workspace_name);
    s->backend->release(f);
    return status;
  }
  ax_i32 result = s->backend->close(f->raw);
  /* Opening with "w" truncates even without a write call. A failed close
   * can also have changed persistent state, so still attempt the barrier
   * and retain the close error. Read-only closes never request a flush. */
  ax_i32 sync_result = f->mode == AX_FILE_WRITE && s->backend->sync ? s->backend->sync() : 0;
  s->backend->release(f);
  return result == 0 && sync_result == 0 ? AX_OK : AX_E_IO;
}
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
  if (s->surface) {
    void* surface = s->surface;
    s->surface = 0;
    s->backend->redraw(surface);
  }
  return AX_OK;
}
ax_status ax_services_end(struct ax_service_scope* s) {
  ax_status result = AX_OK;
  if (!scope(s))
    return AX_OK;
  ax_app_managed_redraw(s);
  while (s->files)
    if (ax_app_file_close(s, s->files->token) != AX_OK)
      result = AX_E_IO;
  while (s->blocks)
    ax_app_mem_free(s, s->blocks->data);
  s->magic = 0;
  return result;
}
