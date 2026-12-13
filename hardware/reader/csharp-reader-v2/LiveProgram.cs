// MIT. Explicit interactive Windows entry; no device transfer occurs on startup.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
internal static class LiveProgram
{
    private static int cancel;
    internal static void RequireInfoMode(string mode)
    {
        RequireMode(mode, false);
    }
    internal static void RequireMode(string mode, bool backup)
    {
        if (mode != "inspect" && mode != (backup ? "backup" : "info"))
            throw new IOException(backup ? "This backup candidate accepts only inspect or backup"
                                         : "This INFO-only candidate accepts only inspect or info");
    }
    private static void Log(Dictionary<string, object> value)
    {
        value["utc"] = DateTime.UtcNow.ToString("o");
        Console.WriteLine(Data.Serializer().Serialize(value));
        Console.Out.Flush();
    }
    private static uint Tag()
    {
        byte[] b = new byte[4];
        using (RandomNumberGenerator random = RandomNumberGenerator.Create()) random.GetBytes(b);
        uint tag = Wire.Get(b, 0);
        return tag == 0 ? 1u : tag;
    }
    private static int Worker(bool backup)
    {
        try
        {
            WorkerText.Bind();
            int inJob;
            if (SupervisorNative.IsProcessInJob(Process.GetCurrentProcess().Handle, IntPtr.Zero,
                                                out inJob) == 0 ||
                inJob == 0)
                throw new IOException("The native worker requires its supervising job");
            string line = Console.ReadLine();
            if (line == null || line.Length > 8192)
                throw new IOException("Missing bounded parent handshake");
            var request = Data.Serializer().DeserializeObject(line) as Dictionary<string, object>;
            if (request == null ||
                !Object.Equals(request["schema"], "aspex.reader-v2.reviewed-attempt.v1"))
                throw new IOException("Unrecognized parent request");
            string mode = (string)request["mode"];
            RequireMode(mode, backup); // Before payload loading, enumeration or any HID operation.
            string cancelName = (string)request["cancel_event"];
            if (!System.Text.RegularExpressions.Regex.IsMatch(
                    cancelName, @"^Local\\Aspex\.ReaderV2\.[0-9a-f]{32}$"))
                throw new IOException("Invalid cancellation event");
            using (EventWaitHandle stop = EventWaitHandle.OpenExisting(
                       cancelName, System.Security.AccessControl.EventWaitHandleRights.Synchronize))
            {
                Acquisition.CheckCancelled(() => stop.WaitOne(0));
                PinnedReader release = PinnedReader.Load();
                Log(Data.Map("event", "worker-start", "mode", mode, "release", release.Record()));
                if (mode == "inspect")
                {
                    ReaderEndpoint rom = DevicePath.RequireRom(DevicePath.Inventory(null, Log));
                    Descriptor descriptor = new WindowsDescriptors(new WindowsNative())
                                                .Describe(rom.Path, rom.Identity);
                    DescriptorLog.Write("rom-inspection", descriptor, Log);
                    RomProfile.Require(descriptor);
                    Log(Data.Map("event", "result", "status", "rom-inspected-no-commands",
                                 "path_sha256", ReaderWorkflow.PathHash(rom.Path),
                                 "usb_port_sha256", rom.Port, "input_api_capacity", 65,
                                 "output_api_capacity", 49, "wire_bytes", null,
                                 "port_scheme", DevicePath.PortScheme));
                    return 0;
                }
                var result = new ReaderWorkflow().Run(
                    new WindowsReaderPlatform(Log), release, (string)request["path_sha256"],
                    (string)request["usb_port_sha256"], backup,
                    backup ? (string)request["output_directory"] : null, Tag(), () => stop.WaitOne(0),
                    Log, new MonotonicClock());
                Log(Data.Map("event", "result", "status", result["status"], "complete_raw_nand",
                             result["complete_raw_nand"], "recovery_verified", false));
                return 0;
            }
        }
        catch (Exception error)
        {
            Log(Data.Map("event", "failure", "type", error.GetType().FullName, "message",
                         error.Message, "hresult", error.HResult, "retry_attempted", false));
            return 1;
        }
    }
    private static Dictionary<string, object> Request(string mode)
    {
        return Data.Map("schema", "aspex.reader-v2.reviewed-attempt.v1", "mode", mode);
    }
    internal static int Main(string[] args)
    {
        return Run(args, false);
    }
    internal static int Run(string[] args, bool backup)
    {
#if READER_BOOT_CONFIG
        if (backup)
            throw new InvalidOperationException("Boot configuration candidate has no backup entry");
#endif
        if (args.Length == 2 && args[0] == "--contract-child")
            return Contracts.ContractChild(args[1]);
        if (args.Length == 1 && args[0] == "--worker")
            return Worker(backup);
        if (args.Length == 1 && args[0] == "--self-check")
            return Program.Main(args);
        if (args.Length == 1 && args[0] == "--release-check")
        {
            try
            {
                var record = PinnedReader.Load().Record();
                record["native_device_calls"] = 0;
                record["attempt_scope"] = backup ? "read-only-two-pass-and-stop" : "info-and-stop-only";
                record["backup_entry_available"] = backup;
                record["maximum_nand_page_reads"] = backup ? 2 * Wire.Pages : 0;
                record["total_attempt_deadline_ms"] =
                    backup ? WorkerSupervisor.BackupTotalMilliseconds : 120000;
                Console.WriteLine(Data.Serializer().Serialize(record));
                return 0;
            }
            catch (Exception error)
            {
                Console.Error.WriteLine(error.Message);
                return 1;
            }
        }
        if (args.Length != 0)
        {
            Console.Error.WriteLine("Double-click this program, or use --self-check. No " +
                                    "image/path/hash override is supported.");
            return 2;
        }
        string directory = null;
        int code = 1;
        try
        {
            if (Environment.OSVersion.Platform != PlatformID.Win32NT)
                throw new PlatformNotSupportedException();
            Console.OutputEncoding = new UTF8Encoding(false);
            Console.CancelKeyPress += (sender, eventArgs) =>
            {
                eventArgs.Cancel = true;
                Interlocked.Exchange(ref cancel, 1);
            };
            PinnedReader release = PinnedReader.Load();
            Console.WriteLine(backup ? "Aspex read-only NAND acquisition / NAND 只读双遍获取"
                                     : "Aspex SRAM reader INFO trial / SRAM reader 信息试验");
            Console.WriteLine("Reader build: " + release.Build +
                              "  SB SHA-256: " + release.Image.Sha256);
            Console.WriteLine("This is a first-device validation candidate. Windows API and host " +
                              "contracts are distinct from physical acceptance.");
            Console.WriteLine(backup
                ? "本候选单次加载 SRAM，核对 INFO，完整读取 NAND 两遍并确认 STOP。" +
                  "完整保存每页原始 2112 字节，不解交错、不纠错、不跳过坏块、不编程或擦除 NAND。\n"
                : "这是仅 INFO/STOP 的实体试验候选工具，不读取 NAND " +
                  "页面。现有合同通过不代表 ROM、SRAM、NAND " + "或掉电恢复已实测。\n");
            Console.WriteLine(
                "Connect exactly one calculator already in the reviewed ROM mode. No " +
                "firmware updater or driver replacement is used.");
            Console.WriteLine(
                "仅连接一台已按审阅步骤进入 ROM " +
                "模式的计算器。当前只检查描述符，不下载代码。按 Enter 检查；Ctrl+C 取消。");
            Console.ReadLine();
            if (Volatile.Read(ref cancel) != 0)
                throw new OperationCanceledException();
            string parent = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "Aspex backups");
            Directory.CreateDirectory(parent);
            for (DirectoryInfo check = new DirectoryInfo(parent); check != null;
                 check = check.Parent)
                if ((check.Attributes & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("Output location traverses a reparse point; choose a " +
                                          "normal local Documents folder before any transfer");
            directory = Path.Combine(parent, DateTime.UtcNow.ToString("yyyyMMddTHHmmssfffZ") + "-" +
                                                 Guid.NewGuid().ToString("N").Substring(0, 8));
            if (Directory.Exists(directory) || File.Exists(directory))
                throw new IOException("Run directory already exists");
            Directory.CreateDirectory(directory);
            string nandOutput = backup ? Path.Combine(directory, "nand") : null;
            if (backup)
            {
                FileAcquisition.RequireOutput(nandOutput, Wire.Pages);
                Console.WriteLine("Output / 输出: " + nandOutput);
                Console.WriteLine("The two raw files require 264 MiB; keep at least 512 MiB free. / " +
                                  "两份原始文件共 264 MiB，开始前须至少有 512 MiB 可用空间。");
            }
            string executable = Assembly.GetExecutingAssembly().Location;
            File.WriteAllText(Path.Combine(directory, "release.json"),
                              Data.Serializer().Serialize(release.Record()),
                              new UTF8Encoding(false));
            using (var writer = new StreamWriter(
                       new FileStream(Path.Combine(directory, "run.jsonl"), FileMode.CreateNew,
                                      FileAccess.Write, FileShare.Read),
                       new UTF8Encoding(false)))
            {
                var inspection =
                    WorkerSupervisor.Run(executable, "--worker", Request("inspect"), writer,
                                         () => Volatile.Read(ref cancel) != 0, null, 30000);
                Console.WriteLine(
                    "ROM identity and physical USB port matched / ROM 身份与物理端口检查通过。");
                Console.WriteLine(backup
                    ? "This candidate reads all 65536 pages twice, compares both raw files, then acknowledges STOP. / " +
                      "本候选完整读取 65536 页两遍，对比全部原始数据并确认 STOP。"
                    : "This candidate only loads SRAM, checks INFO and acknowledges STOP. / " +
                      "本候选仅加载 SRAM、核对 INFO、确认 STOP；没有备份入口。");
                Console.WriteLine(
                    "The next step sends the embedded SRAM-only LOAD/JUMP image once. NAND " +
                    "program/erase is absent.");
                Console.WriteLine("下一步将单次下载内嵌 SRAM 程序；不写 NAND。ROM/SRAM " +
                                  "实体验收尚未完成。中断或失败后不自动重试。");
                Console.WriteLine(
                    "After STOP or failure, unplug USB, keep batteries removed until fully " +
                    "off, then restore batteries and start normally.");
                Console.WriteLine(
                    "结束或失败后拔下 " +
                    "USB，保持电池取出直到完全断电，再装回电池正常开机；此恢复路径仍需实体确认。");
                string expected = backup ? "READ NAND TWICE" : "LOAD SRAM INFO";
                Console.Write("Type " + expected + " to proceed / 输入该短语继续: ");
                if (Console.ReadLine() != expected || Volatile.Read(ref cancel) != 0)
                    throw new OperationCanceledException();
                var request = Request(backup ? "backup" : "info");
                request["path_sha256"] = inspection["path_sha256"];
                request["usb_port_sha256"] = inspection["usb_port_sha256"];
                if (backup)
                    request["output_directory"] = nandOutput;
                Console.WriteLine(
                    "One attempt in progress. Ctrl+C cancels; do not unplug during a " +
                    "successful read. / 单次执行中，Ctrl+C 取消。");
                Dictionary<string, object> result;
                using (var display = backup
                    ? new LiveProgress(Console.Out, new MonotonicClock(),
                                       !Console.IsOutputRedirected, true)
                    : null)
                {
                    if (backup)
                        Console.WriteLine("Live progress: pass, pages, pass %, average pages/s, elapsed. / " +
                                          "实时进度：遍数、页数、本遍百分比、平均页速和读取耗时。");
                    result = WorkerSupervisor.Run(
                        executable, "--worker", request, writer, () => Volatile.Read(ref cancel) != 0,
                        record =>
                        {
                            string kind = (string)record["event"];
                            if (display != null)
                                display.Observe(record);
                            if (kind == "rom-status-accepted" || kind == "reader-reenumerated" ||
                                kind == "reader-info-accepted")
                            {
                                string message = kind == "rom-status-accepted"
                                        ? "ROM status accepted / ROM 接收状态通过"
                                    : kind == "reader-reenumerated"
                                        ? "SRAM reader connected / SRAM reader 已连接"
                                        : "Reader identity verified / reader 身份与 NAND 信息已核对";
                                if (display != null)
                                    display.Message(message);
                                else
                                    Console.WriteLine(message);
                            }
                        },
                        backup ? WorkerSupervisor.BackupTotalMilliseconds : 120000);
                }
                Console.WriteLine("Result / 结果: " + result["status"]);
                code = 0;
            }
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("Stopped / 已停止: " + error.Message +
                                    ("\nNo retry was made. Preserve the complete run directory. " +
                                     "/ 未重试，请保留完整记录目录。"));
            if (directory != null)
            {
                try
                {
                    File.WriteAllText(Path.Combine(directory, "failure.txt"), error.ToString(),
                                      new UTF8Encoding(false));
                }
                catch (IOException)
                {
                }
                catch (UnauthorizedAccessException)
                {
                }
            }
        }
        Console.WriteLine(
            "STOP does not reboot or resume the original OS. / STOP 不会自动重启或恢复原厂系统。");
        Console.WriteLine("Disconnect USB and fully remove power before restoring batteries and " +
                          "starting normally. Do not run this attempt again automatically.");
        Console.WriteLine(
            "拔下 USB 并完全断电，再装回电池正常开机。不要自动再次执行。\nRun / 记录: " +
            (directory ?? "none"));
        Console.WriteLine("Press Enter to close / 按 Enter 关闭。");
        Console.ReadLine();
        return code;
    }
}
}
