param([string]$Destination = '')
$ErrorActionPreference = 'Stop'
if (!$Destination) { $Destination = Join-Path $env:RUNNER_TEMP 'aspex-net452-reference-1.0.3' }
if (Test-Path -LiteralPath $Destination) { throw 'Use a fresh Framework reference directory' }
$archive = $Destination + '.zip'
$url = 'https://api.nuget.org/v3-flatcontainer/microsoft.netframework.referenceassemblies.net452/1.0.3/microsoft.netframework.referenceassemblies.net452.1.0.3.nupkg'
Invoke-WebRequest -Uri $url -OutFile $archive
$hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
if ($hash -ne '4533ee146f03ee09f020d12812d02a9959b8a135bc2b867ceefd68e030de2cc2') { throw 'Framework reference package SHA-256 mismatch' }
Expand-Archive -LiteralPath $archive -DestinationPath $Destination
$directory = Join-Path $Destination 'build/.NETFramework/v4.5.2'
if (!(Test-Path -LiteralPath (Join-Path $directory 'mscorlib.dll'))) { throw 'Framework reference package layout changed' }
if ($env:GITHUB_ENV) { Add-Content -LiteralPath $env:GITHUB_ENV -Value ('ASPEX_NET452_REFERENCE_DIR=' + $directory) }
Write-Host ('Framework 4.5.2 reference assemblies: ' + $directory)
