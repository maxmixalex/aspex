#include "ax_migration.h"
#include <stddef.h>

struct task {
  uint32_t command, value, callee;
};
struct task_block {
  struct task_block* previous;
  uint32_t count;
  struct task tasks[32];
};
struct parser {
  const struct ax_migration_memory* memory;
  const uint8_t* source;
  uint32_t bytes, cursor, used, capacity, bindings;
  uint8_t* output;
  struct task_block* stack;
  uint32_t command_mask;
};

static uint32_t word(const uint8_t* p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static uint32_t half(const uint8_t* p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8);
}
static void put_word(uint8_t* p, uint32_t n) {
  for (uint32_t i = 0; i < 4; ++i)
    p[i] = (uint8_t)(n >> (i * 8));
}
static int available(const struct parser* p, uint32_t count) {
  return count <= p->bytes - p->cursor;
}
static int append(struct parser* p, const uint8_t* data, uint32_t count) {
  if (count > p->capacity - p->used)
    return -1;
  for (uint32_t i = 0; i < count; ++i)
    p->output[p->used + i] = data[i];
  p->used += count;
  return 0;
}
static int push(struct parser* p, struct task task) {
  if (!p->stack || p->stack->count == 32) {
    struct task_block* block = p->memory->allocate(p->memory->context, sizeof(*block));
    if (!block)
      return -2;
    block->count = 0;
    block->previous = p->stack;
    p->stack = block;
  }
  p->stack->tasks[p->stack->count++] = task;
  return 0;
}
static struct task pop(struct parser* p) {
  struct task_block* block = p->stack;
  struct task task = block->tasks[--block->count];
  if (!block->count) {
    p->stack = block->previous;
    p->memory->release(p->memory->context, block);
  }
  return task;
}
static int terminated(const struct parser* p, uint32_t start, uint32_t* end) {
  while (start <= p->bytes && p->bytes - start >= 2) {
    if (!half(p->source + start)) {
      *end = start + 2;
      return 0;
    }
    start += 2;
  }
  return -1;
}
static int native_name(const uint8_t* text, uint32_t bytes, uint32_t mask) {
  static const char* const names[] = {"ASPEX", "ASPEXCTL", "ASPEXPUT", "ASPEXRT"};
  for (uint32_t i = 0; i < 4; ++i) {
    if (!(mask & (1u << i)))
      continue;
    uint32_t n = 0;
    while (names[i][n])
      ++n;
    if (bytes != 2 * (n + 1))
      continue;
    uint32_t j = 0;
    while (j < n && text[2 * j] == (uint8_t)names[i][j] && !text[2 * j + 1])
      ++j;
    if (j == n)
      return 1;
  }
  return 0;
}
static int command(struct parser* p, struct task task) {
  uint32_t end;
  if (terminated(p, p->cursor, &end) || end - p->cursor <= 2 || end - p->cursor > 64)
    return -1;
  uint32_t count = end - p->cursor;
  for (uint32_t i = 0; i + 2 < count; i += 2) {
    uint32_t unit = half(p->source + p->cursor + i);
    if (unit >= 0xd800 && unit <= 0xdbff) {
      if (i + 4 >= count)
        return -1;
      uint32_t next = half(p->source + p->cursor + i + 2);
      if (next < 0xdc00 || next > 0xdfff)
        return -1;
      i += 2;
    } else if (unit >= 0xdc00 && unit <= 0xdfff) {
      return -1;
    }
  }
  if (native_name(p->source + p->cursor, count, p->command_mask)) {
    if (task.callee || task.value > p->used || p->used - task.value < 12)
      return -1;
    put_word(p->output + task.value + 4, 1);
    put_word(p->output + task.value + 8, 0);
    uint8_t identifier[8] = {7, 1, 0, 0, (uint8_t)(count / 2 - 1), 0, 0, 0};
    if (append(p, identifier, sizeof(identifier)))
      return -1;
    ++p->bindings;
  }
  if (append(p, p->source + p->cursor, count))
    return -1;
  p->cursor = end;
  return 0;
}

static int text_record(const uint8_t* data, uint32_t bytes, int allow_empty) {
  if (!bytes)
    return allow_empty;
  if ((bytes & 1u) || bytes < 2 || half(data + bytes - 2))
    return 0;
  for (uint32_t i = 0; i + 2 < bytes; i += 2) {
    uint32_t unit = half(data + i);
    if (!unit)
      return 0;
    if (unit >= 0xd800 && unit <= 0xdbff) {
      if (i + 4 >= bytes)
        return 0;
      uint32_t next = half(data + i + 2);
      if (next < 0xdc00 || next > 0xdfff)
        return 0;
      i += 2;
    } else if (unit >= 0xdc00 && unit <= 0xdfff) {
      return 0;
    }
  }
  return 1;
}

static int empty_saved_view(const uint8_t* data, uint32_t bytes) {
  if (!bytes)
    return 1;
  if (bytes != 20 || word(data) != UINT32_MAX)
    return 0;
  for (uint32_t i = 4; i < bytes; ++i)
    if (data[i])
      return 0;
  return 1;
}

static int native_app_valid(const uint8_t* data, uint32_t bytes) {
  if (bytes < 60 || word(data) != 15 || word(data + 4) != 1 || word(data + 24) != bytes - 28 ||
      word(data + 28) != 0x41435841 || word(data + 32) != 1 || word(data + 36) != bytes - 28 ||
      !word(data + 40) || word(data + 40) > INT32_MAX || !word(data + 44) ||
      word(data + 44) > INT32_MAX || word(data + 52) > 1 || word(data + 56) != bytes - 60)
    return 0;
  uint32_t cursor = 60;
  while (cursor < bytes) {
    if (bytes - cursor < 8 || half(data + cursor + 2))
      return 0;
    uint32_t length = word(data + cursor + 4);
    if (length > bytes - cursor - 8 || length > UINT32_MAX - 3)
      return 0;
    uint32_t padded = (length + 3) & ~3u;
    if (padded > bytes - cursor - 8)
      return 0;
    for (uint32_t i = length; i < padded; ++i)
      if (data[cursor + 8 + i])
        return 0;
    cursor += 8 + padded;
  }
  return 1;
}

int ax_migration_platform_app(const uint8_t* source, uint32_t bytes) {
  return source && bytes == 60 && word(source) == 15 && word(source + 4) == 1 &&
         word(source + 24) == 32 && word(source + 28) == 0x41435841 && word(source + 32) == 1 &&
         word(source + 36) == 32 && word(source + 40) == 0x41535058 &&
         word(source + 44) == 0x00030000 && word(source + 48) == 1 && word(source + 52) == 1 &&
         !word(source + 56);
}

static int same_bytes(const uint8_t* first, const uint8_t* second, uint32_t bytes) {
  for (uint32_t i = 0; i < bytes; ++i)
    if (first[i] != second[i])
      return 0;
  return 1;
}

int ax_migration_settings_remove_platform(const struct ax_migration_memory* memory,
                                          const uint8_t* source, uint32_t bytes,
                                          struct ax_migration_result* result,
                                          uint32_t command_mask) {
  int status = ax_migration_file_select(memory, AX_MIGRATION_SETTINGS, source, bytes, NULL, result,
                                        command_mask);
  if (status)
    return status;
  static const uint8_t name[12] = {'A', 0, 's', 0, 'p', 0, 'e', 0, 'x', 0, 0, 0};
  uint32_t apps = word(result->data + 0x1bc);
  uint32_t cursor = 0x470, removed_at = 0, removed_bytes = 0;
  for (uint32_t i = 0; i < apps; ++i) {
    /* file_select has validated every extent; all records are owned here. */
    uint32_t length = word(result->data + cursor);
    if (length <= 2) {
      status = -1;
      break;
    }
    for (uint32_t previous = 0x470; previous < cursor;) {
      uint32_t previous_length = word(result->data + previous);
      if (previous_length == length &&
          same_bytes(result->data + previous + 4, result->data + cursor + 4, length)) {
        status = -1;
        break;
      }
      previous += 4 + previous_length;
    }
    if (status)
      break;
    if (length == sizeof(name) && !same_bytes(result->data + cursor + 4, name, sizeof(name))) {
      uint32_t matched = 0;
      for (uint32_t j = 0; j < 5; ++j) {
        uint32_t unit = half(result->data + cursor + 4 + 2 * j);
        uint32_t canonical = name[2 * j];
        if (unit >= 'A' && unit <= 'Z')
          unit += 'a' - 'A';
        if (unit == 0x017f)
          unit = 's';
        if (canonical >= 'A' && canonical <= 'Z')
          canonical += 'a' - 'A';
        if (unit == canonical)
          ++matched;
      }
      if (matched == 5) {
        status = -1;
        break;
      }
    }
    if (length == sizeof(name) && same_bytes(result->data + cursor + 4, name, sizeof(name))) {
      if (apps == 1) {
        status = -1;
        break;
      }
      removed_at = cursor;
      removed_bytes = 4 + length;
    }
    cursor += 4 + length;
  }
  if (status) {
    memory->release(memory->context, result->data);
    *result = (struct ax_migration_result){0};
    return status;
  }
  if (removed_bytes) {
    for (uint32_t i = removed_at; i < result->bytes - removed_bytes; ++i)
      result->data[i] = result->data[i + removed_bytes];
    result->bytes -= removed_bytes;
    put_word(result->data + 0x1bc, apps - 1);
  }
  return 0;
}

int ax_migration_file_select(const struct ax_migration_memory* memory,
                             enum ax_migration_file_kind kind, const uint8_t* source,
                             uint32_t bytes, const uint8_t* function_template,
                             struct ax_migration_result* result, uint32_t command_mask) {
  if (!result)
    return -1;
  *result = (struct ax_migration_result){0};
  if (command_mask & ~AX_MIGRATION_ALL_COMMANDS)
    return -1;
  if (kind == AX_MIGRATION_VALUE)
    return ax_migration_value_select(memory, source, bytes, result, command_mask);
  if (!memory || !memory->allocate || !memory->release || !source ||
      bytes > UINT32_MAX - (bytes / 24) * 8)
    return -1;
  uint32_t fixed = 0, expected = 0, apps = 0, history = 0;
  if (kind == AX_MIGRATION_APP) {
    if (!function_template || !native_app_valid(source, bytes))
      return -1;
    struct parser p = {memory, source, bytes, 0, 0, 472, 0, NULL, NULL, command_mask};
    p.output = memory->allocate(memory->context, p.capacity);
    if (!p.output)
      return -2;
    (void)append(&p, source, 24);
    put_word(p.output, 0);
    put_word(p.output + 4, 26);
    uint8_t size[4];
    put_word(size, 400);
    (void)append(&p, size, 4);
    (void)append(&p, function_template, 400);
    put_word(size, 0);
    for (uint32_t i = 0; i < 11; ++i)
      (void)append(&p, size, 4);
    *result = (struct ax_migration_result){p.output, p.used, 0};
    return 0;
  }
  if (kind == AX_MIGRATION_PROGRAM) {
    if (bytes < 16 || word(source) < 12 || word(source) > bytes - 4)
      return -1;
    expected = word(source + 4);
    if (expected > UINT32_MAX - 3)
      return -1;
    expected += 3;
  } else if (kind == AX_MIGRATION_SETTINGS) {
    fixed = 0x470;
    if (bytes < fixed || word(source) != 60)
      return -1;
    apps = word(source + 0x1bc);
    history = word(source + 0x1c8);
    if (apps > UINT32_MAX - history || apps + history > UINT32_MAX - 10)
      return -1;
    expected = apps + history + 9;
  } else {
    return -1;
  }
  struct parser p = {memory, source, bytes, fixed,       0, bytes + (bytes / 24) * 8,
                     0,      NULL,   NULL,  command_mask};
  p.output = memory->allocate(memory->context, p.capacity);
  if (!p.output)
    return -2;
  (void)append(&p, source, fixed);
  uint32_t index = 0;
  int status = 0;
  while (!status && p.cursor < bytes) {
    if (!available(&p, 4)) {
      status = -1;
      break;
    }
    uint32_t length = word(source + p.cursor);
    p.cursor += 4;
    if (!available(&p, length)) {
      status = -1;
      break;
    }
    const uint8_t* record = source + p.cursor;
    int compiled = 0;
    if (kind == AX_MIGRATION_PROGRAM) {
      compiled = index > 0 && index < expected - 1;
      if (index == expected - 1 && !text_record(record, length, 0))
        status = -1;
    } else {
      uint32_t base = apps + history;
      compiled = (index >= apps && index < base) || index == base + 7;
      if (index < apps && !text_record(record, length, 0))
        status = -1;
      if ((index == base && !empty_saved_view(record, length)) || (index == base + 6 && length))
        status = -1;
      if (index > base && index < base + 6 && !text_record(record, length, 1))
        status = -1;
      if (index >= base + 8 && length && ((length & 1u) || length < 2 || half(record + length - 2)))
        status = -1;
    }
    if (status)
      break;
    struct ax_migration_result value = {0};
    if (compiled) {
      status = ax_migration_value_select(memory, record, length, &value, command_mask);
      if (status)
        break;
      record = value.data;
    }
    uint32_t output_bytes = compiled ? value.bytes : length;
    uint8_t size[4];
    put_word(size, output_bytes);
    if (append(&p, size, 4) || append(&p, record, output_bytes))
      status = -1;
    p.bindings += value.bindings;
    if (value.data)
      memory->release(memory->context, value.data);
    p.cursor += length;
    ++index;
  }
  if (!status && index != expected && !(kind == AX_MIGRATION_SETTINGS && index == expected + 1))
    status = -1;
  if (status) {
    memory->release(memory->context, p.output);
    return status;
  }
  *result = (struct ax_migration_result){p.output, p.used, p.bindings};
  return 0;
}
static int value(struct parser* p) {
  if (!available(p, 4))
    return -1;
  const uint8_t* node = p->source + p->cursor;
  uint32_t size = 0, children = 0, callee = 0, bound = 0;
  if (word(node) == UINT32_MAX) {
    if (p->bytes - p->cursor != 4)
      return -1;
    size = 4;
  } else {
    switch (node[0]) {
    case 0:
      size = 16;
      break;
    case 1:
      size = 8;
      break;
    case 2:
      if (!available(p, 6))
        return -1;
      size = 8 + 2 * half(node + 4);
      if (!available(p, size) || half(node + size - 2))
        return -1;
      break;
    case 3:
      size = 32;
      break;
    case 4: {
      if (!available(p, 16))
        return -1;
      uint32_t rows = word(node + 8), columns = word(node + 12);
      uint32_t unit = (node[1] & 16) ? 16 : 8;
      uint32_t remaining = (p->bytes - p->cursor - 16) / unit;
      if (rows && columns > remaining / rows)
        return -1;
      size = 16 + rows * columns * unit;
      break;
    }
    case 5:
      size = 4;
      break;
    case 6:
    case 10:
      if (!available(p, 6))
        return -1;
      children = half(node + 4);
      size = 8 + 4 * children;
      break;
    case 7:
      if (!available(p, 8))
        return -1;
      size = 10 + 2 * ((uint32_t)node[3] + node[4]);
      if (!available(p, size) || half(node + size - 2))
        return -1;
      break;
    case 8:
      if (!available(p, 12))
        return -1;
      children = node[3];
      size = 12 + 4 * children;
      callee = !!word(node + 4);
      bound = !!word(node + 8);
      break;
    case 9:
      if (!available(p, 10))
        return -1;
      size = 12 + 2 * (uint32_t)node[3] + node[8];
      children = 1;
      break;
    case 11: {
      if (!available(p, 8))
        return -1;
      uint32_t end = p->cursor + 8;
      uint32_t strings = node[3] + !!(node[1] & 4) + 1;
      for (uint32_t i = 0; i < strings; ++i)
        if (terminated(p, end, &end))
          return -1;
      size = end - p->cursor;
      children = 1;
      break;
    }
    default:
      return -1;
    }
  }
  if (!available(p, size) || children > (p->bytes - p->cursor - size) / 4)
    return -1;
  uint32_t header = p->used;
  if (append(p, node, size))
    return -1;
  p->cursor += size;
  if (children && push(p, (struct task){0, children, 0}))
    return -2;
  if (bound && push(p, (struct task){1, header, callee}))
    return -2;
  if (callee && push(p, (struct task){0, 1, 0}))
    return -2;
  return 0;
}

int ax_migration_value_select(const struct ax_migration_memory* memory, const uint8_t* source,
                              uint32_t bytes, struct ax_migration_result* result,
                              uint32_t command_mask) {
  if (!result)
    return -1;
  *result = (struct ax_migration_result){0};
  if (command_mask & ~AX_MIGRATION_ALL_COMMANDS)
    return -1;
  if (!memory || !memory->allocate || !memory->release || !source || bytes < 4 ||
      bytes > UINT32_MAX - (bytes / 24) * 8)
    return -1;
  /* A shortest native descriptor call occupies 24 bytes; replacing its name
   * by an identifier adds exactly eight bytes. Allocate the upper bound once. */
  struct parser p = {memory, source, bytes, 0,           0, bytes + (bytes / 24) * 8,
                     0,      NULL,   NULL,  command_mask};
  p.output = memory->allocate(memory->context, p.capacity);
  if (!p.output)
    return -2;
  int status = push(&p, (struct task){0, 1, 0});
  while (!status && p.stack) {
    struct task task = pop(&p);
    if (task.command) {
      status = command(&p, task);
    } else {
      if (task.value > 1)
        status = push(&p, (struct task){0, task.value - 1, 0});
      if (!status)
        status = value(&p);
    }
  }
  if (!status && p.cursor != bytes)
    status = -1;
  while (p.stack)
    (void)pop(&p);
  if (status) {
    memory->release(memory->context, p.output);
    return status;
  }
  *result = (struct ax_migration_result){p.output, p.used, p.bindings};
  return 0;
}

int ax_migration_value(const struct ax_migration_memory* memory, const uint8_t* source,
                       uint32_t bytes, struct ax_migration_result* result) {
  return ax_migration_value_select(memory, source, bytes, result, AX_MIGRATION_ALL_COMMANDS);
}
int ax_migration_file(const struct ax_migration_memory* memory, enum ax_migration_file_kind kind,
                      const uint8_t* source, uint32_t bytes, const uint8_t* function_template,
                      struct ax_migration_result* result) {
  return ax_migration_file_select(memory, kind, source, bytes, function_template, result,
                                  AX_MIGRATION_ALL_COMMANDS);
}
