// MIT. Read-only Windows device-tree correlation across ROM -> SRAM USB identities.
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
#pragma warning disable 0649
[StructLayout(LayoutKind.Sequential)]
internal struct ReaderDeviceInfo
{
    internal uint Size;
    internal Guid ClassGuid;
    internal uint Instance;
    internal UIntPtr Reserved;
}
[StructLayout(LayoutKind.Sequential)]
internal struct ReaderPropertyKey
{
    internal Guid Format;
    internal uint Id;
}
#pragma warning restore 0649
internal static class PathNative
{
    [DllImport("setupapi.dll", ExactSpelling = true, CharSet = CharSet.Unicode,
               SetLastError = true)]
    internal static extern int SetupDiOpenDeviceInterfaceW(IntPtr set, string path, uint flags,
                                                           ref InterfaceData data);
    [DllImport("setupapi.dll", ExactSpelling = true, CharSet = CharSet.Unicode,
               SetLastError = true)]
    internal static extern int SetupDiGetDeviceInterfaceDetailW(IntPtr set, ref InterfaceData data,
                                                                IntPtr detail, uint capacity,
                                                                out uint required,
                                                                ref ReaderDeviceInfo device);
    [DllImport("cfgmgr32.dll", ExactSpelling = true, CharSet = CharSet.Unicode)]
    internal static extern uint CM_Get_Device_IDW(uint instance, [Out] StringBuilder buffer,
                                                  uint characters, uint flags);
    [DllImport("cfgmgr32.dll", ExactSpelling = true)]
    internal static extern uint CM_Get_Parent(out uint parent, uint instance, uint flags);
    [DllImport("cfgmgr32.dll", ExactSpelling = true)]
    internal static extern uint CM_Get_DevNode_PropertyW(uint instance, ref ReaderPropertyKey key,
                                                         out uint type, [Out] byte[] buffer,
                                                         ref uint bytes, uint flags);
}
internal sealed class ReaderEndpoint
{
    internal string Path, Port;
    internal uint Identity;
}
internal static class DevicePath
{
    internal static string LocationList(byte[] bytes)
    {
        if (bytes == null || bytes.Length < 4 || bytes.Length > 8192 || (bytes.Length & 1) != 0)
            throw new IOException("Invalid USB location-path property size");
        string text = new UnicodeEncoding(false, false, true).GetString(bytes);
        if (!text.EndsWith("\0\0", StringComparison.Ordinal))
            throw new IOException("Unterminated USB location-path list");
        string[] paths = text.Substring(0, text.Length - 2).Split('\0');
        if (paths.Length == 0 || paths.Length > 16)
            throw new IOException("Unexpected USB location-path count");
        for (int i = 0; i < paths.Length; ++i)
        {
            if (paths[i].Length == 0 || paths[i].Length > 1024 ||
                paths[i].IndexOf("USB(", StringComparison.OrdinalIgnoreCase) < 0)
                throw new IOException("USB port location is unavailable");
            paths[i] = paths[i].ToUpperInvariant();
        }
        Array.Sort(paths, StringComparer.Ordinal);
        for (int i = 1; i < paths.Length; ++i)
            if (paths[i] == paths[i - 1])
                throw new IOException("Duplicate USB location path");
        // Hash the complete sorted list; do not expose host topology in the log.
        return Data.Hash(Encoding.UTF8.GetBytes(String.Join("\n", paths)));
    }
    internal static string Port(string exactPath, uint identity)
    {
        Guid guid;
        NativeMethods.HidD_GetHidGuid(out guid);
        IntPtr set = NativeMethods.SetupDiGetClassDevsW(ref guid, null, IntPtr.Zero, 0x12);
        if (set == IntPtr.Zero || set == new IntPtr(-1))
            throw new IOException("Cannot inspect USB device tree");
        try
        {
            InterfaceData data =
                new InterfaceData { Size = (uint)Marshal.SizeOf(typeof(InterfaceData)) };
            if (PathNative.SetupDiOpenDeviceInterfaceW(set, exactPath, 0, ref data) == 0)
                throw new IOException("ROM/reader interface disappeared");
            ReaderDeviceInfo info =
                new ReaderDeviceInfo { Size = (uint)Marshal.SizeOf(typeof(ReaderDeviceInfo)) };
            uint required;
            int result = PathNative.SetupDiGetDeviceInterfaceDetailW(set, ref data, IntPtr.Zero, 0,
                                                                     out required, ref info);
            if (result != 0 || Marshal.GetLastWin32Error() != 122 || required < 8 ||
                required > 65536)
                throw new IOException("Cannot resolve USB interface devnode");
            // Even the documented size query fills SP_DEVINFO_DATA. No device-path
            // string is parsed as an instance ID; CM uses this returned DEVINST.
            uint node = info.Instance;
            string prefix = "USB\\VID_" + (identity >> 16).ToString("X4") + "&PID_" +
                            (identity & 0xffff).ToString("X4");
            for (int depth = 0; depth < 8; ++depth)
            {
                var id = new StringBuilder(512);
                if (PathNative.CM_Get_Device_IDW(node, id, 512, 0) != 0)
                    throw new IOException("Cannot inspect USB parent identity");
                string value = id.ToString().ToUpperInvariant();
                int split = value.IndexOf('\\');
                int serial = split < 0 ? -1 : value.IndexOf('\\', split + 1);
                if (value.StartsWith(prefix + "\\", StringComparison.Ordinal) ||
                    (value.StartsWith(prefix + "&", StringComparison.Ordinal) && serial > 0 &&
                     value.Substring(0, serial).IndexOf("&MI_", StringComparison.Ordinal) < 0))
                {
                    var key = new ReaderPropertyKey {
                        Format = new Guid("a45c254e-df1c-4efd-8020-67d146a850e0"), Id = 37
                    };
                    uint type, size = 0;
                    if (PathNative.CM_Get_DevNode_PropertyW(node, ref key, out type, null, ref size,
                                                            0) != 0x1a ||
                        size < 4 || size > 8192 || (size & 1) != 0)
                        throw new IOException("USB location-path property unavailable");
                    byte[] bytes = new byte[size];
                    uint capacity = size;
                    if (PathNative.CM_Get_DevNode_PropertyW(node, ref key, out type, bytes,
                                                            ref size, 0) != 0 ||
                        type != 0x2012 || size != capacity)
                        throw new IOException("USB location-path property changed");
                    return LocationList(bytes);
                }
                uint parent;
                if (PathNative.CM_Get_Parent(out parent, node, 0) != 0 || parent == node)
                    throw new IOException("Cannot identify the physical USB port");
                node = parent;
            }
            throw new IOException("USB parent chain exceeds the bounded profile");
        }
        finally
        {
            if (NativeMethods.SetupDiDestroyDeviceInfoList(set) == 0)
                throw new IOException("Device-tree snapshot release failed");
        }
    }
    internal static List<ReaderEndpoint> Inventory(ReaderEndpoint departing = null)
    {
        return Snapshot(new WindowsDescriptors(new WindowsNative()).Inventory().Paths, departing,
                        Port);
    }
    internal static List<ReaderEndpoint> Snapshot(IList<string> paths, ReaderEndpoint departing,
                                                  Func<string, uint, string> location)
    {
        if (paths == null || paths.Count > Data.MaxMatches || location == null)
            throw new IOException("Invalid bounded HID snapshot");
        var result = new List<ReaderEndpoint>();
        foreach (string path in paths)
        {
            uint identity = Data.Identity(path);
            if (identity == 0)
                throw new IOException("Unexpected interface in the filtered snapshot");
            bool leaving = departing != null && identity == 0x066f3770 &&
                           String.Equals(path, departing.Path, StringComparison.OrdinalIgnoreCase);
            // Once its BLTS is accepted, an old ROM devnode can disappear between
            // enumeration and CM lookup. Its cached physical port cannot authorize
            // a reader: the new reader still requires its own complete location lookup.
            string port = identity == 0x03f0d507 ? null
                          : leaving              ? departing.Port
                                                 : location(path, identity);
            result.Add(new ReaderEndpoint { Path = path, Identity = identity, Port = port });
        }
        return result;
    }
    internal static ReaderEndpoint RequireRom(IList<ReaderEndpoint> endpoints)
    {
        if (endpoints == null || endpoints.Count != 1 || endpoints[0].Identity != 0x066f3770 ||
            String.IsNullOrEmpty(endpoints[0].Path) || String.IsNullOrEmpty(endpoints[0].Port))
            throw new IOException(
                "Connect exactly one reviewed ROM device; no original OS or reader may coexist");
        return endpoints[0];
    }
    internal static ReaderEndpoint FindReader(IList<ReaderEndpoint> endpoints, ReaderEndpoint rom)
    {
        if (endpoints == null || endpoints.Count > 1)
            throw new IOException("Ambiguous device transition; no device will be selected");
        if (endpoints.Count == 0)
            return null;
        ReaderEndpoint one = endpoints[0];
        if (one.Identity == 0x066f3770 &&
            String.Equals(one.Path, rom.Path, StringComparison.OrdinalIgnoreCase) &&
            one.Port == rom.Port)
            return null;
        if (one.Identity != 0x12090001 || one.Port != rom.Port || one.Path == rom.Path)
            throw new IOException("Reader did not appear on the same physical USB port");
        return one;
    }
}
}
