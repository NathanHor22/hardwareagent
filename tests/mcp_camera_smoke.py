"""Actual stdio image-content round trip using a clearly synthetic JPEG fixture.

No webcam, microphone, model call or persistent bench inventory is used.
"""
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from bench_camera import BenchCamera
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters
import cv2


async def run():
    expected_tools = json.loads((ROOT / 'release.json').read_text(encoding='utf-8'))['mcp_tools']
    scratch = Path.cwd() / 'work' / 'hardware-agent-tests'
    scratch.mkdir(parents=True, exist_ok=True)
    reports = []
    with tempfile.TemporaryDirectory(prefix='mcp-image-', dir=scratch) as state:
        pixels = cv2.UMat(240, 320, cv2.CV_8UC3).get()
        pixels[:, :160] = (20, 80, 210)
        pixels[:, 160:] = (190, 170, 30)
        cv2.putText(pixels, 'SYNTHETIC TEST', (10, 125), cv2.FONT_HERSHEY_SIMPLEX, .55, (255, 255, 255), 1)
        ok, encoded = cv2.imencode('.jpg', pixels)
        assert ok
        camera = BenchCamera(state)
        fixture = camera._store(encoded.tobytes(), {
            'captured_at':'2026-10-21T00:00:00+00:00', 'timestamp_basis':'Synthetic fixture timestamp, no exposure',
            'backend':'SYNTHETIC_TEST_FIXTURE', 'synthetic_fixture':True,
            'provenance':{'kind':'webcam_snapshot','backend':'SYNTHETIC_TEST_FIXTURE',
                          'synthetic_fixture':True,'root_captured_at':'2026-10-21T00:00:00+00:00'},
            'note':'Synthetic test pattern; no physical hardware or webcam observed.'})
        for mode in ('2026-07-28', 'legacy'):
            params = StdioServerParameters(command=sys.executable, args=[str(ROOT / 'scripts' / 'mcp_server.py')],
                env=dict(os.environ, HARDWARE_AGENT_STATE=state, HARDWARE_AGENT_CAMERA_ENABLED='0'))
            async with Client(params, mode=mode, read_timeout_seconds=25) as client:
                names = {tool.name for tool in (await client.list_tools()).tools}
                assert len(names - {'guide_chunk', 'guide_step'}) == expected_tools and {'guide_chunk', 'guide_step'} <= names, names
                assert 'camera' in names, names
                result = await client.call_tool('camera', {'action': 'saved_capture', 'args': {'capture_id':fixture['capture_id']}})
                wire = result.model_dump(mode='json', by_alias=True)
                assert not wire.get('isError'), wire
                metadata = wire['structuredContent']
                image = next(item for item in wire['content'] if item['type'] == 'image')
                received = base64.b64decode(image['data'])
                assert image['mimeType'] == 'image/jpeg'
                assert received == encoded.tobytes()
                assert hashlib.sha256(received).hexdigest() == metadata['image_sha256']
                assert metadata['is_live'] is False
                crop = await client.call_tool('camera', {'action': 'crop', 'args': {'capture_id':fixture['capture_id'],
                    'left':0.5,'top':0,'right':1,'bottom':1}})
                cropped = crop.model_dump(mode='json', by_alias=True)
                assert not cropped.get('isError'), cropped
                cm = cropped['structuredContent']
                ci = next(item for item in cropped['content'] if item['type'] == 'image')
                received_path = Path(state) / 'received.jpg'
                received_path.write_bytes(base64.b64decode(ci['data']))
                decoded = cv2.imread(str(received_path))
                assert decoded.shape[:2] == (240, 160)
                assert cm['captured_at'] == fixture['captured_at']
                assert cm['provenance']['parent_capture_id'] == fixture['capture_id']
                assert cm['is_live'] is False
                reports.append({'mode':mode,'actual_jpeg_bytes_verified':True,'crop_pixels_and_provenance_verified':True})
    print(json.dumps({'mcp_camera_image_roundtrip':'passed','synthetic_fixture':True,'physical_camera_accessed':False,
                      'reports':reports}, indent=2))


if __name__ == '__main__':
    asyncio.run(run())
