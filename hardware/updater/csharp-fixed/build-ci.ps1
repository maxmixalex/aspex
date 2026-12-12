param([string]$OutputRoot = "")
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
$reader = Join-Path $repo 'hardware/reader/csharp-reader-v2'
if (!$OutputRoot) { $OutputRoot = Join-Path $repo 'dist/windows-fixed-updater' }
if (Test-Path $OutputRoot) { throw 'Use a fresh fixed-updater output directory' }
$kit = Join-Path $OutputRoot 'aspex-fixed-updater-loader'
$evidence = Join-Path $OutputRoot 'validation'
New-Item -ItemType Directory $kit, $evidence | Out-Null
function Hash([string]$Path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant() }
function Json([string]$Path, $Value) { $Value | ConvertTo-Json -Depth 30 | Set-Content -LiteralPath $Path -Encoding utf8 }
function RunOffline([string]$Executable, [string]$Argument, [int]$ExpectedExit, [string]$Label) {
    # Capture expected rejection stderr without PowerShell treating it as a
    # terminating error. Only fixed, device-free contract arguments are used.
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $Executable
    $start.Arguments = $Argument
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $child = [Diagnostics.Process]::new()
    $child.StartInfo = $start
    try {
        if (!$child.Start()) { throw "Contract process did not start: $Label" }
        $stdout = $child.StandardOutput.ReadToEndAsync()
        $stderr = $child.StandardError.ReadToEndAsync()
        if (!$child.WaitForExit(30000)) {
            $child.Kill()
            $child.WaitForExit()
            throw "Contract process timed out: $Label"
        }
        $raw = $stdout.GetAwaiter().GetResult()
        $errorText = $stderr.GetAwaiter().GetResult()
        [IO.File]::WriteAllText((Join-Path $evidence ($Label + '.log')), $raw + $errorText, [Text.UTF8Encoding]::new($false))
        if ($child.ExitCode -ne $ExpectedExit) {
            Write-Host ($raw + $errorText)
            throw "Contract $Label exited $($child.ExitCode), expected $ExpectedExit"
        }
        return $raw
    } finally { $child.Dispose() }
}
$sources = @(Get-ChildItem -LiteralPath $reader -Filter '*.cs' -File | ForEach-Object { $_.FullName })
$sources += @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' -File | ForEach-Object { $_.FullName })
$sources += @('MetadataV2.cs','ValueCaps.cs') | ForEach-Object { Join-Path $repo ('hardware/reader/csharp-metadata-v2/' + $_) }
$sourceHashes = @{}
foreach ($source in $sources) {
    $relative = $source.Substring($repo.Length + 1).Replace('\','/')
    $sourceHashes[$relative] = Hash $source
    Copy-Item -LiteralPath $source -Destination $kit
}
foreach ($source in @((Join-Path $reader 'app.manifest'), (Join-Path $PSScriptRoot 'build.cmd'), (Join-Path $PSScriptRoot 'README.md'))) {
    Copy-Item -LiteralPath $source -Destination $kit
}
if (Get-ChildItem -LiteralPath $kit -Recurse -Filter '*.sb') { throw 'CI must never receive an original updater payload' }
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
$framework = & (Join-Path $reader 'framework-references.ps1') -Compiler $compiler -Evidence $evidence
$tests = @{}
$commands = [Collections.Generic.List[object]]::new()
foreach ($platform in @('x86','x64','anycpu')) {
    $target = if ($platform -eq 'anycpu') { Join-Path $kit 'Aspex.FixedUpdater.Candidate.exe' } else { Join-Path $evidence "Loader-$platform.exe" }
    $argsCommon = @('/nologo','/noconfig','/target:exe',"/platform:$platform",'/codepage:65001','/langversion:5',
        '/optimize+','/warnaserror+','/main:Aspex.FixedUpdater.FixedUpdaterProgram',"/win32manifest:$kit/app.manifest")
    $argsCommon += $framework.arguments
    $sourceArguments = @($sources | ForEach-Object { Join-Path $kit ([IO.Path]::GetFileName($_)) })
    $argsLive = $argsCommon + @("/out:$target") + $sourceArguments
    $commands.Add(@{ executable=$compiler; arguments=$argsLive })
    & $compiler @argsLive
    if ($LASTEXITCODE -ne 0) { throw "Fixed loader compile failed: $platform" }
    Copy-Item -LiteralPath (Join-Path $reader 'Aspex.ReaderV2.Contracts.exe.config') -Destination ($target + '.config')
    # No fixed payload exists in CI. Candidate rejects it before native calls.
    $null = RunOffline $target '--self-check' 1 "missing-payload-$platform"
    $null = RunOffline $target '--arbitrary-image' 2 "rejected-override-$platform"
    $fixture = Join-Path $evidence "Offline-$platform.exe"
    $argsFixture = $argsCommon + @('/define:ASPEX_FIXED_UPDATER_OFFLINE',"/out:$fixture") + $sourceArguments
    $commands.Add(@{ executable=$compiler; arguments=$argsFixture })
    & $compiler @argsFixture
    if ($LASTEXITCODE -ne 0) { throw "Offline fixture compile failed: $platform" }
    Copy-Item -LiteralPath (Join-Path $reader 'Aspex.ReaderV2.Contracts.exe.config') -Destination ($fixture + '.config')
    $raw = RunOffline $fixture '--self-check' 0 "offline-$platform"
    $test = $raw | ConvertFrom-Json
    if ($test.status -ne 'passed' -or $test.native_device_calls -ne 0 -or $test.physical_device_acceptance -or
        $test.fixed_packet_count -ne 3689 -or $test.sb_bytes -ne 176992 -or
        $test.expected_stock_sb_sha256 -ne '471915a767d1cbe4f9c1f0f919fef84984862eeb3568094c3173d09280c062b2' -or
        $test.payload_sha256 -eq $test.expected_stock_sb_sha256) { throw 'Offline scope differs' }
    foreach ($entry in @('--worker','--release-check','--arbitrary-image')) {
        $null = RunOffline $fixture $entry 2 ("blocked-$platform-" + $entry.TrimStart('-'))
    }
    $tests[$platform] = @{contracts=$test;executable_sha256=(Hash $target);fixture_sha256=(Hash $fixture)}
    Json (Join-Path $evidence "fixed-$platform.json") $tests[$platform]
}
$hashes = @{}
Get-ChildItem -LiteralPath $kit -File | ForEach-Object { $hashes[$_.Name] = Hash $_.FullName }
Json (Join-Path $kit 'kit.json') @{schema='aspex.fixed-stock-updater-code-kit.v1';source_commit=$env:GITHUB_SHA;
    sha256=$hashes;source_sha256=$sourceHashes;original_firmware_included=$false;physical_device_acceptance=$false;
    expected_sb_sha256='471915a767d1cbe4f9c1f0f919fef84984862eeb3568094c3173d09280c062b2';expected_sb_bytes=176992;
    fixed_payload_filename='original-updater.sb';entry='Aspex.FixedUpdater.Candidate.exe';updater_cdbs_sent=0}
Json (Join-Path $OutputRoot 'build-receipt.json') @{schema='aspex.fixed-stock-updater-build.v1';source_commit=$env:GITHUB_SHA;
    compiler_sha256=(Hash $compiler);framework=$framework;commands=$commands;tests=$tests;
    native_device_calls=0;original_firmware_included=$false;physical_device_acceptance=$false;
    source_sha256=$sourceHashes;build_script_sha256=(Hash $PSCommandPath);kit_sha256=(Hash (Join-Path $kit 'kit.json'))}
$zip = Join-Path $OutputRoot 'aspex-fixed-updater-loader.zip'
Compress-Archive -LiteralPath $kit -DestinationPath $zip -CompressionLevel Optimal
[IO.File]::WriteAllText(($zip + '.sha256'), ((Hash $zip) + '  ' + [IO.Path]::GetFileName($zip) + "`n"), [Text.ASCIIEncoding]::new())
$global:LASTEXITCODE = 0
