// MIT. Offline fixed-payload/transport failure contracts; no native device calls.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using Aspex.MetadataV2;
using Aspex.ReaderV2;

namespace Aspex.FixedUpdater
{
internal sealed class FixedReports : IRomReports
{
    internal int Count, Offset;
    internal uint Tag;
    internal bool BadStatus;
    private readonly FixedUpdaterImage image;
    internal FixedReports(FixedUpdaterImage value) { image = value; }
    public void Output(byte[] report)
    {
        if (Count++ == 0)
        {
            if (report.Length != 32 || report[0] != 1 || Wire.Get(report, 1) != 0x43544c42 ||
                Wire.Get(report, 9) != FixedUpdaterImage.Bytes || report[16] != 2)
                throw new Exception("Wrong fixed ROM command");
            Tag = Wire.Get(report, 5);
            Equal(report, image.Command(Tag));
        }
        else
        {
            Equal(report, image.Chunk(Offset));
            Offset += Math.Min(48, FixedUpdaterImage.Bytes - Offset);
        }
        if (RomProfile.ApiOutput(report).Length != 49) throw new Exception("Wrong API output capacity");
    }
    internal static void Equal(byte[] a, byte[] b)
    {
        if (a.Length != b.Length) throw new Exception("Bytes differ");
        for (int i = 0; i < a.Length; ++i) if (a[i] != b[i]) throw new Exception("Bytes differ");
    }
    public RomStatus Status()
    {
        if (Offset != FixedUpdaterImage.Bytes) throw new Exception("Status before all fixed bytes");
        byte[] status = new byte[65]; status[0] = 4;
        Wire.Put(status, 1, 0x53544c42); Wire.Put(status, 5, BadStatus ? Tag + 1 : Tag);
        return new RomStatus { Buffer = status, CompletedBytes = 65 };
    }
    public void Dispose() { }
}
internal static class FixedUpdaterContracts
{
    private static void Rejected(Action action)
    {
        try { action(); }
        catch (IOException) { return; }
        catch (ArgumentException) { return; }
        catch (InvalidOperationException) { return; }
        catch (OperationCanceledException) { return; }
        throw new Exception("Invalid operation was accepted");
    }
    private static void WorkerLineEndings()
    {
        const string progress = "{\"event\":\"progress\"}";
        const string result = "{\"event\":\"result\"}";
        foreach (string ending in new[] { "\n", "\r\n" })
        {
            byte[] bytes = new UTF8Encoding(false).GetBytes(progress + ending + result + ending);
            using (var input = new MemoryStream(bytes))
            using (var reader = WorkerText.Input(input))
            using (var output = new StringWriter { NewLine = "\r\n" })
            {
                var lines = new WorkerLines(reader, output, null, Stopwatch.StartNew());
                if (!lines.Thread.Join(5000) || lines.Failed || lines.Result == null ||
                    output.ToString() != progress + "\r\n" + result + "\r\n")
                    throw new Exception("Worker newline forwarding changed event framing");
            }
        }
    }
    internal static int Run()
    {
        try
        {
            WorkerLineEndings();
            FixedUpdaterImage image = FixedUpdaterImage.Load();
            byte[] mutated = new byte[FixedUpdaterImage.Bytes]; mutated[0] = 1;
            Rejected(() => FixedUpdaterImage.Require(mutated));
            Rejected(() => FixedUpdaterImage.Require(new byte[FixedUpdaterImage.Bytes - 1]));
            Rejected(() => image.Command(0));
            Rejected(() => image.Chunk(-48));
            Rejected(() => image.Chunk(1));
            Rejected(() => image.Chunk(FixedUpdaterImage.Bytes));
            var transport = new FixedReports(image);
            var attempt = new FixedUpdaterTransfer();
            attempt.Run(transport, image, 0x12345678, () => false, row => { });
            if (transport.Count != 1 + (FixedUpdaterImage.Bytes + 47) / 48) throw new Exception("Wrong packet count");
            int sent = transport.Count;
            Rejected(() => attempt.Run(transport, image, 1, () => false, row => { }));
            if (transport.Count != sent) throw new Exception("Retry sent data");
            var cancelled = new FixedReports(image);
            Rejected(() => new FixedUpdaterTransfer().Run(cancelled, image, 1, () => true, row => { }));
            if (cancelled.Count != 0) throw new Exception("Cancellation sent data");
            var bad = new FixedReports(image) { BadStatus = true };
            Rejected(() => new FixedUpdaterTransfer().Run(bad, image, 1, () => false, row => { }));
            var request = Data.Map("schema", "aspex.fixed-stock-updater-request.v1", "mode", "inspect",
                "cancel_event", "Local\\Aspex.ReaderV2." + new string('a', 32));
            FixedUpdaterProgram.RequireRequest(request);
            request["mode"] = "load-arbitrary";
            Rejected(() => FixedUpdaterProgram.RequireRequest(request));
            request["mode"] = "inspect"; request["path"] = "arbitrary.sb";
            Rejected(() => FixedUpdaterProgram.RequireRequest(request));
            request.Remove("path"); request["mode"] = "load-fixed";
            Rejected(() => FixedUpdaterProgram.RequireRequest(request));
            request["path_sha256"] = new string('1', 64); request["usb_port_sha256"] = new string('2', 64);
            FixedUpdaterProgram.RequireRequest(request);
            Console.WriteLine(Data.Serializer().Serialize(Data.Map("schema", "aspex.fixed-stock-updater-contracts.v1",
                "status", "passed", "native_device_calls", 0, "physical_device_acceptance", false,
                "expected_stock_sb_sha256", FixedUpdaterImage.Digest, "payload_sha256", FixedUpdaterImage.PayloadDigest, "sb_bytes", FixedUpdaterImage.Bytes,
                "fixed_packet_count", transport.Count, "reader_contract_unchanged", true)));
            return 0;
        }
        catch (Exception error) { Console.Error.WriteLine(error.ToString()); return 1; }
    }
}
}
