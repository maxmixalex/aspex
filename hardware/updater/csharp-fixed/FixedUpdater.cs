// MIT. Private fixed original-updater launcher; the Reader image contract is unchanged.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using Aspex.MetadataV2;
using Aspex.ReaderV2;

namespace Aspex.FixedUpdater
{
internal sealed class FixedUpdaterImage
{
    internal const int Bytes = 176992;
    internal const string Digest = "471915a767d1cbe4f9c1f0f919fef84984862eeb3568094c3173d09280c062b2";
#if ASPEX_FIXED_UPDATER_OFFLINE
    // Separate CI-only executable: its Main rejects every device/worker entry.
    internal const string PayloadDigest = "b51fec21e223ef11860cf78702a9dd27508b14929a3ab4796942a548316dea1e";
#else
    internal const string PayloadDigest = Digest;
#endif
    private readonly byte[] bytes;
    private FixedUpdaterImage(byte[] owned) { bytes = owned; }
    internal static FixedUpdaterImage Require(byte[] supplied)
    {
        if (supplied == null || supplied.Length != Bytes)
            throw new IOException("The fixed original updater length differs");
        byte[] owned = (byte[])supplied.Clone();
        if (Data.Hash(owned) != PayloadDigest)
            throw new IOException("The fixed original updater SHA-256 differs");
        return new FixedUpdaterImage(owned);
    }
    internal static FixedUpdaterImage Load()
    {
#if ASPEX_FIXED_UPDATER_OFFLINE
        return Require(new byte[Bytes]);
#else
        string path = Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location),
                                   "original-updater.sb");
        for (FileSystemInfo check = new FileInfo(path); check != null;
             check = check is FileInfo ? ((FileInfo)check).Directory : ((DirectoryInfo)check).Parent)
            if ((check.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new IOException("Fixed updater path traverses a reparse point");
        using (var input = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            if (input.Length != Bytes) throw new IOException("The fixed original updater length differs");
            byte[] bytes = new byte[Bytes];
            int offset = 0;
            while (offset != bytes.Length)
            {
                int count = input.Read(bytes, offset, bytes.Length - offset);
                if (count == 0) throw new EndOfStreamException();
                offset += count;
            }
            if (input.ReadByte() != -1) throw new IOException("Unexpected updater file tail");
            return Require(bytes);
        }
#endif
    }
    internal byte[] Command(uint tag)
    {
        if (tag == 0) throw new ArgumentException("A nonzero ROM tag is required");
        byte[] result = new byte[RomWire.CommandBytes];
        result[0] = 1;
        Wire.Put(result, 1, 0x43544c42);
        Wire.Put(result, 5, tag);
        Wire.Put(result, 9, Bytes);
        result[16] = 2;
        for (int i = 0; i < 4; ++i) result[17 + i] = (byte)((uint)Bytes >> (24 - 8 * i));
        return result;
    }
    internal byte[] Chunk(int offset)
    {
        if (offset < 0 || offset >= Bytes || offset % 48 != 0)
            throw new ArgumentOutOfRangeException("offset");
        byte[] result = new byte[RomWire.DataBytes];
        result[0] = 2;
        Buffer.BlockCopy(bytes, offset, result, 1, Math.Min(48, Bytes - offset));
        return result;
    }
}

internal sealed class FixedUpdaterTransfer
{
    private bool attempted;
    internal void Run(IRomReports transport, FixedUpdaterImage image, uint tag,
                      Func<bool> cancelled, Action<Dictionary<string, object>> log)
    {
        if (transport == null || image == null || tag == 0 || log == null)
            throw new ArgumentException("A fixed image, transport, tag and log are required");
        if (attempted) throw new InvalidOperationException("An updater attempt cannot be retried");
        attempted = true;
        Acquisition.CheckCancelled(cancelled);
        log(Data.Map("event", "rom-command", "sb_bytes", FixedUpdaterImage.Bytes,
                     "sb_sha256", FixedUpdaterImage.Digest, "tag", tag));
        transport.Output(image.Command(tag));
        for (int offset = 0; offset < FixedUpdaterImage.Bytes; offset += 48)
        {
            Acquisition.CheckCancelled(cancelled);
            transport.Output(image.Chunk(offset));
            log(Data.Map("event", "rom-data", "offset", offset, "api_buffer_bytes", 49));
        }
        Acquisition.CheckCancelled(cancelled);
        log(Data.Map("event", "rom-status-wait", "api_buffer_bytes", 65));
        RomStatus status = transport.Status();
        if (status == null || status.Buffer == null || status.Buffer.Length > 65)
            throw new IOException("Missing or oversized ROM status");
        RomWire.RequireStatus(status.Buffer, status.CompletedBytes, tag);
        Acquisition.CheckCancelled(cancelled);
        log(Data.Map("event", "rom-status-accepted", "tag", tag,
                     "completed_bytes", status.CompletedBytes, "api_buffer_hex", Wire.Hex(status.Buffer)));
    }
}

internal static class FixedUpdaterProgram
{
    private const string RequestSchema = "aspex.fixed-stock-updater-request.v1";
#if !ASPEX_FIXED_UPDATER_OFFLINE
    private static int cancelled;
#endif
    private static void Log(Dictionary<string, object> value)
    {
        value["utc"] = DateTime.UtcNow.ToString("o");
        Console.WriteLine(Data.Serializer().Serialize(value));
        Console.Out.Flush();
    }
    private static uint Tag()
    {
        byte[] bytes = new byte[4];
        using (RandomNumberGenerator random = RandomNumberGenerator.Create()) random.GetBytes(bytes);
        uint tag = Wire.Get(bytes, 0);
        return tag == 0 ? 1u : tag;
    }
    internal static void RequireRequest(Dictionary<string, object> request)
    {
        if (request == null || !request.ContainsKey("schema") ||
            !Object.Equals(request["schema"], RequestSchema) || !request.ContainsKey("mode") ||
            !request.ContainsKey("cancel_event")) throw new IOException("Unrecognized parent request");
        string mode = request["mode"] as string;
        if (mode != "inspect" && mode != "load-fixed") throw new IOException("Unsupported mode");
        if (request.Count != (mode == "inspect" ? 3 : 5)) throw new IOException("Unexpected request fields");
        string cancelName = request["cancel_event"] as string;
        if (cancelName == null || !Regex.IsMatch(cancelName, @"\ALocal\\Aspex\.ReaderV2\.[0-9a-f]{32}\z"))
            throw new IOException("Invalid cancellation event");
        if (mode == "load-fixed")
            foreach (string name in new string[] { "path_sha256", "usb_port_sha256" })
                if (!request.ContainsKey(name) || !(request[name] is string) ||
                    !Regex.IsMatch((string)request[name], @"\A[0-9a-f]{64}\z"))
                    throw new IOException("Missing exact inspected ROM identity");
    }
    private static int Worker()
    {
#if ASPEX_FIXED_UPDATER_OFFLINE
        throw new InvalidOperationException("Offline contracts contain no worker entry");
#else
        try
        {
            WorkerText.Bind();
            int owned;
            if (SupervisorNative.IsProcessInJob(Process.GetCurrentProcess().Handle, IntPtr.Zero,
                                                out owned) == 0 || owned == 0)
                throw new IOException("The worker requires its supervising job");
            string line = Console.ReadLine();
            if (line == null || line.Length > 8192) throw new IOException("Missing bounded handshake");
            var request = Data.Serializer().DeserializeObject(line) as Dictionary<string, object>;
            RequireRequest(request);
            FixedUpdaterImage image = FixedUpdaterImage.Load(); // Before any device operation.
            using (EventWaitHandle stop = EventWaitHandle.OpenExisting((string)request["cancel_event"],
                       System.Security.AccessControl.EventWaitHandleRights.Synchronize))
            {
                Acquisition.CheckCancelled(() => stop.WaitOne(0));
                ReaderEndpoint rom = DevicePath.RequireRom(DevicePath.Inventory(null, Log));
                Descriptor descriptor = new WindowsDescriptors(new WindowsNative()).Describe(rom.Path, rom.Identity);
                DescriptorLog.Write("rom-inspection", descriptor, Log);
                RomProfile.Require(descriptor);
                string path = ReaderWorkflow.PathHash(rom.Path);
                if ((string)request["mode"] == "inspect")
                {
                    Log(Data.Map("event", "result", "status", "rom-inspected-no-commands",
                        "path_sha256", path, "usb_port_sha256", rom.Port,
                        "port_scheme", DevicePath.PortScheme));
                    return 0;
                }
                if (path != (string)request["path_sha256"] || rom.Port != (string)request["usb_port_sha256"])
                    throw new IOException("ROM identity or physical port changed after inspection");
                using (IRomReports transport = WindowsRom.Open(rom.Path, Log))
                    new FixedUpdaterTransfer().Run(transport, image, Tag(), () => stop.WaitOne(0), Log);
                // Do not open the updater or send any SCSI CDB. Storage enumeration/read
                // belongs to the existing supervised inspector, which must match this port.
                Log(Data.Map("event", "result", "status", "rom-transfer-complete-awaiting-storage",
                    "rom_status_accepted", true, "path_sha256", path, "usb_port_sha256", rom.Port,
                    "port_scheme", DevicePath.PortScheme, "updater_cdbs_sent", 0));
                return 0;
            }
        }
        catch (Exception error)
        {
            Log(Data.Map("event", "failure", "type", error.GetType().FullName,
                         "message", error.Message, "retry_attempted", false));
            return 1;
        }
#endif
    }
    private static Dictionary<string, object> Request(string mode)
    { return Data.Map("schema", RequestSchema, "mode", mode); }
    private static void WriteNew(string path, object value)
    {
        byte[] bytes = new UTF8Encoding(false).GetBytes(Data.Serializer().Serialize(value) + "\n");
        using (var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.Read))
        { file.Write(bytes, 0, bytes.Length); file.Flush(true); }
    }
    internal static int Main(string[] args)
    {
#if ASPEX_FIXED_UPDATER_OFFLINE
        if (args.Length == 1 && args[0] == "--self-check") return FixedUpdaterContracts.Run();
        Console.Error.WriteLine("Offline contracts have no device entry");
        return 2;
#else
        if (args.Length == 1 && args[0] == "--worker") return Worker();
        if (args.Length == 1 && args[0] == "--self-check") return FixedUpdaterContracts.Run();
        if (args.Length == 1 && args[0] == "--release-check")
        {
            FixedUpdaterImage.Load();
            Console.WriteLine(Data.Serializer().Serialize(Data.Map("schema", "aspex.fixed-stock-updater-release.v1",
                "sb_sha256", FixedUpdaterImage.Digest, "sb_bytes", FixedUpdaterImage.Bytes,
                "native_device_calls", 0, "updater_cdbs_sent", 0, "physical_device_acceptance", false)));
            return 0;
        }
        if (args.Length != 0)
        { Console.Error.WriteLine("No payload, path, hash, address or device override is supported."); return 2; }
        string directory = null;
        try
        {
            if (Environment.OSVersion.Platform != PlatformID.Win32NT) throw new PlatformNotSupportedException();
            Console.OutputEncoding = new UTF8Encoding(false);
            Console.CancelKeyPress += (sender, value) => { value.Cancel = true; Interlocked.Exchange(ref cancelled, 1); };
            FixedUpdaterImage.Load();
            Console.WriteLine("Aspex fixed original updater loader / 固定原厂 updater 加载工具");
            Console.WriteLine("仅连接一台已进入 066f:3770 ROM 模式的计算器。Enter 检查描述符；Ctrl+C 取消。");
            Console.ReadLine();
            if (Volatile.Read(ref cancelled) != 0) throw new OperationCanceledException();
            string parent = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "Aspex updater inspection");
            Directory.CreateDirectory(parent);
            for (DirectoryInfo check = new DirectoryInfo(parent); check != null; check = check.Parent)
                if ((check.Attributes & FileAttributes.ReparsePoint) != 0) throw new IOException("Output path traverses a reparse point");
            directory = Path.Combine(parent, DateTime.UtcNow.ToString("yyyyMMddTHHmmssfffZ") + "-" + Guid.NewGuid().ToString("N"));
            if (Directory.Exists(directory) || File.Exists(directory)) throw new IOException("Run path already exists");
            Directory.CreateDirectory(directory);
            string executable = Assembly.GetExecutingAssembly().Location;
            string loaderHash = Data.Hash(File.ReadAllBytes(executable));
            string logPath = Path.Combine(directory, "run.jsonl");
            Dictionary<string, object> result;
            using (var writer = new StreamWriter(new FileStream(logPath, FileMode.CreateNew, FileAccess.Write, FileShare.Read), new UTF8Encoding(false)))
            {
                var inspected = WorkerSupervisor.Run(executable, "--worker", Request("inspect"), writer,
                    () => Volatile.Read(ref cancelled) != 0, null, 30000);
                Console.WriteLine("固定原厂 updater 将单次加载到 RAM。主机不发送任何 updater 读写 CDB。");
                Console.WriteLine("原厂 updater 启动本身可能维护 NAND；这不是零 NAND 写入承诺。失败不自动重试。");
                Console.WriteLine("完成后保持同一 USB 端口，使用检查工具选择本次 load-receipt.json。实际返回步骤须按已审阅说明执行。");
                Console.Write("Type LOAD FIXED UPDATER to continue / 输入该短语继续: ");
                if (Console.ReadLine() != "LOAD FIXED UPDATER" || Volatile.Read(ref cancelled) != 0)
                    throw new OperationCanceledException();
                var request = Request("load-fixed");
                request["path_sha256"] = inspected["path_sha256"];
                request["usb_port_sha256"] = inspected["usb_port_sha256"];
                result = WorkerSupervisor.Run(executable, "--worker", request, writer,
                    () => Volatile.Read(ref cancelled) != 0, null, 120000);
            }
            if (!Object.Equals(result["status"], "rom-transfer-complete-awaiting-storage") ||
                !Object.Equals(result["rom_status_accepted"], true) ||
                Data.Hash(File.ReadAllBytes(executable)) != loaderHash)
                throw new IOException("Loader identity or worker result changed");
            var receipt = Data.Map("schema", "aspex.fixed-stock-updater-load.v1",
                "status", "rom-transfer-complete-awaiting-storage", "sb_sha256", FixedUpdaterImage.Digest,
                "sb_bytes", FixedUpdaterImage.Bytes, "loader_sha256", loaderHash,
                "rom_path_sha256", result["path_sha256"], "usb_port_sha256", result["usb_port_sha256"],
                "port_scheme", DevicePath.PortScheme, "rom_status_accepted", true,
                "worker_exit_observed", true, "worker_exit_code", 0, "updater_cdbs_sent", 0,
                "retry_attempted", false, "log_sha256", Data.Hash(File.ReadAllBytes(logPath)),
                "stock_updater_may_maintain_nand", true, "physical_device_acceptance", false,
                "utc", DateTime.UtcNow.ToString("o"));
            WriteNew(Path.Combine(directory, "load-receipt.json"), receipt);
            Console.WriteLine("ROM transfer complete; updater storage identity still requires checking. / ROM 传输完成，尚需检查同端口 updater 存储身份。");
            Console.WriteLine(Path.Combine(directory, "load-receipt.json"));
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("Stopped; no retry. Preserve the run directory. / 已停止，未重试：" + error.Message);
            if (directory != null)
                try { WriteNew(Path.Combine(directory, "failure.json"), Data.Map("error", error.ToString(), "retry_attempted", false)); }
                catch (IOException) { }
            return 1;
        }
#endif
    }
}
}
