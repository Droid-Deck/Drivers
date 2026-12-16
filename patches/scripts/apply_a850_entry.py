"""Adreno 850 (chip ID 0x44051431): its own device entry instead of its chip ID on the A840 entry.

Every value has its source next to it in the entry: KGSL on the A850 (REDMAGIC 12 Pro), the
proprietary driver on the same phone (register recordings and reported Vulkan limits), measurements,
and Mesa MR 45384 only where those give no answer. Exits 0 without a change once Mesa lists the A850.
"""
import re
import sys
from pathlib import Path

DEVICES = Path('src/freedreno/common/freedreno_devices.py')
ANCHOR = 'GPUId(chip_id=0xffff44050A31, name="Adreno (TM) 840"),\n'
NEEDED = ("a7xx_base = GPUProps(", "a7xx_gen3 = GPUProps(", "a8xx_base = GPUProps(",
          "a8xx_gen2 = GPUProps(", "a8xx_base_raw_magic_regs = [", "REG_A8XX_PC_UNKNOWN_980B")

A850_ENTRY = """
# Adreno 850: its own entry (DD-Turnip, from Banners-Turnip). Every value has its source next to it:
#   K  = KGSL on the A850 (Red Magic 12 Pro, kernel qcom,adreno-gpu-gen8-11-1, read 2026-12-14)
#   Q  = the Qualcomm driver on the same phone (DriverLab recordings / reported Vulkan limits,
#        Qualcomm driver V@0891.9)
#   T  = measured on the phone (DriverLab speed scenes, GPU held at 1126 MHz)
#   MR = Mesa MR 45384 "freedreno: add basic device support for Adreno 850 and 845" (Qualcomm),
#        used only where K/Q/T give no answer
a850_raw_magic_regs = [
        # Q: PC_UNKNOWN_980B 0x00c00280 (Mesa a8xx base: 0x00800280); the rest as a8xx base
        [reg, 0x00c00280 if reg == A6XXRegs.REG_A8XX_PC_UNKNOWN_980B else val]
        for reg, val in a8xx_base_raw_magic_regs
    ] + [
        # Q + MR: RB_BIN_FOVEAT_XY_FDM_OFFSET 0..5 = 0
        [A6XXRegs.REG_A8XX_RB_BIN_FOVEAT_XY_FDM_OFFSET + i, 0x00000000] for i in range(6)]

a8xx_850 = GPUProps(
        shading_rate_matches_vk = True,           # MR
        # VPC buffer sizes per CCU, Q: VPC/PC_ATTR_BUF_GMEM_SIZE and VPC/PC_POS_BUF_GMEM_SIZE as the
        # Qualcomm driver writes them (sysmem passes 0x20000 / 0x10000, GMEM passes 0xc000 / 0x6000);
        # BV position buffer: Q writes the same values Turnip does
        sysmem_vpc_attr_buf_size = 128 * 1024,
        sysmem_vpc_pos_buf_size = 64 * 1024,
        sysmem_vpc_bv_pos_buf_size = 32 * 1024,
        gmem_vpc_attr_buf_size = 48 * 1024,
        gmem_vpc_pos_buf_size = 24 * 1024,
        gmem_vpc_bv_pos_buf_size = 32 * 1024,
)

add_gpus([
        GPUId(chip_id=0xffff44051431, name="Adreno (TM) 850"),
        GPUId(chip_id=0x44051431, name="Adreno (TM) 850"), # K: DEVICE_INFO chip_id
    ], A6xxGPUInfo(
        CHIP.A8XX,
        # MR: the same feature sets (a8xx_gen2 = register file, CCU split and sizes; Q writes the
        # same sysmem CCU split: color FULL, 6 x 128 KiB at 0x1038000..0x10f8000)
        [a7xx_base, a7xx_gen3, a8xx_base, a8xx_gen2, a8xx_850],
        gmem_size = 18 * 1024 * 1024,             # K: DEVICE_INFO gmem_sizebytes 18874368
        num_ccu = 6,                              # Q: 6 x 128 KiB color CCU (sysmem layout); MR
        num_slices = 3,                           # MR (K: 3 x 3 GPU temperature sensors)
        tile_align_w = 96,                        # Q: bins 96x32, 192x128
        tile_align_h = 32,                        # Q
        tile_max_w = 16416,                       # MR
        tile_max_h = 16384,                       # MR (Q: maxFramebufferHeight 16384)
        num_vsc_pipes = 32,                       # MR
        cs_shared_mem_size = 32 * 1024,           # Q: maxComputeSharedMemorySize 32768
        wave_granularity = 2,                     # MR
        fibers_per_sp = 128 * 2 * 16,             # MR
        # max_waves / max_wg_waves: default (MR does not set them); T: 16 and 32 measured the same
        # (9 DriverLab scenes, within 1 %); max_wg_waves 16 = Q maxComputeWorkGroupInvocations 1024 / 64
        raw_magic_regs = a850_raw_magic_regs,
    ))

"""

text = DEVICES.read_text()
if re.search(r'chip_id=0x(ffff)?44051431\b', text, re.IGNORECASE):
    print(f'{DEVICES}: Adreno 850 entry already present upstream')
    sys.exit(0)
for name in NEEDED:
    if name not in text:
        sys.exit(f'{DEVICES}: anchor missing for the Adreno 850 entry ({name!r})')
at = text.find(ANCHOR)
if at < 0:
    sys.exit(f'{DEVICES}: anchor missing for the Adreno 850 entry (A840 entry)')
start = text.rfind('add_gpus(', 0, at)
end = text.find('add_gpus(', at + len(ANCHOR))
close = text.rfind('))', start, end if end >= 0 else len(text))
if start < 0 or close < 0:
    sys.exit(f'{DEVICES}: end of the A840 entry not found')
at = close + 2 + 1
text = text[:at] + A850_ENTRY + text[at:]
compile(text, str(DEVICES), 'exec')
DEVICES.write_text(text)
print(f'{DEVICES}: Adreno 850 entry')
