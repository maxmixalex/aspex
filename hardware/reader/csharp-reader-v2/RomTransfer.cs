// MIT. Single-attempt ROM download policy. Native calls are supplied by the supervised worker.
using System;
using System.Collections.Generic;
using System.IO;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
internal sealed class RomStatus
{
    internal byte[] Buffer;
    internal int CompletedBytes;
}
internal interface IRomReports : IDisposable
{
    void Output(byte[] semanticReport);
    RomStatus Status();
}
internal static class RomProfile
{
    internal const int InputCapacity = 65, OutputCapacity = 49;
    internal static void Require(Descriptor descriptor)
    {
        if (descriptor == null)
            throw new IOException("Missing ROM descriptor");
        Attributes a = descriptor.Attributes;
        Capabilities c = descriptor.Caps;
        if (a.Vendor != 0x066f || a.Product != 0x3770 || a.Release != 1 || c.UsagePage != 0xff00 ||
            c.Usage != 1 || c.InputBytes != InputCapacity || c.OutputBytes != OutputCapacity ||
            c.FeatureBytes != 0 || c.InputValues != 4 || c.OutputValues != 4 ||
            c.FeatureValues != 0 || c.InputButtons != 0 || c.OutputButtons != 0 ||
            c.FeatureButtons != 0 || !descriptor.ValuesComplete ||
            descriptor.ValueCapabilities == null || descriptor.ValueCapabilities.Length != 3)
            throw new IOException("Not the reviewed 066f:3770 ROM collection");
        Check(descriptor.ValueCapabilities[0], new int[] { 3, 4, 7, 8 });
        Check(descriptor.ValueCapabilities[1], new int[] { 1, 2, 5, 6 });
        Check(descriptor.ValueCapabilities[2], new int[0]);
    }
    private static void Check(Dictionary<string, object> type, int[] ids)
    {
        if (type == null || !type.ContainsKey("status") ||
            !Object.Equals(type["status"], "complete"))
            throw new IOException("Partial ROM value capabilities");
        var fields = type["value_caps"] as IList<object>;
        if (fields == null || fields.Count != ids.Length)
            throw new IOException("ROM report field count differs");
        var found = new HashSet<int>();
        foreach (object item in fields)
        {
            var value = item as Dictionary<string, object>;
            if (value == null)
                throw new IOException("Malformed ROM value capability");
            int id = Convert.ToInt32(value["report_id"]);
            var usage = value["usage"] as Dictionary<string, object>;
            // Both Rev17818 observations use a one-element usage RANGE 1..1,
            // independently of report ID. Its one value does not describe wire length.
            if (Array.IndexOf(ids, id) < 0 || !found.Add(id) ||
                Convert.ToInt32(value["usage_page"]) != 0xff00 ||
                Convert.ToInt32(value["bit_size"]) != 8 ||
                Convert.ToInt32(value["report_count"]) != 1 ||
                !Object.Equals(value["is_alias"], false) ||
                !Object.Equals(value["is_range"], true) || usage == null ||
                !usage.ContainsKey("min") || !usage.ContainsKey("max") ||
                Convert.ToInt32(usage["min"]) != 1 || Convert.ToInt32(usage["max"]) != 1)
                throw new IOException(
                    "ROM report ID or field shape differs from both observations");
        }
    }
    internal static byte[] ApiOutput(byte[] semantic)
    {
        if (semantic == null || !((semantic.Length == RomWire.CommandBytes && semantic[0] == 1) ||
                                  (semantic.Length == RomWire.DataBytes && semantic[0] == 2)))
            throw new ArgumentException("Only BLTC command/data reports are supported");
        // Documented Windows API capacity, not a claim about bus packet length.
        byte[] api = new byte[OutputCapacity];
        Buffer.BlockCopy(semantic, 0, api, 0, semantic.Length);
        return api;
    }
}
internal sealed class RomTransfer
{
    private bool attempted;
    internal void Run(IRomReports transport, SramImage image, uint tag, Func<bool> cancelled,
                      Action<Dictionary<string, object>> log)
    {
        if (transport == null || image == null || tag == 0 || log == null)
            throw new ArgumentException("A validated image, transport, tag and log are required");
        if (attempted)
            throw new InvalidOperationException("A ROM attempt cannot be retried");
        attempted = true;
        Acquisition.CheckCancelled(cancelled);
        log(Data.Map("event", "rom-command", "semantic_bytes", 32, "api_buffer_bytes", 49,
                     "wire_bytes", null, "tag", tag, "sb_bytes", image.Length, "sb_sha256",
                     image.Sha256));
        transport.Output(RomWire.Command(image, tag));
        for (int offset = 0; offset < image.Length; offset += 48)
        {
            Acquisition.CheckCancelled(cancelled);
            transport.Output(image.Chunk(offset));
            log(Data.Map("event", "rom-data", "offset", offset, "semantic_bytes", 49,
                         "api_buffer_bytes", 49));
        }
        Acquisition.CheckCancelled(cancelled);
        // Maintained sbloader receives BLTS after all SB chunks. There is no extra
        // host JUMP command: JUMP is already the last canonical SB command.
        log(Data.Map("event", "rom-status-wait", "api_buffer_bytes", 65));
        RomStatus status = transport.Status();
        if (status == null || status.Buffer == null || status.Buffer.Length > 65)
            throw new IOException("Missing or oversized ROM status buffer");
        log(Data.Map("event", "rom-status", "api_buffer_bytes", status.Buffer.Length,
                     "completed_bytes", status.CompletedBytes, "api_buffer_hex",
                     Wire.Hex(status.Buffer)));
        RomWire.RequireStatus(status.Buffer, status.CompletedBytes, tag);
        Acquisition.CheckCancelled(cancelled);
        log(Data.Map("event", "rom-status-accepted", "completed_bytes", status.CompletedBytes,
                     "semantic_bytes", RomWire.StatusBytes, "api_padding_bytes",
                     status.CompletedBytes - RomWire.StatusBytes, "wire_bytes", null));
    }
}
}
