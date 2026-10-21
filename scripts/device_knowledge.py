"""Evidence summaries and finished-device guides; no network or image recognition."""
from collections import Counter
from copy import deepcopy
from datetime import date

RETRIEVAL_STATES = frozenset({
    'page_read', 'supplier_listing_read', 'document_text_read',
    'document_excerpt_read', 'search_index_only', 'blocked',
})
ACCESSED_STATES = RETRIEVAL_STATES - {'search_index_only', 'blocked'}


def evidence_summary(component, audit):
    states = Counter(s.get('retrieval_status', 'not_recorded') for s in component.get('sources', []))
    accessed = any(state in ACCESSED_STATES for state in states)
    checks = [c for c in audit.get('checks', []) if c.get('component_id') == component['id']]
    checked = [claim for c in checks if c.get('result') == 'consistent_with_primary_source'
               for claim in c.get('checked_claims', [])]
    return {
        'source_origin': component.get('evidence_level'),
        'source_access_states': dict(sorted(states.items())),
        'verification_status': ('sampled_claims_rechecked' if checked else
                                'source_material_recorded' if accessed else 'provisional_source_access'),
        'provisional': not accessed,
        'independently_rechecked_claims': checked,
        'audit_date': audit.get('audited_on') if checks else None,
        'limits': 'Source origin/access is not verification of every claim. Only named audit checks were independently rechecked; exact wiring and firmware still require the applicable revision documents.',
    }


def validate_finished_device(component, valid_url):
    device = component.get('finished_device')
    if device is None:
        return []
    if not isinstance(device, dict):
        return ['finished_device must be an object']
    errors = []
    def strings(value):
        return isinstance(value,list) and all(isinstance(s,str) and bool(s.strip()) for s in value)

    def iso_date(value):
        try:
            date.fromisoformat(value)
            return True
        except (TypeError,ValueError):
            return False

    identity = device.get('identity')
    if not isinstance(identity, dict) or not identity.get('model') or not identity.get('revision_scope'):
        errors.append('finished_device.identity requires model and revision_scope')
    for field in ('capabilities', 'variant_checks', 'interfaces', 'unresolved'):
        if not strings(device.get(field)):
            errors.append('finished_device.' + field + ' must be a string list')
    for field in ('firmware', 'first_use', 'programming'):
        if not isinstance(device.get(field), dict):
            errors.append('finished_device.' + field + ' must be an object')
    records = component.get('sources', [])
    sources = {s.get('url') for s in records if isinstance(s, dict)} if isinstance(records,list) else set()
    if device.get('verification_status') not in {'documentation_reviewed_not_hardware_tested','unverified'}:
        errors.append('finished_device.verification_status must distinguish documentation from hardware tests')
    if not iso_date(device.get('reviewed_on')):
        errors.append('finished_device.reviewed_on must be an ISO date')
    for section, fields in {'firmware':('compatibility','preservation'),
                            'first_use':('steps',),'programming':('steps','verification')}.items():
        value = device.get(section)
        if isinstance(value,dict):
            for field in fields:
                if not strings(value.get(field)):
                    errors.append('finished_device.' + section + '.' + field + ' must be a string list')
    first = device.get('first_use')
    if isinstance(first,dict) and not isinstance(first.get('expected_result'),str):
        errors.append('finished_device.first_use.expected_result must be text')
    recipes = device.get('usage_recipes')
    if not isinstance(recipes,list):
        errors.append('finished_device.usage_recipes must be a list')
    else:
        for recipe in recipes:
            if (not isinstance(recipe,dict) or not recipe.get('goal') or not strings(recipe.get('steps'))
                    or recipe.get('basis') != 'engineering_synthesis_not_physically_tested'):
                errors.append('finished_device project recipes require a goal, string steps and explicit untested engineering basis')
            elif not isinstance(recipe.get('source_urls'),list) or not recipe['source_urls'] or any(u not in sources for u in recipe['source_urls']):
                errors.append('finished_device project recipes must cite registered sources')
    checks = device.get('claim_checks')
    if not isinstance(checks, list) or not checks:
        errors.append('finished_device requires nonempty claim_checks')
    else:
        for check in checks:
            if not isinstance(check, dict) or not check.get('claim') or not check.get('status'):
                errors.append('finished_device claim check requires claim and status')
                continue
            if check['status'] not in {'supported','unresolved','inferred'}:
                errors.append('finished_device claim check status must be supported, unresolved or inferred')
            if not iso_date(check.get('checked_on')):
                errors.append('finished_device claim check requires an ISO checked_on date')
            urls = check.get('source_urls')
            if not isinstance(urls, list) or not urls or any(not valid_url(u) or u not in sources for u in urls):
                errors.append('finished_device claim check must cite registered source URLs')
    return errors


def device_guide(component, workflow='overview'):
    device = component.get('finished_device')
    if not device:
        raise ValueError('No finished-device guide is recorded for this component; research the exact model rather than inventing setup steps.')
    sections = {'overview': None, 'identify':'identity', 'first_use':'first_use',
                'programming':'programming', 'firmware':'firmware',
                'interfaces':'interfaces', 'projects':'usage_recipes'}
    if workflow not in sections:
        raise ValueError('workflow must be overview, identify, first_use, programming, firmware, interfaces or projects')
    key = sections[workflow]
    content = deepcopy(device if key is None else device[key])
    source_states = {s['url']:s.get('retrieval_status','not_recorded') for s in component['sources']}
    claim_evidence = [deepcopy(check) | {'source_access_states':{
        url:source_states.get(url,'not_recorded') for url in check.get('source_urls',[])}}
        for check in device.get('claim_checks',[])]
    return {'component_id':component['id'], 'name':component['name'], 'workflow':workflow,
            'identity':deepcopy(device['identity']), 'guide':content,
            'variant_checks':deepcopy(device.get('variant_checks', [])),
            'unresolved':deepcopy(device.get('unresolved', [])),
            'sources':deepcopy(component['sources']),
            'claim_evidence':claim_evidence,
            'evidence_summary':deepcopy(component.get('evidence_summary', {})),
            'status':'source_documented_guide_not_a_physical_device_test',
            'before_programming':'Confirm the exact device/revision and current firmware. First-use inspection does not require reflashing; programming can replace existing software.'}
