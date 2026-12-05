#include "aspex.h"

/* GraphPad: a persistent 120 x 48 sketch sheet, displayed at 2x scale.
 * All drawing, input, storage and allocations use the public application ABI.
 * Two independently checked save banks preserve the previous complete page. */
enum
{
    WIDTH = 120,
    HEIGHT = 48,
    PIXELS = 720,
    INK = 7
};
enum
{
    KEY_F1 = 0,
    KEY_F2 = 1,
    KEY_F3 = 2,
    KEY_F4 = 3,
    KEY_F5 = 4,
    KEY_F6 = 5,
    KEY_UP = 9,
    KEY_LEFT = 14,
    KEY_DOWN = 15,
    KEY_RIGHT = 10
};
struct page
{
    ax_u32 magic, version, sequence, width, height, x, y, checksum;
    ax_u8 bits[PIXELS];
};
struct state
{
    struct page page, verify;
    ax_u8 undo[PIXELS];
    ax_u32 bank, dirty, can_undo, mode;
};

/* Compact original 5 x 7 glyphs; each row occupies five bits. */
static const ax_u8 letters[26][7] = {
    {14, 17, 17, 31, 17, 17, 17}, {30, 17, 17, 30, 17, 17, 30}, {14, 17, 16, 16, 16, 17, 14},
    {30, 17, 17, 17, 17, 17, 30}, {31, 16, 16, 30, 16, 16, 31}, {31, 16, 16, 30, 16, 16, 16},
    {14, 17, 16, 23, 17, 17, 15}, {17, 17, 17, 31, 17, 17, 17}, {31, 4, 4, 4, 4, 4, 31},
    {7, 2, 2, 2, 2, 18, 12},      {17, 18, 20, 24, 20, 18, 17}, {16, 16, 16, 16, 16, 16, 31},
    {17, 27, 21, 21, 17, 17, 17}, {17, 25, 21, 19, 17, 17, 17}, {14, 17, 17, 17, 17, 17, 14},
    {30, 17, 17, 30, 16, 16, 16}, {14, 17, 17, 17, 21, 18, 13}, {30, 17, 17, 30, 20, 18, 17},
    {15, 16, 16, 14, 1, 1, 30},   {31, 4, 4, 4, 4, 4, 4},       {17, 17, 17, 17, 17, 17, 14},
    {17, 17, 17, 17, 17, 10, 4},  {17, 17, 17, 21, 21, 27, 17}, {17, 17, 10, 4, 10, 17, 17},
    {17, 17, 10, 4, 4, 4, 4},     {31, 1, 2, 4, 8, 16, 31}};

static void copy(void *to, const void *from, ax_u32 n)
{
    ax_u8 *a = to;
    const ax_u8 *b = from;
    while (n--)
        *a++ = *b++;
}
static void zero(void *to, ax_u32 n)
{
    ax_u8 *a = to;
    while (n--)
        *a++ = 0;
}
static ax_u32 crc(const struct page *p)
{
    const ax_u8 *bytes = (const ax_u8 *)p;
    ax_u32 c = 0xffffffffu;
    for (ax_u32 i = 0; i < sizeof(*p); ++i)
    {
        c ^= (i >= 28 && i < 32) ? 0 : bytes[i];
        for (ax_u32 j = 0; j < 8; ++j)
            c = (c >> 1) ^ (0xedb88320u & (0u - (c & 1u)));
    }
    return ~c;
}
static ax_u32 pixel(const struct page *p, ax_u32 x, ax_u32 y)
{
    ax_u32 bit = y * WIDTH + x;
    return (p->bits[bit >> 3] >> (bit & 7u)) & 1u;
}
static void text(const struct ax_api *api, void *surface, ax_i32 x, ax_i32 y, const char *s)
{
    while (*s)
    {
        if (*s >= 'A' && *s <= 'Z')
            for (ax_u32 row = 0; row < 7; ++row)
                for (ax_u32 col = 0; col < 5; ++col)
                    if (letters[(ax_u32)(*s - 'A')][row] & (16u >> col))
                        api->pixel(surface, x + (ax_i32)col, y + (ax_i32)row, INK);
        ++s;
        x += 6;
    }
}
static void cell(const struct ax_api *api, void *surface, const struct page *p, ax_u32 x, ax_u32 y,
                 ax_u32 cursor)
{
    ax_u32 color = pixel(p, x, y) ? INK : 0;
    ax_i32 px = 8 + (ax_i32)x * 2, py = 16 + (ax_i32)y * 2;
    if (cursor)
        color = INK - color;
    api->line(surface, px, py, px + 1, py, color);
    api->line(surface, px, py + 1, px + 1, py + 1, color);
}
static void paint(const struct ax_api *api, void *surface, const struct state *s)
{
    for (ax_i32 y = 0; y < 127; ++y)
        api->line(surface, 0, y, 255, y, 0);
    text(api, surface, 8, 3, "GRAPHPAD");
    text(api, surface, 100, 3, s->mode == 1 ? "DRAW" : s->mode == 2 ? "ERASE" : "MOVE");
    text(api, surface, 172, 3, s->dirty ? "UNSAVED" : "SAVED");
    api->line(surface, 6, 14, 249, 14, INK);
    api->line(surface, 6, 113, 249, 113, INK);
    api->line(surface, 6, 14, 6, 113, INK);
    api->line(surface, 249, 14, 249, 113, INK);
    for (ax_u32 y = 0; y < HEIGHT; ++y)
        for (ax_u32 x = 0; x < WIDTH; ++x)
            if (pixel(&s->page, x, y))
                cell(api, surface, &s->page, x, y, 0);
    cell(api, surface, &s->page, s->page.x, s->page.y, 1);
    text(api, surface, 3, 119, "DRAW");
    text(api, surface, 44, 119, "ERASE");
    text(api, surface, 89, 119, "UNDO");
    text(api, surface, 130, 119, "CLEAR");
    text(api, surface, 176, 119, "SAVE");
    text(api, surface, 219, 119, "EXIT");
}
static int read_page(const struct ax_api *api, ax_u32 bank, struct page *p)
{
    ax_i32 h = api->file_open_named(api->context, bank ? "page1.dat" : "page0.dat", AX_FILE_READ);
    if (h < 0)
        return 0;
    ax_i32 n = api->file_read(api->context, h, p, sizeof(*p));
    ax_u8 extra;
    ax_i32 tail = n == (ax_i32)sizeof(*p) ? api->file_read(api->context, h, &extra, 1) : -1;
    ax_status close = api->file_close(api->context, h);
    return n == (ax_i32)sizeof(*p) && tail == 0 && close == AX_OK && p->magic == 0x44505841u &&
           p->version == 1 && p->sequence && p->width == WIDTH && p->height == HEIGHT &&
           p->x < WIDTH && p->y < HEIGHT && p->checksum == crc(p);
}
static int save(const struct ax_api *api, struct state *s)
{
    if (s->page.sequence == 0xffffffffu)
        return 0;
    struct page *p = &s->verify;
    copy(p, &s->page, sizeof(*p));
    ++p->sequence;
    p->checksum = crc(p);
    ax_u32 bank = s->bank ^ 1u;
    ax_i32 h = api->file_open_named(api->context, bank ? "page1.dat" : "page0.dat", AX_FILE_WRITE);
    if (h < 0)
        return 0;
    ax_i32 n = api->file_write(api->context, h, p, sizeof(*p));
    ax_status close = api->file_close(api->context, h);
    if (n != (ax_i32)sizeof(*p) || close != AX_OK || !read_page(api, bank, p) ||
        p->sequence != s->page.sequence + 1u)
        return 0;
    copy(&s->page, p, sizeof(*p));
    s->bank = bank;
    s->dirty = 0;
    return 1;
}
static void remember(struct state *s)
{
    copy(s->undo, s->page.bits, PIXELS);
    s->can_undo = 1;
    s->dirty = 1;
}
static void mark(struct state *s)
{
    ax_u32 bit = s->page.y * WIDTH + s->page.x;
    if (s->mode == 1)
        s->page.bits[bit >> 3] |= (ax_u8)(1u << (bit & 7u));
    if (s->mode == 2)
        s->page.bits[bit >> 3] &= (ax_u8) ~(1u << (bit & 7u));
}

ax_status axf_app_entry(const struct ax_api *api, const struct ax_call *call, struct ax_result *out)
{
    const ax_u32 required = AX_CAP_TIME_KEY | AX_CAP_DIRECT_GRAPHICS | AX_CAP_MEMORY |
                            AX_CAP_APP_FILES | AX_CAP_MANAGED_GRAPHICS | AX_CAP_NAMED_FILES;
    if (!api || !call || !out || call->argc)
        return AX_E_ARGUMENT;
    if (api->magic != AX_API_MAGIC || api->major != 1 || api->minor < 4 || api->size < 112 ||
        api->negotiate(1, 4, AX_REV19148, required) != AX_OK)
        return AX_E_ABI;
    struct state *s = api->mem_alloc(api->context, sizeof(*s));
    if (!s)
        return AX_E_RESOURCE;
    zero(s, sizeof(*s));
    int a = read_page(api, 0, &s->page), b = read_page(api, 1, &s->verify);
    if (b && (!a || s->verify.sequence > s->page.sequence))
    {
        copy(&s->page, &s->verify, sizeof(s->page));
        s->bank = 1;
    }
    else if (!a)
    {
        zero(&s->page, sizeof(s->page));
        s->page.magic = 0x44505841u;
        s->page.version = 1;
        s->page.width = WIDTH;
        s->page.height = HEIGHT;
        s->page.x = WIDTH / 2;
        s->page.y = HEIGHT / 2;
    }
    void *surface = api->managed_surface(api->context);
    if (!surface)
    {
        api->mem_free(api->context, s);
        return AX_E_UNAVAILABLE;
    }
    paint(api, surface, s);
    for (;;)
    {
        ax_u32 key = api->key_wait(30000);
        if (key == AX_KEY_NONE || key == AX_KEY_INTERNAL)
            continue;
        if (key == AX_KEY_ON_C || key == KEY_F6)
            break;
        if (key == KEY_F1 || key == KEY_F2)
        {
            ax_u32 mode = key == KEY_F1 ? 1 : 2;
            s->mode = s->mode == mode ? 0 : mode;
            if (s->mode)
            {
                remember(s);
                mark(s);
            }
        }
        else if (key == KEY_F3 && s->can_undo)
        {
            for (ax_u32 i = 0; i < PIXELS; ++i)
            {
                ax_u8 tmp = s->page.bits[i];
                s->page.bits[i] = s->undo[i];
                s->undo[i] = tmp;
            }
            s->dirty = 1;
        }
        else if (key == KEY_F4)
        {
            remember(s);
            zero(s->page.bits, PIXELS);
        }
        else if (key == KEY_F5)
        {
            if (!save(api, s))
            {
                paint(api, surface, s);
                text(api, surface, 172, 3, "ERROR");
                continue;
            }
        }
        else if (key == KEY_UP || key == KEY_DOWN || key == KEY_LEFT || key == KEY_RIGHT)
        {
            if (s->mode)
                remember(s);
            if (key == KEY_UP && s->page.y)
                --s->page.y;
            if (key == KEY_DOWN && s->page.y < HEIGHT - 1)
                ++s->page.y;
            if (key == KEY_LEFT && s->page.x)
                --s->page.x;
            if (key == KEY_RIGHT && s->page.x < WIDTH - 1)
                ++s->page.x;
            mark(s);
        }
        else
            continue;
        paint(api, surface, s);
    }
    /* Exiting does not overwrite a saved page. SAVE is an explicit action. */
    api->managed_redraw(api->context);
    api->mem_free(api->context, s);
    out->kind = AX_RESULT_U32;
    out->value.number = 0;
    return AX_OK;
}
