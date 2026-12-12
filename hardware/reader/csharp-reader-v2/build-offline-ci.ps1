param([string]$OutputRoot = '', [switch]$LauncherFixtureOnly)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
if (!$OutputRoot) {
    $folder = if ($LauncherFixtureOnly) { 'dist/windows-reader-launcher-fixture' } else { 'dist/windows-reader-offline-checks' }
    $OutputRoot = Join-Path $repo $folder
}
if (Test-Path -LiteralPath $OutputRoot) { throw 'Use a fresh offline output directory' }
$kit = Join-Path $OutputRoot 'aspex-windows-offline-checks'
New-Item -ItemType Directory -Path $kit | Out-Null
$contracts = Join-Path $repo 'dist/windows-reader-v2-contracts'
$candidate = Join-Path $repo 'dist/windows-reader-v2-candidate'
function Hash([string]$Path) { (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() }
function Manifest([string]$Directory) {
    $hashes = @{}
    Get-ChildItem -LiteralPath $Directory -File | Where-Object { $_.Name -ne 'offline-kit.json' } | ForEach-Object { $hashes[$_.Name] = Hash $_.FullName }
    @{schema='aspex.reader.offline-windows-kit.v2';launcher_fixture_only=[bool]$LauncherFixtureOnly;public_source_commit=$env:GITHUB_SHA;windows_ci_run=$env:GITHUB_RUN_ID;sha256=$hashes} |
        ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $Directory 'offline-kit.json') -Encoding utf8
}
if ($LauncherFixtureOnly) {
    # Independent host-shell contract: these are explicitly labeled fixtures,
    # not Reader builds or evidence of Reader/ARM/device acceptance.
    $contracts = Join-Path $OutputRoot 'fixture-inputs/contracts'
    $candidate = Join-Path $OutputRoot 'fixture-inputs/candidate'
    $contractKit = Join-Path $contracts 'aspex-reader-v2-offline-contracts'
    $candidateKit = Join-Path $candidate 'aspex-reader-info-candidate'
    $fixtureEvidence = Join-Path $OutputRoot 'fixture-inputs/validation'
    New-Item -ItemType Directory -Path $contractKit,$candidateKit,$fixtureEvidence | Out-Null
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    $framework = & (Join-Path $PSScriptRoot 'framework-references.ps1') -Compiler $compiler -Evidence $fixtureEvidence
    $reply = @{fixture_only=$true;status='passed';native_device_calls=0;physical_device_acceptance=$false;arm_vectors=18;synthetic_rom_vectors=5;attempt_scope='info-and-stop-only';backup_entry_available=$false;maximum_nand_page_reads=0} | ConvertTo-Json -Compress
    $fixtureSource = Join-Path $OutputRoot 'fixture-child.cs'
    [IO.File]::WriteAllText($fixtureSource, ('class LauncherFixture { static int Main() { System.Console.WriteLine(@"' + $reply.Replace('"','""') + '"); return 0; } }'), [Text.ASCIIEncoding]::new())
    foreach ($pair in @(@($contractKit,'Aspex.ReaderV2.Contracts.exe'),@($candidateKit,'Aspex.ReaderInfo.Candidate.exe'))) {
        $fixtureArgs = @('/nologo','/noconfig','/target:exe',('/out:' + (Join-Path $pair[0] $pair[1]))) + $framework.arguments + @($fixtureSource)
        & $compiler @fixtureArgs
        if ($LASTEXITCODE -ne 0) { throw 'Could not compile independent launcher fixture' }
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Aspex.ReaderV2.Contracts.exe.config') -Destination (Join-Path $pair[0] ($pair[1]+'.config'))
    }
    foreach ($name in @('arm-vectors.json','rom-vectors.json')) { [IO.File]::WriteAllText((Join-Path $contractKit $name), '{"fixture_only":true}', [Text.ASCIIEncoding]::new()) }
    foreach ($directory in @($contracts,$candidate)) { @{schema='aspex.reader.launcher-fixture-build.v1';fixture_only=$true;framework=$framework;source_sha256=(Hash $fixtureSource);native_device_calls=0} | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath (Join-Path $directory 'build-receipt.json') -Encoding utf8 }
    Compress-Archive -LiteralPath $contractKit -DestinationPath (Join-Path $contracts 'aspex-reader-v2-offline-contracts.zip')
    Compress-Archive -LiteralPath $candidateKit -DestinationPath (Join-Path $candidate 'aspex-reader-info-candidate.zip')
}
foreach ($name in @('Aspex.ReaderV2.Contracts.exe','Aspex.ReaderV2.Contracts.exe.config','arm-vectors.json','rom-vectors.json')) {
    Copy-Item -LiteralPath (Join-Path $contracts ('aspex-reader-v2-offline-contracts/' + $name)) -Destination $kit
}
foreach ($name in @('Aspex.ReaderInfo.Candidate.exe','Aspex.ReaderInfo.Candidate.exe.config')) {
    Copy-Item -LiteralPath (Join-Path $candidate ('aspex-reader-info-candidate/' + $name)) -Destination $kit
}
foreach ($name in @('Run-OfflineChecks.ps1','run-offline-checks.cmd','OFFLINE_CHECKS.zh-CN.md')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $kit
}
Copy-Item -LiteralPath (Join-Path $contracts 'build-receipt.json') -Destination (Join-Path $kit 'contracts-windows-build-receipt.json')
Copy-Item -LiteralPath (Join-Path $candidate 'build-receipt.json') -Destination (Join-Path $kit 'candidate-windows-build-receipt.json')
Copy-Item -LiteralPath (Join-Path $contracts 'aspex-reader-v2-offline-contracts.zip') -Destination $kit
Copy-Item -LiteralPath (Join-Path $candidate 'aspex-reader-info-candidate.zip') -Destination $kit
Manifest $kit
# Exercise the shipped .cmd on both paths. In particular pwsh -> cmd -> WinPS
# inherits pwsh's module path unless the wrapper selects the WinPS modules.
& $env:ComSpec /d /c ('call "' + (Join-Path $kit 'run-offline-checks.cmd') + '" <nul')
if ($LASTEXITCODE -ne 0) { throw 'Packaged offline launcher failed' }
$summary = Get-ChildItem -LiteralPath (Join-Path $kit 'offline-results') -Recurse -Filter 'run-summary.json' |
    ForEach-Object { Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-Json }
if ($summary.status -ne 'passed' -or $summary.tests.Count -ne 4 -or @($summary.tests | Where-Object { $_.exit_code -ne 0 }).Count) { throw 'Offline launcher did not retain all numeric success codes' }
Copy-Item -LiteralPath (Join-Path $kit 'offline-results') -Destination (Join-Path $OutputRoot 'launcher-success') -Recurse
Remove-Item -LiteralPath (Join-Path $kit 'offline-results') -Recurse -Force
# A real exit-7 child proves the failure report keeps a numeric code, and the
# .cmd entry preserves the PowerShell failure code even after its final pause.
$failure = Join-Path $OutputRoot 'launcher-failure-fixture'
Copy-Item -LiteralPath $kit -Destination $failure -Recurse
$source = Join-Path $OutputRoot 'failure-child.cs'
[IO.File]::WriteAllText($source, 'class FailureChild { static int Main() { System.Console.Error.WriteLine("intentional exit-code fixture"); return 7; } }', [Text.ASCIIEncoding]::new())
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
& $compiler /nologo /target:exe (('/out:') + (Join-Path $failure 'Aspex.ReaderV2.Contracts.exe')) $source
if ($LASTEXITCODE -ne 0) { throw 'Could not compile offline launcher failure fixture' }
# First establish that this is an executable returning 7, not a missing file,
# compiler failure, or a launcher-wide exit code. Process avoids PowerShell's
# native stderr policy changing the meaning of the intentional error output.
$probe = [Diagnostics.Process]::new()
$probe.StartInfo = [Diagnostics.ProcessStartInfo]::new()
$probe.StartInfo.FileName = Join-Path $failure 'Aspex.ReaderV2.Contracts.exe'
$probe.StartInfo.UseShellExecute = $false
$probe.StartInfo.RedirectStandardError = $true
try {
    if (!$probe.Start()) { throw 'Could not start the exit-7 fixture' }
    $probeError = $probe.StandardError.ReadToEnd()
    $probe.WaitForExit()
    $probeCode = $probe.ExitCode
    if ($probeCode -ne 7 -or $probeError.Trim() -ne 'intentional exit-code fixture') { throw 'Exit-7 fixture itself is invalid' }
} finally { $probe.Dispose() }
Manifest $failure
& $env:ComSpec /d /c ('call "' + (Join-Path $failure 'run-offline-checks.cmd') + '" <nul')
if ($LASTEXITCODE -ne 1) { throw 'Offline .cmd did not propagate failure' }
$failed = Get-ChildItem -LiteralPath (Join-Path $failure 'offline-results') -Recurse -Filter 'run-summary.json' |
    ForEach-Object { Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-Json }
# Retain setup errors separately from native child exit codes. A failed hash
# admission starts no children and must never be mislabeled as exit-code loss.
$failed | ConvertTo-Json -Depth 20 | Write-Host
if ($failed.files_verified -ne $true -or $failed.error) { throw ('Failure fixture never reached child tests: ' + $failed.error) }
if ($failed.status -ne 'failed' -or $failed.tests.Count -ne 4 -or
    $failed.tests[0].exit_code -ne 7 -or $failed.tests[1].exit_code -ne 7 -or
    $failed.tests[2].exit_code -ne 0 -or $failed.tests[3].exit_code -ne 0) { throw 'Offline launcher lost native failure exit codes' }
if ($LauncherFixtureOnly) {
    Write-Host 'Independent Windows launcher fixtures passed: child 7,7,0,0; wrapper 1.'
    # The native failure above is expected and fully asserted. GitHub's pwsh
    # wrapper otherwise returns its remaining LASTEXITCODE (1) for this test.
    exit 0
}
$zip = Join-Path $OutputRoot 'aspex-windows-offline-checks.zip'
Compress-Archive -LiteralPath $kit -DestinationPath $zip -CompressionLevel Optimal
[IO.File]::WriteAllText(($zip + '.sha256'), ((Hash $zip) + '  aspex-windows-offline-checks.zip' + "`n"), [Text.ASCIIEncoding]::new())
exit 0
