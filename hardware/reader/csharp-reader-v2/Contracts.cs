// MIT. Offline contracts; fake reports and linked ARM vectors only.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Threading;
using System.Web.Script.Serialization;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
internal sealed class FixtureReports : IFeatureReports
{
    internal const string Build = "00112233445566778899aabbccddeeff";
    internal string NandId = "ecf1009540000000";
    internal uint Reads;
    internal int Sets, Gets;
    internal bool Stopped, Disposed, Unknown, BreakSecondPass;
    internal Action<byte[]> Mutate;
    internal Action OnSet;
    internal byte[] LastResponse;
    private byte[] request;
    public void Set(byte[] report)
    {
        if (Disposed || request != null)
            throw new IOException("Fixture report state");
        Wire.ValidateRequest(report);
        Sets++;
        request = (byte[])report.Clone();
        if (OnSet != null)
            OnSet();
    }
    public byte[] Get()
    {
        if (Disposed || request == null)
            throw new IOException("Fixture pending report");
        Gets++;
        Operation operation = (Operation)(Wire.Get(request, 5) & 0xffff);
        uint sequence = Wire.Get(request, 9), page = Wire.Get(request, 13);
        byte[] payload = new byte[0];
        int status = Stopped ? -6 : 0;
        if (status == 0 && operation == Operation.Info)
        {
            payload = new byte[Wire.InfoBytes];
            Buffer.BlockCopy(Wire.Unhex(Unknown ? "adf1009540000000" : NandId, 8), 0,
                             payload, 0, 8);
            if (!Unknown)
            {
                Wire.Put(payload, 8, 2048);
                Wire.Put(payload, 12, 64);
                Wire.Put(payload, 16, 65536);
                Wire.Put(payload, 20, 64);
            }
            Wire.Put(payload, 24, 1);
            Wire.Put(payload, 28, Reads);
            Buffer.BlockCopy(Wire.Unhex(Build, 16), 0, payload, 32, 16);
            Wire.Put(payload, 48, 2112);
            Wire.Put(payload, 52, 2145);
            Wire.Put(payload, 56, 2);
        }
        else if (status == 0 && operation == Operation.ReadPage)
        {
            if (Unknown)
                status = -4;
            else
            {
                payload = new byte[2112];
                for (int i = 0; i < payload.Length; ++i)
                    payload[i] = (byte)(page * 17 + i * 3 + (i >= 2048 ? 91 : 0));
                if (BreakSecondPass && Reads >= 6)
                    payload[2048] ^= 1;
                Reads++;
            }
        }
        else if (status == 0 && operation == Operation.Stop)
            Stopped = true;
        byte[] result = Response(operation, sequence, page, status, payload);
        request = null;
        LastResponse = result;
        if (Mutate != null)
            Mutate(result);
        return result;
    }
    internal static byte[] Response(Operation op, uint sequence, uint page, int status,
                                    byte[] payload)
    {
        byte[] r = new byte[2145];
        r[0] = 2;
        Wire.Put(r, 1, Wire.Magic);
        Wire.Put(r, 5, 0x20000 | (uint)op);
        Wire.Put(r, 9, sequence);
        Wire.Put(r, 13, unchecked((uint)status));
        Wire.Put(r, 17, page);
        Wire.Put(r, 21, (uint)payload.Length);
        Buffer.BlockCopy(payload, 0, r, 33, payload.Length);
        Wire.Put(r, 25, Wire.Crc(r, 33, payload.Length));
        Wire.Put(r, 29, Wire.Crc(r, 1, 28));
        return r;
    }
    public void Dispose()
    {
        Disposed = true;
    }
}
internal sealed class FailingOutput : MemoryStream
{
    private readonly bool failOnFlush;
    internal FailingOutput(bool flush)
    {
        failOnFlush = flush;
    }
    public override void Write(byte[] buffer, int offset, int count)
    {
        if (!failOnFlush)
            throw new IOException("Fixture storage write failed");
        base.Write(buffer, offset, count);
    }
    public override void Flush()
    {
        if (failOnFlush)
            throw new IOException("Fixture storage flush failed");
        base.Flush();
    }
}
internal sealed class FixtureClock : ICommandClock
{
    internal long Now;
    public long Milliseconds
    {
        get {
            return Now;
        }
    }
}
internal sealed class MutatingOutput : MemoryStream
{
    public override void Write(byte[] buffer, int offset, int count)
    {
        base.Write(buffer, offset, count);
        Array.Clear(buffer, offset, count);
    }
}
internal static partial class Contracts
{
    private static int cases, assertions;
    private static void Check(bool value, string text)
    {
        assertions++;
        if (!value)
            throw new Exception("Contract failed: " + text);
    }
    private static void Reject(Action action)
    {
        assertions++;
        try
        {
            action();
        }
        catch (Exception e)
        {
            if (e is IOException || e is ArgumentException || e is InvalidOperationException ||
                e is OverflowException || e is OperationCanceledException || e is TimeoutException)
                return;
            throw;
        }
        throw new Exception("Malformed input was accepted");
    }
    private static void Case(Action test)
    {
        test();
        cases++;
    }
    private static byte[] InfoResponse()
    {
        var f = new FixtureReports();
        f.Set(Wire.Request(Operation.Info, 19, 0));
        return f.Get();
    }
    private static Dictionary<string, object> Field(int id, int count)
    {
        return new Dictionary<string, object> {
            { "report_id", id },
            { "usage_page", 0xff00 },
            { "bit_size", 8 },
            { "report_count", count },
            { "is_alias", false },
            { "is_range", false },
            { "usage", new Dictionary<string, object> { { "id", id } } }
        };
    }
    private static Dictionary<string, object> Type(params object[] fields)
    {
        return new Dictionary<string, object> { { "status", "complete" },
                                                { "value_caps", new List<object>(fields) } };
    }
    private static Descriptor GoodDescriptor()
    {
        return new Descriptor {
            Attributes = new Attributes { Vendor = 0x1209, Product = 1, Release = 0x0200 },
            Caps = new Capabilities { UsagePage = 0xff00, Usage = 1, InputBytes = 2,
                                      FeatureBytes = 2145, InputValues = 1, FeatureValues = 2 },
            ValuesComplete = true,
            ValueCapabilities =
                new Dictionary<string, object>[] { Type(Field(3, 1)), Type(),
                                                   Type(Field(1, 2144), Field(2, 2144)) }
        };
    }
    internal static Dictionary<string, object> Run(string vectorPath)
    {
        cases = assertions = 0;
        Data.CheckLayout();
        Case(() =>
             {
                 byte[] b = System.Text.Encoding.ASCII.GetBytes("123456789");
                 Check(Wire.Crc(b, 0, b.Length) == 0xcbf43926, "CRC standard vector");
             });
        Case(() =>
             {
                 foreach (Operation op in new Operation[] { Operation.Info, Operation.ReadPage,
                                                            Operation.Stop })
                 {
                     byte[] r = Wire.Request(op, 19, op == Operation.ReadPage ? 65535u : 0);
                     Wire.ValidateRequest(r);
                     Check(r.Length == 2145 && r[0] == 1, "fixed collection length");
                     Check(Wire.Get(r, 5) == (0x20000 | (uint)op), "version separate from v1");
                 }
                 Reject(() => Wire.Request((Operation)4, 1, 0));
                 Reject(() => Wire.Request(Operation.Info, 0, 0));
                 Reject(() => Wire.Request(Operation.ReadPage, 1, 65536));
                 Reject(() => Wire.Request(Operation.Stop, 1, 1));
             });
        Case(() =>
             {
                 for (int i = 33; i < 2145; ++i)
                 {
                     byte[] r = Wire.Request(Operation.Info, 1, 0);
                     r[i] = 1;
                     Reject(() => Wire.ValidateRequest(r));
                 }
                 foreach (int n in new int[] { 0, 1, 32, 33, 2144, 2146 })
                     Reject(() => Wire.ValidateRequest(new byte[n]));
                 for (int i = 0; i < 33; ++i)
                 {
                     byte[] r = Wire.Request(Operation.Info, 1, 0);
                     r[i] ^= 1;
                     Reject(() => Wire.ValidateRequest(r));
                 }
             });
        Case(() =>
             {
                 byte[] r = InfoResponse();
                 byte[] p = Wire.Response(Operation.Info, 19, 0, r);
                 new Identity(p).Require(FixtureReports.Build);
                 Check(p.Length == Wire.InfoBytes, "INFO decode");
                 for (int i = 0; i < 97; ++i)
                 {
                     byte[] bad = (byte[])r.Clone();
                     bad[i] ^= 1;
                     Reject(() => Wire.Response(Operation.Info, 19, 0, bad));
                 }
                 for (int i = 97; i < 2145; ++i)
                 {
                     byte[] bad = (byte[])r.Clone();
                     bad[i] = 1;
                     Reject(() => Wire.Response(Operation.Info, 19, 0, bad));
                 }
                 foreach (int n in new int[] { 0, 1, 33, 2144, 2146 })
                     Reject(() => Wire.Response(Operation.Info, 19, 0, new byte[n]));
             });
        Case(() =>
             {
                 foreach (int offset in new int[] { 1, 5, 9, 17, 21, 25 })
                 {
                     byte[] r = InfoResponse();
                     Wire.Put(r, offset, Wire.Get(r, offset) ^ 1);
                     Wire.Put(r, 29, Wire.Crc(r, 1, 28));
                     Reject(() => Wire.Response(Operation.Info, 19, 0, r));
                 }
                 foreach (int status in new int[] { -7, 1, Int32.MinValue })
                 {
                     byte[] r = FixtureReports.Response(Operation.Info, 19, 0, status, new byte[0]);
                     Reject(() => Wire.Response(Operation.Info, 19, 0, r));
                 }
                 for (int status = -1; status >= -6; --status)
                 {
                     byte[] r = FixtureReports.Response(Operation.Info, 19, 0, status, new byte[0]);
                     try
                     {
                         Wire.Response(Operation.Info, 19, 0, r);
                         throw new Exception("status accepted");
                     }
                     catch (ReaderStatusException e)
                     {
                         Check(e.Status == status, "known status exact");
                     }
                 }
                 Reject(() => Wire.Response(
                            Operation.Info, 19, 0,
                            FixtureReports.Response(Operation.Info, 19, 0, -1, new byte[1])));
             });
        Case(() =>
             {
                 var f = new FixtureReports();
                 using (var s = new Session(f, FixtureReports.Build, 0))
                 {
                     Reject(() => s.Page(0));
                     Check(f.Sets == 0, "no read before verified INFO");
                     s.Info();
                     Reject(() => s.Page(65536));
                     Check(f.Sets == 1, "range failure before transport");
                     byte[] p = s.Page(65535);
                     Check(p.Length == 2112 && p[2048] != (byte)255, "raw non-FF spare");
                     s.Stop();
                     Check(f.Stopped && s.Stopped, "stop exact");
                     Reject(() => s.Page(0));
                     Check(f.Sets == 3, "no post-stop transaction");
                 }
                 Check(f.Disposed, "transport closed");
             });
        Case(() =>
             {
                 var f = new FixtureReports { Unknown = true };
                 using (var s = new Session(f, FixtureReports.Build, 0))
                 {
                     Reject(() => s.Info());
                     Reject(() => s.Page(0));
                     Check(s.Faulted && f.Sets == 1, "unknown NAND refused without page command");
                 }
             });
        Case(() =>
             {
                 var f = new FixtureReports();
                 using (var s = new Session(f, "11112233445566778899aabbccddeeff", 0))
                 {
                     Reject(() => s.Info());
                     Reject(() => s.Page(0));
                     Check(f.Sets == 1, "wrong build fails before NAND read");
                 }
             });
        Case(() =>
             {
                 var f = new FixtureReports { Mutate = r => r[9] ^= 1 };
                 using (var s = new Session(f, FixtureReports.Build, 0))
                 {
                     Reject(() => s.Info());
                     Reject(() => s.Info());
                     Check(s.Faulted && f.Sets == 1, "stale reply latches failure without retry");
                 }
             });
        Case(() =>
             {
                 var f = new FixtureReports();
                 using (var s = new Session(f, FixtureReports.Build, UInt32.MaxValue - 1))
                 {
                     s.Info();
                     Reject(() => s.Info());
                     Check(f.Sets == 1 && s.Faulted, "sequence wrap rejected");
                 }
             });
        Case(() =>
             {
                 var f = new FixtureReports();
                 using (var s = new Session(f, FixtureReports.Build, 0))
                 {
                     Exception error = null;
                     Thread t = new Thread(() =>
                                           {
                                               try
                                               {
                                                   s.Info();
                                               }
                                               catch (Exception e)
                                               {
                                                   error = e;
                                               }
                                           });
                     t.Start();
                     t.Join();
                     Check(error is InvalidOperationException && f.Sets == 0, "thread ownership");
                     f.OnSet = () => s.Info();
                     Reject(() => s.Info());
                     Check(s.Faulted && f.Sets == 1, "reentry rejected");
                 }
             });
        Case(() =>
             {
                 var f = new FixtureReports();
                 using (var s = new Session(f, FixtureReports.Build, 0)) using (
                     var a = new MemoryStream()) using (var b = new MemoryStream())
                 {
                     var receipt = Acquisition.TwoPass(s, a, b, 60, 6, null, null);
                     Check(Object.Equals(receipt["status"], "two-pass-content-match") &&
                               !((bool)receipt["complete_raw_nand"]),
                           "range does not claim complete NAND");
                     Check(a.Length == 6 * 2112 && Wire.Hex(a.ToArray()) == Wire.Hex(b.ToArray()),
                           "two stored raw passes");
                     Check(f.Reads == 12 && f.Sets == 16 && f.Gets == 16 && f.Stopped,
                           "two actual passes and counters");
                     Check(!((bool)receipt["output_durability_verified"]) &&
                               !((bool)receipt["physical_device_acceptance"]),
                           "limited receipt");
                 }
             });
        Case(() =>
             {
                 var f = new FixtureReports { BreakSecondPass = true };
                 using (var s = new Session(f, FixtureReports.Build, 0)) using (
                     var a = new MemoryStream()) using (var b = new MemoryStream())
                 {
                     Reject(() => Acquisition.TwoPass(s, a, b, 60, 6, null, null));
                     Check(s.Faulted && f.Reads == 12 && !f.Stopped,
                           "mismatch never produces verified receipt");
                 }
             });
        Case(() =>
             {
                 foreach (bool failOnFlush in new bool[] { false, true })
                 {
                     var f = new FixtureReports();
                     using (var s = new Session(f, FixtureReports.Build, 0)) using (
                         var a = new FailingOutput(failOnFlush)) using (var b = new MemoryStream())
                     {
                         Reject(() => Acquisition.TwoPass(s, a, b, 0, 2, null, null));
                         Check(s.Faulted && !s.Stopped && f.Reads == (failOnFlush ? 2u : 1u) &&
                                   b.Length == 0,
                               "storage failure stops before second pass and success receipt");
                     }
                 }
             });
        Case(() =>
             {
                 var f = new FixtureReports();
                 f.Mutate = r =>
                 {
                     if (Wire.Get(r, 5) == 0x20001 && f.Reads != 0)
                     {
                         Wire.Put(r, 61, 0);
                         Wire.Put(r, 25, Wire.Crc(r, 33, Wire.InfoBytes));
                         Wire.Put(r, 29, Wire.Crc(r, 1, 28));
                     }
                 };
                 using (var s = new Session(f, FixtureReports.Build, 0)) using (
                     var a = new MemoryStream()) using (var b = new MemoryStream())
                 {
                     Reject(() => Acquisition.TwoPass(s, a, b, 0, 2, null, null));
                     Check(s.Faulted && f.Reads == 2 && b.Length == 0,
                           "counter reset rejected before second pass");
                 }
             });
        Case(
            () =>
            {
                var f = new FixtureReports();
                using (var s = new Session(f, FixtureReports.Build, 0)) using (
                    var a = new MemoryStream()) using (var b = new MemoryStream())
                {
                    var receipt = Acquisition.TwoPass(s, a, b, 63, 65, null, null);
                    var digest = (Dictionary<string, object>)receipt["pass1"];
                    Check(Object.Equals(receipt["schema"], "aspex.reader-v2.two-pass.v2") &&
                              Object.Equals(receipt["logical_page_decoded"], false) &&
                              !digest.ContainsKey("main_sha256") && !digest.ContainsKey("spare_sha256"),
                          "raw receipt never labels physical slices decoded main/OOB");
                    var chunks = (List<string>)digest["chunks_64_pages_sha256"];
                    byte[] raw = a.ToArray(), main = new byte[65 * 2048], spare = new byte[65 * 64];
                    for (int i = 0; i < 65; ++i)
                    {
                        Buffer.BlockCopy(raw, i * 2112, main, i * 2048, 2048);
                        Buffer.BlockCopy(raw, i * 2112 + 2048, spare, i * 64, 64);
                    }
                    using (SHA256 sha = SHA256.Create())
                    {
                        Check(Object.Equals(digest["raw_sha256"], Wire.Hex(sha.ComputeHash(raw))),
                              "whole-stream raw hash");
                        Check(Object.Equals(digest["raw_prefix_2048_sha256"], Wire.Hex(sha.ComputeHash(main))),
                              "raw first-2048-byte slice hash");
                        Check(
                            Object.Equals(digest["raw_suffix_64_sha256"], Wire.Hex(sha.ComputeHash(spare))),
                            "raw final-64-byte slice hash");
                        Check(chunks.Count == 2 &&
                                  chunks[0] == Wire.Hex(sha.ComputeHash(raw, 0, 64 * 2112)) &&
                                  chunks[1] == Wire.Hex(sha.ComputeHash(raw, 64 * 2112, 2112)),
                              "64-page chunk and one-page remainder");
                    }
                    Check(f.Reads == 130 && s.Stopped, "two complete 65-page passes");
                }
            });
        Case(() =>
             {
                 var f = new FixtureReports();
                 using (var s = new Session(f, FixtureReports.Build, 0)) using (
                     var a = new MemoryStream()) using (var b = new MemoryStream())
                 {
                     Reject(() => Acquisition.TwoPass(s, a, a, 0, 6, null, null));
                     Reject(() => Acquisition.TwoPass(s, a, b, 65535, 2, null, null));
                     Check(f.Sets == 0, "bad output/range before I/O");
                     Reject(() => Acquisition.TwoPass(s, a, b, 0, 6, () => true, null));
                     Check(f.Sets == 0 && s.Faulted && f.Reads == 0,
                           "cancel between commands with no hidden STOP/retry");
                 }
             });
        Case(() =>
             {
                 Profile.Require(GoodDescriptor());
                 foreach (Action<Descriptor> change in new Action<Descriptor>[] {
                              d => d.Attributes.Vendor = 0x066f, d => d.Attributes.Release = 0x0100,
                              d => d.Caps.FeatureBytes = 33, d => d.Caps.OutputBytes = 49,
                              d => d.Caps.FeatureButtons = 1, d => d.ValuesComplete = false,
                              d => d.ValueCapabilities[2] = Type(Field(1, 32), Field(2, 2144)),
                              d => d.ValueCapabilities[2] = Type(Field(1, 2144), Field(1, 2144)),
                              d => d.ValueCapabilities[0] = Type(Field(4, 1)),
                              d => d.ValueCapabilities[2]["status"] = "unavailable"
                          })
                 {
                     Descriptor d = GoodDescriptor();
                     change(d);
                     Reject(() => Profile.Require(d));
                 }
             });
        Case(() =>
             {
                 MethodInfo[] methods =
                     typeof(FeatureNative).GetMethods(BindingFlags.Static | BindingFlags.NonPublic);
                 Check(methods.Length == 2, "only two native feature APIs");
                 foreach (MethodInfo method in methods)
                 {
                     var a = (DllImportAttribute)Attribute.GetCustomAttribute(
                         method, typeof(DllImportAttribute));
                     Check(a != null && a.Value == "hid.dll" && a.ExactSpelling && a.SetLastError &&
                               method.ReturnType == typeof(byte),
                           "BOOLEAN signature");
                     var parameters = method.GetParameters();
                     Check(parameters.Length == 3 &&
                               parameters[0].ParameterType == typeof(IntPtr) &&
                               parameters[1].ParameterType == typeof(byte[]) &&
                               parameters[2].ParameterType == typeof(uint),
                           "pointer/buffer/ULONG layout");
                 }
             });
        Case(() =>
             {
                 foreach (bool afterGet in new bool[] { false, true })
                 {
                     var clock = new FixtureClock();
                     var f = new FixtureReports();
                     if (afterGet)
                         f.Mutate = r => clock.Now = 10;
                     else
                         f.OnSet = () => clock.Now = 10;
                     using (var s = new Session(f, FixtureReports.Build, 0, clock, 10))
                     {
                         Reject(() => s.Info());
                         Reject(() => s.Info());
                         Check(s.Faulted && f.Sets == 1 && f.Gets == (afterGet ? 1 : 0),
                               "late set/get cannot produce a response or hidden retry");
                     }
                 }
                 var backwards = new FixtureClock();
                 var bad = new FixtureReports();
                 bad.OnSet = () => backwards.Now = -1;
                 using (var s = new Session(bad, FixtureReports.Build, 0, backwards, 10))
                 {
                     Reject(() => s.Info());
                     Check(s.Faulted && bad.Gets == 0, "clock reversal rejected");
                 }
             });
        Case(() =>
             {
                 var f = new FixtureReports();
                 using (var s = new Session(f, FixtureReports.Build, 0))
                 {
                     Exception error = null;
                     Thread thread = new Thread(() =>
                                                {
                                                    try
                                                    {
                                                        s.Dispose();
                                                    }
                                                    catch (Exception e)
                                                    {
                                                        error = e;
                                                    }
                                                });
                     thread.Start();
                     thread.Join();
                     Check(error is InvalidOperationException && !f.Disposed,
                           "foreign thread cannot close handle");
                     f.OnSet = () => s.Dispose();
                     Reject(() => s.Info());
                     Check(s.Faulted && !f.Disposed,
                           "reentrant disposal cannot close busy transport");
                 }
                 Check(f.Disposed, "owning idle worker closes transport");
             });
        Case(() =>
             {
                 var f = new FixtureReports();
                 using (var s = new Session(f, FixtureReports.Build, 0))
                 {
                     s.Info();
                     byte[] page = s.Page(0);
                     byte first = page[0];
                     f.LastResponse[33] ^= 1;
                     Check(page[0] == first, "page owns a copy of transport response");
                 }
                 var reports = new FixtureReports();
                 using (var s = new Session(reports, FixtureReports.Build, 0)) using (
                     var a = new MutatingOutput()) using (var b = new MutatingOutput())
                 {
                     var receipt = Acquisition.TwoPass(s, a, b, 0, 2, null, null);
                     var digest = (Dictionary<string, object>)receipt["pass1"];
                     using (SHA256 sha = SHA256.Create())
                         Check(Object.Equals(digest["raw_sha256"],
                                             Wire.Hex(sha.ComputeHash(a.ToArray()))),
                               "stream cannot mutate the acquired digest");
                 }
             });
        Case(() =>
             {
                 for (int boundary = 0; boundary < 4; ++boundary)
                 {
                     int selected = boundary;
                     bool cancel = false;
                     var f = new FixtureReports();
                     f.Mutate = r =>
                     {
                         if ((selected == 2 && f.Reads == 4 && Wire.Get(r, 5) == 0x20001) ||
                             (selected == 3 && f.Stopped))
                             cancel = true;
                     };
                     using (var s = new Session(f, FixtureReports.Build, 0)) using (
                         var a = new MemoryStream()) using (var b = new MemoryStream())
                     {
                         Reject(() => Acquisition.TwoPass(s, a, b, 0, 2, () => cancel,
                                                          (pass, page) =>
                                                          {
                                                              if (selected < 2 &&
                                                                  pass == selected + 1 && page == 2)
                                                                  cancel = true;
                                                          }));
                         Check(s.Faulted && f.Reads == (selected == 0 ? 2u : 4u),
                               "final page cancellation preserved");
                         Check(f.Stopped == (selected == 3),
                               "no hidden STOP before cancellation boundary");
                     }
                 }
             });
        Case(() =>
             {
                 string root = Path.Combine(Path.GetTempPath(),
                                            "aspex-reader-v2-" + Guid.NewGuid().ToString("N"));
                 Directory.CreateDirectory(root);
                 try
                 {
                     string output = Path.Combine(root, "saved");
                     var f = new FixtureReports();
                     using (var s = new Session(f, FixtureReports.Build, 0))
                     {
                         var receipt = FileAcquisition.Run(s, output, 60, 6, null, null);
                         var disk = new JavaScriptSerializer().DeserializeObject(File.ReadAllText(
                             Path.Combine(output, "receipt.json"))) as Dictionary<string, object>;
                         Check(Object.Equals(disk["status"], "saved-two-pass-content-match") &&
                                   (bool)disk["files_read_back_verified"] &&
                                   !(bool)disk["output_durability_verified"],
                               "committed receipt reflects verified local files only");
                         Check(f.Reads == 12 && s.Stopped &&
                                   !File.Exists(Path.Combine(output, "receipt.json.partial")),
                               "manifest is committed last");
                         foreach (string name in new string[] { "pass1.raw", "pass2.raw" })
                             FileAcquisition.VerifyFile(
                                 Path.Combine(output, name),
                                 (Dictionary<string, object>)receipt["pass1"]);
                         string firstFile = Path.Combine(output, "pass1.raw");
                         byte[] bytes = File.ReadAllBytes(firstFile);
                         bytes[2048] ^= 1;
                         File.WriteAllBytes(firstFile, bytes);
                         Reject(() => FileAcquisition.VerifyFile(
                                    firstFile, (Dictionary<string, object>)receipt["pass1"]));
                     }
                     var other = new FixtureReports();
                     using (var s = new Session(other, FixtureReports.Build, 0))
                     {
                         Reject(() => FileAcquisition.Run(s, output, 0, 1, null, null));
                         Check(other.Sets == 0,
                               "existing directory rejected before device commands");
                     }
                 }
                 finally
                 {
                     Directory.Delete(root, true);
                 }
             });
        Case(() =>
             {
                 string root = Path.Combine(Path.GetTempPath(),
                                            "aspex-reader-v2-" + Guid.NewGuid().ToString("N"));
                 Directory.CreateDirectory(root);
                 try
                 {
                     for (int collision = 0; collision < 2; ++collision)
                     {
                         int chosen = collision;
                         string output = Path.Combine(root, "failed-" + collision);
                         var f = new FixtureReports();
                         using (var s = new Session(f, FixtureReports.Build, 0))
                         {
                             Reject(() => FileAcquisition.Run(
                                        s, output, 0, 2, null,
                                        (pass, page) =>
                                        {
                                            if (pass == 2 && page == 2)
                                            {
                                                if (chosen == 0)
                                                    File.WriteAllText(
                                                        Path.Combine(output, "receipt.json"),
                                                        "existing sentinel");
                                                else
                                                    Directory.CreateDirectory(
                                                        Path.Combine(output, "pass2.raw"));
                                            }
                                        }));
                             Check(s.Faulted && s.Stopped && f.Reads == 4,
                                   "storage commit error produces no success return");
                             if (chosen == 0)
                                 Check(
                                     File.ReadAllText(Path.Combine(output, "receipt.json")) ==
                                             "existing sentinel" &&
                                         File.Exists(Path.Combine(output, "receipt.json.partial")),
                                     "existing manifest preserved after rename failure");
                             else
                                 Check(!File.Exists(Path.Combine(output, "receipt.json")) &&
                                           File.Exists(Path.Combine(output, "pass2.raw.partial")),
                                       "partial output preserved without final manifest");
                         }
                     }
                 }
                 finally
                 {
                     Directory.Delete(root, true);
                 }
             });
        int arm = vectorPath == null ? 0 : ArmVectors(vectorPath);
        int rom = RomContracts(vectorPath);
        InfoDiagnosticContracts();
        HynixProfileContracts();
        ProgressContracts();
        WorkflowContracts();
        int locations = DevicePathContracts.Run();
        int diagnostics = UsbPathDiagnosticContracts.Run();
        return new Dictionary<string, object> { { "schema", "aspex.csharp-reader-v2-contracts.v1" },
                                                { "status", "passed" },
                                                { "cases", cases },
                                                { "assertions", assertions },
                                                { "arm_vectors", arm },
                                                { "synthetic_rom_vectors", rom },
                                                { "usb_location_assertions", locations },
                                                { "usb_diagnostic_assertions", diagnostics },
                                                { "native_device_calls", 0 },
                                                { "physical_device_acceptance", false },
                                                { "rom_download_implemented", true },
                                                { "rom_codec_implemented", true },
                                                { "pointer_bytes", IntPtr.Size },
                                                { "feature_bytes", 2145 },
                                                { "protocol_version", 2 } };
    }
    private static int ArmVectors(string path)
    {
        var file = new FileInfo(path);
        if (file.Length > 1024 * 1024)
            throw new IOException("Oversized ARM vector input");
        var json = new JavaScriptSerializer { MaxJsonLength = 1024 * 1024 };
        var root = json.DeserializeObject(File.ReadAllText(path)) as Dictionary<string, object>;
        Check(root != null &&
                  Object.Equals(root["schema"], "aspex.reader-v2.arm-contract-vectors.v1") &&
                  Object.Equals(root["physical_device"], false),
              "ARM vector schema");
        var rows = root["vectors"] as object[];
        Check(rows != null && rows.Length == 18, "actual ARM vector count");
        int count = 0;
        foreach (var item in rows)
        {
            var row = (Dictionary<string, object>)item;
            Operation op = (Operation)Convert.ToUInt32(row["operation"]);
            uint seq = Convert.ToUInt32(row["sequence"]), page = Convert.ToUInt32(row["page"]);
            byte[] request = Wire.Unhex((string)row["request_hex"], 2145),
                   response = Wire.Unhex((string)row["response_hex"], 2145);
            Check(Wire.Hex(Wire.Request(op, seq, page)) == Wire.Hex(request),
                  "C# command matches linked ARM command");
            try
            {
                byte[] payload = Wire.Response(op, seq, page, response);
                if (op == Operation.Info)
                    new Identity(payload).Require((string)root["build_id"]);
                if (op == Operation.ReadPage)
                    for (int i = 0; i < payload.Length; ++i)
                        Check(payload[i] == (byte)(page * 17 + i * 3 + (i >= 2048 ? 91 : 0)),
                              "ARM raw main/OOB vector");
            }
            catch (ReaderStatusException e)
            {
                Check(op == Operation.ReadPage && count % 9 == 8 && e.Status == -6,
                      "ARM STOP latch vector");
            }
            count++;
        }
        return count;
    }
}
}
