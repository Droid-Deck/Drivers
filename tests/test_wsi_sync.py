import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

from apply_patches import series

PATCH = 'wsi/0001-wsi-handle-signaled-sync-fd.patch'
SOURCE = 'src/vulkan/wsi/wsi_common_drm.c'

HARNESS = r'''
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include "vulkan/vulkan_core.h"
#include "drm-uapi/dma-buf.h"

static int calls, log_calls, kernel_result, kernel_errno;
static int seen_dma_fd, seen_sync_fd;
static unsigned long seen_request;
static uint32_t seen_flags;

static int drmIoctl(int fd, unsigned long request, void *data) {
   const struct dma_buf_import_sync_file *import = data;
   calls++;
   seen_dma_fd = fd;
   seen_request = request;
   seen_flags = import->flags;
   seen_sync_fd = import->fd;
   if (kernel_result)
      errno = kernel_errno;
   return kernel_result;
}

static void mesa_loge(const char *format, ...) {
   (void)format;
   log_calls++;
}

@FUNCTION@

#define REQUIRE(condition) do { \
   if (!(condition)) { \
      fprintf(stderr, "failed: %s\n", #condition); \
      return 1; \
   } \
} while (0)

int main(int argc, char **argv) {
   REQUIRE(argc == 2);
   if (!strcmp(argv[1], "signaled")) {
      kernel_result = -1;
      kernel_errno = EINVAL;
      errno = EBUSY;
      REQUIRE(wsi_dma_buf_import_sync_file(41, -1) == VK_SUCCESS);
      REQUIRE(calls == 0 && log_calls == 0 && errno == EBUSY);
   } else if (!strcmp(argv[1], "real")) {
      int pipe_fds[2];
      REQUIRE(pipe(pipe_fds) == 0);
      REQUIRE(wsi_dma_buf_import_sync_file(41, pipe_fds[0]) == VK_SUCCESS);
      REQUIRE(calls == 1 && seen_dma_fd == 41 && seen_sync_fd == pipe_fds[0]);
      REQUIRE(seen_request == DMA_BUF_IOCTL_IMPORT_SYNC_FILE && seen_flags == DMA_BUF_SYNC_RW);
      REQUIRE(log_calls == 0 && fcntl(pipe_fds[0], F_GETFD) >= 0);
      close(pipe_fds[0]);
      close(pipe_fds[1]);
   } else if (!strcmp(argv[1], "errors")) {
      const int errors[] = {EINVAL, ENOTTY, EBADF, ENOSYS};
      kernel_result = -1;
      for (unsigned i = 0; i < sizeof(errors) / sizeof(errors[0]); i++) {
         kernel_errno = errors[i];
         int previous = calls;
         int previous_logs = log_calls;
         VkResult expected = i == 0 ? VK_ERROR_OUT_OF_HOST_MEMORY : VK_ERROR_FEATURE_NOT_PRESENT;
         REQUIRE(wsi_dma_buf_import_sync_file(41, 7) == expected);
         REQUIRE(calls == previous + 1 && seen_sync_fd == 7 && errno == errors[i]);
         REQUIRE(log_calls == previous_logs + (i == 0));
      }
   } else if (!strcmp(argv[1], "negative")) {
      kernel_result = -1;
      kernel_errno = EINVAL;
      REQUIRE(wsi_dma_buf_import_sync_file(41, -2) == VK_ERROR_OUT_OF_HOST_MEMORY);
      REQUIRE(calls == 1 && seen_sync_fd == -2 && log_calls == 1);
   } else {
      return 1;
   }
   return 0;
}
'''


class SharedWsiPatchTest(unittest.TestCase):
    def test_both_platforms_select_the_shared_patch(self):
        for target in ('android', 'linux'):
            with self.subTest(target=target):
                self.assertEqual(sum(entry['file'] == PATCH for entry in series(target)), 1)
        self.assertTrue((ROOT / 'patches' / PATCH).is_file())


class WsiSyncImportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = os.environ.get('MESA_SOURCE')
        if not source:
            raise unittest.SkipTest('MESA_SOURCE required; Check supplies the patched Mesa tree')
        root = Path(source)
        text = (root / SOURCE).read_text()
        start = text.index('static VkResult\nwsi_dma_buf_import_sync_file(')
        end = text.index('\n}\n', start) + 3
        cc = shutil.which('cc')
        if not cc:
            raise RuntimeError('C compiler required to check the Mesa WSI import function')
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        directory = Path(cls.temp.name)
        code = directory / 'wsi-import.c'
        cls.binary = directory / 'wsi-import'
        code.write_text(HARNESS.replace('@FUNCTION@', text[start:end]))
        subprocess.run([cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-I', str(root / 'include'),
                        str(code), '-o', str(cls.binary)], check=True)

    def probe(self, mode):
        result = subprocess.run([str(self.binary), mode], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_already_signaled_payload_skips_kernel_import(self):
        self.probe('signaled')

    def test_real_fd_keeps_import_parameters_and_caller_ownership(self):
        self.probe('real')

    def test_kernel_error_mapping_is_preserved(self):
        self.probe('errors')

    def test_other_negative_fd_is_not_accepted(self):
        self.probe('negative')


if __name__ == '__main__':
    unittest.main()
