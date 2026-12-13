# MIT. Windows PowerShell 5.1. Runs only offline modes; never launches an interactive entry.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$results = Join-Path $root ('offline-results/' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ') + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $results | Out-Null
$summary = [ordered]@{
    schema = 'aspex.reader.offline-windows-user-run.v2'
    started_utc = [DateTime]::UtcNow.ToString('o')
    status = 'failed'
    operating_system = [Environment]::OSVersion.VersionString
    os_64bit = [Environment]::Is64BitOperatingSystem
    powershell_64bit = [Environment]::Is64BitProcess
    powershell_version = $PSVersionTable.PSVersion.ToString()
    clr_version = [Environment]::Version.ToString()
    files_verified = $false
    physical_device_acceptance = $false
    tests = @()
}
function Write-Json([string]$Path, $Value) {
    [IO.File]::WriteAllText($Path, ($Value | ConvertTo-Json -Depth 20), [Text.UTF8Encoding]::new($false))
}
function Run-Offline([string]$Name, [string]$Executable, [string]$Arguments) {
    $record = [ordered]@{ test=$Name; status='failed'; exit_code=$null; error=$null }
    $process = New-Object Diagnostics.Process
    $process.StartInfo = New-Object Diagnostics.ProcessStartInfo
    $process.StartInfo.FileName = Join-Path $root $Executable
    $process.StartInfo.Arguments = $Arguments
    $process.StartInfo.WorkingDirectory = $root
    $process.StartInfo.UseShellExecute = $false
    $process.StartInfo.CreateNoWindow = $true
    $process.StartInfo.RedirectStandardOutput = $true
    $process.StartInfo.RedirectStandardError = $true
    try {
        if (!$process.Start()) { throw 'Could not start offline executable' }
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        $finished = $process.WaitForExit(120000)
        if (!$finished) {
            $process.Kill()
            $process.WaitForExit()
        }
        # Read ExitCode on the same Process after WaitForExit. Neither $LASTEXITCODE
        # in a different PowerShell scope nor cmd block expansion is involved.
        $record.exit_code = $process.ExitCode
        [IO.File]::WriteAllText((Join-Path $results ($Name + '.stdout.json')), $stdout.Result, [Text.UTF8Encoding]::new($false))
        [IO.File]::WriteAllText((Join-Path $results ($Name + '.stderr.log')), $stderr.Result, [Text.UTF8Encoding]::new($false))
        if (!$finished) { throw 'Offline executable exceeded 120 seconds' }
        if ($record.exit_code -ne 0) { throw ('Executable returned exit code ' + $record.exit_code) }
        $json = $stdout.Result | ConvertFrom-Json
        if ($json.native_device_calls -ne 0) { throw 'Offline scope check failed' }
        if ($Name -eq 'candidate-release') {
            if ($json.attempt_scope -ne 'info-and-stop-only' -or $json.backup_entry_available -ne $false -or $json.maximum_nand_page_reads -ne 0) { throw 'Candidate scope check failed' }
        } else {
            if ($json.status -ne 'passed' -or $json.physical_device_acceptance -ne $false) { throw 'Offline contract failed' }
            if ($Name -eq 'contracts-arm-vectors' -and ($json.arm_vectors -ne 18 -or $json.synthetic_rom_vectors -ne 5)) { throw 'ARM vector count mismatch' }
        }
        $record.status = 'passed'
    } catch { $record.error = $_.Exception.ToString() }
    finally { $process.Dispose() }
    $summary.tests += $record
    Write-Host ($Name + ': ' + $record.status + ' (exit code ' + $record.exit_code + ')')
}
try {
    $manifest = Get-Content -LiteralPath (Join-Path $root 'offline-kit.json') -Raw | ConvertFrom-Json
    $summary.public_source_commit = $manifest.public_source_commit
    $summary.windows_ci_run = $manifest.windows_ci_run
    foreach ($file in $manifest.sha256.PSObject.Properties) {
        $actual = (Get-FileHash -LiteralPath (Join-Path $root $file.Name) -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actual -ne $file.Value) { throw ('Package file changed: ' + $file.Name) }
    }
    $summary.files_verified = $true
    Run-Offline 'contracts-self-check' 'Aspex.ReaderV2.Contracts.exe' '--self-check'
    Run-Offline 'contracts-arm-vectors' 'Aspex.ReaderV2.Contracts.exe' '--arm-vectors arm-vectors.json'
    Run-Offline 'candidate-self-check' 'Aspex.ReaderInfo.Candidate.exe' '--self-check'
    Run-Offline 'candidate-release' 'Aspex.ReaderInfo.Candidate.exe' '--release-check'
    if (@($summary.tests | Where-Object { $_.status -ne 'passed' }).Count -eq 0) { $summary.status = 'passed' }
} catch { $summary.error = $_.Exception.ToString() }
finally {
    $summary.finished_utc = [DateTime]::UtcNow.ToString('o')
    Write-Json (Join-Path $results 'run-summary.json') $summary
    $archive = $results + '.zip'
    Compress-Archive -LiteralPath $results -DestinationPath $archive -CompressionLevel Optimal
    Write-Host ('Result: ' + $summary.status)
    Write-Host ('Report: ' + $archive)
}
if ($summary.status -eq 'passed') { exit 0 }
exit 1
