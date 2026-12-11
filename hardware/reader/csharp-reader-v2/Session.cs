// MIT. Sequential reader session and two independent streaming passes.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Threading;

namespace Aspex.ReaderV2
{
internal interface IFeatureReports : IDisposable
{
    void Set(byte[] report);
    byte[] Get();
}
internal interface ICommandClock
{
    long Milliseconds { get; }
}
internal sealed class MonotonicClock : ICommandClock
{
    private readonly Stopwatch elapsed = Stopwatch.StartNew();
    public long Milliseconds
    {
        get {
            return elapsed.ElapsedMilliseconds;
        }
    }
}
internal sealed class Session : IDisposable
{
    private readonly IFeatureReports reports;
    private readonly string buildId;
    private readonly int owner;
    private readonly ICommandClock clock;
    private readonly int timeoutMilliseconds;
    private uint sequence;
    private bool busy, faulted, stopped, disposed, identified;
    internal bool Faulted
    {
        get {
            return faulted;
        }
    }
    internal bool Stopped
    {
        get {
            return stopped;
        }
    }
    internal Session(IFeatureReports reports, string expectedBuild, uint initialSequence)
        : this(reports, expectedBuild, initialSequence, new MonotonicClock(), 5000)
    {
    }
    internal Session(IFeatureReports reports, string expectedBuild, uint initialSequence,
                     ICommandClock clock, int timeoutMilliseconds)
    {
        if (reports == null || clock == null)
            throw new ArgumentNullException("reports");
        if (timeoutMilliseconds < 1 || timeoutMilliseconds > 60000)
            throw new ArgumentOutOfRangeException("timeoutMilliseconds");
        buildId = Wire.Hex(Wire.Unhex(expectedBuild, 16));
        if (initialSequence == UInt32.MaxValue)
            throw new ArgumentOutOfRangeException("initialSequence");
        this.reports = reports;
        sequence = initialSequence;
        owner = Thread.CurrentThread.ManagedThreadId;
        this.clock = clock;
        this.timeoutMilliseconds = timeoutMilliseconds;
    }
    internal void Poison()
    {
        faulted = true;
        identified = false;
    }
    private void CheckDeadline(long started)
    {
        long now = clock.Milliseconds;
        if (started < 0 || now < started)
            throw new InvalidOperationException("Command clock moved backwards");
        if (now - started >= timeoutMilliseconds)
            throw new TimeoutException("Reader command exceeded its response deadline");
        // This rejects late responses. A blocked synchronous native call still
        // requires an externally supervised process before live use is enabled.
    }
    private byte[] Exchange(Operation operation, uint page)
    {
        if (Thread.CurrentThread.ManagedThreadId != owner || busy)
            throw new InvalidOperationException(
                "Reader session is sequential and owned by one worker");
        if (disposed || stopped || faulted)
            throw new InvalidOperationException(
                "Reader session is closed, stopped or faulted; no retry");
        if (sequence == UInt32.MaxValue)
        {
            Poison();
            throw new OverflowException("Reader sequence exhausted");
        }
        byte[] command = Wire.Request(operation, sequence + 1, page);
        busy = true;
        sequence++;
        try
        {
            long started = clock.Milliseconds;
            CheckDeadline(started);
            reports.Set(command);
            CheckDeadline(started);
            byte[] response = reports.Get();
            CheckDeadline(started);
            return Wire.Response(operation, sequence, page, response);
        }
        catch
        {
            Poison();
            throw;
        }
        finally
        {
            busy = false;
        }
    }
    internal Identity Info(Action<Dictionary<string, object>> observed = null)
    {
        byte[] payload = Exchange(Operation.Info, 0);
        try
        {
            // Exchange has already checked the fixed INFO length, frame identity,
            // sequence, status, padding and both CRCs. Retain the bounded response
            // before a rejected NAND ID/geometry loses the only physical evidence.
            if (observed != null)
                observed(new Dictionary<string, object> {
                    { "event", "reader-info-response" }, { "payload_bytes", payload.Length },
                    { "payload_hex", Wire.Hex(payload) }, { "frame_integrity_validated", true },
                    { "identity_accepted", false }, { "expected_reader_build_id", buildId }
                });
            Identity identity = new Identity(payload);
            if (observed != null)
                observed(new Dictionary<string, object> {
                    { "event", "reader-info-fields" }, { "nand_id", identity.NandId },
                    { "reader_build_id", identity.BuildId }, { "main_bytes", identity.MainBytes },
                    { "spare_bytes", identity.SpareBytes }, { "page_count", identity.PageCount },
                    { "block_pages", identity.BlockPages }, { "raw_mode", identity.RawMode },
                    { "pages_read", identity.PagesRead }, { "page_bytes", identity.PageBytes },
                    { "feature_bytes", identity.FeatureBytes },
                    { "transport_version", identity.TransportVersion }, { "identity_accepted", false }
                });
            identity.Require(buildId);
#if READER_BOOT_CONFIG
            if (identity.PagesRead != 0)
                throw new IOException("Boot configuration INFO requires pages_read=0");
            if (observed != null)
                observed(new Dictionary<string, object> {
                    { "event", "reader-boot-config" }, { "identity_accepted", true },
                    { "ocotp_ctrl_address", "0x8002c000" },
                    { "ocotp_ctrl_hex", identity.OcotpControl.ToString("x8") },
                    { "ocotp_shadow_address", "0x8002c1b0" },
                    { "ocotp_shadow_hex", identity.OcotpShadow.ToString("x8") },
                    { "chipid_address", "0x8001c310" },
                    { "chipid_hex", identity.ChipId.ToString("x8") },
                    { "chipid_low_byte", identity.ChipId & 255u },
                    { "ocotp_rd_bank_open", (identity.OcotpControl & 0x1000u) != 0 },
                    { "ocotp_shadow_read", (identity.OcotpControl & 0x1100u) == 0x1000u },
                    { "ocotp_shadow_interpretable", (identity.OcotpControl & 0x1100u) == 0x1000u },
                    { "ocotp_boot_search_nibble", (identity.OcotpControl & 0x1100u) == 0x1000u
                        ? (object)((identity.OcotpShadow >> 8) & 15u) : null },
                    { "ocotp_bank_opened_by_reader", false }, { "pages_read", 0 }
                });
#endif
            identified = true;
            return identity;
        }
        catch
        {
            Poison();
            throw;
        }
    }
    internal byte[] Page(uint page)
    {
        if (!identified)
            throw new InvalidOperationException(
                "A verified INFO response is required before any page read");
        return Exchange(Operation.ReadPage, page);
    }
    internal void Stop()
    {
        if (!identified)
            throw new InvalidOperationException("An unverified device cannot receive STOP");
        Exchange(Operation.Stop, 0);
        stopped = true;
    }
    public void Dispose()
    {
        if (Thread.CurrentThread.ManagedThreadId != owner || busy)
            throw new InvalidOperationException(
                "Only the idle owning worker can dispose a session");
        if (!disposed)
        {
            disposed = true;
            reports.Dispose();
        }
        // Disposal closes owned host resources only. No surprise device command.
    }
}
internal sealed class PassDigest
{
    internal uint StartPage, PageCount;
    internal long Bytes;
    internal string RawSha256, PrefixSha256, SuffixSha256;
    internal List<string> BlockSha256 = new List<string>();
    internal Dictionary<string, object> Record()
    {
        return new Dictionary<string, object> { { "start_page", StartPage },
                                                { "page_count", PageCount },
                                                { "raw_bytes", Bytes },
                                                { "raw_sha256", RawSha256 },
                                                { "raw_prefix_2048_sha256", PrefixSha256 },
                                                { "raw_suffix_64_sha256", SuffixSha256 },
                                                { "chunks_64_pages_sha256", BlockSha256 } };
    }
    internal bool Same(PassDigest other)
    {
        if (StartPage != other.StartPage || PageCount != other.PageCount || Bytes != other.Bytes ||
            RawSha256 != other.RawSha256 || PrefixSha256 != other.PrefixSha256 ||
            SuffixSha256 != other.SuffixSha256 || BlockSha256.Count != other.BlockSha256.Count)
            return false;
        for (int i = 0; i < BlockSha256.Count; ++i)
            if (BlockSha256[i] != other.BlockSha256[i])
                return false;
        return true;
    }
}
internal static class Acquisition
{
    internal static void CheckCancelled(Func<bool> cancelled)
    {
        if (cancelled != null && cancelled())
            throw new OperationCanceledException("Cancelled between complete reader commands");
    }
    private static void Add(HashAlgorithm hash, byte[] data, int offset, int count)
    {
        hash.TransformBlock(data, offset, count, data, offset);
    }
    private static string Finish(HashAlgorithm hash)
    {
        hash.TransformFinalBlock(new byte[0], 0, 0);
        return Wire.Hex(hash.Hash);
    }
    private static PassDigest Pass(Session session, Stream output, uint first, uint count,
                                   Func<bool> cancelled, Action<uint> progress)
    {
        PassDigest digest = new PassDigest { StartPage = first, PageCount = count };
        using (SHA256 raw = SHA256.Create()) using (SHA256 prefix = SHA256.Create()) using (
            SHA256 suffix = SHA256.Create()) using (SHA256 block = SHA256.Create())
        {
            for (uint i = 0; i < count; ++i)
            {
                CheckCancelled(cancelled);
                byte[] page = session.Page(first + i);
                // Hash our owned response before handing it to an output
                // implementation; a stream cannot change the receipt digest.
                Add(raw, page, 0, page.Length);
                // Physical offsets only: raw ECC layout is not decoded here.
                Add(prefix, page, 0, 2048);
                Add(suffix, page, 2048, 64);
                Add(block, page, 0, page.Length);
                output.Write(page, 0, page.Length);
                digest.Bytes += page.Length;
                if ((i + 1) % 64 == 0 || i + 1 == count)
                {
                    digest.BlockSha256.Add(Finish(block));
                    block.Initialize();
                }
                if (progress != null)
                    progress(i + 1);
            }
            CheckCancelled(cancelled);
            output.Flush();
            digest.RawSha256 = Finish(raw);
            digest.PrefixSha256 = Finish(prefix);
            digest.SuffixSha256 = Finish(suffix);
        }
        return digest;
    }
    internal static Dictionary<string, object> TwoPass(Session session, Stream firstOutput,
                                                       Stream secondOutput, uint first, uint count,
                                                       Func<bool> cancelled,
                                                       Action<int, uint> progress)
    {
        if (session == null || firstOutput == null || secondOutput == null)
            throw new ArgumentNullException("output");
        if (Object.ReferenceEquals(firstOutput, secondOutput) || !firstOutput.CanWrite ||
            !secondOutput.CanWrite)
            throw new ArgumentException("Two separate writable outputs are required");
        if (first >= Wire.Pages || count == 0 || count > Wire.Pages - first)
            throw new ArgumentOutOfRangeException("count");
        try
        {
            CheckCancelled(cancelled);
            Identity identity = session.Info();
            uint afterFirst = checked(identity.PagesRead + count),
                 afterSecond = checked(afterFirst + count);
            PassDigest a = Pass(session, firstOutput, first, count, cancelled,
                                progress == null ? (Action<uint>)null : n => progress(1, n));
            CheckCancelled(cancelled);
            session.Info().RequireSame(identity, afterFirst);
            PassDigest b = Pass(session, secondOutput, first, count, cancelled,
                                progress == null ? (Action<uint>)null : n => progress(2, n));
            CheckCancelled(cancelled);
            session.Info().RequireSame(identity, afterSecond);
            if (!a.Same(b))
                throw new IOException("Two raw NAND read passes differ; neither is accepted as a " +
                                      "verified acquisition");
            CheckCancelled(cancelled);
            session.Stop();
            CheckCancelled(cancelled);
            return new Dictionary<string, object> { { "schema", "aspex.reader-v2.two-pass.v2" },
                                                    { "status", "two-pass-content-match" },
                                                    { "format",
                                                      "physical NAND serial order, 2112 unmodified bytes per page" },
                                                    { "logical_page_decoded", false },
                                                    { "digest_slices",
                                                      "per-page raw offsets [0,2048) and [2048,2112), " +
                                                          "not decoded main/OOB" },
                                                    { "complete_raw_nand",
                                                      first == 0 && count == Wire.Pages },
                                                    { "nand_id", identity.NandId },
                                                    { "reader_build_id", identity.BuildId },
                                                    { "pass1", a.Record() },
                                                    { "pass2", b.Record() },
                                                    { "stopped", session.Stopped },
                                                    { "output_durability_verified", false },
                                                    { "physical_device_acceptance", false },
                                                    { "ecc_corrected", false },
                                                    { "bad_blocks_skipped", false } };
        }
        catch
        {
            session.Poison();
            throw;
        }
    }
}
}
