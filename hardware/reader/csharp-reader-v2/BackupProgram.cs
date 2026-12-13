// MIT. Separate fixed two-pass entry; the INFO-only executable keeps its own Main.
namespace Aspex.ReaderV2
{
internal static class BackupProgram
{
    internal static int Main(string[] args)
    {
        return LiveProgram.Run(args, true);
    }
}
}
