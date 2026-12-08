"""Compléments traçables : intégrité, agrégation, tiers NA et résiduels ODG."""

from collections import Counter, defaultdict
from decimal import Decimal
import hashlib
import json
from pathlib import Path

from reconciliation_contract import control_identity, digest, money
from reconciliation_contract.odg import atlas_id, match_odg, is_odg
from reconciliation_contract.ods_party import party_scope
from examples.audit_piece_types import kind, piece, total, save, proposal_refs


def main():
    folder = Path('.work_app/audit-pieces')
    data = json.loads((folder / 'cache.json').read_text(encoding='utf-8'))
    audit = json.loads((folder / 'audit.json').read_text(encoding='utf-8'))
    sim = json.loads((folder / 'simulations.json').read_text(encoding='utf-8'))
    worker = json.loads((folder / 'worker_replay.json').read_text(encoding='utf-8'))
    candidates = json.loads((folder / 'candidate_simulations.json').read_text(encoding='utf-8'))
    sha = hashlib.sha256()
    with Path('data/outputs/campagne_04122026.jsonl').open('rb') as stream:
        for line in stream:
            if line.startswith(b'{"complete":'):
                break
            sha.update(line.replace(b'\r\n', b'\n'))
    assert sha.hexdigest() == data['footer']['stream_sha256']
    audit['sha256'] = sha.hexdigest()
    save(folder / 'audit.json', audit)
    aa, ss = defaultdict(list), defaultdict(list)
    with party_scope(True):
        for a in data['atlas']:
            aa[digest(control_identity(a))].append(a)
    for r in data['sage']:
        ss[r['control_key']].append(r)
    aggregation = []
    for key in worker['matched_keys']:
        left, right = aa[key], [r['entry'] for r in ss[key]]
        if not left or not right or not all(kind(a) == 'ODS' for a in left):
            continue
        if len(left) == len(right) and {a['sage_document_number'] for a in left} == {e['document'] for e in right}:
            continue
        aggregation.append({'key': key, 'atlas_count': len(left), 'sage_count': len(right),
            'atlas_total': str(total(left, 'total_sage_charges')), 'sage_total': str(total(right, 'amount')),
            'atlas_ids': [a['source_id'] for a in left], 'atlas_documents': sorted({a['sage_document_number'] for a in left}),
            'sage_documents': sorted({e['document'] for e in right}), 'sage_refs': [e['ref'] for e in right],
            'atlas_label': left[0]['sage_label'], 'sage_label': right[0]['label'],
            'project': left[0]['project_code'], 'party': left[0]['sage_third_party_code']})
    cascade = sim['odg_worker_replay']
    groups_a = [a for a in data['atlas'] if a['bap_status'] == 'Comptabilisé' and is_odg(a)]
    groups_s = [r for r in data['sage'] if is_odg(r['entry'], sage=True)]
    shared = set(data['shared'])
    with party_scope(True):
        protected = {atlas_id(a) for a in groups_a if digest(control_identity(a)) in shared}
    reserved = {r['entry']['ref'] for r in groups_s if r['control_key'] in shared}
    reserved.update(proposal_refs(data))
    no_alias = match_odg(groups_a, groups_s, atlas_codes=[], protected_ids=protected, reserved_refs=reserved)
    baseline_ids = {tuple(a) for g in cascade['matches'] for a in g['atlas_ids']}
    no_alias_ids = {tuple(a) for g in no_alias['matches'] for a in g['atlas_ids']}
    new_alias_ids = no_alias_ids - baseline_ids
    no_alias_refs = {ref for g in no_alias['matches'] for ref in g['sage_refs']}
    baseline_refs = {ref for g in cascade['matches'] for ref in g['sage_refs']}
    residual_ids = {tuple(a) for a in cascade['unmatched']}
    ambiguous_ids = {tuple(t['atlas_id']) for t in cascade['trace'] if t['reason'] == 'AMBIGUOUS' and tuple(t['atlas_id']) in residual_ids}
    sage_docs = defaultdict(list)
    for r in groups_s:
        sage_docs[piece(r['entry'], True)].append(r)
    residual_causes, residual_examples = Counter(), []
    consumed = {ref for g in cascade['matches'] for ref in g['sage_refs']}
    for a in groups_a:
        if atlas_id(a) not in residual_ids:
            continue
        rr = sage_docs.get(piece(a), [])
        available = [r for r in rr if r['entry']['ref'] not in consumed]
        if atlas_id(a) in ambiguous_ids:
            cause = 'AMBIGUOUS_AT_ONE_OR_MORE_STAGES'
        elif not rr:
            cause = 'NO_SAME_DOCUMENT_SAGE'
        elif not available:
            cause = 'SAME_DOCUMENT_SAGE_ALREADY_CONSUMED'
        elif not a.get('accounting_date') or str(a['accounting_date'])[:4] != str(a['fiscal_year']):
            cause = 'ATLAS_DATE_YEAR_INVALID'
        elif money(a.get('total_sage_charges')) is None:
            cause = 'ATLAS_AMOUNT_INVALID'
        else:
            cause = 'NO_COMPATIBLE_COMPLETE_GROUP_OR_UNIQUE_ENTRY_AFTER_CASCADE'
        residual_causes[cause] += 1
        if len(residual_examples) < 20 and not any(e['cause'] == cause for e in residual_examples):
            residual_examples.append({'cause': cause, 'atlas': a, 'sage_same_document': rr[:10]})
    union = {ref for rows in candidates['candidates'].values() for row in rows for ref in row['sage_refs']}
    claims_by_ref, claims_by_id = defaultdict(set), defaultdict(set)
    for rows in candidates['candidates'].values():
        for row in rows:
            signature = (tuple(sorted(tuple(a) for a in row['atlas_ids'])), tuple(sorted(row['sage_refs'])))
            for ref in row['sage_refs']:
                claims_by_ref[ref].add(signature)
            for a in row['atlas_ids']:
                claims_by_id[tuple(a)].add(signature)
    ref_type = {r['entry']['ref']: kind(r['entry'], True) for r in data['sage']}
    journal_conflicts = Counter(kind(r['entry'], True) for r in data['sage'] if r['entry']['journal'] in ('ODS', 'ODG') and kind(r['entry'], True) != r['entry']['journal'])
    result = {'integrity': {'normalized_stream_sha256': sha.hexdigest(), 'footer_valid': True},
        'ods_balanced_groups_with_different_cardinality_or_documents': len(aggregation),
        'ods_aggregation_examples': sorted(aggregation, key=lambda a: (a['project'], a['key']))[:5],
        'odg_aliases': {'aliases': len(cascade['aliases']), 'groups_using_alias': sum(bool(g['aliases']) for g in cascade['matches']),
            'matched_atlas_with_aliases': len(baseline_ids), 'matched_atlas_without_aliases': len(no_alias_ids),
            'lost_without_aliases': len(baseline_ids-no_alias_ids), 'gained_without_aliases': len(no_alias_ids-baseline_ids),
            'new_atlas_ids_without_aliases': sorted(no_alias_ids-baseline_ids),
            'new_sage_refs_without_aliases': sorted(no_alias_refs-baseline_refs),
            'lost_sage_refs_without_aliases': sorted(baseline_refs-no_alias_refs),
            'groups_covering_new_atlas': [g for g in no_alias['matches'] if any(tuple(a) in new_alias_ids for a in g['atlas_ids'])]},
        'odg_residual_unique_atlas_causes': residual_causes, 'odg_residual_examples': residual_examples,
        'prefix_journal_conflicts': journal_conflicts, 'residual_ambiguous_unique_atlas': len(ambiguous_ids),
        'candidate_union_unique_sage_refs': len(union), 'candidate_union_types': Counter(ref_type[ref] for ref in union),
        'candidate_union_unique_atlas_ids': len(claims_by_id),
        'candidate_union_conflicting_sage_claims': sum(len(v) > 1 for v in claims_by_ref.values()),
        'candidate_union_conflicting_atlas_claims': sum(len(v) > 1 for v in claims_by_id.values()),
        'historical_unknown_type_note': 'Ne pas déduire le type d’une clé composite projet/exercice/tiers/libellé seule.'}
    save(folder / 'findings.json', result)
    print(json.dumps({k:v for k,v in result.items() if not k.endswith('examples')}, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
