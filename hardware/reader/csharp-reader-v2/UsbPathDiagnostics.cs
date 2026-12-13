// MIT. Separately compiled metadata/device-tree entry: no ROM/feature transport or payload.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Text.RegularExpressions;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
internal static class UsbPathDiagnostics
{
    internal const string Schema = "aspex.usb-path-diagnostics.v1";
    private static int cancel;
    private static void Log(Dictionary<string, object> record)
    {
        record["utc"] = DateTime.UtcNow.ToString("o");
        Console.WriteLine(Data.Serializer().Serialize(record));
        Console.Out.Flush();
    }
    internal static Dictionary<string, object> Scope()
    {
        return Data.Map("schema", Schema, "handle_desired_access", 0,
            "input_reports", 0, "output_reports", 0, "feature_reports", 0,
            "rom_commands", 0, "code_downloads", 0, "nand_page_reads", 0,
            "transport_authorized", false, "physical_device_acceptance", false,
            "port_scheme", DevicePath.PortScheme);
    }
    internal static Dictionary<string, object> Collect(IBackend backend,
        Func<string, uint, Action<Dictionary<string, object>>, string> location,
        Func<bool> cancelled, Action<Dictionary<string, object>> log)
    {
        Inventory inventory = backend.Inventory();
        if (inventory.Paths.Count > Data.MaxMatches || inventory.Examined > Data.MaxInterfaces)
            throw new IOException("HID inventory exceeds diagnostic bounds");
        log(Data.Map("event", "inventory", "interfaces_examined", inventory.Examined,
                     "matching_interfaces", inventory.Paths.Count));
        bool complete = true;
        foreach (string path in inventory.Paths)
        {
            if (cancelled != null && cancelled())
                throw new OperationCanceledException();
            uint identity = Data.Identity(path);
            if (identity == 0)
                throw new IOException("Unrecognized diagnostic interface");
            string hash = Data.Hash(Encoding.Unicode.GetBytes(path.ToLowerInvariant()));
            Action<Dictionary<string, object>> deviceLog = record =>
            {
                record["path_sha256"] = hash;
                log(record);
            };
            deviceLog(Data.Map("event", "device", "vid", identity >> 16,
                               "pid", identity & 65535));
            try
            {
                string port = location(path, identity, deviceLog);
                deviceLog(Data.Map("event", "usb-port", "status", "available",
                                   "usb_port_sha256", port));
            }
            catch (Exception error)
            {
                if (!(error is IOException) && !(error is ArgumentException))
                    throw;
                complete = false;
                deviceLog(Data.Map("event", "usb-port", "status", "unavailable",
                    "error_type", error.GetType().Name, "message", error.Message));
            }
            // A location failure must not discard independently available metadata.
            if (cancelled != null && cancelled())
                throw new OperationCanceledException();
            try
            {
                Descriptor descriptor = backend.Describe(path, identity);
                DescriptorLog.Write("path-diagnostic", descriptor, deviceLog);
                if (!descriptor.ValuesComplete)
                    complete = false;
            }
            catch (InspectionError error)
            {
                complete = false;
                deviceLog(Data.Map("event", "hid-inspection-error", "error", error.Record()));
            }
        }
        var result = Scope();
        result["event"] = "result";
        result["status"] = complete ? "complete" : "partial";
        result["matching_interfaces"] = inventory.Paths.Count;
        return result;
    }
    private static int Worker()
    {
        try
        {
            WorkerText.Bind();
            int inJob;
            if (SupervisorNative.IsProcessInJob(Process.GetCurrentProcess().Handle, IntPtr.Zero,
                                                out inJob) == 0 || inJob == 0)
                throw new IOException("Diagnostic worker requires its supervising job");
            string line = Console.ReadLine();
            if (line == null || line.Length > 8192)
                throw new IOException("Missing bounded diagnostic handshake");
            var request = Data.Serializer().DeserializeObject(line) as Dictionary<string, object>;
            if (request == null || !request.ContainsKey("schema") ||
                !Object.Equals(request["schema"], Schema) || !request.ContainsKey("mode") ||
                !Object.Equals(request["mode"], "inspect") || !request.ContainsKey("cancel_event"))
                throw new IOException("Only the read-only path diagnostic is available");
            string cancelName = request["cancel_event"] as string;
            if (cancelName == null || !Regex.IsMatch(cancelName,
                    @"^Local\\Aspex\.ReaderV2\.[0-9a-f]{32}$", RegexOptions.CultureInvariant))
                throw new IOException("Invalid diagnostic cancellation event");
            using (EventWaitHandle stop = EventWaitHandle.OpenExisting(cancelName,
                       System.Security.AccessControl.EventWaitHandleRights.Synchronize))
            {
                if (stop.WaitOne(0)) throw new OperationCanceledException();
                Data.CheckLayout();
                var start = Scope(); start["event"] = "diagnostic-start";
                start["os_release"] = Environment.OSVersion.Version.ToString();
                start["pointer_bits"] = IntPtr.Size * 8;
                start["dotnet"] = Environment.Version.ToString();
                Log(start);
                Log(Collect(new WindowsDescriptors(new WindowsNative()),
                    (path, identity, log) => DevicePath.Port(path, identity, log, true),
                    () => stop.WaitOne(0), Log));
                return 0;
            }
        }
        catch (Exception error)
        {
            Log(Data.Map("event", "failure", "type", error.GetType().Name,
                "message", error.Message, "retry_attempted", false));
            return 1;
        }
    }
    internal static Dictionary<string, object> SelfCheck()
    {
        Data.CheckLayout();
        Assembly assembly = Assembly.GetExecutingAssembly();
        foreach (string forbidden in new[] { "RomNative", "FeatureNative", "WindowsRom",
            "WindowsFeatures", "PinnedReader", "ReaderWorkflow", "Session", "Wire" })
            if (assembly.GetType("Aspex.ReaderV2." + forbidden) != null)
                throw new IOException("Diagnostic executable contains transport code: " + forbidden);
        if (assembly.GetManifestResourceNames().Length != 0)
            throw new IOException("Diagnostic executable must contain no embedded payload");
        var result = Scope();
        result["status"] = "passed";
        result["assertions"] = DevicePathContracts.Run();
        result["diagnostic_assertions"] = UsbPathDiagnosticContracts.Run();
        result["native_device_calls"] = 0;
        result["transport_types_absent"] = true;
        result["embedded_resources"] = 0;
        return result;
    }
    internal static int Main(string[] args)
    {
        bool pause = args.Length == 0;
        try
        {
            if (args.Length == 1 && args[0] == "--worker") return Worker();
            if (args.Length == 1 && args[0] == "--self-check")
            {
                Console.WriteLine(Data.Serializer().Serialize(SelfCheck()));
                return 0;
            }
            if (args.Length != 0 && !(args.Length == 1 && args[0] == "--no-pause"))
                throw new IOException("Use --self-check or --no-pause; no transport mode exists");
            if (Environment.OSVersion.Platform != PlatformID.Win32NT)
                throw new PlatformNotSupportedException("Windows is required for metadata inspection");
            Console.OutputEncoding = new UTF8Encoding(false);
            Console.CancelKeyPress += (sender, value) =>
            {
                value.Cancel = true; Interlocked.Exchange(ref cancel, 1);
            };
            Console.WriteLine("Aspex USB path diagnostic / USB 端口只读诊断");
            Console.WriteLine("Only Windows metadata is read; no ROM, SRAM or NAND commands exist in this tool.");
            Console.WriteLine("仅读取 Windows 元数据；报告包含本机 USB 拓扑原值，不包含设备序列号或接口路径原值。");
            string parent = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),
                                         "Aspex diagnostics");
            Directory.CreateDirectory(parent);
            for (DirectoryInfo check = new DirectoryInfo(parent); check != null; check = check.Parent)
                if ((check.Attributes & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("Diagnostic output traverses a reparse point");
            string path = Path.Combine(parent, "usb-path-" +
                DateTime.UtcNow.ToString("yyyyMMddTHHmmssfffZ") + "-" +
                Guid.NewGuid().ToString("N").Substring(0, 8) + ".jsonl");
            Console.WriteLine("Report / 报告: " + path);
            using (var stream = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.Read))
            using (var writer = new StreamWriter(stream, new UTF8Encoding(false)))
            {
                try
                {
                    var result = WorkerSupervisor.Run(Assembly.GetExecutingAssembly().Location,
                        "--worker", Data.Map("schema", Schema, "mode", "inspect"), writer,
                        () => Volatile.Read(ref cancel) != 0, null, 30000);
                    Console.WriteLine("Status / 状态: " + result["status"]);
                    return Object.Equals(result["status"], "complete") ? 0 : 2;
                }
                catch (Exception error)
                {
                    writer.WriteLine(Data.Serializer().Serialize(Data.Map("event", "parent-failure",
                        "type", error.GetType().Name, "message", error.Message,
                        "retry_attempted", false)));
                    throw;
                }
                finally { writer.Flush(); stream.Flush(true); }
            }
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("Diagnostic stopped / 诊断停止: " + error.Message);
            return 1;
        }
        finally
        {
            if (pause && !Console.IsInputRedirected)
            {
                Console.WriteLine("Retain the report. Press Enter to close. / 保留报告，按 Enter 关闭。");
                Console.ReadLine();
            }
        }
    }
}
}
