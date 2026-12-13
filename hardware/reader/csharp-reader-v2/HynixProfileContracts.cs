// MIT. Exact observed Hynix ID, unchanged fixed geometry and read-only session.
using System;
using System.Collections.Generic;
using System.IO;

namespace Aspex.ReaderV2 {
internal static partial class Contracts {
  private const string HynixId = "adf1001dadf1001d";
  private static void HynixProfileContracts() {
    Case(() => {
      var reports = new FixtureReports { NandId = HynixId };
      using (var session = new Session(reports, FixtureReports.Build, 0)) {
        Check(session.Info().NandId == HynixId, "exact Hynix INFO admitted");
        session.Stop();
        Check(reports.Reads == 0 && session.Stopped && reports.Sets == 2,
              "Hynix INFO-only terminates with STOP and no page read");
      }
    });
    Case(() => {
      var reports = new FixtureReports { NandId = HynixId };
      using (var session = new Session(reports, FixtureReports.Build, 0)) using (
          var first = new MemoryStream()) using (var second = new MemoryStream()) {
        var receipt = Acquisition.TwoPass(session, first, second, 63, 2, null, null);
        Check(reports.Reads == 4 && session.Stopped && first.Length == 2 * 2112 &&
                  second.Length == first.Length && receipt != null,
              "Hynix two-pass raw+spare crosses block boundary and stops");
      }
    });
    Case(() => {
      for (int index = 0; index < 8; ++index) {
        byte[] id = Wire.Unhex(HynixId, 8);
        id[index] ^= (byte)(index == 2 ? 0x80 : 1);
        var reports = new FixtureReports { NandId = Wire.Hex(id) };
        using (var session = new Session(reports, FixtureReports.Build, 0)) {
          Reject(() => session.Info());
          Reject(() => session.Page(0));
          Reject(() => session.Stop());
          Check(session.Faulted && reports.Reads == 0 && reports.Sets == 1,
                "neighboring/partial Hynix ID never enables read or retry");
        }
      }
    });
    Case(() => {
      // Exact observed old payload: known ID does not override missing geometry.
      byte[] raw = Wire.Unhex("adf1001dadf1001d0000000000000000000000000000000001000000000000000d" +
                                  "1bae6b6345418431116f1827d8032940080000610800000200000000000000",
                              64);
      Reject(() => new Identity(raw).Require("0d1bae6b6345418431116f1827d80329"));
      var reports = new FixtureReports { NandId = HynixId };
      using (var session = new Session(reports, FixtureReports.Build, 0)) {
        using (var first = new MemoryStream()) using (var second = new MemoryStream()) {
          Reject(() => Acquisition.TwoPass(session, first, second, 0, 2, null,
            (pass, page) => { if (pass == 1) reports.NandId = "ecf1009540000000"; }));
          Check(session.Faulted && reports.Reads == 2 && second.Length == 0,
                "switching supported identities blocks the second pass");
        }
      }
    });
  }
}
}
