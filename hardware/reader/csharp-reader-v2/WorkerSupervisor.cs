// MIT. A kill-on-close Windows job owns the one native-I/O worker.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
#pragma warning disable 0649
[StructLayout(LayoutKind.Sequential)]
internal struct ReaderJobBasic
{
    internal long ProcessTime, JobTime;
    internal uint Flags;
    internal UIntPtr MinimumWorkingSet, MaximumWorkingSet;
    internal uint ActiveProcesses;
    internal UIntPtr Affinity;
    internal uint PriorityClass, SchedulingClass;
}
[StructLayout(LayoutKind.Sequential)]
internal struct ReaderIoCounters
{
    internal ulong ReadOperations, WriteOperations, OtherOperations, ReadBytes, WriteBytes,
        OtherBytes;
}
[StructLayout(LayoutKind.Sequential)]
internal struct ReaderJobLimits
{
    internal ReaderJobBasic Basic;
    internal ReaderIoCounters Io;
    internal UIntPtr ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
}
#pragma warning restore 0649
internal static class SupervisorNative
{
    [DllImport("kernel32.dll", ExactSpelling = true, CharSet = CharSet.Unicode,
               SetLastError = true)]
    internal static extern IntPtr CreateJobObjectW(IntPtr security, string name);
    [DllImport("kernel32.dll", ExactSpelling = true, SetLastError = true)]
    internal static extern int SetInformationJobObject(IntPtr job, int kind,
                                                       ref ReaderJobLimits limits, uint bytes);
    [DllImport("kernel32.dll", ExactSpelling = true, SetLastError = true)]
    internal static extern int AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32.dll", ExactSpelling = true, SetLastError = true)]
    internal static extern int IsProcessInJob(IntPtr process, IntPtr job, out int result);
}
internal sealed class WorkerLines
{
    internal readonly Thread Thread;
    internal volatile bool Failed;
    internal string Error;
    internal Dictionary<string, object> Result;
    private readonly StreamReader source;
    private readonly TextWriter destination;
    private readonly Action<Dictionary<string, object>> progress;
    private readonly Stopwatch clock;
    private readonly object gate = new object();
    private long last;
    private int budget = 15000;
    internal WorkerLines(StreamReader source, TextWriter destination,
                         Action<Dictionary<string, object>> progress, Stopwatch clock)
    {
        this.source = source;
        this.destination = destination;
        this.progress = progress;
        this.clock = clock;
        last = clock.ElapsedMilliseconds;
        Thread = new Thread(Read) { IsBackground = true };
        Thread.Start();
    }
    internal bool Expired()
    {
        lock (gate) return clock.ElapsedMilliseconds - last >= budget;
    }
    private void Read()
    {
        try
        {
            var line = new StringBuilder();
            for (;;)
            {
                int c = source.Read();
                if (c < 0)
                {
                    if (line.Length != 0)
                        throw new IOException("Truncated worker record");
                    return;
                }
                if (c != '\n')
                {
                    if (line.Length >= 16384)
                        throw new IOException("Worker record exceeds limit");
                    line.Append((char)c);
                    continue;
                }
                // Read consumes LF; remove the worker's CR before WriteLine
                // appends the destination newline on Windows.
                if (line.Length != 0 && line[line.Length - 1] == '\r')
                    line.Length--;
                string raw = line.ToString();
                line.Length = 0;
                destination.WriteLine(raw);
                destination.Flush();
                var record = Data.Serializer().DeserializeObject(raw) as Dictionary<string, object>;
                if (record == null || !record.ContainsKey("event"))
                    throw new IOException("Malformed worker record");
                int next = record.ContainsKey("deadline_ms")
                               ? Convert.ToInt32(record["deadline_ms"])
                               : 15000;
                if (next < 100 || next > 120000)
                    throw new IOException("Invalid worker deadline");
                lock (gate)
                {
                    last = clock.ElapsedMilliseconds;
                    budget = next;
                }
                if (Object.Equals(record["event"], "result"))
                {
                    if (Result != null)
                        throw new IOException("Duplicate worker result");
                    Result = record;
                }
                if (progress != null)
                    progress(record);
            }
        }
        catch (Exception e)
        {
            Error = e.Message;
            Failed = true;
        }
    }
}
internal static class WorkerText
{
    internal static StreamReader Input(Stream stream)
    {
        return new StreamReader(stream, new UTF8Encoding(false, true), true, 1024, true);
    }
    internal static string Handshake(Dictionary<string, object> request)
    {
        string json = Data.Serializer().Serialize(request);
        var ascii = new StringBuilder();
        foreach (char value in json)
        {
            if (value <= 127)
                ascii.Append(value);
            else
            {
                ascii.Append("\\u");
                ascii.Append(
                    ((int)value).ToString("x4", System.Globalization.CultureInfo.InvariantCulture));
            }
            if (ascii.Length > 4096)
                throw new IOException("Parent handshake exceeds its bound");
        }
        return ascii.ToString();
    }
    internal static void Bind()
    {
        // Framework Console.*Encoding setters call SetConsoleCP/SetConsoleOutputCP,
        // which fail in a CREATE_NO_WINDOW child. Configure redirected streams only.
        var encoding = new UTF8Encoding(false, true);
        // Process.Start's own StandardInput writer may already have emitted a
        // preamble when it enabled AutoFlush. Honor it; do not treat U+FEFF as JSON.
        Console.SetIn(Input(Console.OpenStandardInput()));
        Console.SetOut(new StreamWriter(Console.OpenStandardOutput(), encoding, 1024,
                                        true) { AutoFlush = true });
        Console.SetError(new StreamWriter(Console.OpenStandardError(), encoding, 1024,
                                          true) { AutoFlush = true });
    }
}
internal static class WorkerSupervisor
{
    // Fixed whole-attempt bound; per-command and no-progress limits stay unchanged.
    internal const int BackupTotalMilliseconds = 4 * 60 * 60 * 1000;
    internal static bool TotalBudgetAllowed(int milliseconds)
    {
        return milliseconds >= 100 && milliseconds <= BackupTotalMilliseconds;
    }

    internal static Dictionary<string, object> Run(string executable, string arguments,
                                                   Dictionary<string, object> request,
                                                   TextWriter log, Func<bool> cancelled,
                                                   Action<Dictionary<string, object>> progress,
                                                   int totalMilliseconds)
    {
        if (Environment.OSVersion.Platform != PlatformID.Win32NT)
            throw new PlatformNotSupportedException();
        if (log == null || request == null || !TotalBudgetAllowed(totalMilliseconds))
            throw new ArgumentException("Bounded supervisor parameters required");
        if (cancelled != null && cancelled())
            throw new OperationCanceledException("Cancelled before worker start");
        IntPtr job = SupervisorNative.CreateJobObjectW(IntPtr.Zero, null);
        if (job == IntPtr.Zero)
            throw new IOException("Cannot create the worker ownership job");
        var limits = new ReaderJobLimits { Basic = new ReaderJobBasic { Flags = 0x2000 } };
        Process worker = null;
        WorkerLines lines = null;
        Capture errors = null;
        bool exited = false, started = false;
        string reason = null;
        EventWaitHandle cancelEvent = null;
        var clock = Stopwatch.StartNew();
        try
        {
            if (SupervisorNative.SetInformationJobObject(
                    job, 9, ref limits, (uint)Marshal.SizeOf(typeof(ReaderJobLimits))) == 0)
                throw new IOException("Cannot set kill-on-close worker ownership");
            string cancelName = "Local\\Aspex.ReaderV2." + Guid.NewGuid().ToString("N");
            cancelEvent = new EventWaitHandle(false, EventResetMode.ManualReset, cancelName);
            request = new Dictionary<string, object>(request);
            request["cancel_event"] = cancelName;
            worker = new Process { StartInfo = new ProcessStartInfo(executable, arguments) {
                UseShellExecute = false, RedirectStandardInput = true,
                RedirectStandardOutput = true, RedirectStandardError = true, CreateNoWindow = true,
                StandardOutputEncoding = new UTF8Encoding(false, true),
                StandardErrorEncoding = new UTF8Encoding(false, true),
                WorkingDirectory = Path.GetDirectoryName(executable)
            } };
            if (!worker.Start())
                throw new IOException("Cannot start the reviewed worker");
            started = true;
            // Worker waits for the handshake. No native device operation is reachable
            // until the parent has attached it to this kill-on-close job.
            if (SupervisorNative.AssignProcessToJobObject(job, worker.Handle) == 0)
                throw new IOException("Worker job attachment failed; no handshake sent");
            lines = new WorkerLines(worker.StandardOutput, log, progress, clock);
            errors = new Capture(worker.StandardError.BaseStream);
            // Framework owns this writer and may have already written its encoding
            // preamble. ASCII-escaped JSON uses one writer/encoding/close owner and
            // preserves Unicode paths independently of the parent's console code page.
            worker.StandardInput.WriteLine(WorkerText.Handshake(request));
            worker.StandardInput.Close();
            while (!(exited = worker.WaitForExit(50)))
            {
                if (cancelled != null && cancelled())
                {
                    reason = "cancelled";
                    break;
                }
                if (clock.ElapsedMilliseconds >= totalMilliseconds)
                {
                    reason = "total-deadline";
                    break;
                }
                if (lines.Failed || errors.Exceeded || errors.Failed)
                {
                    reason = "worker-log-failure";
                    break;
                }
                if (lines.Expired())
                {
                    reason = "native-or-stage-deadline";
                    break;
                }
            }
            if (reason == null && clock.ElapsedMilliseconds >= totalMilliseconds)
                reason = "total-deadline";
            if (reason == null && cancelled != null && cancelled())
                reason = "cancelled";
            if (reason != null)
            {
                cancelEvent.Set();
                // Give a worker between commands a short chance to close its own
                // streams. A blocked native call cannot prevent the ensuing job kill.
                if (!exited)
                    exited = worker.WaitForExit(500);
                // Closing the job terminates the process, not a thread with live
                // native buffers. No retry, STOP or further device command is sent.
                NativeMethods.CloseHandle(job);
                job = IntPtr.Zero;
                exited = worker.WaitForExit(2000);
            }
            bool outputDone = lines.Thread.Join(2000), errorsDone = errors.Thread.Join(2000);
            if (!exited || !outputDone || !errorsDone)
                throw new IOException(
                    "Worker exit/drain unconfirmed; retain this run and do not reconnect/retry");
            log.WriteLine(Data.Serializer().Serialize(Data.Map(
                "event", "worker-exit", "exit_code", worker.ExitCode, "reason", reason,
                "exit_observed", true, "stderr", Encoding.UTF8.GetString(errors.Bytes()))));
            log.Flush();
            if (reason != null)
                throw new IOException("Attempt ended: " + reason + "; no retry");
            if (worker.ExitCode != 0 || lines.Failed || errors.Exceeded || errors.Failed ||
                lines.Result == null)
                throw new IOException("Worker did not complete successfully: " +
                                      (lines.Error ?? "see run log"));
            return lines.Result;
        }
        finally
        {
            if (job != IntPtr.Zero)
                NativeMethods.CloseHandle(job);
            if (cancelEvent != null)
                cancelEvent.Dispose();
            if (worker != null && started)
            {
                if (!exited)
                {
                    // Handles the pre-handshake job-assignment failure as well.
                    try
                    {
                        worker.Kill();
                    }
                    catch (InvalidOperationException)
                    {
                    }
                    catch (System.ComponentModel.Win32Exception)
                    {
                    }
                    exited = worker.WaitForExit(2000);
                }
                if (exited && (lines == null || lines.Thread.Join(0)) &&
                    (errors == null || errors.Thread.Join(0)))
                    worker.Dispose();
            }
        }
    }
}
}
