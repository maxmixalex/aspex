param([Parameter(Mandatory=$true)][string]$ArmContracts, [string]$OutputRoot = "", [switch]$Backup, [string]$SourceArchive = "")
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
function Hash([string]$Path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant() }
$expectedSourceCommit = if ($env:ASPEX_READER_SOURCE_COMMIT) { $env:ASPEX_READER_SOURCE_COMMIT } else { $env:GITHUB_SHA }
$sourcePackage = $null
$sourceArchiveHash = $null
$sourceManifestHash = $null
if ($SourceArchive) {
    $SourceArchive = (Resolve-Path -LiteralPath $SourceArchive).Path
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($SourceArchive)
    try {
        $manifests = @($archive.Entries | Where-Object { $_.FullName.EndsWith('/source-manifest.json') })
        if ($manifests.Count -ne 1 -or $archive.Entries.Count -gt 512) { throw 'Reader source archive manifest differs' }
        $reader = [IO.StreamReader]::new($manifests[0].Open())
        try { $sourcePackage = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
        $Version = [string]$sourcePackage.version
        if ($sourcePackage.schema -ne 'aspex.reader-v2.source-package.v1' -or
            $Version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$' -or
            $sourcePackage.source_commit -notmatch '^[0-9a-f]{40}$' -or
            ($expectedSourceCommit -and $sourcePackage.source_commit -ne $expectedSourceCommit) -or
            $sourcePackage.protocol_version -ne 2 -or $sourcePackage.transport_profile -ne 'windows-feature-v2' -or
            $sourcePackage.physical_device_acceptance -ne $false -or $sourcePackage.contains_device_backup -ne $false -or
            $sourcePackage.contains_original_firmware -ne $false -or $sourcePackage.license -ne 'MIT') {
            throw 'Reader source archive profile/commit differs'
        }
        $prefix = "aspex-reader-$Version-source/"
        if ([IO.Path]::GetFileName($SourceArchive) -ne "aspex-reader-$Version-source.zip" -or
            $manifests[0].FullName -ne ($prefix + 'source-manifest.json')) { throw 'Reader source archive name differs' }
        $expected = @($sourcePackage.sha256.PSObject.Properties)
        if ($archive.Entries.Count -ne $expected.Count + 1) { throw 'Reader source archive member count differs' }
        $seen = @{}
        foreach ($entry in $archive.Entries) {
            if (!$entry.FullName.StartsWith($prefix) -or $entry.Length -gt 8388608 -or
                $seen.ContainsKey($entry.FullName)) { throw 'Reader source archive member differs' }
            $seen[$entry.FullName] = $true
            $relative = $entry.FullName.Substring($prefix.Length)
            if ($relative -match '\\|(^|/)\.\.(/|$)|^/' -or !$relative) { throw 'Unsafe Reader source archive path' }
            $stream = $entry.Open()
            $hasher = [Security.Cryptography.SHA256]::Create()
            try { $digest = [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-','').ToLowerInvariant() }
            finally { $hasher.Dispose(); $stream.Dispose() }
            if ($relative -eq 'source-manifest.json') { $sourceManifestHash = $digest; continue }
            $property = $sourcePackage.sha256.PSObject.Properties[$relative]
            if (!$property -or $property.Value -ne $digest) { throw "Reader source archive hash differs: $relative" }
        }
        foreach ($source in $sourcePackage.source_sha256.PSObject.Properties) {
            if ($source.Name -notmatch '^(hardware/reader/[^:]+|firmware/sb_gate\.py|tools/json_data\.py|toolchain/(install\.py|packages\.json|README\.md)|LICENSE)$' -or
                $source.Name -match '\\|(^|/)\.\.(/|$)' -or
                (Hash (Join-Path $repo $source.Name)) -ne $source.Value -or
                $sourcePackage.sha256.PSObject.Properties[('src/' + $source.Name)].Value -ne $source.Value) {
                throw "Reader source closure differs: $($source.Name)"
            }
        }
        $sourceArchiveHash = Hash $SourceArchive
    } finally { $archive.Dispose() }
}

$sourceCommit = if ($sourcePackage) { $sourcePackage.source_commit } else { $expectedSourceCommit }
$kitName = if ($sourcePackage) { "aspex-reader-$Version-windows" } elseif ($Backup) { 'aspex-reader-backup-candidate' } else { 'aspex-reader-info-candidate' }
$entryName = if ($Backup) { 'Aspex.ReaderBackup.Candidate.exe' } else { 'Aspex.ReaderInfo.Candidate.exe' }
$mainClass = if ($Backup) { 'Aspex.ReaderV2.BackupProgram' } else { 'Aspex.ReaderV2.LiveProgram' }
$defines = if ($Backup) { 'READER_IMAGE,READER_BACKUP' } else { 'READER_IMAGE' }
$scope = if ($Backup) { 'read-only-two-pass-and-stop' } else { 'info-and-stop-only' }
$maximumReads = if ($Backup) { 131072 } else { 0 }
if (!$OutputRoot) { $OutputRoot = Join-Path $repo $(if ($Backup) { 'dist/windows-reader-v2-backup-candidate' } else { 'dist/windows-reader-v2-candidate' }) }
$OutputRoot = [IO.Path]::GetFullPath($OutputRoot)
if (Test-Path $OutputRoot) { throw 'Use a fresh candidate output directory' }
$kit = Join-Path $OutputRoot $kitName
$evidence = Join-Path $OutputRoot 'validation'
New-Item -ItemType Directory $kit, $evidence | Out-Null
function Json([string]$Path, $Value) { $Value | ConvertTo-Json -Depth 30 | Set-Content -LiteralPath $Path -Encoding utf8 }
$record = Get-Content -LiteralPath (Join-Path $ArmContracts 'payload/build.json') -Raw | ConvertFrom-Json
$check = Get-Content -LiteralPath (Join-Path $ArmContracts 'checks.json') -Raw | ConvertFrom-Json
$vectors = Get-Content -LiteralPath (Join-Path $ArmContracts 'arm-vectors.json') -Raw | ConvertFrom-Json
if ($sourcePackage) {
    if (!$Backup) { throw 'The versioned Reader distribution requires the read-only backup entry' }
    foreach ($field in @('build_id','binary_sha256','image_sha256','elf_sha256')) {
        if ($sourcePackage.reader.$field -ne $record.$field) { throw "Reader source payload differs: $field" }
    }
    if ($sourcePackage.arm_contract_sha256 -ne (Hash (Join-Path $ArmContracts 'checks.json')) -or
        $sourcePackage.vectors_sha256 -ne (Hash (Join-Path $ArmContracts 'arm-vectors.json')) -or
        $sourcePackage.rom_vectors_sha256 -ne (Hash (Join-Path $ArmContracts 'rom-vectors.json'))) {
        throw 'Reader source contract evidence differs'
    }
    Copy-Item -LiteralPath $SourceArchive -Destination $kit
}
if ($check.status -ne 'PASS' -or $check.physical_device_acceptance -or $check.nand_program_erase_commands -ne 0 -or
    $record.protocol_version -ne 2 -or $record.transport_profile -ne 'windows-feature-v2' -or
    $record.load_address -ne 65536 -or $record.entry -ne 65536 -or $record.sram_end -ne 131072 -or
    $record.stack_bottom -ne 122880 -or $record.stack_bytes -ne 8192 -or
    $record.bss_start -lt (65536 + $record.binary_bytes) -or $record.bss_end -lt $record.bss_start -or
    $record.bss_end -gt $record.stack_bottom -or $record.binary_bytes -lt 4 -or $record.binary_bytes -gt 57344) { throw 'Unreviewed reader layout/profile' }
foreach ($file in $record.source_sha256.PSObject.Properties) {
    if ((Hash (Join-Path $repo $file.Name)) -ne $file.Value) { throw "Payload source differs: $($file.Name)" }
}
foreach ($file in $check.source_sha256.PSObject.Properties) {
    if ((Hash (Join-Path $repo $file.Name)) -ne $file.Value) { throw "ARM contract source differs: $($file.Name)" }
}
if ($record.build_id -notmatch '^[0-9a-f]{32}$' -or $record.binary_sha256 -notmatch '^[0-9a-f]{64}$' -or
    $record.image_sha256 -notmatch '^[0-9a-f]{64}$' -or $record.elf_sha256 -notmatch '^[0-9a-f]{64}$' -or
    $record.build_id -ne $vectors.build_id -or $record.binary_sha256 -ne $vectors.binary_sha256 -or
    $record.elf_sha256 -ne $vectors.elf_sha256 -or
    (Hash (Join-Path $ArmContracts 'arm-vectors.json')) -ne $check.vectors_sha256) { throw 'ARM vectors do not bind this reader' }
foreach ($pair in @(@('aspex-nand-reader.bin','binary_sha256'),@('aspex-nand-reader.sb','image_sha256'),@('aspex-nand-reader.elf','elf_sha256'))) {
    $path = Join-Path $ArmContracts ('payload/' + $pair[0])
    if ((Hash $path) -ne $record.($pair[1])) { throw "Payload identity mismatch: $($pair[0])" }
    Copy-Item -LiteralPath $path -Destination $kit
}
$sources = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' -File | Sort-Object Name | ForEach-Object { $_.FullName })
$sources += @((Join-Path $PSScriptRoot '../csharp-metadata-v2/MetadataV2.cs'),(Join-Path $PSScriptRoot '../csharp-metadata-v2/ValueCaps.cs'))
foreach ($source in $sources) { Copy-Item -LiteralPath $source -Destination $kit }
$pin = @"
// Generated only by the checked release packager. No runtime manifest/hash override exists.
namespace Aspex.ReaderV2 {
internal static class ReaderImagePin {
    internal const string Build = "$($record.build_id)";
    internal const string BinarySha = "$($record.binary_sha256)";
    internal const string SbSha = "$($record.image_sha256)";
    internal const uint BssStart = $($record.bss_start), BssEnd = $($record.bss_end);
}
}
"@
[IO.File]::WriteAllText((Join-Path $kit 'ReaderImagePin.cs'), $pin, [Text.UTF8Encoding]::new($false))
$documents = @('app.manifest','ROM_PROTOCOL.md','ROM_STATUS_REVIEW.md','USB_PATH_DIAGNOSTICS.md','ReaderLive.csproj')
$documents += $(if ($Backup) { @('BACKUP_TRIAL.zh-CN.md') } else { @('LIVE_README.md','INFO_TRIAL.zh-CN.md') })
foreach ($name in $documents) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $kit }
Copy-Item -LiteralPath (Join-Path $repo 'LICENSE') -Destination $kit
Copy-Item -LiteralPath (Join-Path $PSScriptRoot '../references.json') -Destination $kit
Copy-Item -LiteralPath (Join-Path $PSScriptRoot '../NAND_PROFILES.md') -Destination $kit
Copy-Item -LiteralPath (Join-Path $ArmContracts 'payload/build.json') -Destination (Join-Path $kit 'reader-build.json')
Copy-Item -LiteralPath (Join-Path $ArmContracts 'checks.json') -Destination (Join-Path $kit 'reader-arm-contract.json')
foreach ($name in @('arm-vectors.json','rom-vectors.json')) { Copy-Item -LiteralPath (Join-Path $ArmContracts $name) -Destination $kit }
if ($Backup) {
    $project = Join-Path $kit 'ReaderLive.csproj'
    $text = [IO.File]::ReadAllText($project).Replace('Aspex.ReaderInfo.Candidate','Aspex.ReaderBackup.Candidate').Replace('Aspex.ReaderV2.LiveProgram','Aspex.ReaderV2.BackupProgram').Replace('<DefineConstants>READER_IMAGE</DefineConstants>','<DefineConstants>READER_IMAGE;READER_BACKUP</DefineConstants>')
    [IO.File]::WriteAllText((Join-Path $kit 'ReaderBackup.csproj'), $text, [Text.UTF8Encoding]::new($false))
    Remove-Item -LiteralPath $project
}
$content = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'build-live.cmd')).Replace("`r`n","`n").Replace("`n","`r`n")
if ($Backup) {
    $content = $content.Replace('Aspex.ReaderInfo.Candidate.exe',$entryName).Replace('Aspex.ReaderV2.LiveProgram',$mainClass).Replace('/define:READER_IMAGE',('/define:' + $defines))
}
[IO.File]::WriteAllText((Join-Path $kit 'build.cmd'),$content,[Text.ASCIIEncoding]::new())
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
if (!(Test-Path $compiler)) { throw 'In-box Framework compiler missing' }
$framework = & (Join-Path $PSScriptRoot 'framework-references.ps1') -Compiler $compiler -Evidence $evidence
$commands = [Collections.Generic.List[object]]::new()
function Compile([string]$Target, [string]$Platform) {
    $argv = @('/nologo','/noconfig','/target:exe',"/platform:$Platform",'/codepage:65001','/langversion:5','/optimize+','/warnaserror+',
        ('/define:' + $defines),
        ('/main:' + $mainClass),"/win32manifest:$kit/app.manifest", "/out:$Target",
        "/resource:$kit/aspex-nand-reader.bin,Aspex.ReaderV2.Binary", "/resource:$kit/aspex-nand-reader.sb,Aspex.ReaderV2.SB")
    $argv += $framework.arguments
    $argv += @(Get-ChildItem -LiteralPath $kit -Filter '*.cs' -File | Sort-Object Name | ForEach-Object { $_.FullName })
    $commands.Add(@{ executable=$compiler; arguments=$argv })
    & $compiler @argv
    if ($LASTEXITCODE -ne 0) { throw "Candidate compile failed: $Platform" }
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Aspex.ReaderV2.Contracts.exe.config') -Destination ($Target+'.config')
}
$tests = @{}
foreach ($platform in @('x86','x64','anycpu')) {
    $target = if ($platform -eq 'anycpu') { Join-Path $kit $entryName } else { Join-Path $evidence "Candidate-$platform.exe" }
    Compile $target $platform
    $managed = (& $target --self-check | Out-String) | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $managed.status -ne 'passed' -or $managed.native_device_calls -ne 0 -or $managed.physical_device_acceptance) { throw "Candidate self-check failed: $platform" }
    $bound = (& $target --release-check | Out-String) | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $bound.sb_sha256 -ne $record.image_sha256 -or $bound.binary_sha256 -ne $record.binary_sha256 -or
        $bound.reader_build_id -ne $record.build_id -or $bound.native_device_calls -ne 0 -or
        $bound.attempt_scope -ne $scope -or $bound.backup_entry_available -ne [bool]$Backup -or
        $bound.maximum_nand_page_reads -ne $maximumReads) { throw 'Embedded image/scope check failed' }
    Json (Join-Path $evidence "candidate-$platform.json") @{contracts=$managed;release=$bound;executable_sha256=(Hash $target)}
    $tests[$platform] = @{contracts=$managed;release=$bound;executable_sha256=(Hash $target)}
}
$isolated = Join-Path $OutputRoot 'isolated-source-rebuild'
Copy-Item -LiteralPath $kit -Destination $isolated -Recurse
& $env:ComSpec /d /c (Join-Path $isolated 'build.cmd')
if ($LASTEXITCODE -ne 0) { throw 'Candidate isolated source rebuild failed' }
$rebuilt = (& (Join-Path $isolated $entryName) --release-check | Out-String) | ConvertFrom-Json
$contract = (& (Join-Path $isolated $entryName) --self-check | Out-String) | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $contract.status -ne 'passed' -or $rebuilt.sb_sha256 -ne $record.image_sha256 -or
    $rebuilt.reader_build_id -ne $record.build_id -or $rebuilt.attempt_scope -ne $scope -or
    $rebuilt.backup_entry_available -ne [bool]$Backup -or $rebuilt.maximum_nand_page_reads -ne $maximumReads) { throw 'Isolated candidate verification failed' }
Json (Join-Path $evidence 'isolated-rebuild.json') @{release=$rebuilt;contracts=$contract}
foreach ($name in @('candidate-x86.json','candidate-x64.json','candidate-anycpu.json','isolated-rebuild.json')) {
    Copy-Item -LiteralPath (Join-Path $evidence $name) -Destination $kit
}
$hashes=@{}; Get-ChildItem -LiteralPath $kit -File | ForEach-Object { $hashes[$_.Name]=Hash $_.FullName }
Json (Join-Path $kit 'kit.json') @{schema='aspex.reader-v2.windows-candidate.v1';source_commit=$sourceCommit;sha256=$hashes;
    version=$(if ($sourcePackage) { $sourcePackage.version } else { $null });source_archive_sha256=$sourceArchiveHash;source_manifest_sha256=$sourceManifestHash;
    source_archive_name=$(if ($sourcePackage) { [IO.Path]::GetFileName($SourceArchive) } else { $null });
    protocol_version=2;transport_profile='windows-feature-v2';live_entry=$entryName;attempt_scope=$scope;backup_entry_available=[bool]$Backup;maximum_nand_page_reads=$maximumReads;
    embedded_sram_image=$true;physical_device_acceptance=$false;windows_rom_wire_acceptance=$false;
    no_device_commands_in_ci=$true;review_required_before_first_device_attempt=$true}
Json (Join-Path $OutputRoot 'build-receipt.json') @{schema='aspex.reader-v2.live-candidate-build.v1';source_commit=$sourceCommit;
    version=$(if ($sourcePackage) { $sourcePackage.version } else { $null });source_archive_sha256=$sourceArchiveHash;source_manifest_sha256=$sourceManifestHash;
    source_archive_name=$(if ($sourcePackage) { [IO.Path]::GetFileName($SourceArchive) } else { $null });
    protocol_version=2;transport_profile='windows-feature-v2';compiler_sha256=(Hash $compiler);framework=$framework;commands=$commands;tests=$tests;reader=$record;arm_contract=$check;
    native_device_calls=0;attempt_scope=$scope;backup_entry_available=[bool]$Backup;maximum_nand_page_reads=$maximumReads;
    physical_device_acceptance=$false;windows_rom_wire_acceptance=$false;
    build_script_sha256=(Hash $PSCommandPath);kit_sha256=(Hash (Join-Path $kit 'kit.json'))}
$zip=Join-Path $OutputRoot ($kitName + '.zip')
Compress-Archive -LiteralPath $kit -DestinationPath $zip -CompressionLevel Optimal
[IO.File]::WriteAllText(($zip+'.sha256'),((Hash $zip)+'  '+[IO.Path]::GetFileName($zip)+"`n"),[Text.ASCIIEncoding]::new())
Write-Host "Built review candidate (not physically accepted): $zip"
