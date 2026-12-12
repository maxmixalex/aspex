// MIT. Pure managed Windows location-format fixtures; no physical capture is claimed.
using System;
using System.IO;
using System.Text;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
internal static class DevicePathContracts
{
    private static int assertions;
    private static void Check(bool value)
    {
        assertions++;
        if (!value)
            throw new IOException("USB location-path contract failed");
    }
    private static void Reject(byte[] bytes)
    {
        assertions++;
        try { DevicePath.LocationList(bytes); }
        catch (IOException) { return; }
        catch (ArgumentException) { return; }
        throw new IOException("Invalid USB location-path fixture was accepted");
    }
    private static byte[] List(params string[] paths)
    {
        return Encoding.Unicode.GetBytes(String.Join("\0", paths) + "\0\0");
    }
    internal static int Run()
    {
        assertions = 0;
        // Microsoft's DeviceOverrides documentation uses this PCI/USB example.
        // The ACPI strings are explicit compatibility fixtures, not user captures.
        const string pci = "PCIROOT(0)#PCI(102)#USBROOT(0)#USB(1)";
        const string acpi = "ACPI(_SB_)#ACPI(PCI0)#ACPI(XHC_)#ACPI(RHUB)#ACPI(HS01)";
        string expected = DevicePath.LocationList(List(pci));
        Check(expected == DevicePath.LocationList(List(pci.ToLowerInvariant())));
        Check(expected == DevicePath.LocationList(List(pci, acpi)));
        Check(expected == DevicePath.LocationList(List(acpi, pci)));
        Check(expected == DevicePath.LocationList(List(acpi + "#USB(1)", pci)));
        Check(expected != DevicePath.LocationList(List(pci + "#USB(2)")));
        Check(expected != DevicePath.LocationList(List(pci.Replace("PCI(102)", "PCI(103)"))));
        Check(expected != DevicePath.LocationList(List(pci.Replace("USB(1)", "USB(2)"))));
        Check(expected != Data.Hash(Encoding.UTF8.GetBytes(pci))); // Old hash scheme is not reusable.
        Check(DevicePath.IsUsbPortPath("PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(3)#USB(12)"));
        foreach (string bad in new[] { "", "USB(1)", "PCIROOT(0)#USBROOT(0)",
            "PCIROOT(0)#USBROOT(0)#USBMI(1)", "PCIROOT(0)#USBROOT(0)#USB(1)#USBMI(0)",
            "PCIROOT(0)#USBROOT(0)#USB(0)", "PCIROOT(0)#USBROOT(0)#USB(256)",
            "PCIROOT(0)#USBROOT(0)#USB(-1)", "PCIROOT(0)#USBROOT(0)#USB(01)",
            "PCIROOT(0)#USBROOT(0)#USB(1)extra", "xUSB(1)", acpi })
            Reject(List(bad));
        Reject(List(pci, pci.ToLowerInvariant()));
        Reject(List(pci, pci.Replace("USB(1)", "USB(2)")));
        Reject(Encoding.Unicode.GetBytes(pci + "\0"));
        Reject(Encoding.Unicode.GetBytes(pci + "\0\0\0"));
        Reject(List(pci, ""));
        Reject(List(pci + "\n"));
        Reject(List(pci, new string('A', 1025)));
        Reject(new byte[] { 0, 0, 0 });
        Reject(new byte[] { 0, 216, 0, 0, 0, 0 }); // Unpaired UTF-16 surrogate.
        Reject(new byte[8194]);
        Reject(null);
        string[] excess = new string[17];
        for (int i = 0; i < excess.Length; ++i) excess[i] = acpi + i;
        Reject(List(excess));
        Check(DevicePath.IsPhysicalUsbInstance(@"USB\VID_066F&PID_3770\example", 0x066f3770));
        Check(DevicePath.IsPhysicalUsbInstance(@"usb\vid_066f&pid_3770\example", 0x066f3770));
        Check(DevicePath.IsPhysicalUsbInstance(@"USB\VID_066F&PID_3770&REV_0001\example", 0x066f3770));
        foreach (string id in new[] { @"HID\VID_066F&PID_3770\example",
            @"USB\VID_066F&PID_3770&MI_00\example", @"USB\VID_066F&PID_37701\example",
            @"USB\VID_066F&PID_3770&OTHER\example", @"USB\VID_066F&PID_3770\",
            @"USB\VID_066F&PID_3770\example\extra", @"USB\VID_03F0&PID_D507\example" })
            Check(!DevicePath.IsPhysicalUsbInstance(id, 0x066f3770));
        return assertions;
    }
}
}
