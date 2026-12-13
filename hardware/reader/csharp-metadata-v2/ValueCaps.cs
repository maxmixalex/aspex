// MIT. HID parser metadata only. This file contains no device-report I/O.
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;

namespace Aspex.MetadataV2
{
    internal enum ReportType : int { Input = 0, Output = 1, Feature = 2 }

#pragma warning disable 0649
    [StructLayout(LayoutKind.Sequential)]
    internal struct UsageRange
    {
        internal ushort UsageMin, UsageMax, StringMin, StringMax;
        internal ushort DesignatorMin, DesignatorMax, DataIndexMin, DataIndexMax;
    }
    [StructLayout(LayoutKind.Sequential)]
    internal struct SingleUsage
    {
        internal ushort Usage, Reserved1, StringIndex, Reserved2;
        internal ushort DesignatorIndex, Reserved3, DataIndex, Reserved4;
    }
    [StructLayout(LayoutKind.Explicit, Size = 16)]
    internal struct ValueUnion
    {
        [FieldOffset(0)] internal UsageRange Range;
        [FieldOffset(0)] internal SingleUsage NotRange;
    }
    [StructLayout(LayoutKind.Sequential)]
    internal struct ValueCaps
    {
        internal ushort UsagePage;
        internal byte ReportId, IsAlias;
        internal ushort BitField, LinkCollection, LinkUsage, LinkUsagePage;
        internal byte IsRange, IsStringRange, IsDesignatorRange, IsAbsolute, HasNull, Reserved;
        internal ushort BitSize, ReportCount;
        internal ushort Reserved20, Reserved21, Reserved22, Reserved23, Reserved24;
        internal uint UnitsExp, Units;
        internal int LogicalMin, LogicalMax, PhysicalMin, PhysicalMax;
        internal ValueUnion Usage;

        internal Dictionary<string, object> Record()
        {
            var range = Usage.Range;
            var single = Usage.NotRange;
            return Data.Map("report_id", ReportId, "usage_page", UsagePage, "is_alias", IsAlias != 0,
                "bit_field", BitField, "link_collection", LinkCollection, "link_usage", LinkUsage,
                "link_usage_page", LinkUsagePage, "is_range", IsRange != 0,
                "is_string_range", IsStringRange != 0, "is_designator_range", IsDesignatorRange != 0,
                "is_absolute", IsAbsolute != 0, "has_null", HasNull != 0,
                "bit_size", BitSize, "report_count", ReportCount,
                "value_field_bits", (ulong)BitSize * ReportCount,
                "units_exponent_raw", UnitsExp, "units_raw", Units,
                "logical_min", LogicalMin, "logical_max", LogicalMax,
                "physical_min", PhysicalMin, "physical_max", PhysicalMax,
                "usage", IsRange != 0 ? Data.Map("min", range.UsageMin, "max", range.UsageMax) : Data.Map("id", single.Usage),
                "string", IsStringRange != 0 ? Data.Map("min", range.StringMin, "max", range.StringMax) : Data.Map("index", single.StringIndex),
                "designator", IsDesignatorRange != 0 ? Data.Map("min", range.DesignatorMin, "max", range.DesignatorMax) : Data.Map("index", single.DesignatorIndex),
                "data_index", IsRange != 0 ? Data.Map("min", range.DataIndexMin, "max", range.DataIndexMax) : Data.Map("index", single.DataIndex));
        }
    }
#pragma warning restore 0649

    internal static class ValueInspection
    {
        internal const int MaxCapsPerType = 64, StructureBytes = 72, GuardBytes = 16;
        private static int Offset(string name) { return Marshal.OffsetOf(typeof(ValueCaps), name).ToInt32(); }
        internal static Dictionary<string, object> Layout()
        {
            return Data.Map("report_type_bytes", Marshal.SizeOf(Enum.GetUnderlyingType(typeof(ReportType))),
                "value_caps", Marshal.SizeOf(typeof(ValueCaps)), "value_usage_page", Offset("UsagePage"),
                "value_report_id", Offset("ReportId"), "value_is_alias", Offset("IsAlias"),
                "value_bit_field", Offset("BitField"), "value_link_collection", Offset("LinkCollection"),
                "value_link_usage", Offset("LinkUsage"), "value_link_usage_page", Offset("LinkUsagePage"),
                "value_is_range", Offset("IsRange"), "value_is_string_range", Offset("IsStringRange"),
                "value_is_designator_range", Offset("IsDesignatorRange"), "value_is_absolute", Offset("IsAbsolute"),
                "value_has_null", Offset("HasNull"), "value_reserved", Offset("Reserved"),
                "value_bit_size", Offset("BitSize"), "value_report_count", Offset("ReportCount"),
                "value_reserved2", Offset("Reserved20"), "value_units_exp", Offset("UnitsExp"), "value_units", Offset("Units"),
                "value_logical_min", Offset("LogicalMin"), "value_logical_max", Offset("LogicalMax"),
                "value_physical_min", Offset("PhysicalMin"), "value_physical_max", Offset("PhysicalMax"),
                "value_union", Offset("Usage"), "value_union_bytes", Marshal.SizeOf(typeof(ValueUnion)),
                "value_range_usage_max", Offset("Usage") + Marshal.OffsetOf(typeof(UsageRange), "UsageMax").ToInt32(),
                "value_range_string_min", Offset("Usage") + Marshal.OffsetOf(typeof(UsageRange), "StringMin").ToInt32(),
                "value_range_designator_min", Offset("Usage") + Marshal.OffsetOf(typeof(UsageRange), "DesignatorMin").ToInt32(),
                "value_range_data_index_max", Offset("Usage") + Marshal.OffsetOf(typeof(UsageRange), "DataIndexMax").ToInt32(),
                "value_single_usage", Offset("Usage") + Marshal.OffsetOf(typeof(SingleUsage), "Usage").ToInt32(),
                "value_single_string_index", Offset("Usage") + Marshal.OffsetOf(typeof(SingleUsage), "StringIndex").ToInt32(),
                "value_single_designator_index", Offset("Usage") + Marshal.OffsetOf(typeof(SingleUsage), "DesignatorIndex").ToInt32(),
                "value_single_data_index", Offset("Usage") + Marshal.OffsetOf(typeof(SingleUsage), "DataIndex").ToInt32());
        }
        internal static void CheckLayout()
        {
            if (Enum.GetUnderlyingType(typeof(ReportType)) != typeof(int)) throw new InspectionError("report-type-layout-mismatch");
            var expected = Data.Map("report_type_bytes", 4, "value_caps", 72, "value_usage_page", 0,
                "value_report_id", 2, "value_is_alias", 3, "value_bit_field", 4, "value_link_collection", 6,
                "value_link_usage", 8, "value_link_usage_page", 10, "value_is_range", 12, "value_is_string_range", 13,
                "value_is_designator_range", 14, "value_is_absolute", 15, "value_has_null", 16, "value_reserved", 17,
                "value_bit_size", 18, "value_report_count", 20, "value_reserved2", 22, "value_units_exp", 32,
                "value_units", 36, "value_logical_min", 40, "value_logical_max", 44, "value_physical_min", 48,
                "value_physical_max", 52, "value_union", 56, "value_union_bytes", 16,
                "value_range_usage_max", 58, "value_range_string_min", 60, "value_range_designator_min", 64,
                "value_range_data_index_max", 70, "value_single_usage", 56, "value_single_string_index", 60,
                "value_single_designator_index", 64, "value_single_data_index", 68);
            var actual = Layout();
            foreach (var pair in expected)
                if (!pair.Value.Equals(actual[pair.Key])) throw new InspectionError("value-cap-layout-mismatch");
        }
        internal static ValueCaps Decode(IntPtr buffer, int index)
        { return (ValueCaps)Marshal.PtrToStructure(IntPtr.Add(buffer, checked(index * StructureBytes)), typeof(ValueCaps)); }

        internal static Dictionary<string, object>[] Inspect(INative api, IntPtr preparsed, Capabilities caps, out bool complete)
        {
            ushort[] counts = { caps.InputValues, caps.OutputValues, caps.FeatureValues };
            ushort[] maxima = { caps.InputBytes, caps.OutputBytes, caps.FeatureBytes };
            ushort[] buttons = { caps.InputButtons, caps.OutputButtons, caps.FeatureButtons };
            string[] names = { "input", "output", "feature" };
            var results = new Dictionary<string, object>[3]; complete = true;
            for (int i = 0; i < results.Length; ++i)
            {
                var record = Data.Map("type", names[i], "report_type", i, "collection_max_bytes", maxima[i],
                    "advertised_value_caps", counts[i], "button_caps_not_inspected", buttons[i],
                    "wire_lengths_known", false, "value_caps", new object[0], "reports", new object[0]);
                try
                {
                    if (counts[i] > MaxCapsPerType) throw new InspectionError("value-cap-count-limit", counts[i]);
                    if (counts[i] != 0 && maxima[i] == 0) throw new InspectionError("values-without-report-capacity");
                    var values = Read(api, preparsed, (ReportType)i, counts[i]);
                    var fields = new List<object>(); var groups = new SortedDictionary<byte, List<int>>();
                    for (int j = 0; j < values.Length; ++j)
                    {
                        fields.Add(values[j].Record());
                        if (!groups.ContainsKey(values[j].ReportId)) groups.Add(values[j].ReportId, new List<int>());
                        groups[values[j].ReportId].Add(j);
                    }
                    var reports = new List<object>();
                    foreach (var pair in groups)
                        reports.Add(Data.Map("report_id", pair.Key, "value_cap_indices", pair.Value, "wire_bytes", null));
                    record["status"] = "complete"; record["returned_value_caps"] = values.Length;
                    record["value_caps"] = fields; record["reports"] = reports;
                }
                catch (InspectionError error)
                { complete = false; record["status"] = "unavailable"; record["error"] = error.Record(); }
                results[i] = record;
            }
            return results;
        }
        private static ValueCaps[] Read(INative api, IntPtr preparsed, ReportType type, ushort expected)
        {
            if (expected == 0) return new ValueCaps[0]; // No null-buffer probe or device operation.
            int size = checked(expected * StructureBytes);
            var bytes = new byte[size + GuardBytes];
            for (int i = size; i < bytes.Length; ++i) bytes[i] = 0xa5;
            IntPtr buffer = Marshal.AllocHGlobal(bytes.Length);
            try
            {
                Marshal.Copy(bytes, 0, buffer, bytes.Length);
                ushort returned = expected;
                int status = api.Values(type, buffer, ref returned, preparsed);
                Marshal.Copy(buffer, bytes, 0, bytes.Length);
                for (int i = size; i < bytes.Length; ++i)
                    if (bytes[i] != 0xa5) throw new InspectionError("value-cap-buffer-guard");
                if (status != 0x00110000) throw new InspectionError("parse-value-capabilities", unchecked((uint)status));
                // A fixed preparsed collection must agree with the preceding caps;
                // never decode an unfilled slot or a returned count above capacity.
                if (returned != expected) throw new InspectionError("changed-value-cap-count", returned);
                var result = new ValueCaps[returned];
                for (int i = 0; i < result.Length; ++i) result[i] = Decode(buffer, i);
                return result;
            }
            finally { Marshal.FreeHGlobal(buffer); }
        }
    }
}
