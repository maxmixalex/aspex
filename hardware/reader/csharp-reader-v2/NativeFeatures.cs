// MIT. Reader feature adapter; the live entry hosts it only in its job-supervised worker.
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Threading;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
internal static class FeatureNative
{
    // Windows BOOLEAN=1 byte, ULONG=4 bytes; the SDK CI probe checks both signatures.
    [DllImport("hid.dll", ExactSpelling = true, SetLastError = true)]
    internal static extern byte HidD_SetFeature(IntPtr handle, [In] byte[] buffer, uint length);
    [DllImport("hid.dll", ExactSpelling = true, SetLastError = true)]
    internal static extern byte HidD_GetFeature(IntPtr handle, [In, Out] byte[] buffer,
                                                uint length);
}
internal static class Profile
{
    internal static void Require(Descriptor descriptor)
    {
        if (descriptor == null)
            throw new IOException("Missing reader descriptor");
        Attributes a = descriptor.Attributes;
        Capabilities c = descriptor.Caps;
        if (a.Vendor != 0x1209 || a.Product != 1 || a.Release != 0x0200 || c.UsagePage != 0xff00 ||
            c.Usage != 1 || c.InputBytes != 2 || c.OutputBytes != 0 ||
            c.FeatureBytes != Wire.FeatureBytes || c.InputValues != 1 || c.OutputValues != 0 ||
            c.FeatureValues != 2 || c.InputButtons != 0 || c.OutputButtons != 0 ||
            c.FeatureButtons != 0 || !descriptor.ValuesComplete)
            throw new IOException("Not the exact private reader v2 collection profile");
        Dictionary<string, object>[] types = descriptor.ValueCapabilities;
        if (types == null || types.Length != 3)
            throw new IOException("Incomplete report capability types");
        Check(types[0], new int[] { 3 }, 1);
        Check(types[1], new int[0], 0);
        Check(types[2], new int[] { 1, 2 }, 2144);
    }
    private static void Check(Dictionary<string, object> type, int[] ids, int reportCount)
    {
        if (type == null || !type.ContainsKey("status") ||
            !Object.Equals(type["status"], "complete"))
            throw new IOException("Partial value capabilities");
        var fields = type["value_caps"] as IList<object>;
        if (fields == null || fields.Count != ids.Length)
            throw new IOException("Unexpected feature field count");
        var found = new HashSet<int>();
        foreach (object item in fields)
        {
            var value = item as Dictionary<string, object>;
            if (value == null)
                throw new IOException("Malformed value capability");
            int id = Convert.ToInt32(value["report_id"]);
            var usage = value["usage"] as Dictionary<string, object>;
            if (Array.IndexOf(ids, id) < 0 || !found.Add(id) ||
                Convert.ToInt32(value["usage_page"]) != 0xff00 ||
                Convert.ToInt32(value["bit_size"]) != 8 ||
                Convert.ToInt32(value["report_count"]) != reportCount ||
                !Object.Equals(value["is_alias"], false) ||
                !Object.Equals(value["is_range"], false) || usage == null ||
                !usage.ContainsKey("id") || Convert.ToInt32(usage["id"]) != id)
                throw new IOException("Reader report ID or field shape differs");
        }
    }
}
internal sealed class WindowsFeatures : IFeatureReports
{
    private IntPtr handle;
    private byte[] pending;
    private bool faulted;
    private readonly int owner;
    private WindowsFeatures(IntPtr ownedHandle)
    {
        handle = ownedHandle;
        owner = Thread.CurrentThread.ManagedThreadId;
    }
    private void CheckOwner()
    {
        if (Thread.CurrentThread.ManagedThreadId != owner)
            throw new InvalidOperationException("Feature handle belongs to one reviewed worker");
    }
    internal static WindowsFeatures OpenInReviewedWorker(string exactPath, Action<Dictionary<string, object>> log = null)
    {
        // Offline Contracts never calls this. No ROM identity is accepted.
        if (Environment.OSVersion.Platform != PlatformID.Win32NT)
            throw new PlatformNotSupportedException();
        Data.CheckLayout();
        if (exactPath == null || exactPath.Length > 32768 || exactPath.IndexOf('\0') >= 0 ||
            !Regex.IsMatch(exactPath, @"^\\\\\?\\hid#vid_1209&pid_0001(?:[&#])",
                           RegexOptions.IgnoreCase | RegexOptions.CultureInvariant))
            throw new ArgumentException("An exact private-reader HID path is required");
        IntPtr h = NativeMethods.CreateFileW(exactPath, 0, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
        if (h == IntPtr.Zero || h == new IntPtr(-1))
            throw new IOException("Cannot open reader descriptor handle",
                                  unchecked((int)NativeMethods.GetLastError()));
        try
        {
            Attributes attributes = new Attributes();
            attributes.Size = (uint)Marshal.SizeOf(typeof(Attributes));
            if (NativeMethods.HidD_GetAttributes(h, ref attributes) == 0)
                throw new IOException("HID attributes unavailable");
            if (attributes.Vendor != 0x1209 || attributes.Product != 1 ||
                attributes.Release != 0x0200)
                throw new IOException("Reader attribute identity mismatch");
            IntPtr data;
            if (NativeMethods.HidD_GetPreparsedData(h, out data) == 0 || data == IntPtr.Zero)
                throw new IOException("HID preparsed data unavailable");
            try
            {
                Capabilities caps = new Capabilities();
                caps.Reserved = new ushort[17];
                if (NativeMethods.HidP_GetCaps(data, ref caps) != 0x00110000)
                    throw new IOException("HID capabilities unavailable");
                bool complete;
                var values = ValueInspection.Inspect(new WindowsNative(), data, caps, out complete);
                var descriptor = new Descriptor { Attributes = attributes, Caps = caps,
                                                  ValuesComplete = complete, ValueCapabilities = values };
                DescriptorLog.Write("reader-handle", descriptor, log);
                Profile.Require(descriptor);
            }
            finally
            {
                if (NativeMethods.HidD_FreePreparsedData(data) == 0)
                    throw new IOException("Preparsed-data release failed");
            }
            WindowsFeatures transport = new WindowsFeatures(h);
            h = IntPtr.Zero;
            return transport;
        }
        finally
        {
            if (h != IntPtr.Zero)
                NativeMethods.CloseHandle(h);
        }
    }
    public void Set(byte[] report)
    {
        CheckOwner();
        if (handle == IntPtr.Zero || pending != null || faulted)
            throw new InvalidOperationException("Invalid feature transaction state");
        byte[] command = report == null ? null : (byte[])report.Clone();
        Wire.ValidateRequest(command);
        try
        {
            // Own the validated command before crossing the native boundary.
            // Neither a caller nor the native buffer can change correlation.
            byte[] copy = (byte[])command.Clone();
            if (FeatureNative.HidD_SetFeature(handle, copy, Wire.FeatureBytes) == 0)
                throw new IOException("SetFeature failed",
                                      unchecked((int)NativeMethods.GetLastError()));
            pending = command;
        }
        catch
        {
            faulted = true;
            throw;
        }
    }
    public byte[] Get()
    {
        CheckOwner();
        if (handle == IntPtr.Zero || pending == null || faulted)
            throw new InvalidOperationException("No pending feature command");
        try
        {
            byte[] result = new byte[Wire.FeatureBytes];
            result[0] = 2;
            if (FeatureNative.HidD_GetFeature(handle, result, Wire.FeatureBytes) == 0)
                throw new IOException("GetFeature failed",
                                      unchecked((int)NativeMethods.GetLastError()));
            Wire.Response((Operation)(Wire.Get(pending, 5) & 0xffff), Wire.Get(pending, 9),
                          Wire.Get(pending, 13), result);
            pending = null;
            return result;
        }
        catch
        {
            faulted = true;
            throw;
        }
    }
    public void Dispose()
    {
        CheckOwner();
        IntPtr h = handle;
        handle = IntPtr.Zero;
        pending = null;
        if (h != IntPtr.Zero && NativeMethods.CloseHandle(h) == 0)
            throw new IOException("Reader handle close failed");
    }
}
}
