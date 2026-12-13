// MIT. Bounded metadata evidence before strict profile validation; no device calls or relaxation.
using System;
using System.Collections.Generic;
using System.IO;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
internal static class DescriptorLog
{
    internal static void Write(string phase, Descriptor descriptor,
                               Action<Dictionary<string, object>> log)
    {
        if (log == null)
            return;
        if (descriptor == null)
            throw new IOException("Missing HID metadata for the attempt log");
        log(Data.Map("event", "hid-capabilities", "phase", phase, "vid",
                     descriptor.Attributes.Vendor, "pid", descriptor.Attributes.Product, "release",
                     descriptor.Attributes.Release, "caps", descriptor.Caps.Record(),
                     "values_complete", descriptor.ValuesComplete));
        var types = descriptor.ValueCapabilities;
        if (types == null || types.Length != 3)
            return; // Profile still rejects this descriptor.
        for (int i = 0; i < types.Length; ++i)
        {
            var type = types[i];
            if (type == null)
                continue;
            log(Data.Map("event", "hid-report-type", "phase", phase, "type_index", i, "status",
                         type.ContainsKey("status") ? type["status"] : null));
            var values =
                type.ContainsKey("value_caps") ? type["value_caps"] as IList<object> : null;
            if (values == null)
                continue;
            if (values.Count > ValueInspection.MaxCapsPerType)
                throw new IOException("HID metadata log exceeds its inspected bound");
            for (int field = 0; field < values.Count; ++field)
                log(Data.Map("event", "hid-value-capability", "phase", phase, "type_index", i,
                             "field_index", field, "value", values[field]));
        }
    }
}
}
