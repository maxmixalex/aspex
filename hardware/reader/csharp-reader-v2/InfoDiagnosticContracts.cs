// MIT. Rejected INFO evidence remains observable without relaxing device admission.
using System;
using System.Collections.Generic;
using System.IO;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
internal static partial class Contracts
{
    private static void InfoDiagnosticContracts()
    {
        Case(() =>
             {
                 int[] offsets = { 0, 8, 12, 16, 20, 24, 32, 48, 52, 56, 60 };
                 string[] fields = { "nand_id", "main_bytes", "spare_bytes", "page_count",
                     "block_pages", "raw_mode", "build_id", "page_bytes", "feature_bytes",
                     "transport_version", "reserved" };
                 for (int i = 0; i < offsets.Length; ++i)
                 {
                     int offset = offsets[i];
                     var transport = new FixtureReports { Mutate = response => {
                         response[33 + offset] ^= 1;
                         Wire.Put(response, 25, Wire.Crc(response, 33, Wire.InfoBytes));
                         Wire.Put(response, 29, Wire.Crc(response, 1, 28));
                     } };
                     var records = new List<Dictionary<string, object>>();
                     using (var session = new Session(transport, FixtureReports.Build, 0))
                     {
                         string failure = null;
                         try { session.Info(records.Add); }
                         catch (IOException error) { failure = error.Message; }
                         Check(failure != null && failure.Contains("Reader INFO " + fields[i] +
                                   " mismatch: actual=") && failure.Contains("required"),
                               "rejected INFO names the actual and required field");
                         Check(records.Count == (offset == 60 ? 1 : 2) &&
                                   Object.Equals(records[0]["event"], "reader-info-response") &&
                                   Object.Equals(records[0]["payload_bytes"], Wire.InfoBytes) &&
                                   Object.Equals(records[0]["frame_integrity_validated"], true),
                               "bounded raw INFO precedes field validation");
                         byte[] raw = Wire.Unhex((string)records[0]["payload_hex"], Wire.InfoBytes);
                         for (int j = 0; j < raw.Length; ++j)
                             Check(raw[j] == transport.LastResponse[33 + j],
                                   "rejected INFO raw bytes are preserved exactly");
                         foreach (var record in records)
                             Check(Object.Equals(record["identity_accepted"], false) &&
                                       Data.Serializer().Serialize(record).Length < 16384,
                                   "observed INFO is bounded and never mislabeled accepted");
                         Reject(() => session.Page(0));
                         Reject(() => session.Stop());
                         Reject(() => session.Info(records.Add));
                         Check(session.Faulted && transport.Sets == 1 && transport.Gets == 1,
                               "rejected observed INFO cannot read, STOP or retry");
                     }
                 }
             });
        Case(() =>
             {
                 var transport = new FixtureReports { Mutate = response => response[33] ^= 1 };
                 var records = new List<Dictionary<string, object>>();
                 using (var session = new Session(transport, FixtureReports.Build, 0))
                 {
                     Reject(() => session.Info(records.Add));
                     Check(records.Count == 0 && session.Faulted,
                           "invalid frame CRC never becomes a validated INFO observation");
                 }
             });
    }
}
}
