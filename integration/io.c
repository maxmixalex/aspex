#include "internal.h"
#include "stock_storage.h"
static const char names[][16] = {"",          "AX6STG.axf", "AX6A0.axf", "AX6A1.axf", "AX6C0.dat",
                                 "AX6C1.dat", "AX6B0.axf",  "AX6B1.axf", "AX6D0.dat", "AX6D1.dat",
                                 "AX6E0.axf", "AX6E1.axf",  "AX6F0.dat", "AX6F1.dat", "AX6G0.axf",
                                 "AX6G1.axf", "AX6H0.dat",  "AX6H1.dat"};
static int32_t file_open(void *user, uint32_t file, int write)
{
    ax_u16 name[16];
    ax_u32 i = 0;
    (void)user;
    if (!file)
        return AXL_E_ARGUMENT;
    if (file < sizeof(names) / sizeof(names[0]))
    {
        do
        {
            name[i] = (ax_u8)names[file][i];
        } while (name[i++] && i < 16);
    }
    else
    {
        static const char hex[] = "0123456789ABCDEF";
        name[0] = 'A';
        name[1] = 'X';
        for (i = 0; i < 8; ++i)
            name[i + 2] = hex[(file >> (28 - 4 * i)) & 15];
        name[10] = '.';
        name[11] = 'd';
        name[12] = 'a';
        name[13] = 't';
        name[14] = 0;
    }
    ax_i32 status = ax_stock_file_open(name, write ? "w" : "r");
    /* Only this exact missing-file status has natural stock evidence.
     * An I/O failure must not turn an existing journal into an empty slot. */
    if (status < 0)
        return (ax_u32)status == 0xF030500Cu ? AXL_E_NOFILE : AXL_E_IO;
    return status;
}
static int32_t file_read(void *user, int32_t h, void *p, uint32_t n)
{
    (void)user;
    return ax_stock_file_read(h, p, n);
}
static int32_t file_write(void *user, int32_t h, const void *p, uint32_t n)
{
    (void)user;
    return ax_stock_file_write(h, p, n);
}
static int32_t file_close(void *user, int32_t h)
{
    (void)user;
    return ax_stock_file_close(h);
}
static void *allocate(void *user, uint32_t n)
{
    (void)user;
    return ax_stock_allocate(n);
}
static void release(void *user, void *p)
{
    (void)user;
    ax_stock_release(p);
}
static int32_t publish(void *user, void *p, uint32_t n)
{
    (void)user;
    ax_stock_publish_code(p, n);
    return AXL_OK;
}
static int32_t storage_sync(void *user)
{
    (void)user;
    return ax_stock_storage_sync();
}
const struct axl_io ax_stock_io = {0,        file_open, file_read, file_write,  file_close,
                                   allocate, release,   publish,   storage_sync};
