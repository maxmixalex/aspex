// MIT. Standalone .NET Framework 4.5.2+ / C# 5 descriptor inspection.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;

[assembly: DefaultDllImportSearchPaths(DllImportSearchPath.System32)]

namespace Aspex.MetadataV2
{
    // These fields are populated by native calls or Marshal, not managed assignments.
#pragma warning disable 0649
    [StructLayout(LayoutKind.Sequential)]
    internal struct InterfaceData
    {
        internal uint Size;
        internal Guid ClassGuid;
        internal uint Flags;
        internal UIntPtr Reserved;
    }

    [StructLayout(LayoutKind.Sequential)]
    internal struct Attributes
    {
        internal uint Size;
        internal ushort Vendor, Product, Release;
    }

    [StructLayout(LayoutKind.Sequential)]
    internal struct Capabilities
    {
        internal ushort Usage, UsagePage, InputBytes, OutputBytes, FeatureBytes;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 17)]
        internal ushort[] Reserved;
        internal ushort LinkNodes, InputButtons, InputValues, InputIndices;
        internal ushort OutputButtons, OutputValues, OutputIndices;
        internal ushort FeatureButtons, FeatureValues, FeatureIndices;

        internal Dictionary<string, object> Record()
        {
            return Data.Map("usage", Usage, "usage_page", UsagePage,
                "input_bytes", InputBytes, "output_bytes", OutputBytes, "feature_bytes", FeatureBytes,
                "link_nodes", LinkNodes, "input_buttons", InputButtons, "input_values", InputValues,
                "input_indices", InputIndices, "output_buttons", OutputButtons, "output_values", OutputValues,
                "output_indices", OutputIndices, "feature_buttons", FeatureButtons,
                "feature_values", FeatureValues, "feature_indices", FeatureIndices);
        }
    }
#pragma warning restore 0649

    // Independent v2: the original twelve metadata bindings plus HidP_GetValueCaps.
    // BOOLEAN is one byte; BOOL and NTSTATUS are four bytes; handles are pointer-sized.
    internal static class NativeMethods
    {
        [DllImport("kernel32.dll", ExactSpelling = true)]
        internal static extern uint GetLastError();
        [DllImport("kernel32.dll", ExactSpelling = true, CharSet = CharSet.Unicode, SetLastError = true)]
        internal static extern IntPtr CreateFileW(string path, uint access, uint share, IntPtr security,
            uint disposition, uint flags, IntPtr template);
        [DllImport("kernel32.dll", ExactSpelling = true, SetLastError = true)]
        internal static extern int CloseHandle(IntPtr handle);
        [DllImport("hid.dll", ExactSpelling = true)]
        internal static extern void HidD_GetHidGuid(out Guid guid);
        [DllImport("hid.dll", ExactSpelling = true, SetLastError = true)]
        internal static extern byte HidD_GetAttributes(IntPtr handle, ref Attributes attributes);
        [DllImport("hid.dll", ExactSpelling = true, SetLastError = true)]
        internal static extern byte HidD_GetPreparsedData(IntPtr handle, out IntPtr data);
        [DllImport("hid.dll", ExactSpelling = true, SetLastError = true)]
        internal static extern byte HidD_FreePreparsedData(IntPtr data);
        [DllImport("hid.dll", ExactSpelling = true)]
        internal static extern int HidP_GetCaps(IntPtr data, ref Capabilities capabilities);
        [DllImport("hid.dll", ExactSpelling = true)]
        internal static extern int HidP_GetValueCaps(ReportType type, IntPtr values, ref ushort count, IntPtr data);
        [DllImport("setupapi.dll", ExactSpelling = true, CharSet = CharSet.Unicode, SetLastError = true)]
        internal static extern IntPtr SetupDiGetClassDevsW(ref Guid guid, string enumerator, IntPtr parent, uint flags);
        [DllImport("setupapi.dll", ExactSpelling = true, SetLastError = true)]
        internal static extern int SetupDiEnumDeviceInterfaces(IntPtr devices, IntPtr device,
            ref Guid guid, uint index, ref InterfaceData data);
        [DllImport("setupapi.dll", ExactSpelling = true, CharSet = CharSet.Unicode, SetLastError = true)]
        internal static extern int SetupDiGetDeviceInterfaceDetailW(IntPtr devices, ref InterfaceData data,
            IntPtr detail, uint capacity, out uint required, IntPtr device);
        [DllImport("setupapi.dll", ExactSpelling = true, SetLastError = true)]
        internal static extern int SetupDiDestroyDeviceInfoList(IntPtr devices);
    }

    internal interface INative
    {
        uint Error();
        void Guid(out Guid guid);
        IntPtr Devices(ref Guid guid);
        int Enumerate(IntPtr devices, ref Guid guid, uint index, ref InterfaceData data);
        int Detail(IntPtr devices, ref InterfaceData data, IntPtr buffer, uint capacity, out uint required);
        int Destroy(IntPtr devices);
        IntPtr Open(string path, uint access, uint share, uint disposition, uint flags);
        int Close(IntPtr handle);
        byte Attributes(IntPtr handle, ref Attributes attributes);
        byte Preparsed(IntPtr handle, out IntPtr data);
        byte Free(IntPtr data);
        int Caps(IntPtr data, ref Capabilities caps);
        int Values(ReportType type, IntPtr values, ref ushort count, IntPtr data);
    }

    internal sealed class WindowsNative : INative
    {
        // Capture the CLR's SetLastError snapshot. Calling another P/Invoke to
        // obtain GetLastError could itself disturb the thread's last-error slot.
        public uint Error() { return unchecked((uint)Marshal.GetLastWin32Error()); }
        public void Guid(out Guid guid) { NativeMethods.HidD_GetHidGuid(out guid); }
        public IntPtr Devices(ref Guid guid) { return NativeMethods.SetupDiGetClassDevsW(ref guid, null, IntPtr.Zero, 0x12); }
        public int Enumerate(IntPtr devices, ref Guid guid, uint index, ref InterfaceData data)
        { return NativeMethods.SetupDiEnumDeviceInterfaces(devices, IntPtr.Zero, ref guid, index, ref data); }
        public int Detail(IntPtr devices, ref InterfaceData data, IntPtr buffer, uint capacity, out uint required)
        { return NativeMethods.SetupDiGetDeviceInterfaceDetailW(devices, ref data, buffer, capacity, out required, IntPtr.Zero); }
        public int Destroy(IntPtr devices) { return NativeMethods.SetupDiDestroyDeviceInfoList(devices); }
        public IntPtr Open(string path, uint access, uint share, uint disposition, uint flags)
        { return NativeMethods.CreateFileW(path, access, share, IntPtr.Zero, disposition, flags, IntPtr.Zero); }
        public int Close(IntPtr handle) { return NativeMethods.CloseHandle(handle); }
        public byte Attributes(IntPtr handle, ref Attributes attributes) { return NativeMethods.HidD_GetAttributes(handle, ref attributes); }
        public byte Preparsed(IntPtr handle, out IntPtr data) { return NativeMethods.HidD_GetPreparsedData(handle, out data); }
        public byte Free(IntPtr data) { return NativeMethods.HidD_FreePreparsedData(data); }
        public int Caps(IntPtr data, ref Capabilities caps) { return NativeMethods.HidP_GetCaps(data, ref caps); }
        public int Values(ReportType type, IntPtr values, ref ushort count, IntPtr data)
        { return NativeMethods.HidP_GetValueCaps(type, values, ref count, data); }
    }

    internal sealed class InspectionError : Exception
    {
        internal readonly string Operation;
        internal readonly uint? Code;
        internal InspectionError(string operation, uint? code = null) : base(operation) { Operation = operation; Code = code; }
        internal Dictionary<string, object> Record()
        { return Aspex.MetadataV2.Data.Map("operation", Operation, "native_code", Code); }
    }

    internal sealed class Inventory
    {
        internal readonly List<string> Paths;
        internal readonly uint Examined;
        internal Inventory(List<string> paths, uint examined) { Paths = paths; Examined = examined; }
    }

    internal sealed class Descriptor
    {
        internal Attributes Attributes;
        internal Capabilities Caps;
        internal Dictionary<string, object>[] ValueCapabilities;
        internal bool ValuesComplete;
    }

    internal interface IBackend
    {
        Inventory Inventory();
        Descriptor Describe(string path, uint identity);
    }

    internal sealed class WindowsDescriptors : IBackend
    {
        private readonly INative api;
        private static readonly IntPtr Invalid = new IntPtr(-1);
        internal WindowsDescriptors(INative native) { api = native; }
        private InspectionError Error(string operation) { return new InspectionError(operation, api.Error()); }

        public Inventory Inventory()
        {
            Guid guid;
            api.Guid(out guid);
            IntPtr devices = api.Devices(ref guid);
            if (devices == IntPtr.Zero || devices == Invalid) throw Error("list-hid-interfaces");
            var paths = new List<string>();
            try
            {
                for (uint index = 0; index < Data.MaxInterfaces; ++index)
                {
                    var detail = new InterfaceData(); detail.Size = (uint)Marshal.SizeOf(typeof(InterfaceData));
                    if (api.Enumerate(devices, ref guid, index, ref detail) == 0)
                    {
                        uint code = api.Error();
                        if (code == 259) return new Inventory(paths, index);
                        throw new InspectionError("enumerate-hid-interface", code);
                    }
                    uint needed;
                    int status = api.Detail(devices, ref detail, IntPtr.Zero, 0, out needed);
                    uint error = api.Error();
                    if (status != 0 || error != 122) throw new InspectionError("size-interface-detail", error);
                    if (needed < 8 || needed > Data.MaxDetailBytes || (needed & 1) != 0)
                        throw new InspectionError("invalid-interface-detail-size", needed);
                    uint capacity = needed;
                    IntPtr buffer = Marshal.AllocHGlobal((int)capacity);
                    try
                    {
                        // Sentinel fill makes a missing terminator detectable.
                        var bytes = new byte[capacity];
                        for (int i = 0; i < bytes.Length; ++i) bytes[i] = 0xff;
                        Marshal.Copy(bytes, 0, buffer, bytes.Length);
                        // SDK sizeof(detail_W): Win32=6, Win64=8. Path offset=4 on both.
                        Marshal.WriteInt32(buffer, IntPtr.Size == 8 ? 8 : 6);
                        if (api.Detail(devices, ref detail, buffer, capacity, out needed) == 0)
                            throw Error("read-interface-detail");
                        if (needed < 8 || needed > capacity || (needed & 1) != 0)
                            throw new InspectionError("changed-interface-detail-size");
                        Marshal.Copy(buffer, bytes, 0, (int)needed);
                        int end = 4;
                        while (end + 1 < needed && (bytes[end] != 0 || bytes[end + 1] != 0)) end += 2;
                        if (end + 1 >= needed) throw new InspectionError("unterminated-interface-path");
                        string path;
                        try { path = new UnicodeEncoding(false, false, true).GetString(bytes, 4, end - 4); }
                        catch (DecoderFallbackException) { throw new InspectionError("invalid-interface-path"); }
                        if (Data.Identity(path) != 0)
                        {
                            if (paths.Count >= Data.MaxMatches) throw new InspectionError("too-many-matching-interfaces");
                            paths.Add(path);
                        }
                    }
                    finally { Marshal.FreeHGlobal(buffer); }
                }
                throw new InspectionError("too-many-hid-interfaces");
            }
            finally { if (api.Destroy(devices) == 0) throw Error("close-interface-list"); }
        }

        public Descriptor Describe(string path, uint identity)
        {
            if (identity == 0 || Data.Identity(path) != identity) throw new InspectionError("path-identity-rejected");
            IntPtr handle = api.Open(path, 0, 3, 3, 0);
            if (handle == IntPtr.Zero || handle == Invalid) throw Error("open-descriptor-handle");
            try
            {
                var attributes = new Attributes(); attributes.Size = (uint)Marshal.SizeOf(typeof(Attributes));
                if (api.Attributes(handle, ref attributes) == 0) throw Error("read-hid-attributes");
                if (((uint)attributes.Vendor << 16 | attributes.Product) != identity)
                    throw new InspectionError("attribute-identity-mismatch");
                IntPtr data;
                if (api.Preparsed(handle, out data) == 0) throw Error("read-preparsed-descriptor");
                if (data == IntPtr.Zero) throw new InspectionError("empty-preparsed-descriptor");
                try
                {
                    var caps = new Capabilities(); caps.Reserved = new ushort[17];
                    int status = api.Caps(data, ref caps);
                    if (status != 0x00110000) throw new InspectionError("parse-hid-capabilities", unchecked((uint)status));
                    bool complete;
                    var values = ValueInspection.Inspect(api, data, caps, out complete);
                    return new Descriptor { Attributes = attributes, Caps = caps, ValueCapabilities = values, ValuesComplete = complete };
                }
                finally { if (api.Free(data) == 0) throw Error("free-preparsed-descriptor"); }
            }
            finally { if (api.Close(handle) == 0) throw Error("close-descriptor-handle"); }
        }
    }

    internal static class Data
    {
        internal const string Schema = "aspex.windows-hid-metadata.v2";
        internal const uint MaxInterfaces = 4096, MaxDetailBytes = 65536;
        internal const int MaxMatches = 64, MaxWorkerBytes = 1048576;
        private static readonly Regex PathId = new Regex(@"^\\\\\?\\hid#vid_([0-9a-f]{4})&pid_([0-9a-f]{4})(?:[&#])", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
        internal static Dictionary<string, object> Map(params object[] pairs)
        {
            var result = new Dictionary<string, object>();
            for (int i = 0; i < pairs.Length; i += 2) result.Add((string)pairs[i], pairs[i + 1]);
            return result;
        }
        internal static uint Identity(string path)
        {
            Match match = PathId.Match(path);
            if (!match.Success) return 0;
            uint identity = (uint.Parse(match.Groups[1].Value, NumberStyles.HexNumber, CultureInfo.InvariantCulture) << 16)
                | uint.Parse(match.Groups[2].Value, NumberStyles.HexNumber, CultureInfo.InvariantCulture);
            return identity == 0x03f0d507 || identity == 0x066f3770 || identity == 0x12090001 ? identity : 0;
        }
        internal static string Hash(byte[] bytes)
        {
            using (var hash = SHA256.Create())
                return BitConverter.ToString(hash.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
        }
        internal static JavaScriptSerializer Serializer()
        { return new JavaScriptSerializer { MaxJsonLength = MaxWorkerBytes, RecursionLimit = 24 }; }
        internal static Dictionary<string, object> Report()
        {
            bool windows = Environment.OSVersion.Platform == PlatformID.Win32NT;
            return Map("schema", Schema, "purpose", "hid-value-capabilities-metadata-only", "utc", DateTime.UtcNow.ToString("o", CultureInfo.InvariantCulture),
                "host", Map("platform", windows ? "win32" : "non-windows", "python", null,
                    "implementation", "csharp-netframework", "dotnet", Environment.Version.ToString(), "pointer_bits", IntPtr.Size * 8,
                    "os_release", Environment.OSVersion.Version.ToString(), "native_windows_execution", windows),
                "operations", Map("handle_desired_access", 0, "input_reports", 0, "output_reports", 0,
                    "feature_reports", 0, "rom_commands", 0, "code_downloads", 0),
                "firmware_revision", null, "physical_nand_read_acceptance", false, "rom_transport_acceptance", false,
                "transport_authorized", false, "report_wire_lengths_verified", false,
                "metadata_api_addition", "HidP_GetValueCaps", "native_metadata_api_count", 13,
                "devices", new object[0]);
        }
        internal static Dictionary<string, object> Profile(uint identity, Descriptor descriptor)
        {
            if (identity == 0x066f3770)
                return Map("status", "no-verified-rom-report-profile", "expected_fields", null, "transport_authorized", false);
            var expected = identity == 0x03f0d507
                ? Map("usage_page", 0xff00, "usage", 1, "input_bytes", 64, "output_bytes", 64)
                : Map("usage_page", 0xff00, "usage", 1, "input_bytes", 2, "output_bytes", 0, "feature_bytes", 2145);
            var caps = descriptor.Caps.Record(); var mismatches = new List<string>();
            foreach (var pair in expected)
                if (Convert.ToInt32(caps[pair.Key], CultureInfo.InvariantCulture) != (int)pair.Value) mismatches.Add(pair.Key);
            if (identity == 0x12090001 && descriptor.Attributes.Release != 0x100) mismatches.Add("usb_release");
            return Map("status", mismatches.Count == 0 ? "descriptor-fields-match" : "descriptor-mismatch",
                "expected_fields", expected, "expected_usb_release", identity == 0x12090001 ? "0100" : null,
                "mismatches", mismatches, "transport_authorized", false);
        }
        internal static Dictionary<string, object> Collect(IBackend backend)
        {
            Inventory inventory = backend.Inventory();
            if (inventory.Paths.Count > MaxMatches || inventory.Examined > MaxInterfaces) throw new InspectionError("inventory-limit");
            var records = new List<object>(); bool complete = true;
            foreach (string path in inventory.Paths)
            {
                uint identity = Identity(path); if (identity == 0) continue;
                var item = Map("kind", identity == 0x03f0d507 ? "original-hp" : identity == 0x066f3770 ? "rom" : "sram-reader",
                    "path_sha256", Hash(Encoding.Unicode.GetBytes(path.ToLowerInvariant())),
                    "vid", (identity >> 16).ToString("x4", CultureInfo.InvariantCulture),
                    "pid", (identity & 65535).ToString("x4", CultureInfo.InvariantCulture));
                try
                {
                    Descriptor descriptor = backend.Describe(path, identity);
                    if (((uint)descriptor.Attributes.Vendor << 16 | descriptor.Attributes.Product) != identity)
                        throw new InspectionError("attribute-identity-mismatch");
                    item["status"] = "observed"; item["usb_release"] = descriptor.Attributes.Release.ToString("x4", CultureInfo.InvariantCulture);
                    item["capabilities"] = descriptor.Caps.Record(); item["profile"] = Profile(identity, descriptor);
                    item["value_capabilities"] = descriptor.ValueCapabilities;
                    if (!descriptor.ValuesComplete) { complete = false; item["status"] = "partial"; }
                }
                catch (InspectionError error) { complete = false; item["status"] = "unavailable"; item["error"] = error.Record(); }
                records.Add(item);
            }
            var report = Report(); report["status"] = complete ? "complete" : "partial";
            report["interfaces_examined"] = inventory.Examined; report["devices"] = records; return report;
        }
        internal static Dictionary<string, object> Failure(string operation, uint? code = null)
        { var report = Report(); report["status"] = "failed"; report["error"] = new InspectionError(operation, code).Record(); return report; }
        internal static string OutputPath(string path)
        {
            if (path.StartsWith(@"\\?\", StringComparison.Ordinal) || path.StartsWith(@"\\.\", StringComparison.Ordinal))
                throw new InspectionError("output-must-be-an-ordinary-json-file");
            // Framework path normalization rejects malformed/stream paths before
            // our leaf checks. Keep these failures in the same bounded contract.
            string full;
            try { full = Path.GetFullPath(path); }
            catch (ArgumentException) { throw new InspectionError("output-must-be-an-ordinary-json-file"); }
            catch (NotSupportedException) { throw new InspectionError("output-must-be-an-ordinary-json-file"); }
            catch (PathTooLongException) { throw new InspectionError("output-must-be-an-ordinary-json-file"); }
            string leaf = Path.GetFileName(full);
            string stem = leaf.Split(new char[] { '.' })[0].TrimEnd(' ', '.').ToUpperInvariant();
            if (!leaf.EndsWith(".json", StringComparison.OrdinalIgnoreCase) || leaf.IndexOf(':') >= 0 ||
                stem == "CON" || stem == "PRN" || stem == "AUX" || stem == "NUL" ||
                Regex.IsMatch(stem, @"^(COM|LPT)[1-9]$", RegexOptions.CultureInvariant))
                throw new InspectionError("output-must-be-an-ordinary-json-file");
            return full;
        }
        internal static Dictionary<string, object> Worker()
        {
            try
            {
                if (Environment.OSVersion.Platform != PlatformID.Win32NT) throw new InspectionError("windows-required");
                CheckLayout();
                return Collect(new WindowsDescriptors(new WindowsNative()));
            }
            catch (InspectionError error) { return Failure(error.Operation, error.Code); }
            catch (Exception) { return Failure("native-inspection-error"); } // Never emit native paths or serial suffixes.
        }
        internal static Dictionary<string, object> Layout()
        {
            var layout = Map("pointer_bytes", IntPtr.Size, "guid", Marshal.SizeOf(typeof(Guid)),
                "boolean_bytes", Marshal.SizeOf(typeof(byte)), "bool_bytes", Marshal.SizeOf(typeof(int)), "ntstatus_bytes", Marshal.SizeOf(typeof(int)),
                "interface_data", Marshal.SizeOf(typeof(InterfaceData)), "interface_reserved", Marshal.OffsetOf(typeof(InterfaceData), "Reserved").ToInt32(),
                "detail_cbsize", IntPtr.Size == 8 ? 8 : 6, "detail_path_offset", 4,
                "attributes", Marshal.SizeOf(typeof(Attributes)), "attributes_vendor", Marshal.OffsetOf(typeof(Attributes), "Vendor").ToInt32(),
                "attributes_release", Marshal.OffsetOf(typeof(Attributes), "Release").ToInt32(),
                "caps", Marshal.SizeOf(typeof(Capabilities)), "caps_reserved", Marshal.OffsetOf(typeof(Capabilities), "Reserved").ToInt32(),
                "caps_link_nodes", Marshal.OffsetOf(typeof(Capabilities), "LinkNodes").ToInt32(),
                "caps_feature_indices", Marshal.OffsetOf(typeof(Capabilities), "FeatureIndices").ToInt32());
            foreach (var field in ValueInspection.Layout()) layout.Add(field.Key, field.Value);
            return layout;
        }
        internal static void CheckLayout()
        {
            var actual = Layout(); var expected = Map("pointer_bytes", IntPtr.Size, "guid", 16,
                "boolean_bytes", 1, "bool_bytes", 4, "ntstatus_bytes", 4,
                "interface_data", IntPtr.Size == 8 ? 32 : 28, "interface_reserved", 24,
                "detail_cbsize", IntPtr.Size == 8 ? 8 : 6, "detail_path_offset", 4,
                "attributes", 12, "attributes_vendor", 4, "attributes_release", 8,
                "caps", 64, "caps_reserved", 10, "caps_link_nodes", 44, "caps_feature_indices", 62);
            foreach (var pair in expected)
                if (!pair.Value.Equals(actual[pair.Key])) throw new InspectionError("managed-layout-mismatch");
            ValueInspection.CheckLayout();
        }
        internal static string CheckPackage(string directory)
        {
            string path = Path.Combine(directory, "kit.json");
            if (!File.Exists(path)) return "not-packaged";
            var record = Serializer().DeserializeObject(File.ReadAllText(path)) as Dictionary<string, object>;
            if (record == null || !record.ContainsKey("schema") || record["schema"] as string != "aspex.hid-metadata-csharp-v2-kit.v1")
                throw new InspectionError("invalid-package-manifest");
            var hashes = record.ContainsKey("sha256") ? record["sha256"] as Dictionary<string, object> : null;
            string[] members = { "Aspex.HidMetadataV2.exe", "Aspex.HidMetadataV2.exe.config", "README.md", "run-metadata.cmd",
                "build.cmd", "MetadataV2.cs", "ValueCaps.cs", "MetadataV2.csproj", "app.manifest", "LICENSE" };
            if (hashes == null || hashes.Count != members.Length) throw new InspectionError("invalid-package-members");
            foreach (string name in members)
                if (!hashes.ContainsKey(name) || hashes[name] as string != Hash(File.ReadAllBytes(Path.Combine(directory, name))))
                    throw new InspectionError("package-integrity-mismatch");
            return "passed";
        }
    }

    // Binary readers are bounded as data arrives, rather than only after capture.
    internal sealed class Capture
    {
        private readonly Stream source;
        private readonly MemoryStream saved = new MemoryStream();
        internal readonly Thread Thread;
        internal bool Exceeded, Failed;
        internal Capture(Stream stream)
        { source = stream; Thread = new Thread(Read); Thread.IsBackground = true; Thread.Start(); }
        private void Read()
        {
            try
            {
                var buffer = new byte[1024]; int count;
                while ((count = source.Read(buffer, 0, buffer.Length)) > 0)
                {
                    if (saved.Length + count <= Data.MaxWorkerBytes && !Exceeded) saved.Write(buffer, 0, count);
                    else Exceeded = true; // Drain without growing storage, so the worker cannot block on a full pipe.
                }
            }
            catch (IOException) { Failed = true; }
            catch (ObjectDisposedException) { Failed = true; }
        }
        internal byte[] Bytes() { return saved.ToArray(); } // Called only after Thread.Join succeeds.
    }

    internal static class Runner
    {
        internal static Dictionary<string, object> Run(string executable, string arguments, int timeout)
        {
            if (timeout < 1 || timeout > 30) throw new InspectionError("invalid-timeout");
            var process = new Process { StartInfo = new ProcessStartInfo(executable, arguments) {
                UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true,
                CreateNoWindow = true, WorkingDirectory = Path.GetDirectoryName(executable) } };
            process.Start();
            var stdout = new Capture(process.StandardOutput.BaseStream);
            var stderr = new Capture(process.StandardError.BaseStream);
            if (!process.WaitForExit(timeout * 1000))
            {
                try { process.Kill(); } catch (InvalidOperationException) { } catch (System.ComponentModel.Win32Exception) { }
                bool exited = process.WaitForExit(2000);
                var report = Data.Report(); report["status"] = "timed-out"; report["deadline_seconds"] = timeout;
                report["worker_exit_observed"] = exited;
                // Do not close a pipe while its background reader may be blocked.
                if (exited && stdout.Thread.Join(0) && stderr.Thread.Join(0)) process.Dispose();
                return report;
            }
            var deadline = Stopwatch.StartNew();
            bool outputDone = stdout.Thread.Join(2000);
            int left = Math.Max(0, 2000 - (int)deadline.ElapsedMilliseconds);
            bool errorDone = stderr.Thread.Join(left);
            if (!outputDone || !errorDone) throw new InspectionError("worker-pipe-deadline");
            int code = process.ExitCode; process.Dispose();
            if (code != 0 || stdout.Exceeded || stderr.Exceeded || stdout.Failed || stderr.Failed)
                throw new InspectionError("worker-failed-or-output-limit", unchecked((uint)code));
            Dictionary<string, object> value;
            try { value = Data.Serializer().DeserializeObject(new UTF8Encoding(false, true).GetString(stdout.Bytes())) as Dictionary<string, object>; }
            catch (Exception) { throw new InspectionError("invalid-worker-output"); }
            if (value == null || !value.ContainsKey("schema") || value["schema"] as string != Data.Schema)
                throw new InspectionError("invalid-worker-schema");
            if (!value.ContainsKey("status") || !(value["status"] is string)) throw new InspectionError("invalid-worker-status");
            return value;
        }
    }

    internal static class Program
    {
        internal static int Main(string[] args)
        {
            bool pause = args.Length == 0, selfCheck = false, worker = false;
            string output = null; int timeout = 20;
            try
            {
                for (int i = 0; i < args.Length; ++i)
                {
                    switch (args[i])
                    {
                        case "--no-pause": pause = false; break;
                        case "--self-check": selfCheck = true; break;
                        case "--worker": worker = true; break;
                        case "--out": if (++i >= args.Length) throw new InspectionError("missing-output-path"); output = args[i]; break;
                        case "--timeout":
                            if (++i >= args.Length || !int.TryParse(args[i], NumberStyles.None, CultureInfo.InvariantCulture, out timeout) || timeout < 1 || timeout > 30)
                                throw new InspectionError("invalid-timeout");
                            break;
                        default: throw new InspectionError("unknown-argument");
                    }
                }
                if (worker)
                {
                    if (args.Length != 1) throw new InspectionError("invalid-worker-arguments");
                    Console.WriteLine(Data.Serializer().Serialize(Data.Worker())); return 0;
                }
                Data.CheckLayout();
                string package = Data.CheckPackage(AppDomain.CurrentDomain.BaseDirectory);
                if (selfCheck)
                {
                    Console.WriteLine(Data.Serializer().Serialize(Data.Map("status", "passed", "layout", Data.Layout(),
                        "native_calls", 0, "windows_runtime_test", false, "physical_device_test", false, "package_integrity", package)));
                    return 0;
                }
                if (output == null) output = Path.Combine(AppDomain.CurrentDomain.BaseDirectory,
                    "aspex-hid-metadata-v2-" + DateTime.UtcNow.ToString("yyyyMMddTHHmmssfffZ", CultureInfo.InvariantCulture) + ".json");
                output = Data.OutputPath(output);
                Dictionary<string, object> report;
                // Reserve before starting the worker or opening a device handle.
                using (var stream = new FileStream(output, FileMode.CreateNew, FileAccess.Write, FileShare.Read))
                using (var writer = new StreamWriter(stream, new UTF8Encoding(false)))
                {
                    try { report = Runner.Run(Assembly.GetExecutingAssembly().Location, "--worker", timeout); }
                    catch (InspectionError error) { report = Data.Failure(error.Operation, error.Code); }
                    catch (Exception) { report = Data.Failure("worker-start-failed"); }
                    writer.WriteLine(Data.Serializer().Serialize(report));
                    writer.Flush(); stream.Flush(true);
                }
                Console.WriteLine("Report: " + Path.GetFullPath(output));
                Console.WriteLine("Status: " + report["status"] + ". Descriptor inspection only; no calculator commands sent.");
                return (string)report["status"] == "complete" ? 0 : 2;
            }
            catch (Exception error)
            {
                var known = error as InspectionError;
                Console.Error.WriteLine("Metadata inspection did not complete: " + (known == null ? error.GetType().Name : known.Operation));
                return 2;
            }
            finally
            {
                if (pause && !Console.IsInputRedirected)
                { Console.WriteLine("Press Enter to close."); Console.ReadLine(); }
            }
        }
    }
}
