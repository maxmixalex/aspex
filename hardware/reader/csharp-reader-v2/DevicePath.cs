// MIT. Read-only Windows device-tree correlation across ROM -> SRAM USB identities.
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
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
    // Windows supplies alternate location paths (for example an ACPI namespace
    // path beside the PCI/USB path). Only a complete, anchored PCI/USB port path
    // is an authorization key. Unknown alternatives remain diagnostic data.
    internal const string PortScheme = "pci-usb-location-v2";
    internal static string[] DecodeLocations(byte[] bytes)
    {
        if (bytes == null || bytes.Length < 4 || bytes.Length > 8192 || (bytes.Length & 1) != 0)
            throw new IOException("Invalid USB location-path property size");
        string text = new UnicodeEncoding(false, false, true).GetString(bytes);
        if (!text.EndsWith("\0\0", StringComparison.Ordinal))
            throw new IOException("Unterminated USB location-path list");
        string[] paths = text.Substring(0, text.Length - 2).Split(new char[] { '\0' });
        if (paths.Length == 0 || paths.Length > 16)
            throw new IOException("Unexpected USB location-path count");
        for (int i = 0; i < paths.Length; ++i)
        {
            if (paths[i].Length == 0 || paths[i].Length > 1024)
                throw new IOException("Invalid USB location-path entry size");
            foreach (char c in paths[i])
                if (c < 32 || c > 126)
                    throw new IOException("Invalid USB location-path character");
            paths[i] = paths[i].ToUpperInvariant();
        }
        Array.Sort(paths, StringComparer.Ordinal);
        for (int i = 1; i < paths.Length; ++i)
            if (paths[i] == paths[i - 1])
                throw new IOException("Duplicate USB location path");
        return paths;
    }
    internal static bool IsUsbPortPath(string path)
    {
        if (path == null || !Regex.IsMatch(path,
                @"\APCIROOT\([0-9A-F]+\)(?:#PCI\([0-9A-F]+\))*#USBROOT\([0-9]+\)(?:#USB\([1-9][0-9]*\))+\z",
                RegexOptions.CultureInvariant))
            return false;
        foreach (Match port in Regex.Matches(path, @"#USB\(([0-9]+)\)"))
        {
            uint number;
            if (!UInt32.TryParse(port.Groups[1].Value, out number) || number > 255)
                return false;
        }
        return true;
    }
    internal static string LocationList(byte[] bytes)
    {
        string[] paths = DecodeLocations(bytes);
        string chosen = null;
        foreach (string path in paths)
        {
            if (!IsUsbPortPath(path))
                continue;
            if (chosen != null)
                throw new IOException("Multiple canonical USB port locations; selection refused");
            chosen = path;
        }
        if (chosen == null)
            throw new IOException("No supported physical USB port path; retain the path diagnostic");
        // Do not let optional aliases or their ordering alter a physical port key.
        // Include the parser version so old all-list hashes cannot be reused.
        return Data.Hash(Encoding.UTF8.GetBytes(PortScheme + "\n" + chosen));
    }
    internal static bool IsPhysicalUsbInstance(string value, uint identity)
    {
        if (value == null || identity == 0 || value.Length > 511)
            return false;
        string prefix = "USB\\VID_" + (identity >> 16).ToString("X4") + "&PID_" +
                        (identity & 0xffff).ToString("X4");
        return Regex.IsMatch(value, @"\A" + Regex.Escape(prefix) +
            @"(?:&REV_[0-9A-F]{4})?\\[^\\\x00-\x1F]+\z",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    }
    private static void Emit(Action<Dictionary<string, object>> log,
                              Dictionary<string, object> value)
    {
        if (log != null)
            log(value);
    }
    internal static string Port(string exactPath, uint identity)
    {
        return Port(exactPath, identity, null, false);
    }
    internal static string Port(string exactPath, uint identity,
                                 Action<Dictionary<string, object>> log, bool includePaths)
    {
        if (String.IsNullOrEmpty(exactPath) || Data.Identity(exactPath) != identity || identity == 0)
            throw new IOException("USB interface identity is invalid");
        Guid guid;
        NativeMethods.HidD_GetHidGuid(out guid);
        IntPtr set = NativeMethods.SetupDiGetClassDevsW(ref guid, null, IntPtr.Zero, 0x12);
        if (set == IntPtr.Zero || set == new IntPtr(-1))
        {
            Emit(log, Data.Map("event", "usb-tree-error", "operation", "get-hid-device-set",
                               "win32_error", Marshal.GetLastWin32Error()));
            throw new IOException("Cannot inspect USB device tree");
        }
        try
        {
            InterfaceData data =
                new InterfaceData { Size = (uint)Marshal.SizeOf(typeof(InterfaceData)) };
            if (PathNative.SetupDiOpenDeviceInterfaceW(set, exactPath, 0, ref data) == 0)
            {
                Emit(log, Data.Map("event", "usb-tree-error", "operation", "open-interface",
                                   "win32_error", Marshal.GetLastWin32Error()));
                throw new IOException("ROM/reader interface disappeared");
            }
            ReaderDeviceInfo info =
                new ReaderDeviceInfo { Size = (uint)Marshal.SizeOf(typeof(ReaderDeviceInfo)) };
            uint required;
            int result = PathNative.SetupDiGetDeviceInterfaceDetailW(set, ref data, IntPtr.Zero, 0,
                                                                     out required, ref info);
            int detailError = Marshal.GetLastWin32Error();
            Emit(log, Data.Map("event", "usb-interface-devnode", "api_result", result,
                               "win32_error", detailError, "detail_bytes", required));
            if (result != 0 || detailError != 122 || required < 8 ||
                required > 65536)
                throw new IOException("Cannot resolve USB interface devnode");
            // Even the documented size query fills SP_DEVINFO_DATA. No device-path
            // string is parsed as an instance ID; CM uses this returned DEVINST.
            uint node = info.Instance;
            var visited = new HashSet<uint>();
            for (int depth = 0; depth < 8; ++depth)
            {
                if (!visited.Add(node))
                    throw new IOException("USB parent chain contains a cycle");
                var id = new StringBuilder(512);
                uint idStatus = PathNative.CM_Get_Device_IDW(node, id, 512, 0);
                if (idStatus != 0)
                {
                    Emit(log, Data.Map("event", "usb-parent", "depth", depth,
                                       "id_status", idStatus));
                    throw new IOException("Cannot inspect USB parent identity");
                }
                string value = id.ToString().ToUpperInvariant();
                bool physical = IsPhysicalUsbInstance(value, identity);
                int firstSlash = value.IndexOf('\\');
                int instanceSlash = firstSlash < 0 ? -1 : value.IndexOf('\\', firstSlash + 1);
                Emit(log, Data.Map("event", "usb-parent", "depth", depth, "id_status", idStatus,
                    "instance_sha256", Data.Hash(Encoding.UTF8.GetBytes(value)),
                    "device_id_prefix", instanceSlash < 0 ? null : value.Substring(0, instanceSlash),
                    "enumerator", value.StartsWith("USB\\", StringComparison.Ordinal) ? "USB" :
                                  value.StartsWith("HID\\", StringComparison.Ordinal) ? "HID" : "other",
                    "physical_identity_match", physical));
                if (physical)
                {
                    var key = new ReaderPropertyKey {
                        Format = new Guid("a45c254e-df1c-4efd-8020-67d146a850e0"), Id = 37
                    };
                    uint type, size = 0;
                    uint query = PathNative.CM_Get_DevNode_PropertyW(node, ref key, out type, null,
                                                                   ref size, 0);
                    Emit(log, Data.Map("event", "usb-location-query", "depth", depth,
                        "native_status", query, "property_type", type, "property_bytes", size));
                    if (query != 0x1a || size < 4 || size > 8192 || (size & 1) != 0)
                        throw new IOException("USB location-path property unavailable");
                    byte[] bytes = new byte[size];
                    uint capacity = size;
                    uint read = PathNative.CM_Get_DevNode_PropertyW(node, ref key, out type, bytes,
                                                                  ref size, 0);
                    Emit(log, Data.Map("event", "usb-location-read", "depth", depth,
                        "native_status", read, "property_type", type, "property_bytes", size,
                        "buffer_bytes", capacity, "property_sha256", Data.Hash(bytes)));
                    if (includePaths && read == 0 && size <= capacity)
                        // Exact bytes survive even a malformed MULTI_SZ. A bounded
                        // single record stays below the supervisor's line limit.
                        Emit(log, Data.Map("event", "usb-location-raw", "depth", depth,
                            "encoding", "utf-16le", "property_type", type,
                            "base64", Convert.ToBase64String(bytes, 0, (int)size)));
                    if (read != 0 || type != 0x2012 || size != capacity)
                        throw new IOException("USB location-path property changed");
                    string[] locations = DecodeLocations(bytes);
                    foreach (string location in locations)
                        Emit(log, Data.Map("event", "usb-location-path", "depth", depth,
                            "path", includePaths ? location : null,
                            "path_sha256", Data.Hash(Encoding.UTF8.GetBytes(location)),
                            "canonical_usb_port", IsUsbPortPath(location), "port_scheme", PortScheme));
                    return LocationList(bytes);
                }
                uint parent;
                uint parentStatus = PathNative.CM_Get_Parent(out parent, node, 0);
                if (parentStatus != 0 || parent == node)
                {
                    Emit(log, Data.Map("event", "usb-parent-failure", "depth", depth,
                                       "native_status", parentStatus));
                    throw new IOException("Cannot identify the physical USB port");
                }
                node = parent;
            }
            throw new IOException("USB parent chain exceeds the bounded profile");
        }
        finally
        {
            if (NativeMethods.SetupDiDestroyDeviceInfoList(set) == 0)
            {
                Emit(log, Data.Map("event", "usb-tree-error", "operation", "release-device-set",
                                   "win32_error", Marshal.GetLastWin32Error()));
                throw new IOException("Device-tree snapshot release failed");
            }
        }
    }
    internal static List<ReaderEndpoint> Inventory(ReaderEndpoint departing = null,
        Action<Dictionary<string, object>> log = null)
    {
        return Snapshot(new WindowsDescriptors(new WindowsNative()).Inventory().Paths, departing,
                        (path, identity) => Port(path, identity, log, false));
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
