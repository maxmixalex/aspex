// MIT. Windows HID control reports and one bounded overlapped status read.
// Only the job-supervised worker calls this adapter. No WriteFile fallback exists.
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
#pragma warning disable 0649
[StructLayout(LayoutKind.Sequential)]
internal struct ReaderOverlapped
{
    internal UIntPtr Internal, InternalHigh;
    internal uint Offset, OffsetHigh;
    internal IntPtr Event;
}
#pragma warning restore 0649
internal static class RomNative
{
    [DllImport("hid.dll", ExactSpelling = true, SetLastError = true)]
    internal static extern byte HidD_SetOutputReport(IntPtr handle, [In] byte[] report, uint bytes);
    [DllImport("kernel32.dll", ExactSpelling = true, CharSet = CharSet.Unicode,
               SetLastError = true)]
    internal static extern IntPtr CreateEventW(IntPtr security, int manual, int initial,
                                               string name);
    [DllImport("kernel32.dll", ExactSpelling = true, SetLastError = true)]
    internal static extern int ReadFile(IntPtr handle, IntPtr buffer, uint bytes, IntPtr completed,
                                        IntPtr overlapped);
    [DllImport("kernel32.dll", ExactSpelling = true, SetLastError = true)]
    internal static extern uint WaitForSingleObject(IntPtr handle, uint milliseconds);
    [DllImport("kernel32.dll", ExactSpelling = true, SetLastError = true)]
    internal static extern int GetOverlappedResult(IntPtr handle, IntPtr overlapped, out uint bytes,
                                                   int wait);
    [DllImport("kernel32.dll", ExactSpelling = true, SetLastError = true)]
    internal static extern int CancelIoEx(IntPtr handle, IntPtr overlapped);
}
internal static class SameHandle
{
    internal static void Require(IntPtr handle, bool rom,
                                 Action<System.Collections.Generic.Dictionary<string, object>> log)
    {
        Attributes attributes = new Attributes { Size = (uint)Marshal.SizeOf(typeof(Attributes)) };
        if (NativeMethods.HidD_GetAttributes(handle, ref attributes) == 0)
            throw new IOException("HID attributes unavailable");
        if (attributes.Vendor != (rom ? 0x066f : 0x1209) ||
            attributes.Product != (rom ? 0x3770 : 1) || attributes.Release != (rom ? 1 : 0x0200))
            throw new IOException("Same-handle device identity changed");
        IntPtr data;
        if (NativeMethods.HidD_GetPreparsedData(handle, out data) == 0 || data == IntPtr.Zero)
            throw new IOException("HID preparsed data unavailable");
        try
        {
            Capabilities caps = new Capabilities { Reserved = new ushort[17] };
            if (NativeMethods.HidP_GetCaps(data, ref caps) != 0x00110000)
                throw new IOException("HID capabilities unavailable");
            bool complete;
            var values = ValueInspection.Inspect(new WindowsNative(), data, caps, out complete);
            var descriptor =
                new Descriptor { Attributes = attributes, Caps = caps, ValuesComplete = complete,
                                 ValueCapabilities = values };
            DescriptorLog.Write(rom ? "rom-handle" : "reader-handle", descriptor, log);
            if (rom)
                RomProfile.Require(descriptor);
            else
                Profile.Require(descriptor);
        }
        finally
        {
            if (NativeMethods.HidD_FreePreparsedData(data) == 0)
                throw new IOException("Preparsed-data release failed");
        }
    }
}
internal sealed class WindowsRom : IRomReports
{
    private IntPtr handle;
    private readonly int owner;
    private bool faulted, statusRead;
    private readonly Action<System.Collections.Generic.Dictionary<string, object>> log;
    private WindowsRom(IntPtr h,
                       Action<System.Collections.Generic.Dictionary<string, object>> logger)
    {
        handle = h;
        owner = Thread.CurrentThread.ManagedThreadId;
        log = logger;
    }
    internal static WindowsRom Open(
        string path, Action<System.Collections.Generic.Dictionary<string, object>> log)
    {
        if (Environment.OSVersion.Platform != PlatformID.Win32NT)
            throw new PlatformNotSupportedException();
        Data.CheckLayout();
        if (String.IsNullOrEmpty(path) || path.Length > 32768 || path.IndexOf('\0') >= 0 ||
            Data.Identity(path) != 0x066f3770 || log == null)
            throw new ArgumentException("One exact ROM interface is required");
        // Read access is required for interrupt IN; control SET_REPORT uses this same handle.
        IntPtr h =
            NativeMethods.CreateFileW(path, 0xc0000000, 3, IntPtr.Zero, 3, 0x40000000, IntPtr.Zero);
        if (h == IntPtr.Zero || h == new IntPtr(-1))
            throw Error("Open ROM collection");
        try
        {
            SameHandle.Require(h, true, log);
            WindowsRom result = new WindowsRom(h, log);
            h = IntPtr.Zero;
            return result;
        }
        finally
        {
            if (h != IntPtr.Zero)
                NativeMethods.CloseHandle(h);
        }
    }
    private static IOException Error(string operation)
    {
        return new IOException(operation + " failed", Marshal.GetLastWin32Error());
    }
    private void Check()
    {
        if (Thread.CurrentThread.ManagedThreadId != owner || handle == IntPtr.Zero || faulted)
            throw new InvalidOperationException("ROM transport is closed, failed or not owned");
    }
    public void Output(byte[] semantic)
    {
        Check();
        if (statusRead)
            throw new InvalidOperationException("ROM status is terminal");
        byte[] api = RomProfile.ApiOutput(semantic);
        try
        {
            log(Data.Map("event", "rom-output-begin", "report_id", api[0], "semantic_bytes",
                         semantic.Length, "api_buffer_bytes", api.Length));
            byte sent = RomNative.HidD_SetOutputReport(handle, api, (uint)api.Length);
            int code = sent == 0 ? Marshal.GetLastWin32Error() : 0;
            log(Data.Map("event", "rom-output-return", "report_id", api[0], "success", sent != 0,
                         "win32_error", code));
            if (sent == 0)
                throw new IOException("ROM SetOutputReport failed", code);
        }
        catch
        {
            faulted = true;
            throw;
        }
    }
    private int Complete(IntPtr overlap, out uint bytes)
    {
        int result;
        // ERROR_IO_INCOMPLETE is the only nonterminal result. Do not release an
        // in-flight buffer even if a broken driver signals its event too early.
        do
        {
            result = RomNative.GetOverlappedResult(handle, overlap, out bytes, 1);
            if (result != 0 || Marshal.GetLastWin32Error() != 996)
                return result;
            Thread.Sleep(10); // Parent process deadline remains authoritative.
        } while (true);
    }
    public RomStatus Status()
    {
        Check();
        if (statusRead)
            throw new InvalidOperationException("ROM status is read only once");
        statusRead = true;
        IntPtr buffer = IntPtr.Zero, overlap = IntPtr.Zero, count = IntPtr.Zero,
               signal = IntPtr.Zero;
        bool pending = false;
        try
        {
            buffer = Marshal.AllocHGlobal(65);
            Marshal.Copy(new byte[65], 0, buffer, 65);
            overlap = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(ReaderOverlapped)));
            count = Marshal.AllocHGlobal(4);
            Marshal.WriteInt32(count, 0);
            signal = RomNative.CreateEventW(IntPtr.Zero, 1, 0, null);
            if (signal == IntPtr.Zero)
                throw Error("Create ROM read event");
            Marshal.StructureToPtr(new ReaderOverlapped { Event = signal }, overlap, false);
            int started = RomNative.ReadFile(handle, buffer, 65, count, overlap);
            int code = started == 0 ? Marshal.GetLastWin32Error() : 0;
            pending = started == 0 && code == 997;
            if (started == 0 && !pending)
                throw new IOException("ROM ReadFile failed", code);
            if (pending)
            {
                uint wait = RomNative.WaitForSingleObject(signal, 5000);
                if (wait != 0)
                {
                    log(Data.Map("event", "rom-read-cancel", "wait_result", wait));
                    int cancelled = RomNative.CancelIoEx(handle, overlap);
                    int cancelError = cancelled == 0 ? Marshal.GetLastWin32Error() : 0;
                    log(Data.Map("event", "rom-read-cancel-request", "success", cancelled != 0,
                                 "win32_error", cancelError));
                    uint lateBytes;
                    // Cancellation is only a request. Retain buffer/event/OVERLAPPED
                    // until completion; an unresponsive driver is bounded by the parent job.
                    int late = Complete(overlap, out lateBytes);
                    int lateError = late == 0 ? Marshal.GetLastWin32Error() : 0;
                    pending = false;
                    byte[] lateBuffer = new byte[65];
                    Marshal.Copy(buffer, lateBuffer, 0, lateBuffer.Length);
                    log(Data.Map("event", "rom-read-cancelled-completion", "api_buffer_bytes", 65,
                                 "completed_bytes", late != 0 ? (object)lateBytes : null,
                                 "api_reported_bytes", lateBytes, "completion_succeeded", late != 0,
                                 "win32_error", lateError, "api_buffer_hex", Wire.Hex(lateBuffer),
                                 "accepted", false));
                    throw new TimeoutException("ROM status deadline; no download retry");
                }
            }
            uint completed;
            int ok = Complete(overlap, out completed);
            code = ok == 0 ? Marshal.GetLastWin32Error() : 0;
            pending = false;
            byte[] bytes = new byte[65];
            Marshal.Copy(buffer, bytes, 0, bytes.Length);
            log(Data.Map("event", "rom-read-completion", "api_buffer_bytes", 65, "completed_bytes",
                         ok != 0 ? (object)completed : null, "api_reported_bytes", completed,
                         "completion_succeeded", ok != 0, "win32_error", code, "api_buffer_hex",
                         Wire.Hex(bytes)));
            if (ok == 0)
                throw new IOException("ROM status completion failed", code);
            if (completed > 65)
                throw new IOException("ROM completion exceeds API capacity");
            return new RomStatus { Buffer = bytes, CompletedBytes = (int)completed };
        }
        catch
        {
            faulted = true;
            throw;
        }
        finally
        {
            if (pending)
            {
                RomNative.CancelIoEx(handle, overlap);
                uint ignored;
                Complete(overlap, out ignored);
            }
            if (signal != IntPtr.Zero)
                NativeMethods.CloseHandle(signal);
            if (count != IntPtr.Zero)
                Marshal.FreeHGlobal(count);
            if (overlap != IntPtr.Zero)
                Marshal.FreeHGlobal(overlap);
            if (buffer != IntPtr.Zero)
                Marshal.FreeHGlobal(buffer);
        }
    }
    public void Dispose()
    {
        if (Thread.CurrentThread.ManagedThreadId != owner)
            throw new InvalidOperationException("ROM handle owner mismatch");
        IntPtr h = handle;
        handle = IntPtr.Zero;
        if (h != IntPtr.Zero && NativeMethods.CloseHandle(h) == 0)
            throw Error("Close ROM handle");
    }
}
}
