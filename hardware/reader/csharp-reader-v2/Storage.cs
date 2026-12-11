// MIT. Local output transaction only. This class never opens a device.
using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

namespace Aspex.ReaderV2
{
internal static class FileAcquisition
{
    internal static string RequireOutput(string path, uint pages)
    {
        if (String.IsNullOrEmpty(path) || !Path.IsPathRooted(path))
            throw new ArgumentException("Use a new absolute output directory");
        string full = Path.GetFullPath(path);
        if (Directory.Exists(full) || File.Exists(full))
            throw new IOException("Output already exists; no files are overwritten");
        DirectoryInfo parent = Directory.GetParent(full);
        if (parent == null || !parent.Exists)
            throw new IOException("Output parent must already exist");
        for (DirectoryInfo next = parent; next != null; next = next.Parent)
            if ((next.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new IOException("Output cannot traverse a reparse point");
        if (pages == 0 || pages > Wire.Pages)
            throw new ArgumentOutOfRangeException("pages");
        string root = Path.GetPathRoot(full);
        if (root == null || root.StartsWith(@"\\", StringComparison.Ordinal))
            throw new IOException("Use a normal local disk for the acquisition");
        // LiveProgram rejects non-Windows hosts before any device entry. Pure
        // file/transport fixtures also run on Unix, where Mono may not expose the
        // container's overlay root as a DriveInfo volume. Windows always performs
        // this capacity admission before enumeration and again before file creation.
        if (Environment.OSVersion.Platform != PlatformID.Win32NT)
            return full;
        var drive = new DriveInfo(root);
        long required = Math.Max(512L * 1024 * 1024, checked((long)pages * 2112 * 2));
        if (!drive.IsReady || drive.AvailableFreeSpace < required)
            throw new IOException("The output disk needs at least 512 MiB free before acquisition");
        return full;
    }
    private static string FreshDirectory(string path, uint pages)
    {
        string full = RequireOutput(path, pages);
        Directory.CreateDirectory(full);
        if ((File.GetAttributes(full) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("Output directory became a reparse point");
        return full;
    }

    internal static void VerifyFile(string path, Dictionary<string, object> digest)
    {
        using (FileStream input = new FileStream(path, FileMode.Open, FileAccess.Read,
                                                 FileShare.Read)) using (SHA256 hash =
                                                                             SHA256.Create())
        {
            if (input.Length != Convert.ToInt64(digest["raw_bytes"]) ||
                Wire.Hex(hash.ComputeHash(input)) != (string)digest["raw_sha256"])
                throw new IOException("Saved raw bytes do not match the acquired digest");
        }
    }

    internal static Dictionary<string, object> Run(Session session, string outputDirectory,
                                                   uint first, uint count, Func<bool> cancelled,
                                                   Action<int, uint> progress)
    {
        if (session == null)
            throw new ArgumentNullException("session");
        if (first >= Wire.Pages || count == 0 || count > Wire.Pages - first)
            throw new ArgumentOutOfRangeException("count");
        Acquisition.CheckCancelled(cancelled);
        string directory = FreshDirectory(outputDirectory, count);
        string firstPart = Path.Combine(directory, "pass1.raw.partial");
        string secondPart = Path.Combine(directory, "pass2.raw.partial");
        string manifestPart = Path.Combine(directory, "receipt.json.partial");
        string manifest = Path.Combine(directory, "receipt.json");
        try
        {
            Dictionary<string, object> receipt;
            // CreateNew claims every name. Even a competing local creator
            // can cause only failure, never an overwrite of an old output.
            using (
                FileStream claim = new FileStream(
                    Path.Combine(directory, "transaction"), FileMode.CreateNew, FileAccess.Write,
                    FileShare.None)) using (FileStream a =
                                                new FileStream(
                                                    firstPart, FileMode.CreateNew, FileAccess.Write,
                                                    FileShare
                                                        .None)) using (FileStream b =
                                                                           new FileStream(
                                                                               secondPart,
                                                                               FileMode.CreateNew,
                                                                               FileAccess.Write,
                                                                               FileShare.None))
            {
                byte[] marker = Encoding.ASCII.GetBytes("aspex.reader-v2.output.v1\n");
                claim.Write(marker, 0, marker.Length);
                claim.Flush(true);
                receipt = Acquisition.TwoPass(session, a, b, first, count, cancelled, progress);
                Acquisition.CheckCancelled(cancelled);
                a.Flush(true);
                b.Flush(true);
            } // Close errors also prevent manifest commit.
            Acquisition.CheckCancelled(cancelled);
            VerifyFile(firstPart, (Dictionary<string, object>)receipt["pass1"]);
            VerifyFile(secondPart, (Dictionary<string, object>)receipt["pass2"]);
            Acquisition.CheckCancelled(cancelled);
            File.Move(firstPart, Path.Combine(directory, "pass1.raw"));
            File.Move(secondPart, Path.Combine(directory, "pass2.raw"));
            receipt["schema"] = "aspex.reader-v2.saved-two-pass.v1";
            receipt["status"] = "saved-two-pass-content-match";
            receipt["files"] = new string[] { "pass1.raw", "pass2.raw" };
            receipt["files_read_back_verified"] = true;
            receipt["flush_to_disk_requested"] = true;
            // OS flush/readback is not a power-loss or physical-media proof.
            receipt["output_durability_verified"] = false;
            byte[] json = new UTF8Encoding(false, true)
                              .GetBytes(new JavaScriptSerializer().Serialize(receipt) + "\n");
            using (FileStream metadata = new FileStream(manifestPart, FileMode.CreateNew,
                                                        FileAccess.Write, FileShare.None))
            {
                metadata.Write(json, 0, json.Length);
                metadata.Flush(true);
            }
            Acquisition.CheckCancelled(cancelled);
            File.Move(manifestPart, manifest); // Sole completed-output commit point.
            return receipt;
        }
        catch
        {
            session.Poison();
            // Preserve partial files for diagnosis; never silently delete,
            // overwrite, retry, or turn a failed commit into a success.
            throw;
        }
    }
}
}
