param(
    [Parameter(Mandatory=$true)][string]$PackageRoot,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$ManagerSha256,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{64}$')][string]$AdmissionSha256
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)
$child = $null
$childStarted = $false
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
    if (!(Test-Path -LiteralPath $Path -PathType Leaf) -or
        (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Digest) {
        throw 'The setup files do not match this package. Nothing was loaded.'
    }
}

try {
    Check-File $manager $ManagerSha256
    Check-File $loader $loaderDigest
    Check-File $admission $AdmissionSha256
    if (!(Test-Path -LiteralPath $config -PathType Leaf) -or
        !(Test-Path -LiteralPath $backup -PathType Container)) {
        throw 'The complete setup folder is required. Nothing was loaded.'
    }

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
    Check-File $manager $ManagerSha256
    $arguments = @(
        '--deployment-config', $config,
        '--deployment-admission', $admission,
        '--deployment-admission-sha256', $AdmissionSha256,
        '--deployment-backup', $backup,
        '--loader-results', $loading
    )
    [Console]::WriteLine('加载完成，正在打开 Aspex。')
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
}
