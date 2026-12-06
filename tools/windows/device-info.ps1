#Requires -Version 5.1
<#
.SYNOPSIS
Collects local HP 39gII USB identity and driver metadata without device I/O.
.DESCRIPTION
Uses Windows PnP/CIM metadata only. It does not open a HID handle, issue USB
commands, change a driver, modify calculator data, or require administrator mode.
The JSON omits full instance paths and serial suffixes.
#>
[CmdletBinding()]
param(
    [string]$InstanceId
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if ($InstanceId) {
    $devices = @(Get-PnpDevice -PresentOnly -InstanceId $InstanceId)
} else {
    $devices = @(Get-PnpDevice -PresentOnly | Where-Object {
        $_.InstanceId -match '^(USB|HID)\\VID_03F0&PID_D507(?:[&\\]|$)'
    })
}

$records = @()
foreach ($device in $devices) {
    $driver = @(Get-CimInstance Win32_PnPSignedDriver | Where-Object {
        $_.DeviceID -eq $device.InstanceId
    })
    $hardwareIds = @(Get-PnpDeviceProperty -InstanceId $device.InstanceId `
        -KeyName 'DEVPKEY_Device_HardwareIds' -ErrorAction SilentlyContinue)
    $ids = @()
    foreach ($property in $hardwareIds) {
        $ids += @($property.Data)
    }
    $driverRecords = @($driver | ForEach-Object {
        [ordered]@{
            provider = $_.DriverProviderName
            version = $_.DriverVersion
            inf_name = $_.InfName
            signed = $_.IsSigned
        }
    })
    $records += [ordered]@{
        name = $device.FriendlyName
        class = $device.Class
        status = $device.Status
        hardware_ids = $ids
        drivers = $driverRecords
    }
}

$os = Get-CimInstance Win32_OperatingSystem
[ordered]@{
    schema = 'aspex.device-info.v1'
    collection = 'local-windows-pnp-metadata-only'
    windows = [ordered]@{
        caption = $os.Caption
        version = $os.Version
        build = $os.BuildNumber
        architecture = $os.OSArchitecture
    }
    devices = $records
    firmware_revision = $null
    note = 'USB identity does not identify firmware; record the calculator display separately.'
} | ConvertTo-Json -Depth 6
