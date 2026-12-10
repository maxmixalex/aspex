// MIT. Synthetic ROM codec contracts only; no Windows HID calls.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;

namespace Aspex.ReaderV2
{
internal static partial class Contracts
{
    private static byte[] Pattern(int size)
    {
        byte[] result = new byte[size];
        for (int i = 0; i < result.Length; ++i)
            result[i] = (byte)(i * 37 + 11);
        return result;
    }
    private static SramImage Image(byte[] raw, byte[] binary, uint bss = 0x11000,
                                   uint bssEnd = 0x11000, uint stack = SramImage.StackBottom)
    {
        return SramImage.Require(raw, binary, bss, bssEnd, stack, SramImage.Hash(binary),
                                 SramImage.Hash(raw));
    }
    private static int RomContracts(string armPath)
    {
        byte[] binary = Pattern(128), raw = SramImage.Encode(binary);
        Case(() =>
             {
                 Check(SramImage.MpegCrc(Encoding.ASCII.GetBytes("123456789")) == 0x0376e6e7,
                       "SB uses CRC-32/MPEG-2, distinct from page protocol CRC");
                 Check(raw.Length == 352 &&
                           SramImage.Hash(raw) ==
                               "4e513fe96cc60ead534827df6bdbd5d7f5ba56b7fe1805a2719e8bca61d8c7cb",
                       "C# canonical SB matches pinned Python synthetic fixture");
                 SramImage image = Image(raw, binary);
                 Check(image.Length == raw.Length && image.Sha256 == SramImage.Hash(raw),
                       "accepted image identity");
             });
        Case(() =>
             {
                 foreach (int size in new int[] { 0, 1, 3, 57345, 57348 })
                     Reject(() => SramImage.Encode(new byte[size]));
                 Reject(() => SramImage.Encode(null));
                 Reject(() => SramImage.Require(null, binary, 0x11000, 0x11000, 0x1e000,
                                                SramImage.Hash(binary), SramImage.Hash(raw)));
                 Reject(() => Image(raw, binary, 0x10000));
                 Reject(() => Image(raw, binary, 0x10040));
                 Reject(() => Image(raw, binary, 0x12000, 0x11000));
                 Reject(() => Image(raw, binary, 0x11000, 0x1e004));
                 Reject(() => Image(raw, binary, 0x11000, 0x11000, 0x1f000));
                 Reject(() => SramImage.Require(raw, binary, 0x11000, 0x11000, 0x1e000,
                                                new string('0', 64), SramImage.Hash(raw)));
                 Reject(() => SramImage.Require(raw, binary, 0x11000, 0x11000, 0x1e000,
                                                SramImage.Hash(binary), new string('0', 64)));
                 byte[] maximum = Pattern(SramImage.MaximumBinaryBytes);
                 SramImage max = Image(SramImage.Encode(maximum), maximum, 0x1e000, 0x1e000);
                 Check(max.Length == SramImage.MaximumImageBytes,
                       "maximum LOAD retains the full 8 KiB stack");
             });
        Case(() =>
             {
                 // Even a caller-supplied hash matching a modified SB cannot bypass
                 // canonical commands, address, reserved fields or encrypted body.
                 for (int offset = 0; offset < raw.Length; ++offset)
                 {
                     byte[] altered = (byte[])raw.Clone();
                     altered[offset] ^= 1;
                     Reject(() => Image(altered, binary));
                 }
                 byte[] alteredBinary = (byte[])binary.Clone();
                 alteredBinary[0] ^= 1;
                 Reject(() => Image(raw, alteredBinary));
                 byte[] shortImage = new byte[raw.Length - 16];
                 Buffer.BlockCopy(raw, 0, shortImage, 0, shortImage.Length);
                 Reject(() => Image(shortImage, binary));
             });
        Case(() =>
             {
                 byte[] ownRaw = (byte[])raw.Clone(), ownBinary = (byte[])binary.Clone();
                 SramImage image = Image(ownRaw, ownBinary);
                 Array.Clear(ownRaw, 0, ownRaw.Length);
                 Array.Clear(ownBinary, 0, ownBinary.Length);
                 byte[] command = RomWire.Command(image, 0x12345678);
                 Check(command.Length == 32 && command[0] == 1 &&
                           Wire.Get(command, 1) == 0x43544c42 &&
                           Wire.Get(command, 5) == 0x12345678 && Wire.Get(command, 9) == 352 &&
                           command[16] == 2 && command[17] == 0 && command[18] == 0 &&
                           command[19] == 1 && command[20] == 0x60,
                       "BLTC command is exactly 32 bytes with both endian length fields");
                 Wire.Zero(command, 13, 16);
                 Wire.Zero(command, 21, 32);
                 byte[] reconstructed = new byte[384];
                 for (int offset = 0; offset < image.Length; offset += 48)
                 {
                     byte[] data = image.Chunk(offset);
                     Check(data.Length == 49 && data[0] == 2, "48-byte semantic data chunk");
                     Buffer.BlockCopy(data, 1, reconstructed, offset, 48);
                     data[1] ^= 1;
                     Check(image.Chunk(offset)[1] != data[1], "chunk ownership is independent");
                 }
                 for (int i = 0; i < raw.Length; ++i)
                     Check(reconstructed[i] == raw[i],
                           "frozen image content survives caller mutation");
                 Wire.Zero(reconstructed, raw.Length, reconstructed.Length);
                 Reject(() => RomWire.Command(null, 1));
                 Reject(() => RomWire.Command(image, 0));
                 foreach (int offset in new int[] { -1, 1, 47, 352, 384, Int32.MaxValue })
                     Reject(() => image.Chunk(offset));
             });
        Case(() =>
             {
                 byte[] status = new byte[65];
                 status[0] = 4;
                 Wire.Put(status, 1, 0x53544c42);
                 Wire.Put(status, 5, 0x12345678);
                 RomWire.RequireStatus(status, 14, 0x12345678);
                 RomWire.RequireStatus(status, 65, 0x12345678);
                 // Each received padding byte is required to be zero, independently.
                 for (int i = 14; i < status.Length; ++i)
                 {
                     status[i] = 1;
                     Reject(() => RomWire.RequireStatus(status, 65, 0x12345678));
                     RomWire.RequireStatus(status, 14, 0x12345678);
                     status[i] = 0;
                 }
                 foreach (int count in new int[] { 14, 65 })
                 {
                     Reject(() => RomWire.RequireStatus(status, count, 0));
                     Reject(() => RomWire.RequireStatus(status, count, 0x12345679));
                     for (int i = 0; i < 14; ++i)
                     {
                         byte[] changed = (byte[])status.Clone();
                         changed[i] ^= 1;
                         Reject(() => RomWire.RequireStatus(changed, count, 0x12345678));
                     }
                 }
                 for (int capacity = 14; capacity <= 65; ++capacity)
                 {
                     byte[] bounded = new byte[capacity];
                     Buffer.BlockCopy(status, 0, bounded, 0, 14);
                     RomWire.RequireStatus(bounded, 14, 0x12345678);
                     if (capacity < 65)
                         Reject(() => RomWire.RequireStatus(bounded, 65, 0x12345678));
                 }
                 for (int count = 15; count < 65; ++count)
                     Reject(() => RomWire.RequireStatus(status, count, 0x12345678));
                 // Bytes outside the API completion are not received protocol bytes.
                 for (int i = 14; i < status.Length; ++i)
                     status[i] = 0xa5;
                 RomWire.RequireStatus(status, 14, 0x12345678);
                 foreach (int n in new int[] { -1, 0, 13, 65, 66, Int32.MaxValue })
                     Reject(() => RomWire.RequireStatus(status, n, 0x12345678));
                 foreach (int n in new int[] { 0, 13, 66 })
                     Reject(() => RomWire.RequireStatus(new byte[n], 14, 0x12345678));
                 Reject(() => RomWire.RequireStatus(null, 14, 0x12345678));
             });
        if (armPath == null)
            return 0;
        string path =
            Path.Combine(Path.GetDirectoryName(Path.GetFullPath(armPath)), "rom-vectors.json");
        if (new FileInfo(path).Length > 65536)
            throw new IOException("Oversized synthetic ROM vector file");
        var json = new JavaScriptSerializer { MaxJsonLength = 65536 };
        var root = json.DeserializeObject(File.ReadAllText(path)) as Dictionary<string, object>;
        Check(root != null &&
                  Object.Equals(root["schema"], "aspex.reader-v2.synthetic-rom-vectors.v1") &&
                  Object.Equals(root["physical_device"], false) &&
                  Convert.ToInt32(root["native_usb_calls"]) == 0,
              "synthetic ROM vectors, never physical evidence");
        var rows = root["vectors"] as object[];
        Check(rows != null && rows.Length == 5, "synthetic ROM vector count");
        uint tag = Convert.ToUInt32(root["tag"]);
        int rowIndex = 0;
        foreach (object item in rows)
        {
            var row = (Dictionary<string, object>)item;
            Case(() =>
                 {
                     int size = Convert.ToInt32(row["binary_bytes"]);
                     Check(size == new int[] { 4, 128, 132, 4096, 57344 }[rowIndex++],
                           "bounded fixture sizes");
                     byte[] input = Pattern(size), encoded = SramImage.Encode(input);
                     uint bss = Convert.ToUInt32(row["bss_start"]);
                     SramImage image = SramImage.Require(encoded, input, bss, bss, 0x1e000,
                                                         (string)row["binary_sha256"],
                                                         (string)row["image_sha256"]);
                     Check(image.Length == Convert.ToInt32(row["image_bytes"]),
                           "C# SB bytes match maintained Python codec");
                     byte[] command = RomWire.Command(image, tag), last = null;
                     Check(Wire.Hex(command) == (string)row["command_hex"],
                           "C# BLTC command matches Python host");
                     using (var transcript = new MemoryStream())
                     {
                         transcript.Write(command, 0, command.Length);
                         int reports = 0;
                         for (int offset = 0; offset < image.Length; offset += 48)
                         {
                             last = image.Chunk(offset);
                             transcript.Write(last, 0, last.Length);
                             reports++;
                         }
                         Check(SramImage.Hash(transcript.ToArray()) ==
                                       (string)row["transcript_sha256"] &&
                                   reports == Convert.ToInt32(row["data_reports"]) &&
                                   Wire.Hex(last) == (string)row["last_data_hex"],
                               "every C# report and final zero tail match Python host");
                     }
                 });
        }
        return rows.Length;
    }
}
}
