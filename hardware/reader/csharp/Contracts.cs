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

namespace Aspex.Preflight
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
            string[] expected = { "GetLastError", "CreateFileW", "CloseHandle", "HidD_GetHidGuid", "HidD_GetAttributes", "HidD_GetPreparsedData", "HidD_FreePreparsedData", "HidP_GetCaps", "SetupDiGetClassDevsW", "SetupDiEnumDeviceInterfaces", "SetupDiGetDeviceInterfaceDetailW", "SetupDiDestroyDeviceInfoList" };
            Check(names.SequenceEqual(expected.OrderBy(n => n)), "exact twelve imports");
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
                if (method.Name == "HidP_GetCaps") Check(method.ReturnType == typeof(int), "NTSTATUS width");
                if (method.Name.EndsWith("W", StringComparison.Ordinal)) Check(attribute.CharSet == CharSet.Unicode, "explicit UTF-16 API");
                if (method.Name != "GetLastError" && method.Name != "HidD_GetHidGuid" && method.Name != "HidP_GetCaps")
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
                string[] members = { "Aspex.HidPreflight.exe", "Aspex.HidPreflight.exe.config", "README.md", "run-preflight.cmd", "build.cmd", "Preflight.cs", "Preflight.csproj", "app.manifest", "LICENSE" };
                var hashes = new Dictionary<string, object>();
                foreach (string name in members)
                { byte[] bytes = Encoding.UTF8.GetBytes(name); File.WriteAllBytes(Path.Combine(directory, name), bytes); hashes[name] = Data.Hash(bytes); }
                var manifest = Data.Map("schema", "aspex.hid-preflight-csharp-kit.v1", "sha256", hashes);
                string path = Path.Combine(directory, "kit.json"); File.WriteAllText(path, Data.Serializer().Serialize(manifest));
                Check(Data.CheckPackage(directory) == "passed", "complete package hashes"); ++cases;
                File.AppendAllText(Path.Combine(directory, "Preflight.cs"), "changed");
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
                Metadata(); NativeBoundaries(); Reports(); Processes(); Package();
                Console.WriteLine(Data.Serializer().Serialize(Data.Map("status", "passed", "cases", cases, "assertions", checks,
                    "layout", Data.Layout(), "native_device_calls", 0, "physical_device_test", false, "framework", Environment.Version.ToString())));
                return 0;
            }
            catch (Exception error) { Console.Error.WriteLine(error.ToString()); return 1; }
        }
    }
}
