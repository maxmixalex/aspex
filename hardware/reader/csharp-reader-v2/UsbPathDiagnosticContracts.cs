// MIT. Injected metadata failures; these tests never invoke Windows or a device.
using System;
using System.Collections.Generic;
using System.IO;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
internal sealed class PathDiagnosticFixture : IBackend
{
    internal int Described;
    internal bool MissingDescriptor;
    public Inventory Inventory()
    {
        return new Inventory(new List<string> { @"\\?\hid#vid_066f&pid_3770#fixture" }, 1);
    }
    public Descriptor Describe(string path, uint identity)
    {
        Described++;
        if (MissingDescriptor) throw new InspectionError("fixture-descriptor-failure", 123);
        return new Descriptor { Attributes = new Attributes { Vendor = 0x066f, Product = 0x3770 },
            Caps = new Capabilities { InputBytes = 65, OutputBytes = 49 }, ValuesComplete = true };
    }
}
internal static class UsbPathDiagnosticContracts
{
    internal static int Run()
    {
        int assertions = 0;
        Action<bool> check = value =>
        {
            assertions++;
            if (!value) throw new IOException("USB diagnostic contract failed");
        };
        var fixture = new PathDiagnosticFixture();
        var logs = new List<Dictionary<string, object>>();
        var result = UsbPathDiagnostics.Collect(fixture,
            (path, identity, log) =>
            {
                log(Data.Map("event", "usb-location-raw", "base64", "fixture-only"));
                throw new IOException("fixture-port-unavailable");
            },
            () => false, logs.Add);
        check(Object.Equals(result["status"], "partial"));
        check(fixture.Described == 1);
        check(logs.Exists(record => Object.Equals(record["event"], "usb-location-raw")));
        check(logs.Exists(record => Object.Equals(record["event"], "hid-capabilities")));
        check(logs.Exists(record => Object.Equals(record["event"], "usb-port") &&
                                   Object.Equals(record["status"], "unavailable")));
        check(Object.Equals(result["code_downloads"], 0) && Object.Equals(result["rom_commands"], 0));
        logs.Clear();
        fixture.MissingDescriptor = true;
        result = UsbPathDiagnostics.Collect(fixture, (path, identity, log) => "fixture-port",
                                            () => false, logs.Add);
        check(Object.Equals(result["status"], "partial"));
        check(logs.Exists(record => Object.Equals(record["event"], "usb-port") &&
                                   Object.Equals(record["status"], "available")));
        check(logs.Exists(record => Object.Equals(record["event"], "hid-inspection-error")));
        bool cancelled = false;
        try
        {
            UsbPathDiagnostics.Collect(fixture, (path, identity, log) =>
                { throw new Exception("Cancelled diagnostic must not inspect a port"); },
                () => true, logs.Add);
        }
        catch (OperationCanceledException) { cancelled = true; }
        check(cancelled && fixture.Described == 2);
        return assertions;
    }
}
}
