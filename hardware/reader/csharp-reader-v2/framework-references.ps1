param([Parameter(Mandatory=$true)][string]$Compiler, [Parameter(Mandatory=$true)][string]$Evidence)
$ErrorActionPreference = 'Stop'
$directory = $env:ASPEX_NET452_REFERENCE_DIR
if (!$directory) {
    $directory = Join-Path ${env:ProgramFiles(x86)} 'Reference Assemblies/Microsoft/Framework/.NETFramework/v4.5.2'
}
$names = @('mscorlib.dll','System.dll','System.Core.dll','System.Web.Extensions.dll')
$arguments = @('/nostdlib+')
$hashes = @{}
foreach ($name in $names) {
    $path = Join-Path $directory $name
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) {
        throw 'Install the .NET Framework 4.5.2 targeting pack, or set ASPEX_NET452_REFERENCE_DIR to its reference assemblies. Runtime/Mono assemblies are not a build fallback.'
    }
    $arguments += ('/r:' + [IO.Path]::GetFullPath($path))
    $hashes[$name] = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}
# This overload caused a real Windows MissingMethodException after a Mono build.
# A compile against the intended Framework API must reject it before packaging.
$probe = Join-Path $Evidence 'framework-api-negative.cs'
$output = Join-Path $Evidence 'framework-api-negative.dll'
[IO.File]::WriteAllText($probe, 'class UnsupportedApi { static string[] Split(string s) { return s.Split('','', System.StringSplitOptions.None); } }', [Text.ASCIIEncoding]::new())
$compilerArguments = @('/nologo','/noconfig','/target:library','/langversion:5',('/out:' + $output)) + $arguments + @($probe)
$diagnostic = (& $Compiler @compilerArguments 2>&1 | Out-String)
$probeExit = $LASTEXITCODE
[IO.File]::WriteAllText((Join-Path $Evidence 'framework-api-negative.log'), $diagnostic, [Text.UTF8Encoding]::new($false))
if ($probeExit -eq 0 -or $diagnostic -notmatch 'CS1503' -or (Test-Path -LiteralPath $output)) {
    throw 'Compiler accepted an API outside .NET Framework 4.5.2, or the negative reference probe failed unexpectedly'
}
[pscustomobject]@{ target='.NETFramework,Version=v4.5.2'; directory=$directory; sha256=$hashes; arguments=$arguments; unsupported_split_rejected=$true }
