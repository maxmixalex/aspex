/* MIT. Official Windows SDK declarations/layouts; no device API is invoked. */
#define _WIN32_WINNT 0x0601
#include <windows.h>
#include <hidsdi.h>
#include <setupapi.h>
#include <cfgmgr32.h>
#include <initguid.h>
#include <devpkey.h>
#include <stddef.h>
#include <stdio.h>

static BOOLEAN(__stdcall* volatile set_feature)(HANDLE, PVOID, ULONG) = HidD_SetFeature;
static BOOLEAN(__stdcall* volatile get_feature)(HANDLE, PVOID, ULONG) = HidD_GetFeature;
static BOOLEAN(__stdcall* volatile set_output)(HANDLE, PVOID, ULONG) = HidD_SetOutputReport;
static BOOL(__stdcall* volatile read_file)(HANDLE, LPVOID, DWORD, LPDWORD, LPOVERLAPPED) = ReadFile;
static BOOL(__stdcall* volatile cancel_io)(HANDLE, LPOVERLAPPED) = CancelIoEx;
static BOOL(__stdcall* volatile overlapped)(HANDLE, LPOVERLAPPED, LPDWORD,
                                            BOOL) = GetOverlappedResult;
static DWORD(__stdcall* volatile wait_one)(HANDLE, DWORD) = WaitForSingleObject;
static BOOL(__stdcall* volatile set_job)(HANDLE, JOBOBJECTINFOCLASS, LPVOID,
                                         DWORD) = SetInformationJobObject;
static BOOL(__stdcall* volatile assign_job)(HANDLE, HANDLE) = AssignProcessToJobObject;
static BOOL(__stdcall* volatile in_job)(HANDLE, HANDLE, PBOOL) = IsProcessInJob;
static BOOL(__stdcall* volatile open_interface)(
    HDEVINFO, PCWSTR, DWORD, PSP_DEVICE_INTERFACE_DATA) = SetupDiOpenDeviceInterfaceW;
static BOOL(__stdcall* volatile detail)(HDEVINFO, PSP_DEVICE_INTERFACE_DATA,
                                        PSP_DEVICE_INTERFACE_DETAIL_DATA_W, DWORD, PDWORD,
                                        PSP_DEVINFO_DATA) = SetupDiGetDeviceInterfaceDetailW;
static CONFIGRET(__stdcall* volatile device_id)(DEVINST, PWSTR, ULONG, ULONG) = CM_Get_Device_IDW;
static CONFIGRET(__stdcall* volatile parent)(PDEVINST, DEVINST, ULONG) = CM_Get_Parent;
static CONFIGRET(__stdcall* volatile property)(DEVINST, const DEVPROPKEY*, DEVPROPTYPE*, PBYTE,
                                               PULONG, ULONG) = CM_Get_DevNode_PropertyW;

int main(void) {
  int wide = sizeof(HANDLE) == 8;
  if (sizeof(BOOLEAN) != 1 || sizeof(ULONG) != 4 || !set_feature || !get_feature || !set_output ||
      !read_file || !cancel_io || !overlapped || !wait_one || !set_job || !assign_job || !in_job ||
      !open_interface || !detail || !device_id || !parent || !property ||
      sizeof(OVERLAPPED) != (wide ? 32u : 20u) ||
      offsetof(OVERLAPPED, hEvent) != (wide ? 24u : 16u) ||
      sizeof(SP_DEVINFO_DATA) != (wide ? 32u : 28u) || sizeof(DEVPROPKEY) != 20 ||
      sizeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION) != (wide ? 144u : 112u) ||
      offsetof(JOBOBJECT_BASIC_LIMIT_INFORMATION, LimitFlags) != 16 ||
      offsetof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION, IoInfo) != (wide ? 64u : 48u) ||
      JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE != 0x2000 || JobObjectExtendedLimitInformation != 9 ||
      DEVPROP_TYPE_STRING_LIST != 0x2012 || DEVPKEY_Device_LocationPaths.pid != 37 ||
      DEVPKEY_Device_LocationPaths.fmtid.Data1 != 0xa45c254e || CR_BUFFER_SMALL != 0x1a)
    return 1;
  printf("{\"status\":\"passed\",\"boolean_bytes\":%u,\"ulong_bytes\":%u,"
         "\"pointer_bytes\":%u,\"feature_signatures_linked\":true,\"rom_and_job_signatures_"
         "linked\":true,"
         "\"overlapped_bytes\":%u,\"job_limit_bytes\":%u,\"native_device_calls\":0}\n",
         (unsigned)sizeof(BOOLEAN), (unsigned)sizeof(ULONG), (unsigned)sizeof(HANDLE),
         (unsigned)sizeof(OVERLAPPED), (unsigned)sizeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION));
  return 0;
}
