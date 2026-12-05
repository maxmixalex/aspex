#ifndef AXL_PRIVATE_H
#define AXL_PRIVATE_H
#include "ax_loader.h"
static inline void axl_zero(void *p, uint32_t n)
{
    uint8_t *b = p;
    while (n--)
        *b++ = 0;
}
static inline void axl_copy(void *p, const void *q, uint32_t n)
{
    uint8_t *a = p;
    const uint8_t *b = q;
    while (n--)
        *a++ = *b++;
}
static inline uint32_t axl_u32(const uint8_t *p)
{
    return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static inline uint32_t axl_u16(const uint8_t *p)
{
    return p[0] | ((uint32_t)p[1] << 8);
}
static inline void axl_w32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}
static inline int axl_add(uint32_t a, uint32_t b, uint32_t *r)
{
    *r = a + b;
    return *r < a;
}
static inline uint32_t axl_crc(uint32_t c, const uint8_t *p, uint32_t n)
{
    uint32_t j;
    while (n--)
    {
        c ^= *p++;
        for (j = 0; j < 8; j++)
            c = (c >> 1) ^ ((0u - (c & 1u)) & 0xedb88320u);
    }
    return c;
}
static inline int axl_io_valid(const struct axl_io *io)
{
    return io && io->open && io->read && io->write && io->close && io->allocate && io->release &&
           io->publish;
}
static inline int32_t axl_exact(const struct axl_io *io, int32_t fd, void *p, uint32_t bytes)
{
    uint8_t *q = p;
    uint32_t done = 0;
    int32_t n;
    while (done < bytes)
    {
        uint32_t chunk = bytes - done;
        if (chunk > 512u)
            chunk = 512u;
        n = io->read(io->user, fd, q + done, chunk);
        if (n <= 0 || (uint32_t)n > chunk)
            return AXL_E_IO;
        done += (uint32_t)n;
    }
    return AXL_OK;
}
int32_t axl_metadata_file(const struct axl_io *, uint32_t, const struct ax_api *,
                          struct axl_metadata *);
int32_t axl_file_read(const struct axl_io *, uint32_t, void *, uint32_t, uint32_t *);
int32_t axl_file_replace(const struct axl_io *, uint32_t, const void *, uint32_t);
#endif
