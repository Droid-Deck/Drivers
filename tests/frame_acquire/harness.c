#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>
#include <vulkan/vulkan.h>

struct wsi_device {
   PFN_vkCreateSemaphore CreateSemaphore;
   PFN_vkGetSemaphoreFdKHR GetSemaphoreFdKHR;
   bool dd_acquire_sync_fd_supported;
};
struct wsi_swapchain {
   const struct wsi_device *wsi;
   VkDevice device;
   VkAllocationCallbacks alloc;
};
struct wsi_image {
   VkSemaphore dd_acquire_semaphore;
   bool dd_acquire_reusable;
};

#include "mesa_acquire_helpers.h"

struct wsi_wl_display {
   uint32_t dd_game_frame_acquire_global;
   bool dd_game_frame_acquire_opt_in;
   bool wl_dmabuf;
   bool standard_syncobj;
};

static bool env_opt_in;

static bool
debug_get_bool_option(const char *name, bool fallback)
{
   assert(strcmp(name, "DROIDDECK_GAME_FRAME_ACQUIRE") == 0 && !fallback);
   return env_opt_in;
}

static bool
wsi_wl_use_explicit_sync(struct wsi_wl_display *display, struct wsi_device *wsi)
{
   (void)wsi;
   return display->standard_syncobj;
}

#include "mesa_acquire_negotiation.h"

static unsigned create_count, export_count;
static VkResult create_result, export_result;
static int export_fd;

static VkResult
fake_create(VkDevice device, const VkSemaphoreCreateInfo *info,
            const VkAllocationCallbacks *alloc, VkSemaphore *out)
{
   (void)device;
   (void)alloc;
   assert(info->sType == VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO);
   const VkExportSemaphoreCreateInfo *export = info->pNext;
   assert(export->sType == VK_STRUCTURE_TYPE_EXPORT_SEMAPHORE_CREATE_INFO);
   assert(export->pNext == NULL);
   assert(export->handleTypes == VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_SYNC_FD_BIT);
   ++create_count;
   if (create_result == VK_SUCCESS)
      *out = (VkSemaphore)(uintptr_t)create_count;
   return create_result;
}

static VkResult
fake_export(VkDevice device, const VkSemaphoreGetFdInfoKHR *info, int *out)
{
   (void)device;
   assert(info->semaphore != VK_NULL_HANDLE);
   assert(info->handleType == VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_SYNC_FD_BIT);
   ++export_count;
   *out = export_fd;
   return export_result;
}

static void
test_negotiation(void)
{
   struct wsi_device device = {.GetSemaphoreFdKHR = fake_export, .dd_acquire_sync_fd_supported = true};
   struct wsi_wl_display display = {.wl_dmabuf = true};

   assert(!wsi_wl_dd_acquire_opt_in(&device, true, false)); // Off by default.
   env_opt_in = true;
   assert(!wsi_wl_dd_acquire_opt_in(&device, false, false)); // Capability query.
   assert(!wsi_wl_dd_acquire_opt_in(&device, true, true)); // Software WSI.
   device.dd_acquire_sync_fd_supported = false;
   assert(!wsi_wl_dd_acquire_opt_in(&device, true, false)); // Unsupported GPU.
   device.dd_acquire_sync_fd_supported = true;
   device.GetSemaphoreFdKHR = NULL;
   assert(!wsi_wl_dd_acquire_opt_in(&device, true, false));
   device.GetSemaphoreFdKHR = fake_export;

   assert(!wsi_wl_dd_acquire_can_bind(&display, &device));
   display.dd_game_frame_acquire_opt_in = wsi_wl_dd_acquire_opt_in(&device, true, false);
   assert(display.dd_game_frame_acquire_opt_in);
   assert(!wsi_wl_dd_acquire_can_bind(&display, &device)); // Older compositor.
   display.dd_game_frame_acquire_global = 1;
   assert(wsi_wl_dd_acquire_can_bind(&display, &device));
   display.wl_dmabuf = false;
   assert(!wsi_wl_dd_acquire_can_bind(&display, &device));
   display.wl_dmabuf = true;
   display.standard_syncobj = true;
   assert(!wsi_wl_dd_acquire_can_bind(&display, &device));
}

int
main(void)
{
   test_negotiation();
   const struct wsi_device wsi = {
      .CreateSemaphore = fake_create,
      .GetSemaphoreFdKHR = fake_export,
   };
   const struct wsi_swapchain chain = {.wsi = &wsi};
   struct wsi_image one = {0}, two = {0}, failed_submit = {0};

   // An optional allocation failure leaves the ordinary present route available.
   create_result = VK_ERROR_OUT_OF_HOST_MEMORY;
   assert(!wsi_prepare_dd_acquire(&chain, &one));
   assert(one.dd_acquire_semaphore == VK_NULL_HANDLE);
   create_result = VK_SUCCESS;
   assert(wsi_prepare_dd_acquire(&chain, &one));
   assert(!wsi_prepare_dd_acquire(&chain, &one));

   // -1 means no transferable fence. A successful export still resets the payload.
   export_fd = -1;
   assert(wsi_export_dd_acquire(&chain, &one) == -1);
   assert(wsi_prepare_dd_acquire(&chain, &one));

   // A positive descriptor remains owned by the caller after successful export.
   int fds[2];
   assert(pipe(fds) == 0);
   export_fd = fds[0];
   assert(wsi_export_dd_acquire(&chain, &one) == fds[0]);
   assert(fcntl(fds[0], F_GETFD) >= 0);
   close(fds[0]);
   close(fds[1]);

   // If the driver fails after allocating a descriptor, it is closed and the
   // affected semaphore cannot be rearmed. Independent images still work.
   assert(wsi_prepare_dd_acquire(&chain, &one));
   assert(pipe(fds) == 0);
   export_fd = fds[0];
   export_result = VK_ERROR_INVALID_EXTERNAL_HANDLE;
   assert(wsi_export_dd_acquire(&chain, &one) == -1);
   errno = 0;
   assert(fcntl(fds[0], F_GETFD) == -1 && errno == EBADF);
   close(fds[1]);
   assert(!wsi_prepare_dd_acquire(&chain, &one));
   assert(wsi_prepare_dd_acquire(&chain, &two));
   assert(two.dd_acquire_semaphore != one.dd_acquire_semaphore);

   // A rejected submission never exports a payload; leave it quarantined.
   assert(wsi_prepare_dd_acquire(&chain, &failed_submit));
   assert(!wsi_prepare_dd_acquire(&chain, &failed_submit));
   assert(create_count == 4 && export_count == 3);
}
