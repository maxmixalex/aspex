// MIT. Pure offline SB/BLTC codec; no device API or transport implementation.
using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;

namespace Aspex.ReaderV2
{
internal sealed class SramImage
{
    internal const uint Start = 0x10000, End = 0x20000, StackBottom = 0x1e000;
    internal const int MaximumBinaryBytes = 57344, MaximumImageBytes = 57568;
    private const uint Section = 0x414e5231;
    private readonly byte[] image;
    internal readonly string Sha256;
    private SramImage(byte[] ownedImage)
    {
        image = ownedImage;
        Sha256 = Hash(image);
    }
    internal int Length
    {
        get {
            return image.Length;
        }
    }
    internal static string Hash(byte[] bytes)
    {
        using (SHA256 hash = SHA256.Create()) return Wire.Hex(hash.ComputeHash(bytes));
    }
    private static void Bound(byte[] binary)
    {
        if (binary == null || binary.Length == 0 || binary.Length > MaximumBinaryBytes ||
            (binary.Length & 3) != 0)
            throw new ArgumentException("Only a bounded word-aligned SRAM image is accepted");
    }
    internal static SramImage Require(byte[] suppliedImage, byte[] suppliedBinary, uint bssStart,
                                      uint bssEnd, uint stackBottom, string binarySha256,
                                      string imageSha256)
    {
        Bound(suppliedBinary);
        if (suppliedImage == null || suppliedImage.Length < 240 ||
            suppliedImage.Length > MaximumImageBytes || (suppliedImage.Length & 15) != 0)
            throw new ArgumentException("SB size is outside the reviewed SRAM profile");
        if (bssStart <= Start || bssStart > bssEnd || bssEnd > stackBottom ||
            stackBottom != StackBottom || Start + suppliedBinary.Length > bssStart)
            throw new ArgumentException("Reader LOAD, BSS and full 8 KiB stack overlap");
        // Freeze caller-owned arrays before hashing or canonical validation.
        byte[] binary = (byte[])suppliedBinary.Clone(), raw = (byte[])suppliedImage.Clone();
        if (Hash(binary) != Wire.Hex(Wire.Unhex(binarySha256, 32)) ||
            Hash(raw) != Wire.Hex(Wire.Unhex(imageSha256, 32)))
            throw new IOException("Reader artifact differs from the reviewed hash pair");
        byte[] canonical = Encode(binary);
        if (canonical.Length != raw.Length)
            throw new IOException("Only the canonical SRAM LOAD/JUMP image is accepted");
        int difference = 0;
        for (int i = 0; i < raw.Length; ++i)
            difference |= canonical[i] ^ raw[i];
        if (difference != 0)
            throw new IOException("Only the canonical SRAM LOAD/JUMP image is accepted");
        return new SramImage(raw);
    }
    internal byte[] Chunk(int offset)
    {
        if (offset < 0 || offset >= image.Length || offset % 48 != 0)
            throw new ArgumentOutOfRangeException("offset");
        byte[] report = new byte[49];
        report[0] = 2;
        Buffer.BlockCopy(image, offset, report, 1, Math.Min(48, image.Length - offset));
        return report;
    }
    private static byte[] Join(params byte[][] parts)
    {
        int length = 0;
        foreach (byte[] part in parts)
            length = checked(length + part.Length);
        byte[] result = new byte[length];
        int offset = 0;
        foreach (byte[] part in parts)
        {
            Buffer.BlockCopy(part, 0, result, offset, part.Length);
            offset += part.Length;
        }
        return result;
    }
    private static byte[] Encrypt(byte[] plain, byte[] key, byte[] iv)
    {
        using (Aes aes = Aes.Create())
        {
            aes.Mode = CipherMode.CBC;
            aes.Padding = PaddingMode.None;
            using (ICryptoTransform transform = aes.CreateEncryptor(
                       key, iv)) return transform.TransformFinalBlock(plain, 0, plain.Length);
        }
    }
    private static byte[] Sha1(byte[] bytes)
    {
        using (SHA1 hash = SHA1.Create()) return hash.ComputeHash(bytes);
    }
    private static byte[] Slice(byte[] source, int start, int length)
    {
        byte[] result = new byte[length];
        Buffer.BlockCopy(source, start, result, 0, length);
        return result;
    }
    internal static uint MpegCrc(byte[] data)
    {
        if (data == null)
            throw new ArgumentNullException("data");
        uint value = 0xffffffff;
        foreach (byte b in data)
        {
            value ^= (uint)b << 24;
            for (int bit = 0; bit < 8; ++bit)
                value = (value << 1) ^ ((value & 0x80000000) != 0 ? 0x04c11db7u : 0u);
        }
        return value;
    }
    private static byte[] BootCommand(byte operation, uint address, uint length, uint value,
                                      byte flags)
    {
        byte[] result = new byte[16];
        result[1] = operation;
        result[2] = flags;
        Wire.Put(result, 4, address);
        Wire.Put(result, 8, length);
        Wire.Put(result, 12, value);
        int sum = 0x5a;
        for (int i = 1; i < result.Length; ++i)
            sum += result[i];
        result[0] = (byte)sum;
        return result;
    }
    internal static byte[] Encode(byte[] suppliedBinary)
    {
        Bound(suppliedBinary);
        byte[] binary = (byte[])suppliedBinary.Clone();
        byte[] payload = new byte[(binary.Length + 15) & ~15];
        Buffer.BlockCopy(binary, 0, payload, 0, binary.Length);
        byte[] body = Join(BootCommand(2, Start, (uint)binary.Length, MpegCrc(payload), 0), payload,
                           BootCommand(4, Start, 0, 0, 0));
        uint blocks = (uint)body.Length / 16;
        byte[] header = new byte[96];
        Buffer.BlockCopy(Encoding.ASCII.GetBytes("STMP"), 0, header, 20, 4);
        header[24] = header[25] = 1;
        Wire.Put(header, 28, blocks + 12);
        Wire.Put(header, 32, 9);
        Wire.Put(header, 36, Section);
        header[40] = 1;
        header[42] = 7;
        header[44] = 6;
        header[46] = header[48] = header[65] = header[77] = 1;
        Buffer.BlockCopy(Sha1(Slice(header, 20, 76)), 0, header, 0, 20);
        byte[] sections = new byte[16];
        Wire.Put(sections, 0, Section);
        Wire.Put(sections, 4, 10);
        Wire.Put(sections, 8, blocks);
        Wire.Put(sections, 12, 1);
        byte[] key;
        using (SHA256 hash = SHA256.Create()) key =
            Slice(hash.ComputeHash(
                      Join(Encoding.ASCII.GetBytes("Aspex SRAM reader image key\0"), binary)),
                  0, 16);
        byte[] prefix = Join(header, sections), iv = Slice(header, 0, 16);
        byte[] mac = Encrypt(prefix, new byte[16], new byte[16]);
        byte[] dictionary = Join(Slice(mac, mac.Length - 16, 16), Encrypt(key, new byte[16], iv));
        byte[] raw =
            Join(prefix, dictionary, Encrypt(BootCommand(1, Section, blocks, 1, 1), key, iv),
                 Encrypt(body, key, iv));
        return Join(raw, Encrypt(Join(Sha1(raw), new byte[12]), key, iv));
    }
}
internal static class RomWire
{
    // These are semantic protocol lengths, not a Windows API/wire-length policy.
    internal const int CommandBytes = 32, DataBytes = 49, StatusBytes = 14;
    internal static byte[] Command(SramImage image, uint tag)
    {
        if (image == null || tag == 0)
            throw new ArgumentException("A validated SRAM image and nonzero tag are required");
        byte[] result = new byte[CommandBytes];
        result[0] = 1;
        Wire.Put(result, 1, 0x43544c42);
        Wire.Put(result, 5, tag);
        Wire.Put(result, 9, (uint)image.Length);
        result[16] = 2;
        for (int i = 0; i < 4; ++i)
            result[17 + i] = (byte)((uint)image.Length >> (24 - 8 * i));
        return result;
    }
    internal static void RequireStatus(byte[] apiBuffer, int completedBytes, uint expectedTag)
    {
        // BLTS has 14 semantic bytes. Windows HID may complete the entire reviewed
        // 65-byte input collection buffer, as observed on Rev17818. Admit only the
        // exact semantic count or that exact API capacity with a wholly zero tail.
        // Neither count establishes the USB bus packet length.
        if (apiBuffer == null || apiBuffer.Length < StatusBytes ||
            apiBuffer.Length > RomProfile.InputCapacity ||
            (completedBytes != StatusBytes && completedBytes != RomProfile.InputCapacity) ||
            completedBytes > apiBuffer.Length || expectedTag == 0)
            throw new IOException("ROM status completion length is not established");
        if (apiBuffer[0] != 4 || Wire.Get(apiBuffer, 1) != 0x53544c42 ||
            Wire.Get(apiBuffer, 5) != expectedTag || Wire.Get(apiBuffer, 9) != 0 ||
            apiBuffer[13] != 0)
            throw new IOException("ROM status ID/signature/tag/residue/status rejected");
        // Bytes outside the actual API completion are never protocol input.
        for (int i = StatusBytes; i < completedBytes; ++i)
            if (apiBuffer[i] != 0)
                throw new IOException("ROM status API padding is not zero");
    }
}
}
