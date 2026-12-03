"""Check the actual patched Mesa helpers and the nested Wayland wire contract."""

import argparse
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET


def verify_wire(source):
    protocol = ET.parse(source / 'droiddeck-game-frame-acquire-v1.xml').getroot()
    name = 'droiddeck_game_frame_acquire_v1'
    assert protocol.attrib == {'name': name}
    interface, = protocol
    assert interface.attrib == {'name': name, 'version': '1'}
    assert not interface.findall('event')
    request, = interface.findall('request')
    assert request.attrib == {'name': 'set_acquire_fence'}
    assert [arg.attrib for arg in request] == [
        {'name': 'surface', 'type': 'object', 'interface': 'wl_surface'},
        {'name': 'buffer', 'type': 'object', 'interface': 'wl_buffer'},
        {'name': 'fence', 'type': 'fd'},
    ]


def verify_present_order(source):
    common = (source / 'wsi_common.c').read_text()
    _, present = common.split('VkResult\nwsi_common_queue_present(', 1)
    _, render_submit = present.split('bool require_queue_order = false;', 1)
    render_submit, blit_submit = render_submit.split('/* Now do blits on any blit queues */', 1)
    assert render_submit.index('require_queue_order |= dd_acquire_signal') < render_submit.index('if (separate_queue_blit)')
    assert '.stageMask = dd_acquire_signal ? VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT' in render_submit
    assert 'image_signal_infos[i].semaphore_infos' in blit_submit
    assert blit_submit.index('wsi_queue_submit2_unordered') < blit_submit.index('wsi_export_dd_acquire')

    wayland = (source / 'wsi_common_wayland.c').read_text()
    _, commit = wayland.split('wsi_wl_swapchain_queue_present_with_acquire_fd(', 1)
    assert commit.index('wl_surface_attach(') < commit.index('set_acquire_fence(') < commit.index('wl_surface_commit(')
    assert 'acquire_fd >= 0 &&' in commit
    assert 'swapchain_display && !sw &&' in wayland
    assert 'debug_get_bool_option("DROIDDECK_GAME_FRAME_ACQUIRE", false)' in wayland
    assert '!wsi_wl_use_explicit_sync(display, wsi)' in wayland


def verify_helpers(source, include):
    common = (source / 'wsi_common.c').read_text()
    _, helpers = common.split('static bool\nwsi_prepare_dd_acquire(', 1)
    helpers, _ = helpers.split('VkResult\nwsi_common_queue_present(', 1)
    wayland = (source / 'wsi_common_wayland.c').read_text()
    _, negotiation = wayland.split('static bool\nwsi_wl_dd_acquire_opt_in(', 1)
    negotiation, _ = negotiation.split('enum wsi_wl_fmt_flag {', 1)
    harness = Path(__file__).with_name('harness.c')

    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        (temp / 'mesa_acquire_helpers.h').write_text('static bool\nwsi_prepare_dd_acquire(' + helpers)
        (temp / 'mesa_acquire_negotiation.h').write_text('static bool\nwsi_wl_dd_acquire_opt_in(' + negotiation)
        executable = temp / 'frame-acquire-check'
        subprocess.run([
            'cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
            '-I', str(include), '-I', str(temp),
            '-o', str(executable), str(harness),
        ], check=True)
        subprocess.run([executable], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mesa', type=Path, help='Mesa checkout with the Drivers Linux series applied')
    parser.add_argument('--headers', type=Path, help='Vulkan include directory if not using the default Mesa headers')
    args = parser.parse_args()
    source = args.mesa / 'src/vulkan/wsi'
    verify_wire(source)
    verify_present_order(source)
    verify_helpers(source, args.headers or args.mesa / 'include')
    print('Frame acquire wire, ordering and semaphore checks passed.')


if __name__ == '__main__':
    main()
