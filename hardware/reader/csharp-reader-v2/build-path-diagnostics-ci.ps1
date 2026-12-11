param([string]$OutputRoot = "")
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
if (!$OutputRoot) { $OutputRoot = Join-Path $repo 'dist/windows-usb-path-diagnostics' }
$OutputRoot = [IO.Path]::GetFullPath($OutputRoot)
if (Test-Path $OutputRoot) { throw 'Use a fresh diagnostic output directory' }
$kit = Join-Path $OutputRoot 'aspex-usb-path-diagnostics'
$evidence = Join-Path $OutputRoot 'validation'
New-Item -ItemType Directory $kit, $evidence | Out-Null
function Hash([string]$Path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant() }
function Json([string]$Path, $Value) { $Value | ConvertTo-Json -Depth 30 | Set-Content -LiteralPath $Path -Encoding utf8 }
# Explicit source allowlist: this executable has no ROM/feature transport, session,
# workflow or embedded reader. It cannot reach those operations through a CLI mode.
$names = @('FrameworkTarget.cs','DevicePath.cs','DevicePathContracts.cs','DescriptorLog.cs','WorkerSupervisor.cs',
    'UsbPathDiagnostics.cs','UsbPathDiagnosticContracts.cs')
$sources = @($names | ForEach-Object { Join-Path $PSScriptRoot $_ })
$sources += @((Join-Path $PSScriptRoot '../csharp-metadata-v2/MetadataV2.cs'),
              (Join-Path $PSScriptRoot '../csharp-metadata-v2/ValueCaps.cs'))
foreach ($source in $sources) { Copy-Item -LiteralPath $source -Destination $kit }
foreach ($name in @('app.manifest','USB_PATH_DIAGNOSTICS.md','UsbPathDiagnostics.csproj')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $kit
}
Copy-Item -LiteralPath (Join-Path $repo 'LICENSE') -Destination $kit
$text = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'build-path-diagnostics.cmd')).Replace("`r`n","`n").Replace("`n","`r`n")
[IO.File]::WriteAllText((Join-Path $kit 'build.cmd'), $text, [Text.ASCIIEncoding]::new())
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
if (!(Test-Path $compiler)) { throw 'In-box Framework compiler missing' }
$framework = & (Join-Path $PSScriptRoot 'framework-references.ps1') -Compiler $compiler -Evidence $evidence
$commands = [Collections.Generic.List[object]]::new()
$tests = @{}
foreach ($platform in @('x86','x64','anycpu')) {
    $target = if ($platform -eq 'anycpu') { Join-Path $kit 'Aspex.UsbPathDiagnostics.exe' } else { Join-Path $evidence "Diagnostics-$platform.exe" }
    $argv = @('/nologo','/noconfig','/target:exe',"/platform:$platform",'/codepage:65001','/langversion:5','/optimize+','/warnaserror+',
        '/main:Aspex.ReaderV2.UsbPathDiagnostics',"/win32manifest:$kit/app.manifest", "/out:$target")
    $argv += $framework.arguments
    $argv += @($sources | ForEach-Object { Join-Path $kit ([IO.Path]::GetFileName($_)) })
    $commands.Add(@{ executable=$compiler; arguments=$argv })
    & $compiler @argv
    if ($LASTEXITCODE -ne 0) { throw "Diagnostic compile failed: $platform" }
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Aspex.ReaderV2.Contracts.exe.config') -Destination ($target+'.config')
    $raw = (& $target --self-check 2>&1 | Out-String)
    [IO.File]::WriteAllText((Join-Path $evidence "diagnostics-$platform.log"), $raw, [Text.UTF8Encoding]::new($false))
    if ($LASTEXITCODE -ne 0) { Write-Host $raw; throw "Diagnostic self-check failed: $platform" }
    $test = $raw | ConvertFrom-Json
    if ($test.status -ne 'passed' -or $test.native_device_calls -ne 0 -or $test.rom_commands -ne 0 -or
        $test.code_downloads -ne 0 -or $test.feature_reports -ne 0 -or $test.nand_page_reads -ne 0 -or
        $test.embedded_resources -ne 0 -or !$test.transport_types_absent -or $test.physical_device_acceptance -or
        $test.assertions -lt 40 -or $test.diagnostic_assertions -lt 9) { throw 'Diagnostic scope/contract mismatch' }
    # Rejection occurs at argument parsing, before any worker or HID enumeration.
    & $target --info 2>$null
    if ($LASTEXITCODE -ne 1) { throw 'Diagnostic accepted a transport-like argument' }
    $tests[$platform] = @{contracts=$test;executable_sha256=(Hash $target)}
    Json (Join-Path $evidence "diagnostics-$platform.json") $tests[$platform]
}
$isolated = Join-Path $OutputRoot 'isolated-source-rebuild'
Copy-Item -LiteralPath $kit -Destination $isolated -Recurse
& $env:ComSpec /d /c (Join-Path $isolated 'build.cmd')
if ($LASTEXITCODE -ne 0) { throw 'Isolated diagnostic rebuild failed' }
$rebuilt = (& (Join-Path $isolated 'Aspex.UsbPathDiagnostics.exe') --self-check | Out-String) | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $rebuilt.status -ne 'passed' -or !$rebuilt.transport_types_absent -or
    $rebuilt.embedded_resources -ne 0 -or $rebuilt.native_device_calls -ne 0) { throw 'Isolated diagnostic verification failed' }
Json (Join-Path $evidence 'isolated-rebuild.json') $rebuilt
$hashes=@{}; Get-ChildItem -LiteralPath $kit -File | ForEach-Object { $hashes[$_.Name]=Hash $_.FullName }
Json (Join-Path $kit 'kit.json') @{schema='aspex.usb-path-diagnostics-kit.v1';source_commit=$env:GITHUB_SHA;
    sha256=$hashes;entry='Aspex.UsbPathDiagnostics.exe';embedded_sram_image=$false;rom_commands=0;
    feature_reports=0;code_downloads=0;nand_page_reads=0;physical_device_acceptance=$false}
Json (Join-Path $OutputRoot 'build-receipt.json') @{schema='aspex.usb-path-diagnostics-build.v1';source_commit=$env:GITHUB_SHA;
    compiler_sha256=(Hash $compiler);framework=$framework;commands=$commands;tests=$tests;native_device_calls=0;
    build_script_sha256=(Hash $PSCommandPath);kit_sha256=(Hash (Join-Path $kit 'kit.json'))}
$zip=Join-Path $OutputRoot 'aspex-usb-path-diagnostics.zip'
Compress-Archive -LiteralPath $kit -DestinationPath $zip -CompressionLevel Optimal
[IO.File]::WriteAllText(($zip+'.sha256'),((Hash $zip)+'  '+[IO.Path]::GetFileName($zip)+"`n"),[Text.ASCIIEncoding]::new())
Write-Host "Built metadata-only diagnostic: $zip"
