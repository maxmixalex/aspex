// MIT. Restricted protocol v2. No address/register/generic NAND operation fields.
#if READER_BOOT_CONFIG && READER_BACKUP
#error Boot configuration diagnostics cannot include a backup entry
#endif
using System;
using System.IO;

namespace Aspex.ReaderV2
{
internal enum Operation : uint
{
    Info = 1,
    ReadPage = 2,
    Stop = 3
}
internal sealed class ReaderStatusException : IOException
{
    internal readonly int Status;
    internal ReaderStatusException(int status) : base("Reader returned status " + status)
    {
        Status = status;
    }
}
internal static class Wire
{
    internal const int FeatureBytes = 2145, HeaderBytes = 32, PageBytes = 2112;
#if READER_BOOT_CONFIG
    internal const int InfoBytes = 76;
#else
    internal const int InfoBytes = 64;
#endif
    internal const uint Magic = 0x31524e41, Version = 2, Pages = 65536;
    internal static uint Get(byte[] data, int offset)
    {
        if (data == null || offset < 0 || offset > data.Length - 4)
            throw new ArgumentOutOfRangeException("offset");
        return (uint)data[offset] | ((uint)data[offset + 1] << 8) | ((uint)data[offset + 2] << 16) |
               ((uint)data[offset + 3] << 24);
    }
    internal static void Put(byte[] data, int offset, uint value)
    {
        if (data == null || offset < 0 || offset > data.Length - 4)
            throw new ArgumentOutOfRangeException("offset");
        for (int i = 0; i != 4; ++i)
            data[offset + i] = (byte)(value >> (8 * i));
    }
    internal static uint Crc(byte[] data, int offset, int length)
    {
        if (data == null || offset < 0 || length < 0 || offset > data.Length - length)
            throw new ArgumentOutOfRangeException("length");
        uint crc = 0xffffffff;
        for (int i = offset; i < offset + length; ++i)
        {
            crc ^= data[i];
            for (int bit = 0; bit != 8; ++bit)
                crc = (crc >> 1) ^ ((crc & 1) != 0 ? 0xedb88320u : 0);
        }
        return ~crc;
    }
    internal static void Zero(byte[] data, int start, int end)
    {
        for (int i = start; i < end; ++i)
            if (data[i] != 0)
                throw new IOException("Nonzero reserved bytes or padding");
    }
    internal static void Arguments(Operation operation, uint sequence, uint page)
    {
#if READER_BOOT_CONFIG
        if (operation == Operation.ReadPage)
            throw new ArgumentException("Boot configuration candidate permits INFO and STOP only");
#endif
        if (operation != Operation.Info && operation != Operation.ReadPage &&
            operation != Operation.Stop)
            throw new ArgumentException("Only INFO, READ_PAGE and STOP are permitted");
        if (sequence == 0 || page >= Pages || (operation != Operation.ReadPage && page != 0))
            throw new ArgumentOutOfRangeException("page");
    }
    internal static byte[] Request(Operation operation, uint sequence, uint page)
    {
        Arguments(operation, sequence, page);
        byte[] data = new byte[FeatureBytes];
        data[0] = 1;
        Put(data, 1, Magic);
        Put(data, 5, (Version << 16) | (uint)operation);
        Put(data, 9, sequence);
        Put(data, 13, page);
        Put(data, 21, operation == Operation.ReadPage ? PageBytes : 0u);
        Put(data, 29, Crc(data, 1, 28));
        return data;
    }
    internal static void ValidateRequest(byte[] data)
    {
        if (data == null || data.Length != FeatureBytes || data[0] != 1)
            throw new IOException("Wrong command feature size or ID");
        uint value = Get(data, 5);
        if (Get(data, 1) != Magic || value >> 16 != Version || Get(data, 29) != Crc(data, 1, 28))
            throw new IOException("Command identity or CRC mismatch");
        Operation operation = (Operation)(value & 0xffff);
        Arguments(operation, Get(data, 9), Get(data, 13));
        if (Get(data, 17) != 0 || Get(data, 25) != 0 ||
            Get(data, 21) != (operation == Operation.ReadPage ? PageBytes : 0u))
            throw new IOException("Invalid command fields");
        Zero(data, 33, FeatureBytes);
    }
    internal static byte[] Response(Operation operation, uint sequence, uint page, byte[] data)
    {
        Arguments(operation, sequence, page);
        if (data == null || data.Length != FeatureBytes || data[0] != 2)
            throw new IOException("Wrong response feature size or ID");
        if (Get(data, 1) != Magic || Get(data, 5) != ((Version << 16) | (uint)operation) ||
            Get(data, 9) != sequence || Get(data, 17) != page)
            throw new IOException("Response operation, sequence, page or version mismatch");
        uint length = Get(data, 21);
        if (length > PageBytes || Get(data, 29) != Crc(data, 1, 28))
            throw new IOException("Response header integrity failure");
        if (Get(data, 25) != Crc(data, 33, (int)length))
            throw new IOException("Response payload CRC mismatch");
        Zero(data, 33 + (int)length, FeatureBytes);
        int status = unchecked((int)Get(data, 13));
        if (status < -6 || status > 0)
            throw new IOException("Unknown reader status");
        if (status != 0)
        {
            if (length != 0)
                throw new IOException("Error response leaked a payload");
            throw new ReaderStatusException(status);
        }
        uint expected = operation == Operation.Info       ? (uint)InfoBytes
                        : operation == Operation.ReadPage ? PageBytes
                                                          : 0u;
        if (length != expected)
            throw new IOException("Unexpected operation payload length");
        byte[] payload = new byte[length];
        Buffer.BlockCopy(data, 33, payload, 0, payload.Length);
        return payload;
    }
    internal static string Hex(byte[] data)
    {
        return BitConverter.ToString(data).Replace("-", "").ToLowerInvariant();
    }
    internal static byte[] Unhex(string text, int bytes)
    {
        if (text == null || bytes < 0 || bytes > 1024 * 1024 || text.Length != bytes * 2)
            throw new ArgumentException("Wrong hex length");
        byte[] result = new byte[bytes];
        for (int i = 0; i < bytes; ++i)
        {
            int hi = Digit(text[2 * i]), lo = Digit(text[2 * i + 1]);
            if (hi < 0 || lo < 0)
                throw new ArgumentException("Invalid hex digit");
            result[i] = (byte)(hi * 16 + lo);
        }
        return result;
    }
    private static int Digit(char value)
    {
        if (value >= '0' && value <= '9')
            return value - '0';
        if (value >= 'a' && value <= 'f')
            return value - 'a' + 10;
        if (value >= 'A' && value <= 'F')
            return value - 'A' + 10;
        return -1;
    }
}
internal sealed class Identity
{
    internal readonly string NandId, BuildId;
    internal readonly uint MainBytes, SpareBytes, PageCount, BlockPages, RawMode, PagesRead,
        PageBytes, FeatureBytes, TransportVersion;
#if READER_BOOT_CONFIG
    internal readonly uint OcotpControl, OcotpShadow, ChipId;
#endif
    internal Identity(byte[] data)
    {
        if (data == null || data.Length != Wire.InfoBytes)
            throw new IOException("INFO size mismatch");
        byte[] id = new byte[8], build = new byte[16];
        Buffer.BlockCopy(data, 0, id, 0, 8);
        Buffer.BlockCopy(data, 32, build, 0, 16);
        NandId = Wire.Hex(id);
        BuildId = Wire.Hex(build);
        MainBytes = Wire.Get(data, 8);
        SpareBytes = Wire.Get(data, 12);
        PageCount = Wire.Get(data, 16);
        BlockPages = Wire.Get(data, 20);
        RawMode = Wire.Get(data, 24);
        PagesRead = Wire.Get(data, 28);
        PageBytes = Wire.Get(data, 48);
        FeatureBytes = Wire.Get(data, 52);
        TransportVersion = Wire.Get(data, 56);
        RequireValue("reserved", Wire.Get(data, 60), 0);
#if READER_BOOT_CONFIG
        OcotpControl = Wire.Get(data, 64);
        OcotpShadow = Wire.Get(data, 68);
        ChipId = Wire.Get(data, 72);
        if ((OcotpControl & 0x1100u) != 0x1000u)
            RequireValue("unread_ocotp_shadow", OcotpShadow, 0);
#endif
    }
    private static void RequireValue(string field, uint actual, uint required)
    {
        if (actual != required)
            throw new IOException("Reader INFO " + field + " mismatch: actual=" + actual +
                                  ", required=" + required);
    }
    internal void Require(string build)
    {
        string expectedBuild = Wire.Hex(Wire.Unhex(build, 16));
        if (BuildId != expectedBuild)
            throw new IOException("Reader INFO build_id mismatch: actual=" + BuildId +
                                  ", required=" + expectedBuild);
        if (!NandId.StartsWith("ecf1009540", StringComparison.Ordinal) &&
            NandId != "adf1001dadf1001d")
            throw new IOException("Reader INFO nand_id mismatch: actual=" + NandId +
                                  ", required=Samsung-prefix-ecf1009540-or-Hynix-exact-adf1001dadf1001d");
        RequireValue("main_bytes", MainBytes, 2048);
        RequireValue("spare_bytes", SpareBytes, 64);
        RequireValue("page_count", PageCount, Wire.Pages);
        RequireValue("block_pages", BlockPages, 64);
        RequireValue("raw_mode", RawMode, 1);
        RequireValue("page_bytes", PageBytes, Wire.PageBytes);
        RequireValue("feature_bytes", FeatureBytes, Wire.FeatureBytes);
        RequireValue("transport_version", TransportVersion, Wire.Version);
    }
    internal void RequireSame(Identity previous, uint expectedReads)
    {
        Require(previous.BuildId);
        if (NandId != previous.NandId)
            throw new IOException("Reader INFO nand_id changed: actual=" + NandId +
                                  ", required=" + previous.NandId);
        RequireValue("pages_read", PagesRead, expectedReads);
    }
}
}
