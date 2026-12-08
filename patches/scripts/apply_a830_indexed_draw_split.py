#!/usr/bin/env python3
"""
Adreno 830 / 831: Cyberpunk 2077 GPU hang workaround (Mesa issue #17166).

Cyberpunk 2077 hangs the A830 with "RBBM: GPC error" (VK_ERROR_DEVICE_LOST) in the built-in
benchmark and in gameplay; A825 and A840 are not affected.
https://gitlab.freedesktop.org/mesa/mesa/-/work_items/17166

The fix is by Artem Peshkov (GitLab: Hugo223), Mesa fork commit c5f5d6f055e1 on branch
turnip-cyberpunk2077-indexed-draw-split (MIT, marked "Generated-by: LLM" by its author):
https://gitlab.freedesktop.org/Hugo223/mesa/-/commit/c5f5d6f055e1de648bbf0e2707d4d763ecc33703
This script makes the same changes:
  - has_indexed_draw_split_quirk on the A830 / A831 device entry
  - driconf option tu_split_indexed_draws, on for Cyberpunk2077.exe only
  - direct indexed triangle-list draws longer than 6144 indices are emitted in 6144-index chunks
    with CP_WAIT_FOR_IDLE between them; draws with instancing, primitive restart, tessellation,
    geometry shaders, stream output, vertex shaders that write memory, or fragment shaders that
    read the primitive ID are left alone
  - ir3 sets has_no_side_effects for every shader stage, not only fragment shaders
  - TU_DIAGNOSTIC_SPLIT_INDEXED=1/0 forces it on / off on any A8XX GPU,
    TU_DIAGNOSTIC_INDEXED_CHUNK=<n> sets the chunk size
Ported from Banners-Turnip (The412Banner/Banners-Turnip, patches/a830_indexed_draw_split.py).

Once Mesa carries its own version (any of the names below, or a vkCmdDrawIndexed that already splits
draws under other names), this does nothing and the build goes on.
Otherwise every edit is checked first and written only if all of them fit, so a moved anchor
fails the build (as the other scripts do) without leaving a half-applied change behind.
Run from the Mesa tree.
"""
import sys
from pathlib import Path

TAG = 'apply_a830_indexed_draw_split.py'
DEV_INFO = 'src/freedreno/common/freedreno_dev_info.h'
DEVICES = 'src/freedreno/common/freedreno_devices.py'
IR3_NIR = 'src/freedreno/ir3/ir3_compiler_nir.c'
CONF = 'src/freedreno/vulkan/00-turnip-defaults.conf'
CMD = 'src/freedreno/vulkan/tu_cmd_buffer.cc'
DEVICE_CC = 'src/freedreno/vulkan/tu_device.cc'
DEVICE_H = 'src/freedreno/vulkan/tu_device.h'
DRIRC = 'src/freedreno/vulkan/tu_drirc_gen.py'

# Names from the fix; Mesa having any of them means the fix (or a renamed version of it) is upstream.
UPSTREAM_MARKERS = ('indexed_draw_split', 'split_indexed', 'indexed_draw_chunk', 'draw_can_split')

files = {p: Path(p).read_text() for p in (DEV_INFO, DEVICES, IR3_NIR, CONF, CMD, DEVICE_CC, DEVICE_H, DRIRC)}

found = sorted({f'{p} ({m})' for p, text in files.items() for m in UPSTREAM_MARKERS if m in text})
# A split under other names: Mesa's vkCmdDrawIndexed waits for idle or sends more than one draw packet.
body = files[CMD].partition('\ntu_CmdDrawIndexed(VkCommandBuffer commandBuffer,')[2].partition('\n}\n')[0]
if 'CP_WAIT_FOR_IDLE' in body or body.count('CP_DRAW_INDX_OFFSET') > 1:
    found.append(f'{CMD} (vkCmdDrawIndexed already splits draws)')
if found:
    print(f'{TAG}: Mesa already has an indexed-draw split for issue #17166, nothing to do: ' + ', '.join(found))
    sys.exit(0)

edited = dict(files)
problems = []
applied = []


def replace(path, old, new, what):
    text = edited[path]
    if new in text:
        applied.append(f'{path}: {what} already present upstream')
        return
    if text.count(old) != 1:
        problems.append(f'{path}: anchor for {what} found {text.count(old)} times, expected 1')
        return
    edited[path] = text.replace(old, new, 1)
    applied.append(f'{path}: {what}')


replace(
    DEV_INFO,
    '\n   } props;\n',
    '\n\n      /* Long indexed triangle-list draws can hang Adreno 830. */\n'
    '      bool has_indexed_draw_split_quirk;\n'
    '   } props;\n',
    'has_indexed_draw_split_quirk property',
)

# The quirk goes on the device entry that lists the Adreno 830 (and 831) chip IDs.
text = edited[DEVICES]
start = text.find('name="Adreno (TM) 830"')
info = text.find('CHIP.A8XX,\n', start) if start >= 0 else -1
end = text.find('],\n', info) if info >= 0 else -1
if start < 0 or info < 0 or end < 0 or 'gmem_size' in text[info:end] or 'a8xx_gen1' not in text[info:end]:
    problems.append(f'{DEVICES}: Adreno 830 property list not found')
else:
    edited[DEVICES] = text[:end] + ',\n         GPUProps(has_indexed_draw_split_quirk = True)' + text[end:]
    applied.append(f'{DEVICES}: has_indexed_draw_split_quirk on the Adreno 830 / 831 entry')

replace(
    IR3_NIR,
    '   if (so->type == MESA_SHADER_FRAGMENT) {\n'
    '      so->empty = is_empty(ir) && so->outputs_count == 0 &&\n'
    '                  so->num_sampler_prefetch == 0;\n'
    '      so->has_no_side_effects = !ctx->s->info.writes_memory;\n',
    '   so->has_no_side_effects = !ctx->s->info.writes_memory;\n'
    '\n'
    '   if (so->type == MESA_SHADER_FRAGMENT) {\n'
    '      so->empty = is_empty(ir) && so->outputs_count == 0 &&\n'
    '                  so->num_sampler_prefetch == 0;\n',
    'has_no_side_effects for every shader stage',
)

replace(
    CONF,
    '    </device>\n</driconf>',
    '        <application name="Cyberpunk 2077" '
    'application_name_match="^[Cc][Yy][Bb][Ee][Rr][Pp][Uu][Nn][Kk]2077[.][Ee][Xx][Ee]$">\n'
    '            <!-- Long indexed triangle lists can hang Adreno 830. -->\n'
    '            <option name="tu_split_indexed_draws" value="true" />\n'
    '        </application>\n'
    '    </device>\n</driconf>',
    'Cyberpunk 2077 driconf entry',
)

DRAW_INDEXED = 'template <chip CHIP>\nVKAPI_ATTR void VKAPI_CALL\ntu_CmdDrawIndexed(VkCommandBuffer commandBuffer,\n'
replace(
    CMD,
    DRAW_INDEXED,
    '/* Splitting must preserve primitive assembly and shader side effects. */\n'
    'template <chip CHIP>\n'
    'static bool\n'
    'tu_indexed_draw_can_split(struct tu_cmd_buffer *cmd,\n'
    '                          uint32_t indexCount,\n'
    '                          uint32_t instanceCount)\n'
    '{\n'
    '   if (CHIP < A8XX || !cmd->device->split_indexed_draws ||\n'
    '       instanceCount != 1 || indexCount <= cmd->device->indexed_draw_chunk)\n'
    '      return false;\n'
    '\n'
    '   const struct vk_dynamic_graphics_state *ds = &cmd->vk.dynamic_graphics_state;\n'
    '   if (ds->ia.primitive_topology != VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST ||\n'
    '       ds->ia.primitive_restart_enable)\n'
    '      return false;\n'
    '\n'
    '   if (cmd->state.shaders[MESA_SHADER_TESS_CTRL]->variant ||\n'
    '       cmd->state.shaders[MESA_SHADER_GEOMETRY]->variant)\n'
    '      return false;\n'
    '\n'
    '   const struct ir3_shader_variant *vs =\n'
    '      cmd->state.shaders[MESA_SHADER_VERTEX]->variant;\n'
    '   if (!vs || !vs->has_no_side_effects || vs->stream_output.num_outputs)\n'
    '      return false;\n'
    '\n'
    '   const struct ir3_shader_variant *fs =\n'
    '      cmd->state.shaders[MESA_SHADER_FRAGMENT]->variant;\n'
    '   return !fs || !fs->reads_primid;\n'
    '}\n'
    '\n' + DRAW_INDEXED,
    'tu_indexed_draw_can_split helper',
)

replace(
    CMD,
    '   tu6_draw_common<CHIP>(cmd, cs, true, indexCount);\n'
    '\n'
    '   tu_cs_emit_pkt7(cs, CP_DRAW_INDX_OFFSET, 7);\n',
    '   tu6_draw_common<CHIP>(cmd, cs, true, indexCount);\n'
    '\n'
    '   if (tu_indexed_draw_can_split<CHIP>(cmd, indexCount, instanceCount)) {\n'
    '      const uint32_t chunk = cmd->device->indexed_draw_chunk;\n'
    '      for (uint32_t offset = 0; offset < indexCount;) {\n'
    '         const uint32_t count = MIN2(chunk, indexCount - offset);\n'
    '         tu_cs_emit_pkt7(cs, CP_DRAW_INDX_OFFSET, 7);\n'
    '         tu_cs_emit(cs, tu_draw_initiator(cmd, DI_SRC_SEL_DMA));\n'
    '         tu_cs_emit(cs, 1);\n'
    '         tu_cs_emit(cs, count);\n'
    '         tu_cs_emit(cs, firstIndex + offset);\n'
    '         tu_cs_emit_qw(cs, cmd->state.index_va);\n'
    '         tu_cs_emit(cs, cmd->state.max_index_count);\n'
    '         tu_cs_emit_pkt7(cs, CP_WAIT_FOR_IDLE, 0);\n'
    '         offset += count;\n'
    '      }\n'
    '      trace_end_draw(&cmd->rp_trace, cs);\n'
    '      return;\n'
    '   }\n'
    '\n'
    '   tu_cs_emit_pkt7(cs, CP_DRAW_INDX_OFFSET, 7);\n',
    'vkCmdDrawIndexed split into chunks',
)

replace(
    DEVICE_CC,
    '   device->physical_device = physical_device;\n'
    '   device->device_idx = device->physical_device->device_count++;\n',
    '   device->physical_device = physical_device;\n'
    '   device->device_idx = device->physical_device->device_count++;\n'
    '\n'
    '   {\n'
    '      const bool split_default =\n'
    '         physical_device->info->props.has_indexed_draw_split_quirk &&\n'
    '         physical_device->instance->drirc.misc.split_indexed_draws;\n'
    '      device->split_indexed_draws =\n'
    '         physical_device->info->chip >= A8XX &&\n'
    '         debug_get_bool_option("TU_DIAGNOSTIC_SPLIT_INDEXED", split_default);\n'
    '      int64_t chunk = debug_get_num_option("TU_DIAGNOSTIC_INDEXED_CHUNK",\n'
    '                                           split_default ? 6144 : 1536);\n'
    '      chunk = CLAMP(chunk, 3, 49152);\n'
    '      device->indexed_draw_chunk = (uint32_t) (chunk / 3 * 3);\n'
    '      if (TU_DEBUG(STARTUP))\n'
    '         mesa_logi("Indexed draw split: %s, chunk=%u, application default=%s",\n'
    '                   device->split_indexed_draws ? "enabled" : "disabled",\n'
    '                   device->indexed_draw_chunk,\n'
    '                   split_default ? "enabled" : "disabled");\n'
    '   }\n',
    'split setting at device creation',
)

replace(
    DEVICE_H,
    '   uint32_t device_idx;\n   int fd;\n',
    '   uint32_t device_idx;\n   int fd;\n'
    '\n'
    '   /* Indexed-draw split for the Cyberpunk 2077 hang workaround. */\n'
    '   bool split_indexed_draws;\n'
    '   uint32_t indexed_draw_chunk;\n',
    'split fields in tu_device',
)

replace(
    DRIRC,
    '          c_name="disable_conservative_fdm_binning"),\n    ]\n',
    '          c_name="disable_conservative_fdm_binning"),\n'
    '        B("tu_split_indexed_draws", False,\n'
    '          "Split safe indexed draws on GPUs requiring the indexed-draw hang workaround",\n'
    '          c_name="split_indexed_draws"),\n'
    '    ]\n',
    'tu_split_indexed_draws driconf option',
)

if problems:
    sys.exit(f'{TAG}: Mesa main changed, nothing written:\n  ' + '\n  '.join(problems) +
             '\nIf Mesa now has its own fix for issue #17166, remove this script from patches/series.json.')

for path in (DEVICES, DRIRC):
    compile(edited[path], path, 'exec')
for path, text in edited.items():
    if text != files[path]:
        Path(path).write_text(text)
print('\n'.join(applied))
print(f'{TAG}: done')
