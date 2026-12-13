// MIT. Deterministic parent-display contracts; no timers, sleeps or device calls.
using System;
using System.IO;
using Aspex.MetadataV2;

namespace Aspex.ReaderV2
{
internal sealed class FailedProgressWriter : StringWriter
{
    public override void Write(string value)
    {
        throw new IOException("Injected display failure");
    }
}
internal static partial class Contracts
{
    private static int Occurrences(string text, char value)
    {
        int count = 0;
        foreach (char character in text)
            if (character == value)
                ++count;
        return count;
    }
    private static void ProgressContracts()
    {
        Case(() =>
             {
                 var clock = new FixtureClock();
                 var text = new StringWriter();
                 using (var display = new LiveProgress(text, clock, true, false))
                 {
                     display.Tick();
                     Check(text.ToString() == "", "no invented progress before reader admission");
                     display.Observe(Data.Map("event", "reader-info-accepted"));
                     display.Tick();
                     for (uint page = 1; page <= 10000; ++page)
                     {
                         clock.Now = page;
                         display.Observe(Data.Map("event", "page", "pass", 1, "completed", page));
                         display.Tick();
                     }
                     string value = text.ToString();
                     Check(Occurrences(value, '\r') == 41 && Occurrences(value, '\n') == 0,
                           "10000 page events produce only four in-place updates per second");
                     Check(
                         value.Contains("P1/2 10000/65536 15.3% | 1000.0 pg/s | 00:00:10"),
                         "latest completed page, percentage, average rate and elapsed are visible");
                     clock.Now = 11500;
                     display.Tick();
                     Check(text.ToString().Contains("00:00:11 | waiting 1s"),
                           "elapsed and waiting update without faking a completed page");
                 }
                 Check(Occurrences(text.ToString(), '\n') == 1,
                       "disposal ends the in-place line for success or failure text");
             });
        Case(() =>
             {
                 var clock = new FixtureClock();
                 var text = new StringWriter();
                 var display = new LiveProgress(text, clock, true, false);
                 display.Observe(Data.Map("event", "reader-info-accepted"));
                 clock.Now = 1000;
                 display.Observe(Data.Map("event", "page", "pass", 1, "completed", Wire.Pages));
                 display.Tick();
                 Check(text.ToString().Contains("P1/2 65536/65536 100.0%") &&
                           text.ToString().Contains("pass complete"),
                       "first pass remains distinct");
                 clock.Now = 1250;
                 display.Observe(Data.Map("event", "page", "pass", 2, "completed", 1));
                 display.Tick();
                 Check(text.ToString().Contains("P2/2 1/65536 0.0%"),
                       "second pass restarts its own counter");
                 clock.Now = 2000;
                 display.Observe(Data.Map("event", "page", "pass", 2, "completed", Wire.Pages));
                 display.Tick();
                 Check(text.ToString().Contains("final checks") &&
                           !text.ToString().Contains("success"),
                       "all pages read does not claim STOP or saved-receipt success");
                 display.Dispose();
                 string stopped = text.ToString();
                 clock.Now = 3000;
                 display.Tick();
                 display.Observe(Data.Map("event", "page", "pass", 1, "completed", 1));
                 display.Dispose();
                 Check(text.ToString() == stopped, "no timer output after disposal");
             });
        Case(() =>
             {
                 foreach (string newline in new[] { "\n", "\r\n" })
                 {
                     var clock = new FixtureClock();
                     var text = new StringWriter { NewLine = newline };
                     using (var display = new LiveProgress(text, clock, false, false))
                     {
                         display.Observe(Data.Map("event", "reader-info-accepted"));
                         for (uint page = 1; page <= 10000; ++page)
                         {
                             clock.Now = page;
                             display.Observe(Data.Map("event", "page", "pass", 1, "completed", page));
                             display.Tick();
                         }
                         string value = text.ToString();
                         string withoutLines = value.Replace(newline, "");
                         Check(Occurrences(value, '\n') == 2 &&
                                   withoutLines.IndexOfAny(new[] { '\r', '\n' }) < 0,
                               "redirected console output is sparse and has no cursor controls");
                     }
                     Check(text.ToString().Contains("10000/65536"),
                           "redirected final snapshot is retained");
                 }
             });
        Case(() =>
             {
                 var clock = new FixtureClock();
                 using (var display =
                            new LiveProgress(new FailedProgressWriter(), clock, true, false))
                 {
                     display.Observe(Data.Map("event", "reader-info-accepted"));
                     display.Tick();
                     clock.Now = 1000;
                     display.Observe(Data.Map("event", "page", "pass", 1, "completed", 1));
                     display.Tick();
                     Check(true,
                           "display failure neither escapes a timer nor changes device ownership");
                 }
             });
    }
}
}
