// Offline native-call substitutes plus bounded subprocess tests. No HID device is opened.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace Aspex.MetadataV2
{
    internal sealed class FakeNative : INative
    {
        internal readonly List<string> Calls = new List<string>();
        internal readonly List<string> Paths = new List<string>();
        internal string Fail = "", Malformed = "";
        internal uint LastError;
        internal int Current;
        internal ushort Vendor = 0x03f0, Product = 0xd507, Release = 0x100;
        internal bool EmptyPreparsed;
        internal readonly ValueCaps[][] ValueRows = { new ValueCaps[0], new ValueCaps[0], new ValueCaps[0] };
        internal ushort? ReturnedCount;
        internal bool DamageGuard, ThrowValueError;
        internal Capabilities Value = new Capabilities { Usage = 1, UsagePage = 0xff00, InputBytes = 64, OutputBytes = 64 };
        private bool Called(string name) { Calls.Add(name); if (Fail == name) { LastError = 5; return false; } return true; }
        public uint Error() { return LastError; }
        public void Guid(out Guid guid) { Called("guid"); guid = System.Guid.Empty; }
        public IntPtr Devices(ref Guid guid) { return Called("devices") ? new IntPtr(1) : new IntPtr(-1); }
        public int Enumerate(IntPtr devices, ref Guid guid, uint index, ref InterfaceData data)
        {
            Contracts.Check(data.Size == (uint)(IntPtr.Size == 8 ? 32 : 28), "interface cbSize");
            if (!Called("enum")) return 0;
            if (index >= Paths.Count) { LastError = 259; return 0; }
            Current = (int)index; return 1;
        }
        public int Detail(IntPtr devices, ref InterfaceData data, IntPtr buffer, uint capacity, out uint required)
        {
            string path = Paths[Current]; byte[] value = Encoding.Unicode.GetBytes(path + "\0");
            required = (uint)value.Length + 4;
            if (buffer == IntPtr.Zero)
            {
                if (!Called("size")) return 0;
                if (Malformed == "small") required = 6;
                if (Malformed == "odd") required = 9;
                if (Malformed == "large") required = Data.MaxDetailBytes + 2;
                LastError = 122; return 0;
            }
            if (!Called("detail")) return 0;
            Contracts.Check(Marshal.ReadInt32(buffer) == (IntPtr.Size == 8 ? 8 : 6), "detail cbSize");
            Contracts.Check(capacity == required, "detail capacity");
            if (Malformed == "changed") { required += 2; return 1; }
            if (Malformed == "unterminated") { for (int i = 0; i < value.Length; ++i) value[i] = 0xff; }
            if (Malformed == "surrogate") { value[0] = 0; value[1] = 0xd8; value[2] = value[3] = 0; }
            Marshal.Copy(value, 0, IntPtr.Add(buffer, 4), value.Length); return 1;
        }
        public int Destroy(IntPtr devices) { return Called("destroy") ? 1 : 0; }
        public IntPtr Open(string path, uint access, uint share, uint disposition, uint flags)
        {
            Contracts.Check(access == 0 && share == 3 && disposition == 3 && flags == 0, "metadata-only open");
            Contracts.Check(Data.Identity(path) != 0, "path filtered before open");
            return Called("open") ? new IntPtr(2) : new IntPtr(-1);
        }
        public int Close(IntPtr handle) { return Called("close") ? 1 : 0; }
        public byte Attributes(IntPtr handle, ref Attributes attributes)
        {
            Contracts.Check(attributes.Size == 12, "attributes cbSize");
            if (!Called("attributes")) return 0;
            attributes.Vendor = Vendor; attributes.Product = Product; attributes.Release = Release; return 1;
        }
        public byte Preparsed(IntPtr handle, out IntPtr data)
        { data = EmptyPreparsed ? IntPtr.Zero : new IntPtr(3); return Called("preparsed") ? (byte)1 : (byte)0; }
        public byte Free(IntPtr data) { return Called("free") ? (byte)1 : (byte)0; }
        public int Caps(IntPtr data, ref Capabilities caps)
        { if (!Called("caps")) return unchecked((int)0xc0110001); caps = Value; return 0x00110000; }
        public int Values(ReportType type, IntPtr values, ref ushort count, IntPtr data)
        {
            int index = (int)type;
            Contracts.Check(index >= 0 && index < 3 && data == new IntPtr(3), "report type and preparsed owner");
            Contracts.Check(count == ValueRows[index].Length && count > 0 && count <= ValueInspection.MaxCapsPerType, "bounded value capacity in elements");
            if (!Called("values-" + index)) return unchecked((int)0xc0110001);
            if (ThrowValueError) throw new InspectionError("fixture-value-error");
            for (int i = 0; i < count; ++i)
                Marshal.StructureToPtr(ValueRows[index][i], IntPtr.Add(values, i * ValueInspection.StructureBytes), false);
            if (DamageGuard) Marshal.WriteByte(values, count * ValueInspection.StructureBytes, 0);
            count = ReturnedCount ?? count;
            return 0x00110000;
        }
    }

    internal static class Contracts
    {
        private static int checks, cases;
        internal static void Check(bool value, string label)
        { ++checks; if (!value) throw new Exception("Contract failed: " + label); }
        private static string PathFor(uint identity)
        { return "\\\\?\\hid#vid_" + (identity >> 16).ToString("x4", CultureInfo.InvariantCulture) + "&pid_" + (identity & 65535).ToString("x4", CultureInfo.InvariantCulture) + "#PRIVATE-SERIAL#{guid}"; }
        private static void Throws(Action action, string operation)
        {
            ++cases;
            try { action(); throw new Exception("Expected " + operation); }
            catch (InspectionError error) { Check(error.Operation == operation, operation); }
        }
        private static void Metadata()
        {
            Data.CheckLayout(); ++cases;
            var imports = typeof(NativeMethods).GetMethods(BindingFlags.NonPublic | BindingFlags.Static);
            var names = imports.Where(m => m.IsDefined(typeof(DllImportAttribute), false)).Select(m => m.Name).OrderBy(n => n).ToArray();
            string[] expected = { "GetLastError", "CreateFileW", "CloseHandle", "HidD_GetHidGuid", "HidD_GetAttributes", "HidD_GetPreparsedData", "HidD_FreePreparsedData", "HidP_GetCaps", "HidP_GetValueCaps", "SetupDiGetClassDevsW", "SetupDiEnumDeviceInterfaces", "SetupDiGetDeviceInterfaceDetailW", "SetupDiDestroyDeviceInfoList" };
            Check(names.SequenceEqual(expected.OrderBy(n => n)), "exact thirteen imports");
            var search = (DefaultDllImportSearchPathsAttribute)Attribute.GetCustomAttribute(typeof(NativeMethods).Assembly, typeof(DefaultDllImportSearchPathsAttribute));
            Check(search.Paths == DllImportSearchPath.System32, "System32 only");
            foreach (var method in imports)
            {
                var attribute = (DllImportAttribute)Attribute.GetCustomAttribute(method, typeof(DllImportAttribute));
                if (attribute == null) continue;
                Check(attribute.ExactSpelling && attribute.CallingConvention == CallingConvention.Winapi, "exact WINAPI export");
                Check(attribute.Value == "hid.dll" || attribute.Value == "setupapi.dll" || attribute.Value == "kernel32.dll", "system library allowlist");
                if (method.Name.StartsWith("HidD_", StringComparison.Ordinal) && method.Name != "HidD_GetHidGuid")
                    Check(method.ReturnType == typeof(byte), "BOOLEAN width");
                if (method.Name.StartsWith("SetupDi", StringComparison.Ordinal) && method.Name != "SetupDiGetClassDevsW")
                    Check(method.ReturnType == typeof(int), "BOOL width");
                if (method.Name.StartsWith("HidP_", StringComparison.Ordinal)) Check(method.ReturnType == typeof(int), "NTSTATUS width");
                if (method.Name == "HidP_GetValueCaps")
                {
                    var parameters = method.GetParameters();
                    Check(parameters.Length == 4 && parameters[0].ParameterType == typeof(ReportType) &&
                        parameters[1].ParameterType == typeof(IntPtr) && parameters[2].ParameterType == typeof(ushort).MakeByRefType() &&
                        parameters[3].ParameterType == typeof(IntPtr), "value parser signature and USHORT in-out count");
                    Check(!attribute.SetLastError, "NTSTATUS parser does not use Win32 last error");
                }
                if (method.Name.EndsWith("W", StringComparison.Ordinal)) Check(attribute.CharSet == CharSet.Unicode, "explicit UTF-16 API");
                if (method.Name != "GetLastError" && method.Name != "HidD_GetHidGuid" && !method.Name.StartsWith("HidP_", StringComparison.Ordinal))
                    Check(attribute.SetLastError, "capture native error before managed cleanup");
            }
            foreach (uint id in new uint[] { 0x03f0d507, 0x066f3770, 0x12090001 }) Check(Data.Identity(PathFor(id).ToUpperInvariant()) == id, "known path");
            foreach (string path in new string[] { "", "C:\\test", PathFor(0x03f0d507).Replace("hid#", "usb#"), PathFor(0x03f0d507).Replace("d507#", "d507f#"), PathFor(0x11112222) })
                Check(Data.Identity(path) == 0, "unknown path rejected");
        }
        private static void NativeBoundaries()
        {
            var fake = new FakeNative(); fake.Paths.Add(PathFor(0x11112222)); fake.Paths.Add(PathFor(0x03f0d507));
            var backend = new WindowsDescriptors(fake); var inventory = backend.Inventory();
            Check(inventory.Examined == 2 && inventory.Paths.Count == 1, "only known collection retained");
            Descriptor descriptor = backend.Describe(inventory.Paths[0], 0x03f0d507);
            Check(descriptor.Caps.InputBytes == 64 && fake.Calls.Count(c => c == "free") == 1 && fake.Calls.Count(c => c == "close") == 1 && fake.Calls.Count(c => c == "destroy") == 1, "normal native lifetime"); ++cases;
            foreach (string malformed in new string[] { "small", "odd", "large", "changed", "unterminated", "surrogate" })
            {
                fake = new FakeNative { Malformed = malformed }; fake.Paths.Add(PathFor(0x03f0d507)); backend = new WindowsDescriptors(fake);
                string expected = malformed == "changed" ? "changed-interface-detail-size" : malformed == "unterminated" ? "unterminated-interface-path" : malformed == "surrogate" ? "invalid-interface-path" : "invalid-interface-detail-size";
                Throws(() => backend.Inventory(), expected);
                Check(fake.Calls.Count(c => c == "destroy") == 1 && !fake.Calls.Contains("open"), "bad path cleanup before device open");
            }
            foreach (string failure in new string[] { "devices", "enum", "size", "detail", "destroy" })
            {
                fake = new FakeNative { Fail = failure }; fake.Paths.Add(PathFor(0x03f0d507)); backend = new WindowsDescriptors(fake);
                var expected = new Dictionary<string, string> { { "devices", "list-hid-interfaces" }, { "enum", "enumerate-hid-interface" }, { "size", "size-interface-detail" }, { "detail", "read-interface-detail" }, { "destroy", "close-interface-list" } };
                Throws(() => backend.Inventory(), expected[failure]);
                Check(fake.Calls.Count(c => c == "destroy") == (failure == "devices" ? 0 : 1), "inventory failure lifetime");
            }
            foreach (string failure in new string[] { "open", "attributes", "preparsed", "caps", "free", "close" })
            {
                fake = new FakeNative { Fail = failure }; backend = new WindowsDescriptors(fake);
                var expected = new Dictionary<string, string> { { "open", "open-descriptor-handle" }, { "attributes", "read-hid-attributes" }, { "preparsed", "read-preparsed-descriptor" }, { "caps", "parse-hid-capabilities" }, { "free", "free-preparsed-descriptor" }, { "close", "close-descriptor-handle" } };
                Throws(() => backend.Describe(PathFor(0x03f0d507), 0x03f0d507), expected[failure]);
                Check(fake.Calls.Count(c => c == "close") == (failure == "open" ? 0 : 1), "handle failure lifetime");
                Check(fake.Calls.Count(c => c == "free") == (failure == "caps" || failure == "free" || failure == "close" ? 1 : 0), "preparsed failure lifetime");
            }
            fake = new FakeNative { Product = 0 }; backend = new WindowsDescriptors(fake);
            Throws(() => backend.Describe(PathFor(0x03f0d507), 0x03f0d507), "attribute-identity-mismatch");
            Check(!fake.Calls.Contains("preparsed") && fake.Calls.Count(c => c == "close") == 1, "attribute mismatch stops");
            fake = new FakeNative { EmptyPreparsed = true }; backend = new WindowsDescriptors(fake);
            Throws(() => backend.Describe(PathFor(0x03f0d507), 0x03f0d507), "empty-preparsed-descriptor");
            Check(!fake.Calls.Contains("free") && fake.Calls.Count(c => c == "close") == 1, "null preparsed stops");
            fake = new FakeNative(); backend = new WindowsDescriptors(fake);
            Throws(() => backend.Describe(PathFor(0x11112222), 0x11112222), "path-identity-rejected");
            Check(fake.Calls.Count == 0, "rejected path performs no native call");
            for (int i = 0; i < 65; ++i) fake.Paths.Add(PathFor(0x03f0d507));
            Throws(() => backend.Inventory(), "too-many-matching-interfaces");
            Check(fake.Calls.Count(c => c == "destroy") == 1, "matching limit cleanup");
            fake = new FakeNative(); backend = new WindowsDescriptors(fake);
            for (int i = 0; i < Data.MaxInterfaces; ++i) fake.Paths.Add(PathFor(0x11112222));
            Throws(() => backend.Inventory(), "too-many-hid-interfaces");
            Check(fake.Calls.Count(c => c == "destroy") == 1, "enumeration limit cleanup");
        }
        private static ValueCaps Sample(byte reportId)
        {
            return new ValueCaps { UsagePage = 0xff00, ReportId = reportId, IsAbsolute = 1,
                BitSize = 8, ReportCount = 48, LogicalMin = 0, LogicalMax = 255,
                Usage = new ValueUnion { NotRange = new SingleUsage { Usage = 1, DataIndex = 3 } } };
        }
        private static FakeNative ValuesFake()
        {
            var fake = new FakeNative { Vendor = 0x066f, Product = 0x3770, Release = 1,
                Value = new Capabilities { Usage = 1, UsagePage = 0xff00, InputBytes = 65, OutputBytes = 49,
                    InputValues = 4, OutputValues = 4 } };
            fake.ValueRows[0] = new[] { Sample(1), Sample(2), Sample(3), Sample(4) };
            fake.ValueRows[1] = new[] { Sample(1), Sample(2), Sample(3), Sample(4) };
            fake.Paths.Add(PathFor(0x066f3770)); return fake;
        }
        private static void ValueContracts()
        {
            var fake = ValuesFake();
            var descriptor = new WindowsDescriptors(fake).Describe(PathFor(0x066f3770), 0x066f3770);
            Check(descriptor.ValuesComplete && descriptor.ValueCapabilities.Length == 3, "all report types inspected");
            Check(fake.Calls.Count(c => c.StartsWith("values-", StringComparison.Ordinal)) == 2 && !fake.Calls.Contains("values-2"), "zero count makes no parser call");
            for (int i = 0; i < 2; ++i)
            {
                var row = descriptor.ValueCapabilities[i];
                Check((int)row["returned_value_caps"] == 4 && !(bool)row["wire_lengths_known"], "raw count, no wire inference");
                var reports = (List<object>)row["reports"];
                Check(reports.Count == 4 && reports.Cast<Dictionary<string, object>>().All(r => r["wire_bytes"] == null), "report IDs never authorize guessed wire lengths");
                var fields = (List<object>)row["value_caps"];
                Check((ulong)((Dictionary<string, object>)fields[0])["value_field_bits"] == 384, "field bits distinct from collection size");
            }
            Check((ushort)descriptor.ValueCapabilities[0]["collection_max_bytes"] == 65 && (ushort)descriptor.ValueCapabilities[1]["collection_max_bytes"] == 49, "synthetic collection maxima retained"); ++cases;
            var report = Data.Collect(new WindowsDescriptors(ValuesFake()));
            Check(!(bool)report["transport_authorized"] && !(bool)report["report_wire_lengths_verified"], "metadata only at top level");
            Check((int)report["native_metadata_api_count"] == 13, "13 metadata exports recorded"); ++cases;
            fake = ValuesFake();
            var alias = Sample(4); alias.IsAlias = 1;
            fake.ValueRows[0] = new[] { Sample(4), alias, Sample(0), Sample(4) };
            descriptor = new WindowsDescriptors(fake).Describe(PathFor(0x066f3770), 0x066f3770);
            var groups = (List<object>)descriptor.ValueCapabilities[0]["reports"];
            var group = (Dictionary<string, object>)groups[1];
            Check(groups.Count == 2 && (byte)group["report_id"] == 4 && ((List<int>)group["value_cap_indices"]).SequenceEqual(new[] { 0, 1, 3 }), "aliases retained without summing duplicate fields"); ++cases;
            foreach (int kind in new[] { 0, 1, 2 })
            {
                fake = ValuesFake(); fake.Value.FeatureBytes = 2145; fake.Value.FeatureValues = 1; fake.ValueRows[2] = new[] { Sample(2) };
                fake.Fail = "values-" + kind;
                descriptor = new WindowsDescriptors(fake).Describe(PathFor(0x066f3770), 0x066f3770);
                Check(!descriptor.ValuesComplete && (string)descriptor.ValueCapabilities[kind]["status"] == "unavailable", "parser failure retained by report type");
                Check(fake.Calls.Count(c => c == "free") == 1 && fake.Calls.Count(c => c == "close") == 1, "parser failure closes both owners"); ++cases;
            }
            foreach (ushort count in new ushort[] { 0, 3, 5, 65535 })
            {
                fake = ValuesFake(); fake.ReturnedCount = count;
                descriptor = new WindowsDescriptors(fake).Describe(PathFor(0x066f3770), 0x066f3770);
                var failure = (Dictionary<string, object>)descriptor.ValueCapabilities[0]["error"];
                Check(!descriptor.ValuesComplete && (string)failure["operation"] == "changed-value-cap-count", "changed returned count rejected before decoding");
                Check((uint?)failure["native_code"] == count, "returned count retained"); ++cases;
            }
            foreach (bool guard in new[] { true, false })
            {
                fake = ValuesFake(); fake.DamageGuard = guard; fake.ThrowValueError = !guard;
                var partial = Data.Collect(new WindowsDescriptors(fake));
                var row = (Dictionary<string, object>)((List<object>)partial["devices"])[0];
                var values = (Dictionary<string, object>[])row["value_capabilities"];
                Check((string)partial["status"] == "partial" && (string)row["status"] == "partial", "failed values preserve aggregate caps");
                Check((string)((Dictionary<string, object>)values[0]["error"])["operation"] == (guard ? "value-cap-buffer-guard" : "fixture-value-error"), "guard or managed failure reported");
                Check(fake.Calls.Count(c => c == "free") == 1 && fake.Calls.Count(c => c == "close") == 1, "value exception lifetime"); ++cases;
            }
            foreach (ushort count in new ushort[] { 65, 65535 })
            {
                fake = ValuesFake(); fake.Value.InputValues = count;
                descriptor = new WindowsDescriptors(fake).Describe(PathFor(0x066f3770), 0x066f3770);
                Check(!descriptor.ValuesComplete && !fake.Calls.Contains("values-0") && fake.Calls.Contains("values-1"), "count limit skips allocation, other type still observed"); ++cases;
            }
            fake = ValuesFake(); fake.Value.InputValues = 64;
            fake.ValueRows[0] = Enumerable.Range(0, 64).Select(i => Sample((byte)i)).ToArray();
            descriptor = new WindowsDescriptors(fake).Describe(PathFor(0x066f3770), 0x066f3770);
            Check(descriptor.ValuesComplete && (int)descriptor.ValueCapabilities[0]["returned_value_caps"] == 64, "exact count limit accepted"); ++cases;
            fake = ValuesFake(); fake.Value.InputBytes = 0;
            descriptor = new WindowsDescriptors(fake).Describe(PathFor(0x066f3770), 0x066f3770);
            Check(!descriptor.ValuesComplete && !fake.Calls.Contains("values-0"), "nonzero count with zero report capacity rejected"); ++cases;
            var wide = Sample(255); wide.BitSize = wide.ReportCount = 65535;
            wide.LogicalMin = int.MinValue; wide.LogicalMax = int.MaxValue;
            wide.PhysicalMin = -100; wide.PhysicalMax = 100; wide.UnitsExp = 0xffffffff;
            var record = wide.Record();
            Check((ulong)record["value_field_bits"] == 4294836225UL && (int)record["logical_min"] == int.MinValue && (uint)record["units_exponent_raw"] == uint.MaxValue, "unsigned product and signed limits preserved");
            Check(!Data.Serializer().Serialize(record).Contains("reserved"), "reserved fields not emitted"); ++cases;
        }
        private static void SdkFixture(string hex)
        {
            Data.CheckLayout();
            Check(hex.Length == 2 * 72 * 2 && hex.All(Uri.IsHexDigit), "two bounded SDK structs");
            var bytes = new byte[hex.Length / 2];
            for (int i = 0; i < bytes.Length; ++i) bytes[i] = byte.Parse(hex.Substring(i * 2, 2), NumberStyles.HexNumber, CultureInfo.InvariantCulture);
            IntPtr buffer = Marshal.AllocHGlobal(bytes.Length);
            try
            {
                Marshal.Copy(bytes, 0, buffer, bytes.Length);
                var a = ValueInspection.Decode(buffer, 0); var b = ValueInspection.Decode(buffer, 1);
                Check(a.UsagePage == 0xff31 && a.ReportId == 4 && a.IsAlias == 1 && a.BitField == 0x102, "SDK prefix fields");
                Check(a.LinkCollection == 17 && a.LinkUsage == 0x201 && a.LinkUsagePage == 0xff32, "SDK collection fields");
                Check(a.IsRange == 1 && a.IsStringRange == 1 && a.IsDesignatorRange == 1 && a.IsAbsolute == 1 && a.HasNull == 1, "SDK BOOLEAN bytes");
                Check(a.BitSize == 17 && a.ReportCount == 253 && a.UnitsExp == 0xfffffff9 && a.Units == 0x12345678, "SDK widths and units");
                Check(a.LogicalMin == -123456789 && a.LogicalMax == int.MaxValue && a.PhysicalMin == int.MinValue && a.PhysicalMax == 123456789, "SDK signed LONG fields");
                var r = a.Usage.Range;
                Check(r.UsageMin == 0x2222 && r.UsageMax == 0x2225 && r.StringMin == 2 && r.StringMax == 7 && r.DesignatorMin == 11 && r.DesignatorMax == 14 && r.DataIndexMin == 31 && r.DataIndexMax == 34, "SDK range union");
                Check(b.ReportId == 0 && b.IsAlias == 0 && b.IsRange == 0 && b.IsStringRange == 0 && b.IsDesignatorRange == 0 && b.IsAbsolute == 0 && b.HasNull == 0, "SDK single flags");
                Check(b.BitSize == 65535 && b.ReportCount == 65535 && b.LogicalMin == -1 && b.LogicalMax == 255 && b.PhysicalMin == -2 && b.PhysicalMax == 512, "SDK second array element and signed values");
                var n = b.Usage.NotRange;
                Check(n.Usage == 0x9abc && n.StringIndex == 33 && n.DesignatorIndex == 44 && n.DataIndex == 65535, "SDK nonrange union");
                var record = b.Record();
                Check((ushort)((Dictionary<string, object>)record["usage"])["id"] == 0x9abc && (ushort)((Dictionary<string, object>)record["data_index"])["index"] == 65535, "SDK union JSON branch");
                Check((ulong)record["value_field_bits"] == 4294836225UL, "SDK wide multiplication");
                Check(!Data.Serializer().Serialize(record).Contains("reserved"), "SDK reserved bytes omitted");
            }
            finally { Marshal.FreeHGlobal(buffer); }
        }
        private static void Reports()
        {
            foreach (uint id in new uint[] { 0x03f0d507, 0x066f3770, 0x12090001 })
            {
                var fake = new FakeNative { Vendor = (ushort)(id >> 16), Product = (ushort)id };
                if (id == 0x12090001) fake.Value = new Capabilities { Usage = 1, UsagePage = 0xff00, InputBytes = 2, FeatureBytes = 2145 };
                fake.Paths.Add(PathFor(id)); var report = Data.Collect(new WindowsDescriptors(fake));
                var rows = (List<object>)report["devices"]; var row = (Dictionary<string, object>)rows[0];
                var profile = (Dictionary<string, object>)row["profile"];
                Check((string)report["status"] == "complete" && !(bool)profile["transport_authorized"], "complete is metadata only");
                Check((string)profile["status"] == (id == 0x066f3770 ? "no-verified-rom-report-profile" : "descriptor-fields-match"), "profile");
                string json = Data.Serializer().Serialize(report);
                Check(!json.Contains("PRIVATE-SERIAL") && !json.Contains("hid#"), "path omitted");
                Check(report["firmware_revision"] == null && !(bool)report["physical_nand_read_acceptance"] && !(bool)report["rom_transport_acceptance"], "no acquisition claim"); ++cases;
            }
            var empty = Data.Collect(new WindowsDescriptors(new FakeNative()));
            Check((string)empty["status"] == "complete" && ((List<object>)empty["devices"]).Count == 0, "empty means no match"); ++cases;
            var unavailable = new FakeNative { Fail = "attributes" }; unavailable.Paths.Add(PathFor(0x03f0d507));
            Check((string)Data.Collect(new WindowsDescriptors(unavailable))["status"] == "partial", "partial metadata error"); ++cases;
            var mismatch = new Descriptor { Attributes = new Attributes { Release = 2 }, Caps = new Capabilities() };
            Check(((List<string>)Data.Profile(0x12090001, mismatch)["mismatches"]).Contains("usb_release"), "release mismatch"); ++cases;
        }
        private static void Processes()
        {
            string exe = Assembly.GetExecutingAssembly().Location;
            var ok = Runner.Run(exe, "--fixture-worker valid", 3); Check((string)ok["status"] == "complete", "subprocess report"); ++cases;
            Throws(() => Runner.Run(exe, "--fixture-worker overflow", 3), "worker-failed-or-output-limit");
            Throws(() => Runner.Run(exe, "--fixture-worker stderr", 3), "worker-failed-or-output-limit");
            Throws(() => Runner.Run(exe, "--fixture-worker invalid", 3), "invalid-worker-output");
            Throws(() => Runner.Run(exe, "--fixture-worker wrongschema", 3), "invalid-worker-schema");
            Throws(() => Runner.Run(exe, "--fixture-worker exit", 3), "worker-failed-or-output-limit");
            var watch = Stopwatch.StartNew(); var timeout = Runner.Run(exe, "--fixture-worker wait", 1);
            Check((string)timeout["status"] == "timed-out" && (bool)timeout["worker_exit_observed"] && watch.ElapsedMilliseconds < 6000, "bounded timeout and terminated worker"); ++cases;
            foreach (string path in new[] { @"\\.\PhysicalDrive0", @"\\?\hid#vid_03f0&pid_d507", "CON.json", "LPT1.json", "report.txt", "report.json:stream" })
                Throws(() => Data.OutputPath(path), "output-must-be-an-ordinary-json-file");
            string file = Path.Combine(Path.GetTempPath(), "aspex-contract-" + System.Guid.NewGuid().ToString("N") + ".json");
            byte[] original = Encoding.UTF8.GetBytes("retain existing report");
            File.WriteAllBytes(file, original);
            TextWriter errors = Console.Error;
            try { Console.SetError(TextWriter.Null); Check(Program.Main(new[] { "--out", file, "--no-pause" }) == 2 && File.ReadAllBytes(file).SequenceEqual(original), "existing report not overwritten"); ++cases; }
            finally { Console.SetError(errors); File.Delete(file); }
        }
        private static void Package()
        {
            string directory = Path.Combine(Path.GetTempPath(), "aspex-kit-" + System.Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(directory);
            try
            {
                Check(Data.CheckPackage(directory) == "not-packaged", "source-only self-check"); ++cases;
                string[] members = { "Aspex.HidMetadataV2.exe", "Aspex.HidMetadataV2.exe.config", "README.md", "run-metadata.cmd", "build.cmd", "MetadataV2.cs", "ValueCaps.cs", "MetadataV2.csproj", "app.manifest", "LICENSE" };
                var hashes = new Dictionary<string, object>();
                foreach (string name in members)
                { byte[] bytes = Encoding.UTF8.GetBytes(name); File.WriteAllBytes(Path.Combine(directory, name), bytes); hashes[name] = Data.Hash(bytes); }
                var manifest = Data.Map("schema", "aspex.hid-metadata-csharp-v2-kit.v1", "sha256", hashes);
                string path = Path.Combine(directory, "kit.json"); File.WriteAllText(path, Data.Serializer().Serialize(manifest));
                Check(Data.CheckPackage(directory) == "passed", "complete package hashes"); ++cases;
                File.AppendAllText(Path.Combine(directory, "MetadataV2.cs"), "changed");
                Throws(() => Data.CheckPackage(directory), "package-integrity-mismatch");
                hashes["../outside"] = "untrusted"; File.WriteAllText(path, Data.Serializer().Serialize(manifest));
                Throws(() => Data.CheckPackage(directory), "invalid-package-members");
                manifest["schema"] = "wrong"; File.WriteAllText(path, Data.Serializer().Serialize(manifest));
                Throws(() => Data.CheckPackage(directory), "invalid-package-manifest");
            }
            finally { Directory.Delete(directory, true); }
        }
        private static int Fixture(string name)
        {
            if (name == "wait") { Thread.Sleep(120000); return 0; }
            if (name == "exit") return 7;
            if (name == "overflow" || name == "stderr")
            { (name == "stderr" ? Console.Error : Console.Out).Write(new string('x', Data.MaxWorkerBytes + 1)); return 0; }
            if (name == "invalid") { Console.Write("not-json"); return 0; }
            if (name == "wrongschema") { Console.Write("{\"schema\":2}"); return 0; }
            Console.Write(Data.Serializer().Serialize(Data.Map("schema", Data.Schema, "status", "complete"))); return 0;
        }
        internal static int Main(string[] args)
        {
            if (args.Length == 2 && args[0] == "--fixture-worker") return Fixture(args[1]);
            try
            {
                if (args.Length == 2 && args[0] == "--sdk-fixture")
                {
                    SdkFixture(args[1]);
                    Console.WriteLine(Data.Serializer().Serialize(Data.Map("status", "passed", "assertions", checks, "sdk_value_fixture_decoded", true, "native_device_calls", 0)));
                    return 0;
                }
                Metadata(); NativeBoundaries(); ValueContracts(); Reports(); Processes(); Package();
                Console.WriteLine(Data.Serializer().Serialize(Data.Map("status", "passed", "cases", cases, "assertions", checks,
                    "layout", Data.Layout(), "native_device_calls", 0, "physical_device_test", false, "framework", Environment.Version.ToString())));
                return 0;
            }
            catch (Exception error) { Console.Error.WriteLine(error.ToString()); return 1; }
        }
    }
}
