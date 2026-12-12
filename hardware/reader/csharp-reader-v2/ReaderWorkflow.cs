// MIT. ROM -> exact reader -> INFO or two-pass acquisition. No retry or arbitrary image mode.
using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Threading;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
internal sealed class PinnedReader
{
    internal readonly SramImage Image;
    internal readonly string Build, BinarySha;
    internal readonly uint BssStart, BssEnd;
    internal PinnedReader(SramImage image, string build, string binarySha, uint bssStart,
                          uint bssEnd)
    {
        Image = image;
        Build = Wire.Hex(Wire.Unhex(build, 16));
        BinarySha = Wire.Hex(Wire.Unhex(binarySha, 32));
        BssStart = bssStart;
        BssEnd = bssEnd;
    }
    private static byte[] Resource(string name, int maximum)
    {
        using (Stream input = Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
        {
            if (input == null || input.Length <= 0 || input.Length > maximum)
                throw new IOException("Missing bounded release resource: " + name);
            byte[] bytes = new byte[(int)input.Length];
            int offset = 0;
            while (offset < bytes.Length)
            {
                int n = input.Read(bytes, offset, bytes.Length - offset);
                if (n == 0)
                    throw new EndOfStreamException();
                offset += n;
            }
            return bytes;
        }
    }
    internal static PinnedReader Load()
    {
#if READER_IMAGE
        byte[] binary = Resource("Aspex.ReaderV2.Binary", SramImage.MaximumBinaryBytes);
        byte[] sb = Resource("Aspex.ReaderV2.SB", SramImage.MaximumImageBytes);
        SramImage image = SramImage.Require(sb, binary, ReaderImagePin.BssStart,
                                            ReaderImagePin.BssEnd, SramImage.StackBottom,
                                            ReaderImagePin.BinarySha, ReaderImagePin.SbSha);
        return new PinnedReader(image, ReaderImagePin.Build, ReaderImagePin.BinarySha,
                                ReaderImagePin.BssStart, ReaderImagePin.BssEnd);
#else
        throw new InvalidOperationException(
            "This offline build contains no reader image or live-device capability");
#endif
    }
    internal Dictionary<string, object> Record()
    {
        return Data.Map("reader_build_id", Build, "binary_sha256", BinarySha, "sb_sha256",
                        Image.Sha256, "sb_bytes", Image.Length, "bss_start", BssStart, "bss_end",
                        BssEnd, "load_address", SramImage.Start, "entry", SramImage.Start,
                        "stack_bottom", SramImage.StackBottom, "stack_bytes", 8192,
                        "info_payload_bytes", Wire.InfoBytes);
    }
}
internal interface IReaderPlatform
{
    List<ReaderEndpoint> Inventory();
    IRomReports OpenRom(ReaderEndpoint endpoint);
    IFeatureReports OpenReader(ReaderEndpoint endpoint);
    void Sleep(int milliseconds);
}
internal sealed class WindowsReaderPlatform : IReaderPlatform
{
    private readonly Action<Dictionary<string, object>> log;
    private ReaderEndpoint departing;
    internal WindowsReaderPlatform(Action<Dictionary<string, object>> logger)
    {
        log = logger;
    }
    public List<ReaderEndpoint> Inventory()
    {
        return DevicePath.Inventory(departing, log);
    }
    public IRomReports OpenRom(ReaderEndpoint endpoint)
    {
        IRomReports result = WindowsRom.Open(endpoint.Path, log);
        departing = endpoint;
        return result;
    }
    public IFeatureReports OpenReader(ReaderEndpoint endpoint)
    {
        return WindowsFeatures.OpenInReviewedWorker(endpoint.Path, log);
    }
    public void Sleep(int milliseconds)
    {
        Thread.Sleep(milliseconds);
    }
}
internal sealed class ReaderWorkflow
{
    private bool attempted;
    internal static string PathHash(string path)
    {
        return Data.Hash(System.Text.Encoding.Unicode.GetBytes(path.ToLowerInvariant()));
    }
    internal Dictionary<string, object> Run(IReaderPlatform platform, PinnedReader release,
                                            string expectedPathHash, string expectedPort,
                                            bool backup, string output, uint tag,
                                            Func<bool> cancelled,
                                            Action<Dictionary<string, object>> log,
                                            ICommandClock clock)
    {
        if (attempted)
            throw new InvalidOperationException("This device attempt has already ended");
        if (platform == null || release == null || log == null || clock == null || tag == 0)
            throw new ArgumentException("Missing reviewed release or workflow dependencies");
        attempted = true;
        Acquisition.CheckCancelled(cancelled);
        if (backup)
            FileAcquisition.RequireOutput(output, Wire.Pages); // Before any device enumeration/download.
        ReaderEndpoint rom = DevicePath.RequireRom(platform.Inventory());
        if (PathHash(rom.Path) != expectedPathHash || rom.Port != expectedPort)
            throw new IOException("ROM identity changed after inspection; start a new review");
        log(Data.Map("event", "release", "identity", release.Record(), "mode",
                     backup ? "two-pass" : "info"));
        using (IRomReports transport = platform.OpenRom(rom)) new RomTransfer().Run(
            transport, release.Image, tag, cancelled, log);
        // A disconnect after the accepted terminal BLTS is expected. A missing,
        // malformed BLTS or nonzero received padding fails even if a reader later appears.
        long started = clock.Milliseconds;
        ReaderEndpoint reader = null;
        while (reader == null)
        {
            Acquisition.CheckCancelled(cancelled);
            long now = clock.Milliseconds;
            if (now < started || now - started >= 15000)
                throw new TimeoutException(
                    "No matching reader within 15 seconds; do not retry the download");
            reader = DevicePath.FindReader(platform.Inventory(), rom);
            if (reader == null)
                platform.Sleep(100);
        }
        log(Data.Map("event", "reader-reenumerated", "path_sha256", PathHash(reader.Path),
                     "usb_port_sha256", reader.Port));
        using (var session = new Session(platform.OpenReader(reader), release.Build, 0))
        {
            Acquisition.CheckCancelled(cancelled);
            Identity info =
                session.Info(log); // Record observed fields, then require profile/build/NAND geometry.
            log(Data.Map("event", "reader-info-accepted", "reader_build_id", release.Build,
                         "nand_id", info.NandId, "pages_read", info.PagesRead));
            if (info.PagesRead != 0)
                throw new IOException("Reader INFO pages_read mismatch: actual=" + info.PagesRead +
                                      ", required=0 for a fresh SRAM reader");
            if (backup)
            {
                var receipt = FileAcquisition.Run(
                    session, output, 0, Wire.Pages, cancelled,
                    (pass, pages) => log(
                        Data.Map("event", "page", "pass", pass, "completed", pages, "deadline_ms",
                                 pass == 2 && pages == Wire.Pages ? 120000 : 15000)));
                log(Data.Map("event", "backup-committed", "status", receipt["status"],
                             "receipt_file", "nand/receipt.json", "files_read_back_verified",
                             true));
                return receipt;
            }
            Acquisition.CheckCancelled(cancelled);
            session.Stop();
            Acquisition.CheckCancelled(cancelled);
            return Data.Map("status", "reader-info-and-stop-accepted", "nand_id", info.NandId,
                            "reader_build_id", release.Build, "pages_read", 0, "complete_raw_nand",
                            false, "physical_recovery_verified", false);
        }
    }
}
}
