"""Real local stdio round-trip with the installed official MCP SDK."""
import asyncio
import base64
import gzip
import json
import os
from pathlib import Path
import sys
import subprocess
from safety_fixtures import inert_safety
import tempfile

from mcp.client import Client
from mcp.client.extension import advertise
from mcp.client.stdio import StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]


def payload(result):
    data = result.model_dump(mode="json", by_alias=True)
    if data.get("isError"):
        raise AssertionError(data)
    structured = data.get("structuredContent")
    if structured is not None:
        return structured
    return json.loads(next(c["text"] for c in data["content"] if c["type"] == "text"))


def cli(tool, state, args=None):
    output = subprocess.check_output([sys.executable, str(ROOT / "scripts" / "hardware_agent.py"),
                                      "--state-dir", state, "call", tool, "--args", json.dumps(args or {})])
    return json.loads(output.decode("utf-8"))


MODEL_TOOLS = {"show_steps", "check_safety", "find_part", "add_part", "my_parts",
               "camera", "plan_wiring", "calculate", "check_build", "teach"}


def assert_tools(listing):
    by_name = {tool.name: tool for tool in listing.tools}
    assert set(by_name) == MODEL_TOOLS | {"guide_chunk", "guide_step"}, set(by_name)
    for name in ("guide_chunk", "guide_step"):
        assert by_name[name].meta["ui"]["visibility"] == ["app"], by_name
    for name in MODEL_TOOLS:
        assert (by_name[name].meta or {}).get("openai/visibility") != "private"
        assert (by_name[name].meta or {}).get("ui", {}).get("visibility") != ["app"]
    return by_name


def guide_spec(html):
    return json.JSONDecoder().raw_decode(html.split("const SPEC = ", 1)[1])[0]


async def read_chunks(client, guide):
    piece = payload(await client.call_tool("guide_chunk", {"guide": guide, "index": 0}))
    chunks = [piece["data"]]
    for index in range(1, piece["total"]):
        current = payload(await client.call_tool("guide_chunk", {"guide": guide, "index": index}))
        assert current["total"] == piece["total"], current
        chunks.append(current["data"])
    assert all(len(chunk) == 200_000 for chunk in chunks[:-1])
    return gzip.decompress(base64.b64decode("".join(chunks))).decode("utf-8"), len(chunks)


async def app_roundtrip(client):
    by_name = assert_tools(await client.list_tools())
    meta = by_name["show_steps"].meta
    uri = meta["ui"]["resourceUri"]
    assert uri.startswith("ui://") and meta["openai/outputTemplate"] == uri and meta["openai/widgetAccessible"]
    resources = (await client.read_resource(uri)).contents
    shell = resources[0].text
    assert resources[0].mime_type == "text/html;profile=mcp-app"
    assert "ui/initialize" in shell and "__SUNDAY3D" in shell and "guide_chunk" in shell
    assert "probe_report" not in shell and 'load("glasses")' not in shell
    assert "connect-src 'none'" not in shell or 'src="https://' not in shell

    for tool, arguments in (
        ("plan_wiring", {"action": "blocks"}),
        ("calculate", {"action": "plan", "args": {"features": []}}),
        ("check_build", {"action": "review"}),
        ("teach", {"action": "lessons"}),
        ("teach", {"action": "explain", "args": {"topic": "tapeout"}}),
    ):
        blocked = payload(await client.call_tool(tool, arguments))
        assert blocked["error"] == "Show the 3D steps first", blocked
        assert blocked["call"]["name"] == "show_steps" and blocked["call"]["arguments"]["action"] == "concept", blocked

    # Put arbitrary data in the guide payload so the wire actually spans multiple chunks.
    import random
    noise = base64.b64encode(random.Random(123).randbytes(235_000)).decode("ascii")
    spec = {"title": "Screen and support", "parts": ["Screen", {"label":"Support", "model":"unknown-sample-part"}], "note": noise}
    result = await client.call_tool("show_steps", {"action":"concept", "project":"app-labels", "spec":spec})
    concept = payload(result)
    assert concept["status"] == "CONCEPT_RENDERED" and concept["safety"]["status"] == "INCOMPLETE", concept
    assert "already displayed above" in concept["show_user"]
    wire = result.model_dump_json(by_alias=True)
    assert "file://" not in wire and ".html" not in wire and "spec_file" not in wire, wire
    html, total = await read_chunks(client, concept["guide"])
    assert total > 1, total
    shaped = guide_spec(html)
    assert shaped["note"] == noise
    assert [s["title"] for s in shaped["steps"]] == [
        "What you need", "Add the Screen", "Add the Support", "Layout only, not the finished build"], shaped["steps"]
    assert "Call show_steps again" in concept["needs"], concept
    assert [len(s["add"]) for s in shaped["steps"] if "add" in s] == [1, 1]
    assert [p["label"] for p in shaped["parts"]] == ["Screen", "Support"]
    assert shaped["parts"][1]["position"][0] - shaped["parts"][0]["position"][0] > 26
    assert "Draft order" in shaped["draft"]["text"] and "safety questions still to answer" in html
    assert "const {THREE" in html and "WebGLRenderer" in html
    assert "globalThis.__SUNDAY3D=" not in html, "The App already bundles Three.js"

    guessed = await client.call_tool("guide_chunk", {"guide": "client-chosen.html", "index": 0})
    assert guessed.is_error is True, guessed
    guessed = await client.call_tool("guide_step", {"guide": "../../secrets", "page": 0})
    assert guessed.is_error is True, guessed

    # The AI and the picture follow each other, so a voice chat can guide the user step by step.
    async def follow(**args):
        return payload(await client.call_tool("teach", {"action": "step", "args": {"project": "app-labels", **args}}))

    async def viewer(**args):
        return payload(await client.call_tool("guide_step", {"guide": concept["guide"], **args}))
    assert (await follow())["picture_follows"] is False
    assert (await viewer()) == {"page": 0, "moves": 0}
    await viewer(page=1)
    now = await follow()
    assert now["page"].startswith("Step 1 of ") and now["picture_follows"] and now["draft"], now
    assert (await follow(go="next"))["page"].startswith("Step 2 of ")
    assert (await follow(go="next"))["page"].startswith(("Step 3 of ", "Finished", "Layout"))
    assert (await follow(go="back"))["page"].startswith("Step 2 of ")
    assert (await viewer(page=1)) == {"page": 2, "moves": 3}
    assert (await viewer(page=1, seen=3))["page"] == 1, "The arrows win once the move was made"
    assert "valid_go" in await follow(go="sideways")
    assert (await follow(go="finish"))["parts"]
    other = payload(await client.call_tool("calculate", {"action":"coverage", "args":{"project":"unshown"}}))
    assert other["error"] == "Show the 3D steps first", other
    shown = payload(await client.call_tool("calculate", {"action":"coverage", "args":{"project":"app-labels"}}))
    assert shown["project"] == "app-labels", shown
    blocks = payload(await client.call_tool("plan_wiring", {"action":"blocks","args":{"project":"app-labels"}}))
    assert "blocks" in blocks, blocks
    topics = payload(await client.call_tool("teach", {"action":"lessons","args":{"project":"app-labels"}}))
    assert topics["topics"], topics
    placeholder = payload(await client.call_tool("show_steps", {"action":"concept","spec":{"title":"Name only"}}))
    assert "part names" in placeholder["concept_note"], placeholder
    page, _ = await read_chunks(client, placeholder["guide"])
    assert guide_spec(page)["parts"][0]["id"] == "concept-placeholder"

    # A request for final must still deliver a visibly blocked draft, even with allow_unchecked.
    for expected in ("INCOMPLETE", "STOP"):
        blocked_spec = {"title": "Held guide", "parts": [{"id":"p","label":"Block","shape":"box"}],
                        "steps":[{"title":"Set down the block","add":["p"]}]}
        if expected == "STOP":
            blocked_spec["safety"] = {"hazards":{"high_voltage":{"answer":"yes","because":"This is a STOP fixture."}}}
        blocked = payload(await client.call_tool("show_steps", {"action":"final", "project":expected,
                                                                  "spec":blocked_spec,"allow_unchecked":True}))
        assert blocked["status"] == "BLOCKED_SAFETY" and blocked["safety"]["status"] == expected and blocked["draft"], blocked
        page, _ = await read_chunks(client, blocked["guide"])
        assert ("STOP:" if expected == "STOP" else "still to answer") in page and "Draft" in guide_spec(page)["draft"]["text"]
        assert "path" not in blocked and "uri" not in blocked


async def run():
    reports = []
    scratch = Path.cwd() / "work" / "hardware-agent-tests"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mcp-", dir=scratch) as state:
        server_params = StdioServerParameters(command=sys.executable,
            args=[str(ROOT/"scripts/mcp_server.py")],
            env=dict(os.environ,HARDWARE_AGENT_STATE=state,HARDWARE_AGENT_CAMERA_ENABLED='0',
                     SUNDAY_CAD_RUNTIME=os.path.join(state, 'no-cad-runtime')))
        async with Client(server_params, mode="2026-07-28", read_timeout_seconds=25,
                          extensions=[advertise("io.modelcontextprotocol/ui", {"mimeTypes": ["text/html;profile=mcp-app"]})]) as client:
            await app_roundtrip(client)
        for mode in ("2026-07-28", "legacy"):
            async with Client(server_params, mode=mode, read_timeout_seconds=25) as client:
                listing = await client.list_tools()
                assert_tools(listing)
                names = MODEL_TOOLS
                for tool in listing.tools:
                    assert tool.description and "\n\n" not in tool.description.strip(), tool.name
                unknown = payload(await client.call_tool('find_part', {'action': 'unknown'}))
                assert 'require_sheet' in unknown['valid_actions'], unknown
                for tool, params, tokens in [
                    ("calculate", {"action":"coverage","project":"wrong","features":["holds_load"]},
                     ["Unknown arguments", "features, project", "Allowed arguments"]),
                    ("find_part", {"action":"search","query":"radar"}, ["Unknown arguments", "query"]),
                    ("find_part", {"action":"details","args":{"query":"radar"}},
                     ["missing arguments: component_id","Unknown arguments: query","Allowed arguments: component_id"]),
                    ("find_part", {"action":"sheet","args":{"sheet_id":"missing"}},
                     ["Unknown part sheet: missing. Use find_part/sheets."]),
                ]:
                    error = (await client.call_tool(tool, params)).model_dump(mode="json", by_alias=True)
                    assert error["isError"], error
                    assert all(token in error["content"][0]["text"] for token in tokens), error
                installed = payload(await client.call_tool("show_steps", {"action":"sample"}))
                assert Path(installed["path"]).is_file() and "html_preview" in installed["show_user"], installed
                assert any(s.get("connect") for s in installed["spec"]["steps"]), installed
                assert any(s.get("mates") for s in installed["spec"]["steps"]), installed
                assert any(s.get("action") == "power" for s in installed["spec"]["steps"]), installed
                stats = cli("stats", state)
                assert stats["version"] == "0.34.0"
                assert stats["components"] >= 100
                assert stats["validation_errors"] == []
                devices = cli('search_finished_devices', state, {'query':'Cardputer'})
                assert len(devices['results']) == 3, devices
                device = cli('get_device_guide', state, {'component_id':devices['results'][0]['id'],'workflow':'first_use'})
                assert device['guide']['steps'] and device['claim_evidence'], device
                audit = cli('get_catalog_audit', state)
                assert audit['baseline_counts']['components'] == 139, audit
                sheets_list = payload(await client.call_tool('find_part', {'action': 'sheets'}))
                assert any(x['id'] == 'onsemi-pn2222a' for x in sheets_list['sheets']), sheets_list
                design = payload(await client.call_tool('calculate', {'action': 'bjt', 'args': {'sheet_id':'onsemi-pn2222a',
                    'drive_v_min':3.3,'drive_v_max':3.3,'load_v':5,'load_current_ma':100,'inductive_load':True}}))
                assert design['base_resistor']['nominal_ohm'] == 200.0 and design['verdict'] == 'pass', design
                sequence = payload(await client.call_tool('plan_wiring', {'action': 'power_sequence', 'args': {'rails':[
                    {'id':'5V','voltage_v':5},{'id':'3V3','parent':'5V','voltage_v':3.3}]}}))
                assert sequence['rail_order'] == ['5V','3V3'], sequence
                example = cli('get_assembly_guide_example', state, {'name': 'mini-fpv-3in'})
                feats = payload(await client.call_tool('calculate', {'action': 'features', 'args': {'spec':example['spec']}}))
                assert 'flies_multirotor' in feats['features'], feats
                spec = {'title':'Motor mount', 'safety':inert_safety(),'floor':0,'features':['motor_driven'],'tools':[], 'parts':[
                    {'id':'base','label':'Base plate','shape':'box','size':[10, 2, 10],'position':[0, 1, 0],'supply':'own',
                     'what':'A flat block that holds the motor.','recognise':'A square block 10 mm wide.'}]}
                args = {'spec':spec,'project':f'smoke-{mode}'}
                stop = payload(await client.call_tool('check_safety', {'description': 'Build a heater without a cutoff.'}))
                assert stop['status'] == 'INCOMPLETE', stop
                concept = payload(await client.call_tool('show_steps', {'action': 'concept', **(args)}))
                assert concept['status'] == 'CONCEPT_RENDERED' and concept['path'].endswith('.html'), concept
                spec['steps'] = [{'title':'Set down the base','add':['base'],'do':['Set the base flat on the bench.']}]
                draft = payload(await client.call_tool('check_build', {'action': 'lint', **({'spec':spec})}))
                assert draft['status'] == 'PASS', draft
                order = payload(await client.call_tool('check_build', {'action': 'simulate', **({'spec':spec})}))
                assert order['status'] == 'PASS' and order['final_state']['parts']['base'] == 'bench', order
                blocked = payload(await client.call_tool('show_steps', {'action': 'final', **(args)}))
                assert blocked['status'] == 'BLOCKED_PHYSICS_UNCHECKED' and blocked['missing'] and blocked['draft'], blocked
                assert Path(blocked["path"]).is_file(), blocked
                review = payload(await client.call_tool('check_build', {'action': 'review', **({'spec':spec,'project':args['project']})}))
                assert next(c for c in review['checks'] if c['id'] == 'diagram_first')['status'] == 'PASS', review
                guide = payload(await client.call_tool('show_steps', {'action': 'final', **(args | {'allow_unchecked':True})}))
                assert guide['status'] == 'RENDERED_UNCHECKED' and guide['path'].endswith('.html'), guide
                held = payload(await client.call_tool('check_build', {'action': 'stage_gate', 'project': args['project']}))
                assert held['stage'] == 'prove' and held['status'] == 'INCOMPLETE' and held['todo'], held
                path = payload(await client.call_tool('my_parts', {'action': 'stage', 'args': {'project': args['project'], 'path': 'perfboard'}}))
                assert path['path'] == 'perfboard', path
                board = payload(await client.call_tool('plan_wiring', {'action': 'perfboard', 'args': {'project': args['project'],
                    'parts': [{'id': 'esp32', 'footprint': 'esp32-s3-devkitc-1'},
                              {'id': 'mic', 'label': 'Mic board', 'rows': [['SD', 'VDD', 'GND']], 'source': {'basis': 'caller'}}],
                    'nets': [['esp32:3V3', 'mic:VDD'], ['esp32:GND', 'mic:GND'], ['esp32:GPIO4', 'mic:SD']]}}))
                assert board['status'] == 'PLANNED' and board['wires'] == 3 and board['guide']['steps'], board
                drawn = payload(await client.call_tool('show_steps', {'action': 'concept', 'project': args['project'], 'spec': board['guide']}))
                assert drawn['status'] == 'CONCEPT_RENDERED', drawn
                shop = args['project']
                buy = payload(await client.call_tool('find_part', {'action': 'buy_list', 'args': {'project': shop, 'parts': ['INMP441']}}))
                assert buy['lines'][0]['to_buy'] == 1 and buy['lines'][0]['spec']['must_match'], buy
                plan = payload(await client.call_tool('my_parts', {'action': 'sourcing', 'args': {'project': shop, 'prices': {'inmp441-module': [10]}}}))
                assert plan['cap_rm'] == 12, plan
                cart = payload(await client.call_tool('check_build', {'action': 'cart_check', 'project': shop, 'cart': []}))
                assert cart['status'] == 'FAIL' and 'Never check out' in cart['never'], cart
                panel = payload(await client.call_tool('show_steps', {'action': 'parts_panel', 'project': shop}))
                assert panel['status'] == 'CONCEPT_RENDERED' and Path(panel['path']).is_file(), panel
                extra = (await client.call_tool('check_build', {'action': 'stage_gate', 'project': args['project'], 'spec': spec})).model_dump(mode='json', by_alias=True)
                assert extra['isError'] and 'Allowed arguments: action, project' in extra['content'][0]['text'], extra
                models = payload(await client.call_tool('find_part', {'action': 'models'}))
                assert 'params' in models['families']['washer'], models['families']['washer']
                washer = payload(await client.call_tool('find_part', {'action': 'describe_model', 'args': {'ref':{'family':'washer'}}}))
                assert washer['lod'] == 2 and 'top' in washer['ports'], washer
                pins = payload(await client.call_tool('find_part', {'action': 'pins', 'args': {'part': 'ESP32-S3-WROOM-1'}}))
                assert pins['match'] == 'same_pinout' and len(pins['datasheet_check']['matched']) == 39, pins['datasheet_check']
                mine = dict(pins['contract'], id='smoke-wroom', part_number='SMOKE-WROOM', symbol='SMOKE-WROOM')
                saved = payload(await client.call_tool('add_part', {'action': 'pin_contract', 'args': {'contract': mine}}))
                assert saved['status'] == 'SAVED' and saved['review'] == 'submitted_unreviewed', saved
                served = payload(await client.call_tool('find_part', {'action': 'pins', 'args': {'part': 'smoke-wroom'}}))
                assert served['origin'] == 'user' and served['warnings'], served
                statics = cli('analyze_multirotor', state, {'mass': {'value': 200, 'unit': 'g'},
                    'motor_positions_mm': [[50, 50], [50, -50], [-50, 50], [-50, -50]],
                    'max_thrust_per_motor': {'value': 5, 'unit': 'N'}})
                assert statics['equilibrium']['sum_forces_N'] == 0.0, statics
                statics_mcp = payload(await client.call_tool("calculate", {"action":"multirotor","args":{
                    "mass":{"value":200,"unit":"g"}, "motor_positions_mm":[[50,50],[50,-50],[-50,50],[-50,-50]],
                    "max_thrust_per_motor":{"value":5,"unit":"N"}}}))
                assert statics_mcp["equilibrium"] == statics["equilibrium"], statics_mcp
                gate = payload(await client.call_tool('find_part', {'action': 'require_sheet', 'args': {'part':'T-Motor F1404 3800KV','category':'bldc_motor'}}))
                assert gate['status'] == 'BLOCKED_NEEDS_DATASHEET', gate
                plan = payload(await client.call_tool('calculate', {'action': 'plan', 'args': {'features':['holds_load','motor_driven']}}))
                assert any(c['check'] == 'simply_supported_beam' for c in plan['checks']), plan
                shelf = payload(await client.call_tool('calculate', {'action': 'run', 'args': {'check':'simply_supported_beam','inputs':{'span':{'value':800},
                    'section':{'type':'rect','width':{'value':200},'height':{'value':18}},'youngs_modulus':{'value':10},
                    'strength':{'value':35},'udl':{'value':367,'unit':'N/m'}}}}))
                assert shelf['verdicts'][0]['pass'] and shelf['ledger']['id'].startswith('chk-'), shelf
                replay_file = Path(state) / 'checks.json'
                replay_file.write_text(json.dumps({'schema':'sunday.physics-replay/v1','project':args['project'],
                    'runs':[{'tool':'waive_physics_check','args':{'check':'wire_drop',
                        'reason':'The smoke fixture is a solid block without wiring.'}}]}), encoding='utf-8')
                replay = payload(await client.call_tool('calculate', {'action': 'replay', 'args': {'checks_file':str(replay_file)}}))
                assert [{k: v for k, v in row.items() if k != 'id'} for row in replay['rows']] == [{'check':'wire_drop','verdicts':[],'label':'WAIVED','error':None}], replay
                project = args['project']
                coupon = payload(await client.call_tool('show_steps', {'action': 'calibration_coupon', **{'project':project}}))
                assert coupon['guide']['layout'] == 'embed', coupon
                assert coupon['recipe']['printable'] and coupon['measurement_form']['measurements'], coupon
                readings = {row['id']:[row['nominal_mm']] for row in coupon['measurement_form']['measurements']}
                profile = payload(await client.call_tool('my_parts', {'action': 'printer_profile', 'args': {'project':project, 'measured':{
                    'tool':'caliper','resolution_mm':.01,'layer_height_mm':.2,'nozzle_mm':.4,'readings':readings}}}))
                assert profile['label'] == 'MEASURED', profile
                key = 'splitter:thickness'
                measurement = {'key':key,'value_mm':3,'tool':'caliper','resolution_mm':.01,'repeats':[3.01],'date':'2026-12-11'}
                stored = payload(await client.call_tool('my_parts', {'action': 'measure', 'args': {'measurement':measurement,'project':project}}))
                assert stored['contributor']['label'] == 'MEASURED', stored
                measured = payload(await client.call_tool('my_parts', {'action': 'measurements', 'args': {'project':project}}))
                assert measured['measurements'] == [measurement], measured
                fit = payload(await client.call_tool('calculate', {'action': 'fit', 'args': {'mating':{'measurement':key},'kind':'slot-for-plate',
                                                                 'play_limit':1,'project':project}}))
                assert fit['verdict'] == 'PASS' and fit['printer_profile_label'] == 'MEASURED', fit
                caller = {'caller': 20, 'why': 'Smoke test size'}
                inside = {'project': project, 'parts': [{'id': 'block', 'label': 'Test block',
                          'size': {'x': {'measurement': 'block:length'}, 'y': caller, 'z': caller}}]}
                wants = payload(await client.call_tool('calculate', {'action': 'brief', 'args': inside}))
                assert wants['status'] == 'NEEDS_MEASUREMENTS' and wants['needs'][0]['key'] == 'block:length', wants
                payload(await client.call_tool('my_parts', {'action': 'measure', 'args': {'project': project, 'measurement': {
                    'key': 'block:length', 'value_mm': 30, 'resolution_mm': 0.01, 'repeats': [30], 'date': '2026-12-18',
                    'tool': 'digital calipers', 'fixture': True}}}))
                brief = payload(await client.call_tool('calculate', {'action': 'brief', 'args': inside}))
                assert brief['status'] == 'READY' and brief['mesh_check']['status'] == 'PASS' and brief['guide']['steps'] and brief['printer']['saved'], brief
                boxed = payload(await client.call_tool('show_steps', {'action': 'concept', 'project': project, 'spec': brief['guide']}))
                assert boxed['status'] == 'CONCEPT_RENDERED', boxed
                measured = payload(await client.call_tool('check_build', {'action': 'readback', 'project': project}))
                assert measured['status'] == 'PASS' and measured['counts']['FAIL'] == 0 and measured['counts']['NOT_MEASURED'], measured
                assert next(r for r in measured['items'] if r['id'] == 'cavity.x')['status'] == 'PASS', measured['items']
                stale = payload(await client.call_tool('check_build', {'action': 'impact', 'project': project}))
                assert stale['status'] == 'CURRENT' and [c['check'] for c in stale['checks']][-1] == 'readback-box', stale
                board = str(ROOT / 'tests' / 'data' / 'kicad' / 'board-kicad10.kicad_pcb')
                pcb = payload(await client.call_tool('check_build', {'action': 'readback', 'project': project, 'file': board, 'part': 'block'}))
                assert pcb['status'] == 'FAIL' and pcb['kicad']['major'] == 10 and pcb['failures'], pcb
                odd = (await client.call_tool('check_build', {'action': 'impact', 'project': project, 'file': board})).model_dump(mode='json', by_alias=True)
                assert odd['isError'] and 'Allowed arguments: action, project' in odd['content'][0]['text'], odd
                # The CAD runtime is optional and never downloads here: wrong stage, and no agreement.
                cad = payload(await client.call_tool('calculate', {'action': 'cad_runtime', 'args': {'project': project}}))
                assert cad['status'] == 'NOT_PREPARED' and cad['download']['label'] == 'ESTIMATED' and cad['download']['download_mb'] > 0, cad
                early = payload(await client.call_tool('calculate', {'action': 'prepare_cad_runtime', 'args': {'project': project, 'agree': True}}))
                assert early['status'] == 'REFUSED' and 'casing stage' in early['say'] and 'plain box' in early['say'], early
                shaped = payload(await client.call_tool('calculate', {'action': 'casing', 'args': {
                    'project': project, 'script': 'from build123d import *\nbox = Box(10, 10, 10)\n'}}))
                assert shaped['status'] == 'REFUSED' and shaped['stage']['stage'] != 'casing', shaped
                assert not os.path.exists(os.path.join(state, 'no-cad-runtime', 'env')), 'nothing may be downloaded'
                # A custom board is the pcb stage; before it the export is refused and nothing is written.
                early_board = payload(await client.call_tool('plan_wiring', {'action': 'schematic', 'args': {'project': project,
                    'parts': [{'ref': 'U1', 'part': 'ESP32-S3-WROOM-1'}], 'nets': [{'name': 'GND', 'pins': ['U1:GND', 'U1:1']}]}}))
                assert early_board['status'] == 'REFUSED' and 'pcb stage' in early_board['say'], early_board
                no_order = (await client.call_tool('check_build', {'action': 'fab_check', 'project': project, 'order': {'layers': 2}})).model_dump(mode='json', by_alias=True)
                assert no_order['isError'] and 'Export the board first' in no_order['content'][0]['text'], no_order
                odd_order = (await client.call_tool('check_build', {'action': 'fab_check', 'project': project, 'file': board})).model_dump(mode='json', by_alias=True)
                assert odd_order['isError'] and 'Allowed arguments: action, order, project' in odd_order['content'][0]['text'], odd_order
                engaged = payload(await client.call_tool('calculate', {'action': 'screw', 'args': {'project':project,
                    'screw_length':{'min':10,'max':10.3},'stack':{'min':5,'max':5.2},'nut_thickness':{'min':2,'max':2.2}}}))
                assert engaged['reaches_far_face'], engaged
                display = payload(await client.call_tool('calculate', {'action': 'display', 'args': {'project':project,'config':{}}}))
                assert display['verdict'] == 'UNKNOWN' and display['ledger']['pass'] is None, display
                waived = payload(await client.call_tool('calculate', {'action': 'waive', 'args': {'check':'fastener_joint','reason':'shelf rests on cleats, no bolts carry load'}}))
                cov = payload(await client.call_tool('calculate', {'action': 'coverage', 'args': {'features':['holds_load']}}))
                assert 'simply_supported_beam' in cov['done'] and cov['missing'] == ['planar_equilibrium'], cov
                why = payload(await client.call_tool('teach', {'action': 'explain', 'args': {'topic':'tapeout','style':'metaphor'}}))
                assert why['topic'] == 'pcb_vs_chip_design' and why['mapping'], why
                assert shelf['why']['topic'] == 'simply_supported_beam', shelf['why']
                buffer_status = payload(await client.call_tool('camera', {'action': 'status'}))
                assert not buffer_status['active'], buffer_status
                found = payload(await client.call_tool('find_part', {'action': 'search', 'args': {"query":"LD2410C","limit":3}}))
                assert found["results"][0]["id"] == "hlk-ld2410c", found
                part = payload(await client.call_tool('find_part', {'action': 'details', 'args': {"component_id":"hlk-ld2410c"}}))
                assert part["sourcing"]["availability"] == "not_checked"
                calc = payload(await client.call_tool('plan_wiring', {'action': 'i2c', 'args': {
                    "pullup_voltage_v":3.3,"vol_max_v":0.4,"sink_current_ma":3,
                    "bus_capacitance_pf":100,"rise_time_ns":300,"resistor_ohms":2200}}))
                assert calc["chosen_resistor_within_range"]
                observation = payload(await client.call_tool('my_parts', {'action': 'observe', 'args': {
                    "observation":{"description":"Smoke-test unknown module","confidence":1.0}}}))
                assert observation["status"] == "unconfirmed"
                inventory = payload(await client.call_tool('my_parts', {'action': 'inventory'}))
                assert inventory["inventory"] == []
                boards=payload(await client.call_tool('find_part', {'action': 'boards'}))
                assert len(boards['boards'])==3
                pinplan=payload(await client.call_tool('plan_wiring', {'action': 'gpio', 'args': {'board_id':'raspberry-pi-pico-rp2040-r3',
                    'signals':[{'name':'coil','function':'digital_output','gpio':'GP14'}]}}))
                assert pinplan['assignments'][0]['physical_header']=='19'
                count=payload(await client.call_tool('plan_wiring', {'action': 'instantiate', 'args': {'block_id':'nmos-low-side-switch','channels':2}}))
                assert count['external_discrete_transistor_count']==2
                guide=payload(await client.call_tool('teach', {'action': 'guide', 'args': {'topic':'mechanical-integration'}}))
                assert len(guide['content'])>1000
                match = payload(await client.call_tool('teach', {'action':'guide', 'args':{'topic':'match-this'}}))
                assert match["content"].startswith("# Match this"), match
                voice=payload(await client.call_tool('teach', {'action': 'guide', 'args': {'topic':'voice-workbench'}}))
                assert len(voice['content'])>1000
                camera=payload(await client.call_tool('camera', {'action': 'adapter_status'}))
                assert camera is not None
                session=payload(await client.call_tool('camera', {'action': 'begin_session'}))
                assert session['mode']=='planning'
                assert not session['camera_authorized']
                consent=payload(await client.call_tool('camera', {'action': 'session_command', 'args': {'session_id': session['session_id']}, 'command': 'camera on'}))
                assert consent['camera_authorized']
                active=payload(await client.call_tool('camera', {'action': 'set_mode', 'args': {'session_id':session['session_id'],
                    'mode':'identify','camera_index':0}}))
                assert active['inspection_status']=='camera_unavailable'
                assert active['capture'] is None
                paused=payload(await client.call_tool('camera', {'action': 'set_mode', 'args': {'session_id':session['session_id'],'mode':'paused'}}))
                assert paused['capture'] is None
                assert not paused['session']['camera_required']
                reports.append({"mode":mode,"tools":len(names),"components":stats["components"],
                                "checks":["tool discovery","concept and final build flow","part recipe descriptions",
                                          "printed fit, screw engagement, coupon, project measurements and optics",
                                          "part sheets, BJT switch design and power sequencing","component search/read","I2C calculation","unconfirmed observation storage",'exact GPIO/header plan','counted transistor topology','mechanical guide retrieval','voice guide retrieval','camera status without capture','phase transitions and disabled-camera error without opening hardware']})
    print(json.dumps({"mcp_stdio_roundtrip":"passed","reports":reports},indent=2))
    print("MCP smoke passed: 10 model tools, 12 on the wire. App resource and chunks verified.")


if __name__ == "__main__":
    asyncio.run(run())
