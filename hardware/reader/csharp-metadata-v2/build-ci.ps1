param([string]$OutputRoot = "")
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false
$repo = (Resolve-Path (Join-Path $PSScriptRoot "../../..")).Path
if (!$OutputRoot) { $OutputRoot = Join-Path $repo "dist/windows-hid-metadata-csharp-v2" }
$OutputRoot = [IO.Path]::GetFullPath($OutputRoot)
if (Test-Path $OutputRoot) { throw "Use a fresh output directory" }
$kit = Join-Path $OutputRoot "aspex-windows-hid-metadata-csharp-v2"
$evidence = Join-Path $OutputRoot "validation"
New-Item -ItemType Directory $kit, $evidence | Out-Null
$compiler = Join-Path $env:WINDIR "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
if (!(Test-Path $compiler)) { throw "In-box .NET Framework compiler missing" }
$commands = [Collections.Generic.List[object]]::new()
function Hash([string]$Path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant() }
function Json([string]$Path, $Value) { $Value | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $Path -Encoding utf8 }
function Compile([string]$Target, [string]$Platform, [string]$Entry, [string[]]$Sources) {
    $argv = @('/nologo', '/noconfig', '/target:exe', "/platform:$Platform", '/langversion:5', '/optimize+', '/warnaserror+',
        '/r:System.dll', '/r:System.Core.dll', '/r:System.Web.Extensions.dll', "/main:$Entry",
        "/win32manifest:$PSScriptRoot/app.manifest", "/out:$Target") + $Sources
    $commands.Add(@{ executable=$compiler; arguments=$argv })
    & $compiler @argv
    if ($LASTEXITCODE -ne 0) { throw "C# compilation failed: $Target" }
}
$legacy = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'legacy-source-pin.json') -Raw | ConvertFrom-Json
foreach ($file in $legacy.files.PSObject.Properties) {
    if ((Hash (Join-Path $repo $file.Name)) -ne $file.Value) { throw "Legacy twelve-API source changed: $($file.Name)" }
}
$source = Join-Path $PSScriptRoot "MetadataV2.cs"
$valuesSource = Join-Path $PSScriptRoot "ValueCaps.cs"
$program = Join-Path $kit "Aspex.HidMetadataV2.exe"
Compile $program "anycpu" "Aspex.MetadataV2.Program" @($source, $valuesSource)
foreach ($name in @('MetadataV2.cs', 'ValueCaps.cs', 'MetadataV2.csproj', 'app.manifest', 'Aspex.HidMetadataV2.exe.config', 'README.md')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $kit
}
foreach ($name in @('build.cmd', 'run-metadata.cmd')) {
    $content = [IO.File]::ReadAllText((Join-Path $PSScriptRoot $name)).Replace("`r`n", "`n").Replace("`n", "`r`n")
    [IO.File]::WriteAllText((Join-Path $kit $name), $content, [Text.ASCIIEncoding]::new())
}
Copy-Item -LiteralPath (Join-Path $repo "LICENSE") -Destination $kit

# Independent SDK headers establish the native layouts; no device API is called.
$abiPath = Join-Path $evidence 'abi-probe.c'
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'abi-probe.c') -Destination $abiPath
$vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio/Installer/vswhere.exe"
$vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$vs) { throw "Windows SDK compiler missing" }
$vcvars = Join-Path $vs "VC/Auxiliary/Build/vcvarsall.bat"
$contracts = @{}
foreach ($platform in @('x86', 'x64')) {
    $target = Join-Path $evidence "Contracts-$platform.exe"
    Compile $target $platform "Aspex.MetadataV2.Contracts" @($source, $valuesSource, (Join-Path $PSScriptRoot "Contracts.cs"))
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Aspex.HidMetadataV2.exe.config') -Destination ($target + '.config')
    $output = (& $target | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { throw "Managed contracts failed for $platform" }
    $managed = $output | ConvertFrom-Json
    if ($managed.status -ne 'passed' -or $managed.native_device_calls -ne 0) { throw "Invalid contract receipt" }
    Json (Join-Path $evidence "contracts-$platform.json") $managed
    $abiExe = Join-Path $evidence "abi-$platform.exe"
    $abiObject = Join-Path $evidence "abi-$platform.obj"
    $abiScript = Join-Path $evidence "abi-$platform.cmd"
    $cmd = "@echo off`r`ncall `"$vcvars`" $platform >nul`r`nif errorlevel 1 exit /b 1`r`ncl.exe /nologo /W4 /WX /TC `"$abiPath`" /Fe:`"$abiExe`" /Fo:`"$abiObject`" /link hid.lib`r`n"
    [IO.File]::WriteAllText($abiScript, $cmd, [Text.ASCIIEncoding]::new())
    & $env:ComSpec /d /c $abiScript
    if ($LASTEXITCODE -ne 0) { throw "SDK ABI compile failed" }
    $native = (& $abiExe | Out-String) | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw "SDK ABI probe failed" }
    if (!$native.value_parser_signature_linked -or ($native.report_type_values -join ',') -ne '0,1,2') { throw "Native parser signature or enum mismatch" }
    if ($native.layout.PSObject.Properties.Name.Count -ne $managed.layout.PSObject.Properties.Name.Count) { throw "Layout field count mismatch" }
    foreach ($field in $native.layout.PSObject.Properties) {
        if ($managed.layout.($field.Name) -ne $field.Value) { throw "P/Invoke/SDK layout mismatch: $platform $($field.Name)" }
    }
    $fixture = (& $target --sdk-fixture $native.value_fixture_hex | Out-String) | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or !$fixture.sdk_value_fixture_decoded -or $fixture.native_device_calls -ne 0) { throw "SDK populated value-capability decode failed" }
    Json (Join-Path $evidence "windows-sdk-value-fixture-$platform.json") $fixture
    Json (Join-Path $evidence "windows-sdk-abi-$platform.json") $native
    $contracts[$platform] = @{ managed=$managed; windows_sdk=$native; independent_layout_comparison='passed'; sdk_value_fixture=$fixture; test_executable_sha256=(Hash $target); native_executable_sha256=(Hash $abiExe) }
}
$memberHashes = @{}
Get-ChildItem -LiteralPath $kit -File | ForEach-Object { $memberHashes[$_.Name] = Hash $_.FullName }
Json (Join-Path $kit 'kit.json') @{
    schema='aspex.hid-metadata-csharp-v2-kit.v1'; purpose='windows-hid-value-capabilities-metadata-only';
    dependencies='Windows10/11 in-box .NET Framework4.x; no Python or SDK installation';
    native_windows_tested=$true; physical_device_tested=$false; firmware_payload_included=$false;
    rom_commands_implemented=$false; source_commit=$env:GITHUB_SHA; sha256=$memberHashes
}
$self = (& $program --self-check | Out-String) | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $self.package_integrity -ne 'passed') { throw "Packaged self-check failed" }
Json (Join-Path $evidence 'packaged-self-check.json') $self
$nativeReport = Join-Path $evidence 'native-windows.json'
& $program --no-pause --out $nativeReport
if ($LASTEXITCODE -ne 0) { throw "Windows native metadata enumeration did not complete" }
$inspection = Get-Content -LiteralPath $nativeReport -Raw | ConvertFrom-Json
if (!$inspection.host.native_windows_execution -or $inspection.operations.handle_desired_access -ne 0 -or $inspection.native_metadata_api_count -ne 13 -or $inspection.transport_authorized -or $inspection.report_wire_lengths_verified) { throw "Invalid Windows execution report" }
$receipt = @{
    schema='aspex.hid-metadata-csharp-v2-build.v1'; source_commit=$env:GITHUB_SHA; compiler=$compiler;
    compiler_sha256=(Hash $compiler); compiler_file_version=(Get-Item $compiler).VersionInfo.FileVersion;
    commands=$commands; contracts=$contracts; packaged_self_check=$self; native_metadata_enumeration=$inspection;
    physical_device_tested=$false; device_report_io_calls=0; metadata_api_count=13; legacy_preflight_unchanged=$true; legacy_source_pin=$legacy; build_script_sha256=(Hash $PSCommandPath);
    source_sha256=(Hash $source); value_caps_source_sha256=(Hash $valuesSource); sdk_probe_source_sha256=(Hash $abiPath); tests_sha256=(Hash (Join-Path $PSScriptRoot 'Contracts.cs')); executable_sha256=(Hash $program)
}
Json (Join-Path $OutputRoot 'build-receipt.json') $receipt
$zip = Join-Path $OutputRoot 'aspex-windows-hid-metadata-csharp-v2.zip'
Compress-Archive -LiteralPath $kit -DestinationPath $zip -CompressionLevel Optimal
[IO.File]::WriteAllText(($zip + '.sha256'), ((Hash $zip) + '  ' + [IO.Path]::GetFileName($zip) + "`n"), [Text.ASCIIEncoding]::new())
Write-Host "Built runnable C# kit: $zip"
Write-Host "SHA256: $(Hash $zip)"
