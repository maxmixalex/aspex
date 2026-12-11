// MIT. Fake-ROM/reader transition policy plus real Windows child-process supervision; no HID I/O.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
internal sealed class FixtureRom : IRomReports
{
    internal readonly List<byte[]> Sent = new List<byte[]>();
    internal int FailAt = -1, Reads, Count = 14, PaddingByte;
    internal bool Disposed;
    internal Action SentOne;
    public void Output(byte[] report)
    {
        if (Sent.Count == FailAt)
            throw new IOException("Injected native output failure");
        Sent.Add(RomProfile.ApiOutput(report));
        if (SentOne != null)
            SentOne();
    }
    public RomStatus Status()
    {
        Reads++;
        byte[] status = new byte[65];
        status[0] = 4;
        Wire.Put(status, 1, 0x53544c42);
        Wire.Put(status, 5, Wire.Get(Sent[0], 5));
        status[64] = (byte)PaddingByte;
        return new RomStatus { Buffer = status, CompletedBytes = Count };
    }
    public void Dispose()
    {
        Disposed = true;
    }
}
internal sealed class FixturePlatform : IReaderPlatform
{
    internal readonly FixtureRom Rom = new FixtureRom();
    internal readonly FixtureReports Reports = new FixtureReports();
    internal readonly FixtureClock Clock = new FixtureClock();
    internal readonly ReaderEndpoint Before =
        new ReaderEndpoint { Identity = 0x066f3770, Path = @"\\?\hid#vid_066f&pid_3770#fixture",
                             Port = "port-A" };
    internal ReaderEndpoint After =
        new ReaderEndpoint { Identity = 0x12090001, Path = @"\\?\hid#vid_1209&pid_0001#fixture",
                             Port = "port-A" };
    internal int Inventories, Opens;
    internal bool Missing, Ambiguous;
    public List<ReaderEndpoint> Inventory()
    {
        Inventories++;
        if (Inventories == 1 || Missing)
            return new List<ReaderEndpoint> { Before };
        if (Inventories == 2)
            return new List<ReaderEndpoint>();
        if (Ambiguous)
            return new List<ReaderEndpoint> { After, Before };
        return new List<ReaderEndpoint> { After };
    }
    public IRomReports OpenRom(ReaderEndpoint endpoint)
    {
        return Rom;
    }
    public IFeatureReports OpenReader(ReaderEndpoint endpoint)
    {
        Opens++;
        return Reports;
    }
    public void Sleep(int milliseconds)
    {
        Clock.Now += milliseconds;
    }
}
internal static partial class Contracts
{
    private static Descriptor GoodRomDescriptor()
    {
        var types = new Dictionary<string, object>[3];
        int[][] ids = { new int[] { 3, 4, 7, 8 }, new int[] { 1, 2, 5, 6 }, new int[0] };
        for (int i = 0; i < 3; ++i)
        {
            var fields = new List<object>();
            foreach (int id in ids[i])
            {
                var field = Field(id, 1);
                field["is_range"] = true;
                field["usage"] = Data.Map("min", 1, "max", 1);
                fields.Add(field);
            }
            types[i] = Data.Map("status", "complete", "value_caps", fields);
        }
        return new Descriptor {
            Attributes = new Attributes { Vendor = 0x066f, Product = 0x3770, Release = 1 },
            Caps = new Capabilities { UsagePage = 0xff00, Usage = 1, InputBytes = 65,
                                      OutputBytes = 49, InputValues = 4, OutputValues = 4 },
            ValuesComplete = true, ValueCapabilities = types
        };
    }
    private static void WorkflowContracts()
    {
        Case(() =>
             {
                 Check(WorkerSupervisor.BackupTotalMilliseconds == 14400000,
                       "backup has a fixed four-hour whole-attempt ceiling");
                 foreach (int accepted in new int[] { 100, 120000, 7200000, 14400000 })
                     Check(WorkerSupervisor.TotalBudgetAllowed(accepted),
                           "bounded INFO and full-backup budgets are admitted");
                 foreach (int refused in new int[] { Int32.MinValue, -1, 0, 99, 14400001, Int32.MaxValue })
                     Check(!WorkerSupervisor.TotalBudgetAllowed(refused),
                           "unbounded or below-minimum worker budgets are rejected");
             });
        byte[] binary = Pattern(128), sb = SramImage.Encode(binary);
        var image = Image(sb, binary);
        var release =
            new PinnedReader(image, FixtureReports.Build, SramImage.Hash(binary), 0x11000, 0x11000);
        var logs = new List<Dictionary<string, object>>();
        Case(() =>
             {
                 LiveProgram.RequireInfoMode("inspect");
                 LiveProgram.RequireInfoMode("info");
                 foreach (string mode in new[] { "backup", "INFO", "", null })
                     Reject(() => LiveProgram.RequireInfoMode(mode));
                 LiveProgram.RequireMode("inspect", true);
                 LiveProgram.RequireMode("backup", true);
                 foreach (string mode in new[] { "info", "BACKUP", "", null })
                     Reject(() => LiveProgram.RequireMode(mode, true));
             });
        Case(() =>
             {
                 var p = new FixturePlatform();
                 Reject(() => new ReaderWorkflow().Run(
                     p, release, ReaderWorkflow.PathHash(p.Before.Path), p.Before.Port,
                     true, Path.GetTempPath(), 29, () => false, logs.Add, p.Clock));
                 Check(p.Inventories == 0 && p.Rom.Sent.Count == 0 && p.Opens == 0,
                       "invalid backup output fails before enumeration or ROM download");
             });
        Case(() =>
             {
                 string parent = Path.Combine(Path.GetTempPath(), "aspex-backup-contract-" +
                                              Guid.NewGuid().ToString("N"));
                 Directory.CreateDirectory(parent);
                 string output = Path.Combine(parent, "nand");
                 try
                 {
                     var p = new FixturePlatform();
                     var flow = new ReaderWorkflow();
                     Reject(() => flow.Run(
                         p, release, ReaderWorkflow.PathHash(p.Before.Path), p.Before.Port,
                         true, output, 29, () => p.Reports.Reads == 3, logs.Add, p.Clock));
                     Check(p.Reports.Reads == 3 && !p.Reports.Stopped && p.Reports.Disposed &&
                               p.Rom.Disposed && p.Rom.Reads == 1 && p.Opens == 1,
                           "backup cancellation closes one ROM/reader attempt without hidden STOP or retry");
                     Check(File.Exists(Path.Combine(output, "pass1.raw.partial")) &&
                               !File.Exists(Path.Combine(output, "receipt.json")),
                           "cancelled backup retains partial raw bytes but cannot commit a receipt");
                     Reject(() => flow.Run(
                         p, release, ReaderWorkflow.PathHash(p.Before.Path), p.Before.Port,
                         true, output, 29, () => false, logs.Add, p.Clock));
                     Check(p.Reports.Reads == 3 && p.Opens == 1,
                           "a second workflow attempt never reopens or reads the reader");
                 }
                 finally { Directory.Delete(parent, true); }
             });
        Case(() =>
             {
                 var records = new List<Dictionary<string, object>>();
                 DescriptorLog.Write("rom-test", GoodRomDescriptor(), records.Add);
                 Check(records.Count == 12,
                       "ROM logs one caps record, three types and eight bounded fields");
                 foreach (var item in records)
                     Check(Data.Serializer().Serialize(item).Length < 16384,
                           "each metadata record fits the worker pipe bound");
                 var descriptor = GoodDescriptor();
                 var fields = (List<object>)descriptor.ValueCapabilities[2]["value_caps"];
                 ((Dictionary<string, object>)fields[0])["report_count"] = 1;
                 records.Clear();
                 DescriptorLog.Write("reader-test", descriptor, records.Add);
                 Check(records.Count == 7,
                       "unknown reader field shape is recorded before rejection");
                 Reject(() => Profile.Require(descriptor));
             });
        Case(() =>
             {
                 RomProfile.Require(GoodRomDescriptor());
                 var bad = GoodRomDescriptor();
                 bad.Caps.OutputBytes = 32;
                 Reject(() => RomProfile.Require(bad));
                 bad = GoodRomDescriptor();
                 bad.Attributes.Release = 2;
                 Reject(() => RomProfile.Require(bad));
                 bad = GoodRomDescriptor();
                 bad.ValuesComplete = false;
                 Reject(() => RomProfile.Require(bad));
                 bad = GoodRomDescriptor();
                 var fields = (List<object>)bad.ValueCapabilities[0]["value_caps"];
                 ((Dictionary<string, object>)fields[0])["is_range"] = false;
                 Reject(() => RomProfile.Require(bad));
                 bad = GoodRomDescriptor();
                 fields = (List<object>)bad.ValueCapabilities[1]["value_caps"];
                 ((Dictionary<string, object>)fields[1])["report_id"] = 1;
                 Reject(() => RomProfile.Require(bad));
                 byte[] command = RomWire.Command(image, 7), api = RomProfile.ApiOutput(command);
                 Check(api.Length == 49, "49 is API capacity, not command semantic length");
                 for (int i = 0; i < 32; ++i)
                     Check(api[i] == command[i], "all command bytes preserved");
                 Wire.Zero(api, 32, 49);
                 command[1] ^= 1;
                 Check(api[1] != command[1], "native API buffer owns its copy");
                 Reject(() => RomProfile.ApiOutput(new byte[32]));
                 Reject(() => RomProfile.ApiOutput(new byte[65]));
             });
        Case(() =>
             {
                 var rom = new FixtureRom();
                 var transfer = new RomTransfer();
                 transfer.Run(rom, image, 19, () => false, logs.Add);
                 Check(rom.Sent.Count == 9 && rom.Reads == 1,
                       "command plus eight chunks then one status");
                 Check(rom.Sent[0][0] == 1 && rom.Sent[8][0] == 2,
                       "no separate JUMP/STOP opcode to ROM");
                 Check(Object.Equals(logs[logs.Count - 2]["completed_bytes"], 14),
                       "actual status count logged");
                 Reject(() => transfer.Run(rom, image, 19, () => false, logs.Add));
                 Check(rom.Sent.Count == 9 && rom.Reads == 1, "second attempt sends nothing");
             });
        Case(() =>
             {
                 for (int fail = 0; fail < 9; ++fail)
                 {
                     var rom = new FixtureRom { FailAt = fail };
                     var transfer = new RomTransfer();
                     Reject(() => transfer.Run(rom, image, 19, () => false, logs.Add));
                     Check(rom.Sent.Count == fail && rom.Reads == 0,
                           "native failure stops before next output/status");
                     Reject(() => transfer.Run(rom, image, 19, () => false, logs.Add));
                 }
                 var padded = new FixtureRom { Count = 65 };
                 new RomTransfer().Run(padded, image, 19, () => false, logs.Add);
                 Check(Object.Equals(logs[logs.Count - 1]["completed_bytes"], 65),
                       "accepted padded completion retains actual65");
                 Check(Object.Equals(logs[logs.Count - 1]["semantic_bytes"], 14) &&
                           Object.Equals(logs[logs.Count - 1]["api_padding_bytes"], 51) &&
                           logs[logs.Count - 1]["wire_bytes"] == null,
                       "semantic status, API padding and unknown bus length remain distinct");
                 padded = new FixtureRom { Count = 65, PaddingByte = 1 };
                 Reject(() => new RomTransfer().Run(padded, image, 19, () => false, logs.Add));
                 Check(Object.Equals(logs[logs.Count - 1]["event"], "rom-status") &&
                           Object.Equals(logs[logs.Count - 1]["completed_bytes"], 65),
                       "nonzero padding rejection retains actual65 and raw bytes");
                 for (int boundary = 0; boundary <= 9; ++boundary)
                 {
                     int left = boundary;
                     var rom = new FixtureRom { SentOne = () => --left };
                     Reject(() => new RomTransfer().Run(rom, image, 19, () => left == 0, logs.Add));
                     Check(rom.Sent.Count == boundary && rom.Reads == 0,
                           "cancellation stops at each output boundary");
                 }
             });
        Case(
            () =>
            {
                var p = new FixturePlatform();
                var flow = new ReaderWorkflow();
                var result =
                    flow.Run(p, release, ReaderWorkflow.PathHash(p.Before.Path), p.Before.Port,
                             false, null, 29, () => false, logs.Add, p.Clock);
                Check(
                    Object.Equals(result["status"], "reader-info-and-stop-accepted") &&
                        p.Rom.Disposed && p.Reports.Disposed && p.Reports.Stopped &&
                        p.Reports.Reads == 0,
                    "INFO path owns/closes both transports, reads no NAND page, STOP acknowledged");
                Check(p.Rom.Reads == 1 && p.Opens == 1 && p.Inventories == 3,
                      "BLTS precedes reenumeration and INFO");
                Reject(() => flow.Run(p, release, ReaderWorkflow.PathHash(p.Before.Path),
                                      p.Before.Port, false, null, 29, () => false, logs.Add,
                                      p.Clock));
            });
        Case(() =>
             {
                 var p = new FixturePlatform();
                 p.Rom.Count = 65;
                 var result = new ReaderWorkflow().Run(
                     p, release, ReaderWorkflow.PathHash(p.Before.Path), p.Before.Port, false,
                     null, 29, () => false, logs.Add, p.Clock);
                 Check(Object.Equals(result["status"], "reader-info-and-stop-accepted") &&
                           p.Rom.Disposed && p.Reports.Disposed && p.Reports.Stopped &&
                           p.Reports.Reads == 0 && p.Rom.Reads == 1 && p.Opens == 1,
                       "padded BLTS follows the same no-page INFO/STOP and resource lifecycle");
             });
        Case(() =>
             {
                 for (int failure = 0; failure < 7; ++failure)
                 {
                     var p = new FixturePlatform();
                     string path = ReaderWorkflow.PathHash(p.Before.Path);
                     if (failure == 0)
                         path = new string('0', 64);
                     if (failure == 1)
                     {
                         p.Rom.Count = 65;
                         p.Rom.PaddingByte = 1;
                     }
                     if (failure == 2)
                         p.Missing = true;
                     if (failure == 3)
                         p.Ambiguous = true;
                     if (failure == 4)
                         p.After.Port = "different-port";
                     if (failure == 5)
                         p.Reports.Unknown = true;
                     if (failure == 6)
                         p.Reports.Reads = 1;
                     Reject(() =>
                                new ReaderWorkflow().Run(p, release, path, p.Before.Port, false,
                                                         null, 29, () => false, logs.Add, p.Clock));
                     Check(p.Reports.Reads == (failure == 6 ? 1u : 0u) && !p.Reports.Stopped,
                           "failed identification does not read or send hidden STOP");
                     if (failure <= 4)
                         Check(p.Opens == 0, "bad ROM/transition never opens reader features");
                     if (failure != 0)
                         Check(p.Rom.Disposed, "ROM handle released on transition failure");
                     if (failure >= 5)
                         Check(p.Reports.Disposed, "reader handle released on INFO failure");
                     if (failure == 2)
                         Check(p.Clock.Now == 15000, "re-enumeration budget is finite");
                 }
             });
        Case(
            () =>
            {
                string a = DevicePath.LocationList(
                    Encoding.Unicode.GetBytes("PCIROOT(0)#USBROOT(0)#USB(2)\0\0"));
                string b = DevicePath.LocationList(
                    Encoding.Unicode.GetBytes("pciroot(0)#usbroot(0)#usb(2)\0\0"));
                Check(a == b, "same physical USB path is stable across case");
                var transition = new FixturePlatform();
                int lookups = 0;
                var old = DevicePath.Snapshot(new List<string> { transition.Before.Path },
                                              transition.Before,
                                              (path, id) =>
                                              {
                                                  lookups++;
                                                  throw new IOException("Old ROM has already gone");
                                              });
                Check(lookups == 0 && DevicePath.FindReader(old, transition.Before) == null,
                      "departing ROM uses no racy device-tree lookup and authorizes no reader");
                var current = DevicePath.Snapshot(new List<string> { transition.After.Path },
                                                  transition.Before,
                                                  (path, id) =>
                                                  {
                                                      lookups++;
                                                      return transition.After.Port;
                                                  });
                Check(lookups == 1 && DevicePath.FindReader(current, transition.Before).Path ==
                                          transition.After.Path,
                      "new reader still requires its own physical-port lookup");
                Check(a != DevicePath.LocationList(
                               Encoding.Unicode.GetBytes("PCIROOT(0)#USBROOT(0)#USB(3)\0\0")),
                      "other port rejected");
                foreach (string value in new[] { "", "USB(2)\0", "USB(2)\0\0\0",
                                                 "USB(2)\0USB(2)\0\0", "PCIROOT(0)\0\0" })
                    Reject(() => DevicePath.LocationList(Encoding.Unicode.GetBytes(value)));
                var p = new FixturePlatform();
                Reject(() => DevicePath.RequireRom(new List<ReaderEndpoint> { p.Before, p.After }));
            });
        Case(() =>
             {
                 Check(Marshal.SizeOf(typeof(ReaderOverlapped)) == (IntPtr.Size == 8 ? 32 : 20),
                       "OVERLAPPED exact SDK size");
                 Check(Marshal.OffsetOf(typeof(ReaderOverlapped), "Event").ToInt32() ==
                           (IntPtr.Size == 8 ? 24 : 16),
                       "OVERLAPPED event offset");
                 Check(Marshal.SizeOf(typeof(ReaderDeviceInfo)) == (IntPtr.Size == 8 ? 32 : 28),
                       "SP_DEVINFO_DATA exact size");
                 Check(Marshal.SizeOf(typeof(ReaderPropertyKey)) == 20, "DEVPROPKEY exact size");
                 Check(Marshal.SizeOf(typeof(ReaderJobLimits)) == (IntPtr.Size == 8 ? 144 : 112),
                       "job extended limits exact size");
                 Check(Marshal.OffsetOf(typeof(ReaderJobBasic), "Flags").ToInt32() == 16,
                       "job flags offset");
                 Check(Marshal.OffsetOf(typeof(ReaderJobLimits), "Io").ToInt32() ==
                           (IntPtr.Size == 8 ? 64 : 48),
                       "job IO counters offset");
                 var method = typeof(RomNative).GetMethod(
                     "HidD_SetOutputReport", BindingFlags.Static | BindingFlags.NonPublic);
                 Check(method.ReturnType == typeof(byte) &&
                           method.GetParameters()[2].ParameterType == typeof(uint),
                       "BOOLEAN/ULONG output ABI");
             });
        Case(() =>
             {
                 string message = "往返测试/\U0001f600";
                 string json = WorkerText.Handshake(Data.Map("text", message));
                 foreach (char c in json)
                     Check(c < 128, "parent handshake is ASCII regardless of source paths");
                 foreach (Encoding encoding in new Encoding[] { new UTF8Encoding(false, true),
                                                                new UTF8Encoding(true, true),
                                                                Encoding.Unicode })
                 {
                     byte[] preamble = encoding.GetPreamble(),
                            body = encoding.GetBytes(json + "\n");
                     using (var raw = new MemoryStream())
                     {
                         raw.Write(preamble, 0, preamble.Length);
                         raw.Write(body, 0, body.Length);
                         raw.Position = 0;
                         using (var reader = WorkerText.Input(raw))
                         {
                             var value = Data.Serializer().DeserializeObject(reader.ReadLine())
                                             as Dictionary<string, object>;
                             Check(value != null && Object.Equals(value["text"], message),
                                   "one writer plus BOM-aware child preserves BMP/surrogate-pair " +
                                       "JSON");
                         }
                     }
                 }
                 Reject(() => WorkerText.Handshake(Data.Map("text", new string('中', 1000))));
             });
        if (Environment.OSVersion.Platform == PlatformID.Win32NT)
            Case(() =>
                 {
                     string exe = Assembly.GetExecutingAssembly().Location;
                     foreach (string mode in new[] { "success", "hang", "cancel", "malformed" })
                     {
                         var output = new StringWriter();
                         var elapsed = Stopwatch.StartNew();
                         if (mode == "success")
                         {
                             Dictionary<string, object> result;
                             try
                             {
                                 result = WorkerSupervisor.Run(exe, "--contract-child success",
                                                               Data.Map("test", "往返测试"), output,
                                                               () => false, null, 5000);
                             }
                             catch
                             {
                                 Console.Error.WriteLine("Supervised success-case raw records:\n" +
                                                         output.ToString());
                                 throw;
                             }
                             Check(Object.Equals(result["status"], "fake-success") &&
                                       Object.Equals(result["message"], "往返测试"),
                                   "real Windows supervised child completes with Unicode " +
                                       "handshake/logs");
                         }
                         else
                         {
                             Reject(() => WorkerSupervisor.Run(exe, "--contract-child " + mode,
                                                               Data.Map("test", true), output,
                                                               () => mode == "cancel" &&
                                                                     elapsed.ElapsedMilliseconds >=
                                                                         100,
                                                               null, 400));
                             Check(elapsed.ElapsedMilliseconds < 6500,
                                   "hang/cancel/malformed bounded with worker exit observed");
                         }
                         Check(output.ToString().Contains("worker-exit"),
                               "real process lifecycle receipt retained");
                     }
                 });
#if READER_IMAGE
        if (Environment.OSVersion.Platform == PlatformID.Win32NT)
            Case(() =>
                 {
                     string exe = Assembly.GetExecutingAssembly().Location;
                     var output = new StringWriter();
                     Reject(() => WorkerSupervisor.Run(
                                exe, "--worker",
                                Data.Map("schema", "aspex.reader-v2.reviewed-attempt.v1", "mode",
#if READER_BACKUP
                                         "info"),
#else
                                         "backup"),
#endif
                                output, () => false, null, 5000));
                     string raw = output.ToString();
#if READER_BACKUP
                     Check(raw.Contains("backup candidate accepts only inspect or backup") &&
                               raw.Contains("worker-exit"),
                           "actual backup worker rejects INFO-only mode under its supervisor");
#else
                     Check(raw.Contains("INFO-only candidate accepts only inspect or info") &&
                               raw.Contains("worker-exit"),
                           "actual live worker rejects backup and exits under its supervisor");
#endif
                     Check(!raw.Contains("worker-start") && !raw.Contains("hid-capabilities"),
                           "mode rejection precedes payload loading and device enumeration");
                 });
#endif
    }
    internal static int ContractChild(string mode)
    {
        WorkerText.Bind();
        string line = Console.ReadLine(); // Same pre-job handshake, without a device API.
        if (mode == "success")
        {
            var request = Data.Serializer().DeserializeObject(line) as Dictionary<string, object>;
            if (request == null || !Object.Equals(request["test"], "往返测试"))
                return 3;
            Console.WriteLine(Data.Serializer().Serialize(
                Data.Map("event", "result", "status", "fake-success", "message", request["test"])));
            return 0;
        }
        if (mode == "malformed")
        {
            Console.WriteLine("{}");
            return 1;
        }
        Thread.Sleep(30000);
        return 2;
    }
}
}
