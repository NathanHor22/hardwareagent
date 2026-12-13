"""Real local stdio round-trip with the installed official MCP SDK."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

from mcp.client import Client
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


async def run():
    reports = []
    scratch = Path.cwd() / "work" / "hardware-agent-tests"
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mcp-", dir=scratch) as state:
        for mode in ("2026-07-28", "legacy"):
            params = StdioServerParameters(command=sys.executable,
                args=[str(ROOT/"scripts/mcp_server.py")],
                env=dict(os.environ,HARDWARE_AGENT_STATE=state,HARDWARE_AGENT_CAMERA_ENABLED='0'))
            async with Client(params, mode=mode, read_timeout_seconds=25) as client:
                listing = await client.list_tools()
                names = {tool.name for tool in listing.tools}
                assert len(names) == 80 and 'replay_physics' in names and 'submit_part_model' in names, names
                assert {'search_finished_devices','get_device_guide','get_catalog_audit',
                        'start_camera_session','inspect_camera_session',
                        'buffered_camera_status','stop_camera_session','setup_camera_support',
                        'describe_part','review_build','lint_guide','simulate_build','solve_fit','check_screw_engagement','get_calibration_coupon',
                        'save_printer_profile','record_measurement','list_measurements','check_display_path'} <= names
                stats = payload(await client.call_tool("hardware_library_stats"))
                assert stats["version"] == "0.22.0"
                assert stats["components"] >= 100
                assert stats["validation_errors"] == []
                devices = payload(await client.call_tool('search_finished_devices',{'query':'Cardputer'}))
                assert len(devices['results']) == 3, devices
                device = payload(await client.call_tool('get_device_guide',{
                    'component_id':devices['results'][0]['id'],'workflow':'first_use'}))
                assert device['guide']['steps'] and device['claim_evidence'], device
                audit = payload(await client.call_tool('get_catalog_audit'))
                assert audit['baseline_counts']['components'] == 139, audit
                sheets_list = payload(await client.call_tool('list_part_sheets'))
                assert any(x['id'] == 'onsemi-pn2222a' for x in sheets_list['sheets']), sheets_list
                design = payload(await client.call_tool('design_bjt_switch',{'sheet_id':'onsemi-pn2222a',
                    'drive_v_min':3.3,'drive_v_max':3.3,'load_v':5,'load_current_ma':100,'inductive_load':True}))
                assert design['base_resistor']['nominal_ohm'] == 200.0 and design['verdict'] == 'pass', design
                sequence = payload(await client.call_tool('plan_power_sequence',{'rails':[
                    {'id':'5V','voltage_v':5},{'id':'3V3','parent':'5V','voltage_v':3.3}]}))
                assert sequence['rail_order'] == ['5V','3V3'], sequence
                example = payload(await client.call_tool('get_assembly_guide_example'))
                feats = payload(await client.call_tool('infer_project_features',{'spec':example['spec']}))
                assert 'flies_multirotor' in feats['features'], feats
                spec = {'title':'Motor mount','floor':0,'features':['motor_driven'],'tools':[], 'parts':[
                    {'id':'base','label':'Base plate','shape':'box','size':[10, 2, 10],'position':[0, 1, 0],'supply':'own',
                     'what':'A flat block that holds the motor.','recognise':'A square block 10 mm wide.'}]}
                args = {'spec':spec,'output_dir':state,'project':f'smoke-{mode}'}
                concept = payload(await client.call_tool('render_assembly_guide', args | {'stage':'concept'}))
                assert concept['status'] == 'CONCEPT_RENDERED' and concept['path'].endswith('.html'), concept
                spec['steps'] = [{'title':'Set down the base','add':['base'],'do':['Set the base flat on the bench.']}]
                draft = payload(await client.call_tool('lint_guide', {'spec':spec}))
                assert draft['status'] == 'PASS', draft
                order = payload(await client.call_tool('simulate_build', {'spec':spec}))
                assert order['status'] == 'PASS' and order['final_state']['parts']['base'] == 'bench', order
                blocked = payload(await client.call_tool('render_assembly_guide', args))
                assert blocked['status'] == 'BLOCKED_PHYSICS_UNCHECKED' and blocked['missing'], blocked
                review = payload(await client.call_tool('review_build', {'spec':spec,'project':args['project']}))
                assert next(c for c in review['checks'] if c['id'] == 'diagram_first')['status'] == 'PASS', review
                guide = payload(await client.call_tool('render_assembly_guide', args | {'allow_unchecked':True}))
                assert guide['status'] == 'RENDERED_UNCHECKED' and guide['path'].endswith('.html'), guide
                models = payload(await client.call_tool('list_part_models'))
                assert 'params' in models['families']['washer'], models['families']['washer']
                washer = payload(await client.call_tool('describe_part', {'ref':{'family':'washer'}}))
                assert washer['lod'] == 2 and 'top' in washer['ports'], washer
                statics = payload(await client.call_tool('analyze_multirotor',{'mass':{'value':200,'unit':'g'},
                    'motor_positions_mm':[[50,50],[50,-50],[-50,50],[-50,-50]],'max_thrust_per_motor':{'value':5,'unit':'N'}}))
                assert statics['equilibrium']['sum_forces_N'] == 0.0, statics
                gate = payload(await client.call_tool('require_part_sheet',{'part':'T-Motor F1404 3800KV','category':'bldc_motor'}))
                assert gate['status'] == 'BLOCKED_NEEDS_DATASHEET', gate
                plan = payload(await client.call_tool('plan_physics_checks',{'features':['holds_load','motor_driven']}))
                assert any(c['check'] == 'simply_supported_beam' for c in plan['checks']), plan
                shelf = payload(await client.call_tool('physics_check',{'check':'simply_supported_beam','inputs':{'span':{'value':800},
                    'section':{'type':'rect','width':{'value':200},'height':{'value':18}},'youngs_modulus':{'value':10},
                    'strength':{'value':35},'udl':{'value':367,'unit':'N/m'}}}))
                assert shelf['verdicts'][0]['pass'] and shelf['ledger']['id'].startswith('chk-'), shelf
                replay_file = Path(state) / 'checks.json'
                replay_file.write_text(json.dumps({'schema':'sunday.physics-replay/v1','project':args['project'],
                    'runs':[{'tool':'waive_physics_check','args':{'check':'wire_drop',
                        'reason':'The smoke fixture is a solid block without wiring.'}}]}), encoding='utf-8')
                replay = payload(await client.call_tool('replay_physics',{'checks_file':str(replay_file)}))
                assert [{k: v for k, v in row.items() if k != 'id'} for row in replay['rows']] == [{'check':'wire_drop','verdicts':[],'label':'WAIVED','error':None}], replay
                project = args['project']
                coupon = payload(await client.call_tool('get_calibration_coupon', {'project':project}))
                assert coupon['recipe']['printable'] and coupon['measurement_form']['measurements'], coupon
                readings = {row['id']:[row['nominal_mm']] for row in coupon['measurement_form']['measurements']}
                profile = payload(await client.call_tool('save_printer_profile', {'project':project, 'measured':{
                    'tool':'caliper','resolution_mm':.01,'layer_height_mm':.2,'nozzle_mm':.4,'readings':readings}}))
                assert profile['label'] == 'MEASURED', profile
                key = 'splitter:thickness'
                measurement = {'key':key,'value_mm':3,'tool':'caliper','resolution_mm':.01,'repeats':[3.01],'date':'2026-12-11'}
                stored = payload(await client.call_tool('record_measurement', {'measurement':measurement,'project':project}))
                assert stored['contributor']['label'] == 'MEASURED', stored
                measured = payload(await client.call_tool('list_measurements', {'project':project}))
                assert measured['measurements'] == [measurement], measured
                fit = payload(await client.call_tool('solve_fit', {'mating':{'measurement':key},'kind':'slot-for-plate',
                                                                 'play_limit':1,'project':project}))
                assert fit['verdict'] == 'PASS' and fit['printer_profile_label'] == 'MEASURED', fit
                engaged = payload(await client.call_tool('check_screw_engagement', {'project':project,
                    'screw_length':{'min':10,'max':10.3},'stack':{'min':5,'max':5.2},'nut_thickness':{'min':2,'max':2.2}}))
                assert engaged['reaches_far_face'], engaged
                display = payload(await client.call_tool('check_display_path', {'project':project,'config':{}}))
                assert display['verdict'] == 'UNKNOWN' and display['ledger']['pass'] is None, display
                waived = payload(await client.call_tool('waive_physics_check',{'check':'fastener_joint','reason':'shelf rests on cleats, no bolts carry load'}))
                cov = payload(await client.call_tool('physics_coverage',{'features':['holds_load']}))
                assert 'simply_supported_beam' in cov['done'] and cov['missing'] == ['planar_equilibrium'], cov
                why = payload(await client.call_tool('explain_why',{'topic':'tapeout','style':'metaphor'}))
                assert why['topic'] == 'pcb_vs_chip_design' and why['mapping'], why
                assert shelf['why']['topic'] == 'simply_supported_beam', shelf['why']
                buffer_status = payload(await client.call_tool('buffered_camera_status'))
                assert not buffer_status['active'], buffer_status
                found = payload(await client.call_tool("search_components",{"query":"LD2410C","limit":3}))
                assert found["results"][0]["id"] == "hlk-ld2410c", found
                part = payload(await client.call_tool("get_component",{"component_id":"hlk-ld2410c"}))
                assert part["sourcing"]["availability"] == "not_checked"
                calc = payload(await client.call_tool("check_i2c_pullups",{
                    "pullup_voltage_v":3.3,"vol_max_v":0.4,"sink_current_ma":3,
                    "bus_capacitance_pf":100,"rise_time_ns":300,"resistor_ohms":2200}))
                assert calc["chosen_resistor_within_range"]
                observation = payload(await client.call_tool("record_observation",{
                    "observation":{"description":"Smoke-test unknown module","confidence":1.0}}))
                assert observation["status"] == "unconfirmed"
                inventory = payload(await client.call_tool("list_inventory"))
                assert inventory["inventory"] == []
                boards=payload(await client.call_tool('list_board_profiles'))
                assert len(boards['boards'])==3
                pinplan=payload(await client.call_tool('plan_gpio',{'board_id':'raspberry-pi-pico-rp2040-r3',
                    'signals':[{'name':'coil','function':'digital_output','gpio':'GP14'}]}))
                assert pinplan['assignments'][0]['physical_header']=='19'
                count=payload(await client.call_tool('instantiate_circuit_block',{'block_id':'nmos-low-side-switch','channels':2}))
                assert count['external_discrete_transistor_count']==2
                guide=payload(await client.call_tool('get_engineering_guide',{'topic':'mechanical-integration'}))
                assert len(guide['content'])>1000
                voice=payload(await client.call_tool('get_engineering_guide',{'topic':'voice-workbench'}))
                assert len(voice['content'])>1000
                camera=payload(await client.call_tool('camera_status'))
                assert camera is not None
                session=payload(await client.call_tool('begin_bench_session'))
                assert session['mode']=='planning'
                assert not session['camera_authorized']
                consent=payload(await client.call_tool('camera_control',{'session_id':session['session_id'],'command':'camera on'}))
                assert consent['camera_authorized']
                active=payload(await client.call_tool('set_bench_mode',{'session_id':session['session_id'],
                    'mode':'identify','camera_index':0}))
                assert active['inspection_status']=='camera_unavailable'
                assert active['capture'] is None
                paused=payload(await client.call_tool('set_bench_mode',{'session_id':session['session_id'],'mode':'paused'}))
                assert paused['capture'] is None
                assert not paused['session']['camera_required']
                reports.append({"mode":mode,"tools":len(names),"components":stats["components"],
                                "checks":["tool discovery","concept and final build flow","part recipe descriptions",
                                          "printed fit, screw engagement, coupon, project measurements and optics",
                                          "part sheets, BJT switch design and power sequencing","component search/read","I2C calculation","unconfirmed observation storage",'exact GPIO/header plan','counted transistor topology','mechanical guide retrieval','voice guide retrieval','camera status without capture','phase transitions and disabled-camera error without opening hardware']})
    print(json.dumps({"mcp_stdio_roundtrip":"passed","reports":reports},indent=2))


if __name__ == "__main__":
    asyncio.run(run())
