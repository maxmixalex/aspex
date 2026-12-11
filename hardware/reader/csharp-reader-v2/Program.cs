// MIT. Local contracts only; intentionally no live-device or ROM-download mode.
using System;
using System.Web.Script.Serialization;
namespace Aspex.ReaderV2
{
internal static class Program
{
    internal static int Main(string[] args)
    {
        if (args.Length == 2 && args[0] == "--contract-child") return Contracts.ContractChild(args[1]);
        try
        {
            string vectors = null;
            if (args.Length == 2 && args[0] == "--arm-vectors")
                vectors = args[1];
            else if (args.Length != 0 && !(args.Length == 1 && args[0] == "--self-check"))
                throw new ArgumentException("This development executable runs offline contracts " +
                                            "only; device execution is not exposed.");
            #if READER_BOOT_CONFIG
            Console.WriteLine(new JavaScriptSerializer().Serialize(Contracts.RunBoot(vectors)));
#else
            Console.WriteLine(new JavaScriptSerializer().Serialize(Contracts.Run(vectors)));
#endif
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error.ToString());
            return 1;
        }
    }
}
}
