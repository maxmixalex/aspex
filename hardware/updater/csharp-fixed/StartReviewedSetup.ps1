param(
    [Parameter(Mandatory=$true)][string]$PackageRoot,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$ManagerSha256,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$AdmissionSha256,
    [string]$ContinueAdmission,
    [string]$Journal,
    [string]$JobSha256,
    [string]$LoaderResults,
    [string]$CancelAdmission,
    [string]$CancelAdmissionSha256
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)
$child = $null
$childStarted = $false
$locationPushed = $false
$PackageRoot = [IO.Path]::GetFullPath($PackageRoot)
$manager = Join-Path $PackageRoot 'files\Manager\AspexManager.exe'
$loader = Join-Path $PackageRoot 'files\Loader\Aspex.FixedUpdater.Candidate.exe'
$admission = Join-Path $PackageRoot 'files\admission\prepare.json'
$config = Join-Path $PackageRoot 'files\deployment.json'
$backup = Join-Path $PackageRoot 'files\backup'
$loaderDigest = '0e26da2da9984261544870e77469b9f4680cea9e1d1eca98e6c4ac9c0e15170b'

function Show-LoaderLine([string]$Text) {
    if ($Text.StartsWith('仅连接一台')) {
        [Console]::WriteLine('按 Enter 检查连接。')
        return
    }
    foreach ($prefix in @('Aspex fixed original updater loader', '固定原厂 updater', '原厂 updater 启动', '完成后保持同一 USB', 'Type LOAD FIXED UPDATER', 'ROM transfer complete;')) {
        if ($Text.StartsWith($prefix)) { return }
    }
    if ([IO.Path]::IsPathRooted($Text) -and [IO.Path]::GetFileName($Text) -eq 'load-receipt.json') { return }
    [Console]::WriteLine($Text)
}

function Check-File([string]$Path, [string]$Digest) {
    if ($Digest -cnotmatch '^[0-9a-f]{64}$' -or
        !(Test-Path -LiteralPath $Path -PathType Leaf) -or
        (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Digest) {
        throw 'The setup files do not match this package. Nothing was loaded.'
    }
}

try {
    $continueKeys = @('ContinueAdmission', 'Journal', 'JobSha256', 'LoaderResults')
    $continuing = @($continueKeys | Where-Object { $PSBoundParameters.ContainsKey($_) }).Count -ne 0
    if ($continuing) {
        foreach ($name in $continueKeys) {
            if (!$PSBoundParameters.ContainsKey($name) -or [string]::IsNullOrWhiteSpace($PSBoundParameters[$name])) {
                throw 'The reviewed continuation parameters must all be supplied. Nothing was started.'
            }
        }
        if ($JobSha256 -cnotmatch '^[0-9a-f]{64}$') { throw 'Invalid independent transaction identity.' }
        $ContinueAdmission = [IO.Path]::GetFullPath($ContinueAdmission)
        $Journal = [IO.Path]::GetFullPath($Journal)
        $LoaderResults = [IO.Path]::GetFullPath($LoaderResults)
        $admission = $ContinueAdmission
    }
    $cancelSelected = $PSBoundParameters.ContainsKey('CancelAdmission') -or $PSBoundParameters.ContainsKey('CancelAdmissionSha256')
    if ($cancelSelected) {
        if (!$continuing -or [string]::IsNullOrWhiteSpace($CancelAdmission) -or
            [string]::IsNullOrWhiteSpace($CancelAdmissionSha256)) {
            throw 'Cancellation selection requires both original read-admission parameters and a continuation.'
        }
        $CancelAdmission = [IO.Path]::GetFullPath($CancelAdmission)
        Check-File $CancelAdmission $CancelAdmissionSha256
    }
    Push-Location -LiteralPath $PackageRoot
    $locationPushed = $true
    Check-File $manager $ManagerSha256
    Check-File $loader $loaderDigest
    Check-File $admission $AdmissionSha256
    if (!(Test-Path -LiteralPath $config -PathType Leaf) -or
        !(Test-Path -LiteralPath $backup -PathType Container)) {
        throw 'The complete setup folder is required. Nothing was loaded.'
    }

    if ($continuing) {
        $jobPath = Join-Path $Journal 'job.json'
        $returnMarker = Join-Path $Journal 'terminal-return-issued.json'
        if (Test-Path -LiteralPath $returnMarker) {
            throw 'A return was already attempted for this operation. Do not reuse this connection.'
        }
        Check-File $jobPath $JobSha256
        if ((Get-Item -LiteralPath $jobPath).Length -gt 33554432) { throw 'The saved transaction is too large.' }
        $job = Get-Content -LiteralPath $jobPath -Raw -Encoding UTF8 | ConvertFrom-Json
        $writePermit = Get-Content -LiteralPath $admission -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($writePermit.job_sha256 -cne $JobSha256 -or
            @('install-or-update', 'restore-stock') -cnotcontains $writePermit.operation) {
            throw 'The write review does not select this saved operation.'
        }
        Check-File (Join-Path $LoaderResults 'load-receipt.json') ([string]$job.bindings.loader_receipt_sha256)
        Check-File (Join-Path $LoaderResults 'run.jsonl') ([string]$job.bindings.loader_log_sha256)
        $loading = $LoaderResults
    } else {
        [Console]::WriteLine('拔下 USB，关机并取出全部电池；按住 ON/C 插入 USB，再松开。')
        [Console]::WriteLine('此步只加载临时程序。')
        # Preserve the fixed Loader's interactive confirmation. Read one character
        # at a time so its non-newline prompt remains visible; retain only one line.
        $child = New-Object Diagnostics.Process
        $child.StartInfo.FileName = $loader
        $child.StartInfo.WorkingDirectory = Split-Path -Parent $loader
        $child.StartInfo.UseShellExecute = $false
        $child.StartInfo.RedirectStandardInput = $false
        $child.StartInfo.RedirectStandardOutput = $true
        $child.StartInfo.RedirectStandardError = $false
        $child.StartInfo.StandardOutputEncoding = New-Object Text.UTF8Encoding($false)
        if (!$child.Start()) { throw 'The loader could not be started.' }
        $childStarted = $true
        $line = New-Object Text.StringBuilder
        $lastLine = ''
        $oversized = $false
        $confirmPrefix = 'Type LOAD FIXED UPDATER'
        while (($character = $child.StandardOutput.Read()) -ne -1) {
            if ($character -eq 10) {
                if ($line.Length -gt 0) {
                    $lastLine = $line.ToString().TrimEnd([char]13)
                    Show-LoaderLine $lastLine
                }
                [void]$line.Clear()
            } elseif ($line.Length -lt 32768) {
                [void]$line.Append([char]$character)
                if ($line.Length -eq $confirmPrefix.Length -and $line.ToString() -eq $confirmPrefix) {
                    [Console]::Write('确认继续：输入 LOAD FIXED UPDATER，然后按回车：')
                }
            } else {
                $oversized = $true
            }
        }
        $child.WaitForExit()
        $loaderExit = $child.ExitCode
        $child.Dispose()
        $childStarted = $false
        if ($loaderExit -ne 0) { exit $loaderExit }
        if ($line.Length -gt 0) { $lastLine = $line.ToString().TrimEnd([char]13) }
        if ($oversized -or ![IO.Path]::IsPathRooted($lastLine) -or
            [IO.Path]::GetFileName($lastLine) -ne 'load-receipt.json' -or
            !(Test-Path -LiteralPath $lastLine -PathType Leaf)) {
            throw 'The completed Loader did not identify its result. Do not run it again.'
        }
    
        # This is the result emitted by this process, never a "latest folder" scan.
        $loading = Split-Path -Parent $lastLine
    }
    Check-File $manager $ManagerSha256
    $arguments = @(
        '--deployment-config', $config,
        '--deployment-admission', $admission,
        '--deployment-admission-sha256', $AdmissionSha256,
        '--deployment-backup', $backup,
        '--loader-results', $loading
    )
    if ($continuing) {
        if (Test-Path -LiteralPath $returnMarker) { throw 'A return was already attempted; do not continue.' }
        $arguments += @('--deployment-journal', $Journal, '--deployment-job-sha256', $JobSha256)
    }
    if ($cancelSelected) {
        $arguments += @('--deployment-cancel-admission', $CancelAdmission,
            '--deployment-cancel-admission-sha256', $CancelAdmissionSha256)
    }
    [Console]::WriteLine('正在打开 Aspex。')
    & $manager @arguments
    exit $LASTEXITCODE
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($childStarted -and $null -ne $child) {
        # Do not start Manager or abandon a still-running interactive Loader.
        if (!$child.HasExited) {
            [Console]::Error.WriteLine('Waiting for the loading process to finish. Keep USB connected.')
            $child.WaitForExit()
        }
        $child.Dispose()
    }
    if ($locationPushed) { Pop-Location }
}
