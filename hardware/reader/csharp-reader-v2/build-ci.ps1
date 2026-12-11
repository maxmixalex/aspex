param([Parameter(Mandatory=$true)][string]$ArmContracts, [string]$OutputRoot = "")
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false
$repo = (Resolve-Path (Join-Path $PSScriptRoot "../../..")).Path
if (!$OutputRoot) { $OutputRoot = Join-Path $repo "dist/windows-reader-v2-contracts" }
$OutputRoot = [IO.Path]::GetFullPath($OutputRoot)
if (Test-Path $OutputRoot) { throw "Use a fresh output directory" }
$kit = Join-Path $OutputRoot "aspex-reader-v2-offline-contracts"
$evidence = Join-Path $OutputRoot "validation"
New-Item -ItemType Directory $kit, $evidence | Out-Null
function Hash([string]$Path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant() }
function Json([string]$Path, $Value) { $Value | ConvertTo-Json -Depth 30 | Set-Content -LiteralPath $Path -Encoding utf8 }
$armReceipt = Get-Content -LiteralPath (Join-Path $ArmContracts 'checks.json') -Raw | ConvertFrom-Json
$v1Receipt = Get-Content -LiteralPath (Join-Path $ArmContracts 'legacy-v1-checks.json') -Raw | ConvertFrom-Json
if ($v1Receipt.status -ne 'pass' -or $v1Receipt.physical_device_acceptance) { throw 'Default v1 regression failed' }
$vectors = Join-Path $ArmContracts 'arm-vectors.json'
$romVectors = Join-Path $ArmContracts 'rom-vectors.json'
if ($armReceipt.status -ne 'PASS' -or $armReceipt.physical_device_acceptance -or (Hash $vectors) -ne $armReceipt.vectors_sha256) { throw 'Invalid linked ARM contract input' }
if ((Hash $romVectors) -ne $armReceipt.rom_vectors_sha256) { throw 'Invalid synthetic ROM codec vector input' }
$legacy = Get-Content -LiteralPath (Join-Path $PSScriptRoot '../csharp-metadata-v2/legacy-source-pin.json') -Raw | ConvertFrom-Json
foreach ($file in $legacy.files.PSObject.Properties) { if ((Hash (Join-Path $repo $file.Name)) -ne $file.Value) { throw "Legacy preflight changed: $($file.Name)" } }
$compiler = Join-Path $env:WINDIR "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
if (!(Test-Path $compiler)) { throw "In-box Framework compiler missing" }
$framework = & (Join-Path $PSScriptRoot 'framework-references.ps1') -Compiler $compiler -Evidence $evidence
$sources = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' -File | Sort-Object Name | ForEach-Object { $_.FullName })
$sources += @((Join-Path $PSScriptRoot '../csharp-metadata-v2/MetadataV2.cs'),(Join-Path $PSScriptRoot '../csharp-metadata-v2/ValueCaps.cs'))
$commands = [Collections.Generic.List[object]]::new()
function Compile([string]$Target, [string]$Platform) {
    $argv = @('/nologo','/noconfig','/target:exe',"/platform:$Platform",'/codepage:65001','/langversion:5','/optimize+','/warnaserror+',
        '/main:Aspex.ReaderV2.Program',
        "/win32manifest:$PSScriptRoot/app.manifest", "/out:$Target") + $framework.arguments + $sources
    $commands.Add(@{ executable=$compiler; arguments=$argv })
    & $compiler @argv
    if ($LASTEXITCODE -ne 0) { throw "C# compile failed: $Platform" }
}
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$vs) { throw 'Windows SDK compiler missing' }
$vcvars = Join-Path $vs 'VC/Auxiliary/Build/vcvarsall.bat'
$contracts = @{}
foreach ($platform in @('x86','x64')) {
    $target = Join-Path $evidence "Contracts-$platform.exe"
    Compile $target $platform
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Aspex.ReaderV2.Contracts.exe.config') -Destination ($target+'.config')
    $raw = (& $target --arm-vectors $vectors 2>&1 | Out-String)
    $managedExit = $LASTEXITCODE
    [IO.File]::WriteAllText((Join-Path $evidence "contracts-$platform.log"), $raw, [Text.UTF8Encoding]::new($false))
    if ($managedExit -ne 0) { Write-Host $raw; throw "Managed/ARM contract failed: $platform" }
    $managed = $raw | ConvertFrom-Json
    if ($managedExit -ne 0 -or $managed.status -ne 'passed' -or $managed.native_device_calls -ne 0 -or $managed.arm_vectors -ne 18 -or $managed.synthetic_rom_vectors -ne 5 -or $managed.physical_device_acceptance) { throw "Managed/ARM contract failed: $platform" }
    Json (Join-Path $evidence "contracts-$platform.json") $managed
    $probe = Join-Path $PSScriptRoot 'abi-features.c'
    $nativeExe = Join-Path $evidence "abi-$platform.exe"
    $nativeObj = Join-Path $evidence "abi-$platform.obj"
    $script = Join-Path $evidence "abi-$platform.cmd"
    $text = "@echo off`r`ncall `"$vcvars`" $platform >nul`r`nif errorlevel 1 exit /b 1`r`ncl.exe /nologo /W4 /WX /TC `"$probe`" /Fe:`"$nativeExe`" /Fo:`"$nativeObj`" /link hid.lib setupapi.lib cfgmgr32.lib`r`n"
    [IO.File]::WriteAllText($script,$text,[Text.ASCIIEncoding]::new())
    $commands.Add(@{ executable=$env:ComSpec; arguments=@('/d','/c',$script); script_contents=$text; source_sha256=(Hash $probe) })
    & $env:ComSpec /d /c $script
    if ($LASTEXITCODE -ne 0) { throw "SDK probe compile failed: $platform" }
    $native = (& $nativeExe | Out-String) | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $native.status -ne 'passed' -or $native.boolean_bytes -ne 1 -or $native.ulong_bytes -ne 4 -or $native.pointer_bytes -ne $managed.pointer_bytes -or !$native.feature_signatures_linked -or !$native.rom_and_job_signatures_linked -or $native.native_device_calls -ne 0) { throw "Native SDK signature mismatch: $platform" }
    Json (Join-Path $evidence "sdk-features-$platform.json") $native
    $contracts[$platform] = @{ managed=$managed; sdk=$native; executable_sha256=(Hash $target); sdk_executable_sha256=(Hash $nativeExe) }
}
$program = Join-Path $kit 'Aspex.ReaderV2.Contracts.exe'
Compile $program 'anycpu'
foreach ($source in $sources) { Copy-Item -LiteralPath $source -Destination $kit }
foreach ($name in @('app.manifest','Aspex.ReaderV2.Contracts.exe.config','README.md','ROM_PROTOCOL.md','ROM_STATUS_REVIEW.md','LIVE_README.md','USB_PATH_DIAGNOSTICS.md','ReaderV2.csproj')) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $kit }
$content = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'build.cmd')).Replace("`r`n","`n").Replace("`n","`r`n")
[IO.File]::WriteAllText((Join-Path $kit 'build.cmd'),$content,[Text.ASCIIEncoding]::new())
Copy-Item -LiteralPath (Join-Path $repo 'LICENSE') -Destination $kit
Copy-Item -LiteralPath (Join-Path $PSScriptRoot '../references.json') -Destination $kit
Copy-Item -LiteralPath $vectors -Destination $kit
Copy-Item -LiteralPath $romVectors -Destination $kit
Copy-Item -LiteralPath (Join-Path $ArmContracts 'checks.json') -Destination (Join-Path $evidence 'arm-checks.json')
Copy-Item -LiteralPath (Join-Path $ArmContracts 'legacy-v1-checks.json') -Destination (Join-Path $evidence 'legacy-v1-checks.json')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'abi-features.c') -Destination $evidence
$offline = (& $program --self-check | Out-String) | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $offline.native_device_calls -ne 0 -or $offline.status -ne 'passed') { throw 'Packaged offline self-check failed' }
$rebuild = Join-Path $OutputRoot 'isolated-source-rebuild'
Copy-Item -LiteralPath $kit -Destination $rebuild -Recurse
& $env:ComSpec /d /c (Join-Path $rebuild 'build.cmd')
if ($LASTEXITCODE -ne 0) { throw 'Isolated kit source rebuild failed' }
$rebuilt = (& (Join-Path $rebuild 'Aspex.ReaderV2.Contracts.exe') --arm-vectors (Join-Path $rebuild 'arm-vectors.json') | Out-String) | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $rebuilt.status -ne 'passed' -or $rebuilt.native_device_calls -ne 0 -or $rebuilt.arm_vectors -ne 18 -or $rebuilt.synthetic_rom_vectors -ne 5) { throw 'Isolated rebuilt kit contract failed' }
Json (Join-Path $evidence 'isolated-rebuild.json') $rebuilt
$hashes = @{};Get-ChildItem -LiteralPath $kit -File | ForEach-Object { $hashes[$_.Name]=Hash $_.FullName }
Json (Join-Path $kit 'kit.json') @{schema='aspex.reader-v2.offline-kit.v1';source_commit=$env:GITHUB_SHA;native_device_calls=0;physical_device_acceptance=$false;firmware_payload_included=$false;live_device_cli_implemented=$false;sha256=$hashes}
$sourceHashes=@{};foreach($source in $sources) {$sourceHashes[[IO.Path]::GetRelativePath($repo,$source).Replace('\','/')]=Hash $source}
$receipt=@{schema='aspex.reader-v2.windows-contract-build.v1';source_commit=$env:GITHUB_SHA;compiler=$compiler;compiler_sha256=(Hash $compiler);framework=$framework;commands=$commands;contracts=$contracts;arm_vectors_sha256=(Hash $vectors);rom_vectors_sha256=(Hash $romVectors);arm_contract=$armReceipt;offline_self_check=$offline;source_sha256=$sourceHashes;sdk_probe_sha256=(Hash (Join-Path $PSScriptRoot 'abi-features.c'));build_script_sha256=(Hash $PSCommandPath);legacy_preflight_unchanged=$true;native_device_calls=0;physical_device_acceptance=$false;executable_sha256=(Hash $program)}
Json (Join-Path $OutputRoot 'build-receipt.json') $receipt
$zip=Join-Path $OutputRoot 'aspex-reader-v2-offline-contracts.zip'
Compress-Archive -LiteralPath $kit -DestinationPath $zip -CompressionLevel Optimal
[IO.File]::WriteAllText(($zip+'.sha256'),((Hash $zip)+'  '+[IO.Path]::GetFileName($zip)+"`n"),[Text.ASCIIEncoding]::new())
Write-Host "Built offline contracts: $zip"
