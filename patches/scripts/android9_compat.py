"""Keep the Android build loadable on Android 9 (API 28) while it still targets a newer
platform-sdk-version: look AHardwareBuffer_isSupported (API 29) up at run time instead of
linking it, and fall back to Mesa's existing allocate-and-release probe when it is missing.
Newer Android behaves exactly as before. (build_android.sh compiles against API 28 for the rest:
emulated TLS and Mesa's own C11 threads, both of which Android 9's libc/linker lack.)"""
import sys
from pathlib import Path

PATH = Path('src/vulkan/runtime/vk_android.c')

PROBE_OLD = '''#if ANDROID_API_LEVEL >= 29
   return AHardwareBuffer_isSupported(&desc);
#else
   AHardwareBuffer *ahb = NULL;'''

PROBE_NEW = '''#if ANDROID_API_LEVEL >= 29
   /* AHardwareBuffer_isSupported is API 29: look it up so the driver still loads on Android 9,
    * where the allocate-and-release probe below answers instead.
    */
   static int (*is_supported)(const AHardwareBuffer_Desc *desc);
   static bool looked_up;
   if (!looked_up) {
      is_supported = (int (*)(const AHardwareBuffer_Desc *))
         dlsym(RTLD_DEFAULT, "AHardwareBuffer_isSupported");
      looked_up = true;
   }
   if (is_supported)
      return is_supported(&desc);
#endif
   AHardwareBuffer *ahb = NULL;'''

PROBE_END_OLD = '''   AHardwareBuffer_release(ahb);

   return true;
#endif'''

PROBE_END_NEW = '''   AHardwareBuffer_release(ahb);

   return true;'''

INCLUDE_ANCHOR = '#include "vk_android.h"\n'

text = PATH.read_text()
for old in (PROBE_OLD, PROBE_END_OLD, INCLUDE_ANCHOR):
    if text.count(old) != 1:
        sys.exit(f'{PATH}: anchor not found exactly once for Android 9 compatibility edit:\n{old}')
text = text.replace(PROBE_OLD, PROBE_NEW).replace(PROBE_END_OLD, PROBE_END_NEW)
text = text.replace(INCLUDE_ANCHOR, INCLUDE_ANCHOR + '\n#include <dlfcn.h>\n', 1)
PATH.write_text(text)
print(f'{PATH}: AHardwareBuffer_isSupported looked up at run time (Android 9)')
