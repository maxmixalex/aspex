// MIT. Fixed boot-register diagnostics, compiled only into the separate INFO-only candidate.
#if READER_BOOT_CONFIG
using System;
using System.Collections.Generic;
using System.IO;
using System.Web.Script.Serialization;
using Aspex.MetadataV2;
namespace Aspex.ReaderV2
{
internal static partial class Contracts
{
    internal static Dictionary<string, object> RunBoot(string vectors)
    {
        cases = assertions = 0;
        Data.CheckLayout();
        Case(() => {
            Check(Wire.InfoBytes == 76, "independent fixed INFO size");
            Reject(() => Wire.Request(Operation.ReadPage, 1, 0));
            Reject(() => Wire.Request((Operation)4, 1, 0));
            foreach (int size in new[] { 0, 64, 72, 75, 77 })
                Reject(() => new Identity(new byte[size]));
            byte[] legacy = new byte[64];
            Reject(() => Wire.Response(Operation.Info, 1, 0,
                FixtureReports.Response(Operation.Info, 1, 0, 0, legacy)));
        });
        foreach (uint ctrl in new[] { 0u, 0x1000u, 0x1100u })
        {
            uint control = ctrl;
            Case(() => {
                var reports = new FixtureReports { NandId = "adf1001dadf1001d", Mutate = r => {
                    if (Wire.Get(r, 5) != 0x20001u) return;
                    Wire.Put(r, 97, control); Wire.Put(r, 101, control == 0x1000u ? 0x00000400u : 0u);
                    Wire.Put(r, 105, 0x37000001u);
                    Wire.Put(r, 25, Wire.Crc(r, 33, Wire.InfoBytes));
                    Wire.Put(r, 29, Wire.Crc(r, 1, 28));
                } };
                var logs = new List<Dictionary<string, object>>();
                using (var session = new Session(reports, FixtureReports.Build, 0))
                {
                    Identity info = session.Info(logs.Add);
                    Check(info.PagesRead == 0 && info.OcotpControl == control &&
                        info.OcotpShadow == (control == 0x1000u ? 0x400u : 0u) && info.ChipId == 0x37000001u,
                        "fixed 3-register values preserved exactly");
                    Check(logs.Count == 3 && Object.Equals(logs[2]["chipid_low_byte"], 1u),
                        "accepted bounded boot diagnostics logged");
                    Check(Object.Equals(logs[2]["ocotp_shadow_interpretable"], control == 0x1000u),
                        "closed or busy OTP bank is indeterminate");
                    Check(control == 0x1000u ? Object.Equals(logs[2]["ocotp_boot_search_nibble"], 4u)
                        : logs[2]["ocotp_boot_search_nibble"] == null, "no false fuse-zero claim");
                    session.Stop();
                    Check(session.Stopped && reports.Reads == 0 && reports.Sets == 2,
                        "INFO then STOP, zero NAND pages");
                }
            });
        }
        Case(() => {
            var reports = new FixtureReports { Reads = 1 };
            using (var session = new Session(reports, FixtureReports.Build, 0))
            {
                Reject(() => session.Info());
                Check(session.Faulted, "nonzero pages_read poisons diagnostic session");
            }
        });
        InfoDiagnosticContracts();
        int arm = 0;
        if (vectors != null)
        {
            var json = new JavaScriptSerializer { MaxJsonLength = 1024 * 1024 };
            var root = json.DeserializeObject(File.ReadAllText(vectors)) as Dictionary<string, object>;
            Check(root != null && Object.Equals(root["schema"], "aspex.reader-v2.boot-info-vectors.v1"), "boot ARM vector schema");
            foreach (var item in (object[])root["vectors"])
            {
                var row = (Dictionary<string, object>)item;
                Operation op = (Operation)Convert.ToUInt32(row["operation"]);
                uint sequence = Convert.ToUInt32(row["sequence"]);
                byte[] response = Wire.Unhex((string)row["response_hex"], Wire.FeatureBytes);
                Check(Wire.Hex(Wire.Request(op, sequence, 0)) == (string)row["request_hex"], "linked ARM request matches C#");
                byte[] data = Wire.Response(op, sequence, 0, response);
                if (op == Operation.Info)
                {
                    var info = new Identity(data); info.Require((string)root["build_id"]);
                    Check(info.PagesRead == 0 && info.OcotpControl == Convert.ToUInt32(row["ctrl"]) &&
                        info.OcotpShadow == Convert.ToUInt32(row["shadow"]) && info.ChipId == Convert.ToUInt32(row["chipid"]),
                        "linked ARM fixed registers and zero-page identity match C#");
                }
                arm++;
            }
        }
        return new Dictionary<string, object> {
            { "schema", "aspex.csharp-boot-info-contracts.v1" }, { "status", "passed" },
            { "cases", cases }, { "assertions", assertions }, { "arm_vectors", arm },
            { "info_payload_bytes", 76 }, { "native_device_calls", 0 },
            { "physical_device_acceptance", false }, { "maximum_nand_page_reads", 0 }
        };
    }
}
}
#endif
