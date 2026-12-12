// MIT. Parent-only display; never issues device commands or renews worker deadlines.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Threading;

namespace Aspex.ReaderV2
{
internal sealed class LiveProgress : IDisposable
{
    private readonly object gate = new object();
    private readonly TextWriter output;
    private readonly ICommandClock clock;
    private readonly bool interactive;
    private readonly Timer timer;
    private bool active, disposed, displayFailed, rendered;
    private int pass = 1, previousWidth;
    private uint completed;
    private long started, lastPage, lastRender;

    internal LiveProgress(TextWriter output, ICommandClock clock, bool interactive, bool schedule)
    {
        if (output == null || clock == null)
            throw new ArgumentNullException("progress display");
        this.output = output;
        this.clock = clock;
        this.interactive = interactive;
        if (schedule)
            timer = new Timer(ignored => Tick(), null, 250, 250);
    }
    internal void Observe(Dictionary<string, object> record)
    {
        lock (gate)
        {
            if (disposed)
                return;
            if (Object.Equals(record["event"], "reader-info-accepted"))
            {
                active = true;
                started = lastPage = clock.Milliseconds;
            }
            if (Object.Equals(record["event"], "page"))
            {
                int nextPass = Convert.ToInt32(record["pass"]);
                uint nextPage = Convert.ToUInt32(record["completed"]);
                if (nextPass < 1 || nextPass > 2 || nextPage > Wire.Pages)
                    throw new InvalidDataException("Invalid display page counter");
                if (!active)
                {
                    active = true;
                    started = clock.Milliseconds;
                }
                pass = nextPass;
                completed = nextPage;
                lastPage = clock.Milliseconds;
            }
        }
    }
    private string Line(long now)
    {
        long elapsed = Math.Max(0, now - started), seconds = elapsed / 1000;
        double pages = (pass - 1) * (double)Wire.Pages + completed;
        double rate = elapsed == 0 ? 0 : pages * 1000 / elapsed;
        string state = completed == Wire.Pages
                           ? (pass == 2 ? " | final checks" : " | pass complete")
                       : now - lastPage >= 1000 ? " | waiting " + ((now - lastPage) / 1000) + "s"
                                                : "";
        return String.Format(CultureInfo.InvariantCulture,
                             "P{0}/2 {1}/{2} {3:0.0}% | {4:0.0} pg/s | {5:00}:{6:00}:{7:00}{8}",
                             pass, completed, Wire.Pages, completed * 100.0 / Wire.Pages, rate,
                             seconds / 3600, seconds / 60 % 60, seconds % 60, state);
    }
    private void Render(bool force)
    {
        if (!active || displayFailed)
            return;
        long now = clock.Milliseconds;
        if (!force && rendered && now - lastRender < (interactive ? 250 : 5000))
            return;
        string line = Line(now);
        if (interactive)
        {
            output.Write("\r" + line.PadRight(previousWidth));
            previousWidth = line.Length;
        }
        else
            output.WriteLine(line);
        output.Flush();
        lastRender = now;
        rendered = true;
    }
    internal void Tick()
    {
        lock (gate)
        {
            if (disposed)
                return;
            try
            {
                Render(false);
            }
            catch (IOException)
            {
                // A display sink failure cannot issue a device action or replace
                // the separately supervised, flushed acquisition journal.
                displayFailed = true;
            }
            catch (ObjectDisposedException)
            {
                displayFailed = true;
            }
        }
    }
    internal void Message(string message)
    {
        lock (gate)
        {
            if (interactive && rendered && !displayFailed)
                output.WriteLine();
            previousWidth = 0;
            rendered = false;
            output.WriteLine(message);
        }
    }
    public void Dispose()
    {
        lock (gate)
        {
            if (disposed)
                return;
            disposed = true;
            if (timer != null)
                timer.Dispose();
            try
            {
                Render(true);
                if (interactive && rendered && !displayFailed)
                    output.WriteLine();
                output.Flush();
            }
            catch (IOException)
            {
                displayFailed = true;
            }
            catch (ObjectDisposedException)
            {
                displayFailed = true;
            }
        }
    }
}
}
