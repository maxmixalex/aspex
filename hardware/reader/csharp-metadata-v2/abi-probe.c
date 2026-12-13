/* MIT. Independent Windows SDK layout/signature fixture. No device API is called. */
#include <windows.h>
#include <setupapi.h>
#include <hidsdi.h>
#include <hidpi.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

static int first = 1;
static void number(const char* name, size_t value) {
  printf("%s\"%s\":%lu", first ? "" : ",", name, (unsigned long)value);
  first = 0;
}
#define SIZE(name, type) number(name, sizeof(type))
#define OFF(name, type, field) number(name, offsetof(type, field))
int main(void) {
  HIDP_VALUE_CAPS values[2];
  const unsigned char* bytes = (const unsigned char*)values;
  size_t i;
  NTSTATUS(WINAPI* volatile parser)(HIDP_REPORT_TYPE, PHIDP_VALUE_CAPS, PUSHORT,
                                    PHIDP_PREPARSED_DATA) = HidP_GetValueCaps;
  printf("{\"layout\":{");
  SIZE("boolean_bytes", BOOLEAN);
  SIZE("bool_bytes", BOOL);
  SIZE("ntstatus_bytes", NTSTATUS);
  SIZE("pointer_bytes", void*);
  SIZE("guid", GUID);
  SIZE("interface_data", SP_DEVICE_INTERFACE_DATA);
  OFF("interface_reserved", SP_DEVICE_INTERFACE_DATA, Reserved);
  SIZE("detail_cbsize", SP_DEVICE_INTERFACE_DETAIL_DATA_W);
  OFF("detail_path_offset", SP_DEVICE_INTERFACE_DETAIL_DATA_W, DevicePath);
  SIZE("attributes", HIDD_ATTRIBUTES);
  OFF("attributes_vendor", HIDD_ATTRIBUTES, VendorID);
  OFF("attributes_release", HIDD_ATTRIBUTES, VersionNumber);
  SIZE("caps", HIDP_CAPS);
  OFF("caps_reserved", HIDP_CAPS, Reserved);
  OFF("caps_link_nodes", HIDP_CAPS, NumberLinkCollectionNodes);
  OFF("caps_feature_indices", HIDP_CAPS, NumberFeatureDataIndices);
  SIZE("report_type_bytes", HIDP_REPORT_TYPE);
  SIZE("value_caps", HIDP_VALUE_CAPS);
  OFF("value_usage_page", HIDP_VALUE_CAPS, UsagePage);
  OFF("value_report_id", HIDP_VALUE_CAPS, ReportID);
  OFF("value_is_alias", HIDP_VALUE_CAPS, IsAlias);
  OFF("value_bit_field", HIDP_VALUE_CAPS, BitField);
  OFF("value_link_collection", HIDP_VALUE_CAPS, LinkCollection);
  OFF("value_link_usage", HIDP_VALUE_CAPS, LinkUsage);
  OFF("value_link_usage_page", HIDP_VALUE_CAPS, LinkUsagePage);
  OFF("value_is_range", HIDP_VALUE_CAPS, IsRange);
  OFF("value_is_string_range", HIDP_VALUE_CAPS, IsStringRange);
  OFF("value_is_designator_range", HIDP_VALUE_CAPS, IsDesignatorRange);
  OFF("value_is_absolute", HIDP_VALUE_CAPS, IsAbsolute);
  OFF("value_has_null", HIDP_VALUE_CAPS, HasNull);
  OFF("value_reserved", HIDP_VALUE_CAPS, Reserved);
  OFF("value_bit_size", HIDP_VALUE_CAPS, BitSize);
  OFF("value_report_count", HIDP_VALUE_CAPS, ReportCount);
  OFF("value_reserved2", HIDP_VALUE_CAPS, Reserved2);
  OFF("value_units_exp", HIDP_VALUE_CAPS, UnitsExp);
  OFF("value_units", HIDP_VALUE_CAPS, Units);
  OFF("value_logical_min", HIDP_VALUE_CAPS, LogicalMin);
  OFF("value_logical_max", HIDP_VALUE_CAPS, LogicalMax);
  OFF("value_physical_min", HIDP_VALUE_CAPS, PhysicalMin);
  OFF("value_physical_max", HIDP_VALUE_CAPS, PhysicalMax);
  OFF("value_union", HIDP_VALUE_CAPS, Range);
  number("value_union_bytes", sizeof(values[0].Range));
  OFF("value_range_usage_max", HIDP_VALUE_CAPS, Range.UsageMax);
  OFF("value_range_string_min", HIDP_VALUE_CAPS, Range.StringMin);
  OFF("value_range_designator_min", HIDP_VALUE_CAPS, Range.DesignatorMin);
  OFF("value_range_data_index_max", HIDP_VALUE_CAPS, Range.DataIndexMax);
  OFF("value_single_usage", HIDP_VALUE_CAPS, NotRange.Usage);
  OFF("value_single_string_index", HIDP_VALUE_CAPS, NotRange.StringIndex);
  OFF("value_single_designator_index", HIDP_VALUE_CAPS, NotRange.DesignatorIndex);
  OFF("value_single_data_index", HIDP_VALUE_CAPS, NotRange.DataIndex);
  printf("},\"value_parser_signature_linked\":%s,\"report_type_values\":[%u,%u,%u],\"value_fixture_"
         "hex\":\"",
         parser != NULL ? "true" : "false", (unsigned)HidP_Input, (unsigned)HidP_Output,
         (unsigned)HidP_Feature);
  memset(values, 0x7b, sizeof(values));
  values[0].UsagePage = 0xff31;
  values[0].ReportID = 4;
  values[0].IsAlias = 1;
  values[0].BitField = 0x102;
  values[0].LinkCollection = 17;
  values[0].LinkUsage = 0x201;
  values[0].LinkUsagePage = 0xff32;
  values[0].IsRange = values[0].IsStringRange = values[0].IsDesignatorRange = values[0].IsAbsolute =
      values[0].HasNull = 1;
  values[0].BitSize = 17;
  values[0].ReportCount = 253;
  values[0].UnitsExp = 0xfffffff9UL;
  values[0].Units = 0x12345678;
  values[0].LogicalMin = -123456789;
  values[0].LogicalMax = 2147483647;
  values[0].PhysicalMin = (-2147483647 - 1);
  values[0].PhysicalMax = 123456789;
  values[0].Range.UsageMin = 0x2222;
  values[0].Range.UsageMax = 0x2225;
  values[0].Range.StringMin = 2;
  values[0].Range.StringMax = 7;
  values[0].Range.DesignatorMin = 11;
  values[0].Range.DesignatorMax = 14;
  values[0].Range.DataIndexMin = 31;
  values[0].Range.DataIndexMax = 34;
  values[1] = values[0];
  values[1].ReportID = values[1].IsAlias = values[1].IsRange = values[1].IsStringRange =
      values[1].IsDesignatorRange = values[1].IsAbsolute = values[1].HasNull = 0;
  values[1].BitSize = values[1].ReportCount = 65535;
  values[1].LogicalMin = -1;
  values[1].LogicalMax = 255;
  values[1].PhysicalMin = -2;
  values[1].PhysicalMax = 512;
  values[1].NotRange.Usage = 0x9abc;
  values[1].NotRange.StringIndex = 33;
  values[1].NotRange.DesignatorIndex = 44;
  values[1].NotRange.DataIndex = 65535;
  values[1].NotRange.Reserved1 = 0xbbbb;
  values[1].NotRange.Reserved2 = 0xcccc;
  values[1].NotRange.Reserved3 = 0xdddd;
  values[1].NotRange.Reserved4 = 0xeeee;
  for (i = 0; i < sizeof(values); ++i)
    printf("%02x", (unsigned)bytes[i]);
  printf("\"}\n");
  return parser != NULL ? 0 : 1;
}
