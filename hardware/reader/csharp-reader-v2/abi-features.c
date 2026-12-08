/* MIT. Official Windows SDK signature check; does not call either device API. */
#include <windows.h>
#include <hidsdi.h>
#include <stdio.h>

static BOOLEAN(__stdcall* volatile set_feature)(HANDLE, PVOID, ULONG) = HidD_SetFeature;
static BOOLEAN(__stdcall* volatile get_feature)(HANDLE, PVOID, ULONG) = HidD_GetFeature;

int main(void) {
  if (sizeof(BOOLEAN) != 1 || sizeof(ULONG) != 4 || !set_feature || !get_feature)
    return 1;
  printf("{\"status\":\"passed\",\"boolean_bytes\":%u,\"ulong_bytes\":%u,"
         "\"pointer_bytes\":%u,\"feature_signatures_linked\":true,\"native_device_calls\":0}\n",
         (unsigned)sizeof(BOOLEAN), (unsigned)sizeof(ULONG), (unsigned)sizeof(HANDLE));
  return 0;
}
