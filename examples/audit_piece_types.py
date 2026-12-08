"""Audit en lecture seule ODS/ODA/ODG ; écrit uniquement dans le dossier demandé.

python -m examples.audit_piece_types --output .work_app/audit-pieces
Les caches séparés permettent de reprendre l'analyse sans relire le gros JSONL.
"""

import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from time import perf_counter

from reconciliation_contract import control_identity, digest, label, money
from reconciliation_contract.ods_party import party_scope
from reconciliation_contract.odg import atlas_id, match_odg, is_odg
from reconciliation_contract.sage_inventory import consolidate

TYPES = {'ODS', 'ODA', 'ODG'}
FIELDS = {'Code projet': 'project_code', 'Année': 'fiscal_year', 'Id': 'source_id',
          'Statut BAP': 'bap_status', 'Total charges SAGE (€)': 'total_sage_charges',
          'Total charges projet (€)': 'total_project_charges', 'N° pièce SAGE': 'sage_document_number',
          'Date comptable': 'accounting_date', 'Code tiers SAGE': 'sage_third_party_code',
          'Libellé SAGE': 'sage_label', 'Libellé ATLAS': 'atlas_label', 'Devise': 'currency',
          'N° BAP (SAGE)': 'sage_bap_number'}


def kind(row, sage=False):
    doc = str(row.get('document' if sage else 'sage_document_number') or '').strip().upper()
    return doc[:3]


def piece(row, sage=False):
    return (row.get('project_code'), row.get('fiscal_year'),
            row.get('document' if sage else 'sage_document_number'))


def total(rows, field):
    values = [money(row.get(field)) for row in rows]
    return sum(values, Decimal(0)) if all(v is not None for v in values) else None


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str) + '\n', encoding='utf-8')


def proposal_refs(data):
    """Réserve prudemment les preuves des propositions autorisées AUTO du JSONL."""
    return {e['entry_ref'] for p in data['proposals'] if p.get('match_status') == 'MATCHED'
            and p.get('auto_validation', {}).get('state') == 'VALIDATED'
            for g in p.get('evidence', []) for e in g['rows'] if e.get('entry_ref')}


def replay_worker(data, folder):
    """Rejoue le consolidateur pur courant, sans import, base ni décision humaine."""
    left, right, identities = defaultdict(list), defaultdict(list), {}
    with party_scope(data['header'].get('ods_party_policy') == 'missing-equivalent-v1'):
        for a in data['atlas']:
            if a['bap_status'] == 'Comptabilisé':
                identity = control_identity(a)
                key = digest(identity)
                identities[key] = identity
                left[key].append(a)
        for r in data['sage']:
            key = r['control_key']
            identities[key] = control_identity(r['entry'], sage=True)
            right[key].append(r)
        states, reasons, counts, matched_keys = {}, {}, Counter(), []
        for key in identities:
            result = consolidate(identities[key], left[key], right[key], [],
                                 amount_field=data['header']['amount_field'], tolerance=data['header']['tolerance'])
            states[key] = result['state']
            if result['auto_validated'] and result['atlas_count'] and result['sage_count']:
                matched_keys.append(key)
            counts[result['state']] += 1
            if result['reasons']:
                reasons[key] = result['reasons']
    save(folder / 'worker_replay.json', {'notice': 'Consolidateur pur courant avant cascade ODG, sans décisions humaines ; contrôles à libellé absent à expertiser avec les gardes Django.',
                                       'counts': counts, 'states': states, 'reasons': reasons, 'matched_keys': matched_keys})
    return set(matched_keys)


def extract(source, folder):
    atlas, sage, controls, proposals = [], [], [], []
    counts, shared = Counter(), set()
    sha = hashlib.sha256()
    started = perf_counter()
    with source.open('rb') as stream:
        for number, line in enumerate(stream, 1):
            row = json.loads(line)
            typ = row.get('type')
            counts[typ or 'footer'] += 1
            if 'complete' not in row:
                # L'export signe les lignes logiques LF, même sous Windows CRLF.
                sha.update(line.replace(b'\r\n', b'\n'))
            if typ == 'campaign':
                header = row
            elif typ == 'inventory':
                a = {target: row['atlas'].get(src) for src, target in FIELDS.items()}
                if kind(a) in TYPES:
                    atlas.append(a)
                if not (a['bap_status'] == 'Comptabilisé' and is_odg(a)):
                    with party_scope(header.get('ods_party_policy') == 'missing-equivalent-v1'):
                        shared.add(digest(control_identity(a)))
            elif typ == 'sage_inventory':
                data = row['data']
                if kind(data['entry'], True) in TYPES or is_odg(data['entry'], sage=True):
                    sage.append(data)
                if not is_odg(data['entry'], sage=True):
                    shared.add(data['control_key'])
            elif typ == 'control':
                data = row['data']
                if any(kind(a) in TYPES for a in data.get('atlas', [])) or any(kind(e, True) in TYPES for e in data.get('entries', [])):
                    controls.append({k: data.get(k) for k in ('key', 'identity', 'status', 'atlas_count', 'sage_count', 'atlas_total', 'sage_total', 'gap', 'reasons')})
            elif typ == 'proposal':
                if any(str(a.get('N° pièce SAGE') or '')[:3] in TYPES for a in row.get('atlas', [])) or any(str(e.get('Numéro pièce') or '')[:3] in TYPES for g in row.get('evidence', []) for e in g['rows']):
                    proposals.append(row)
            elif row.get('complete'):
                footer = row
            if number % 300000 == 0:
                print(f'JSONL {number:,} enregistrements', flush=True)
    payload = {'header': header, 'footer': footer, 'counts': counts, 'sha256': sha.hexdigest(),
               'atlas': atlas, 'sage': sage, 'controls': controls, 'proposals': proposals, 'shared': sorted(shared)}
    # Cache compact, distinct du fichier de campagne.
    (folder / 'cache.json').write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    print(f'Extraction JSONL terminée : {perf_counter()-started:.1f}s', flush=True)
    return payload


def analyze(data, folder):
    atlas, records = data['atlas'], data['sage']
    by_a, by_s = defaultdict(list), defaultdict(list)
    a_keys = defaultdict(list)
    with party_scope(data['header'].get('ods_party_policy') == 'missing-equivalent-v1'):
        for a in atlas:
            by_a[piece(a)].append(a)
            a_keys[digest(control_identity(a))].append(a)
    for r in records:
        by_s[piece(r['entry'], True)].append(r)
    controls = {r['key']: r for r in data['controls']}
    worker_states = replay_worker(data, folder)
    used = {e.get('entry_ref') for p in data['proposals'] if p['match_status'] == 'MATCHED'
            for g in p['evidence'] for e in g['rows']}
    balanced = {r['entry']['ref'] for r in records if controls.get(r['control_key'], {}).get('status') == 'BALANCED'
                and controls.get(r['control_key'], {}).get('atlas_count', 0)}
    groups_a = [a for a in atlas if a['bap_status'] == 'Comptabilisé' and is_odg(a)]
    groups_s = [r for r in records if is_odg(r['entry'], sage=True)]
    shared = set(data['shared'])
    with party_scope(data['header'].get('ods_party_policy') == 'missing-equivalent-v1'):
        protected = {atlas_id(a) for a in groups_a if digest(control_identity(a)) in shared}
    reserved = {r['entry']['ref'] for r in groups_s if r['control_key'] in shared}
    reserved.update(proposal_refs(data))
    cascade = match_odg(groups_a, groups_s, protected_ids=protected, reserved_refs=reserved)
    cascade_refs = {r for g in cascade['matches'] for r in g['sage_refs']}
    unmatched_ids = {tuple(a) for a in cascade['unmatched']}
    trace = Counter(r['reason'] for r in cascade['trace'] if tuple(r['atlas_id']) in unmatched_ids)
    consumed = [r for g in cascade['matches'] for r in g['sage_refs']]
    ids = [tuple(a) for g in cascade['matches'] for a in g['atlas_ids']]
    assert len(consumed) == len(set(consumed)) and len(ids) == len(set(ids))
    results, examples, simulations = {}, {}, {}
    for typ in sorted(TYPES):
        keys = [k for k in by_s if str(k[2]).startswith(typ)]
        states, reasons, examples[typ] = Counter(), Counter(), []
        absent_other_project = 0
        docs_a = {a.get('sage_document_number') for a in atlas}
        direct, balanced_keys, cascade_keys, worker_keys = set(), set(), set(), set()
        extra = []
        for k in keys:
            rs, aa = by_s[k], by_a.get(k, [])
            entries = [r['entry'] for r in rs]
            eligible = [r for r in rs if r['eligible']]
            refs = {e['ref'] for e in entries}
            if refs & used:
                direct.add(k)
            if refs <= balanced:
                balanced_keys.add(k)
            if refs <= cascade_refs:
                cascade_keys.add(k)
            if all(r['control_key'] in worker_states for r in rs):
                worker_keys.add(k)
            if not aa:
                cause = 'ABSENT_ATLAS_SAME_PROJECT_YEAR_DOCUMENT'
                absent_other_project += k[2] in docs_a
            elif not any(a['bap_status'] in ('Comptabilisé', 'Envoyé SAGE') for a in aa):
                cause = 'ATLAS_STATUS_OUT_OF_SCOPE'
            elif not eligible:
                cause = 'SAGE_EXCLUDED'
            elif refs <= balanced:
                cause = 'JSON_CONTROL_BALANCED'
            elif refs <= cascade_refs:
                cause = 'ODG_WORKER_CASCADE_BALANCED'
            else:
                ats = total([a for a in aa if a['bap_status'] == 'Comptabilisé'], 'total_sage_charges')
                sts = total(entries, 'amount')
                cause = 'SAME_DOCUMENT_AMOUNT_GAP' if ats is not None and sts is not None and abs(ats-sts) > Decimal('.01') else 'SAME_DOCUMENT_BALANCED_BUT_OTHER_KEY_OR_RULE'
            states[cause] += 1
            for r in rs:
                reasons.update(controls.get(r['control_key'], {}).get('reasons', []))
            if len(examples[typ]) < 12 and not any(e['cause'] == cause for e in examples[typ]):
                examples[typ].append({'piece_key': k, 'cause': cause, 'sage_refs': sorted(refs),
                    'sage_lines': len(entries), 'sage_total': total(entries, 'amount'),
                    'atlas_ids': [a['source_id'] for a in aa], 'atlas_statuses': dict(Counter(a['bap_status'] for a in aa)),
                    'atlas_lines': len(aa), 'atlas_sage_total': total(aa, 'total_sage_charges'),
                    'sage_parties': sorted({e['third_party'] for e in entries}),
                    'atlas_parties': sorted({a['sage_third_party_code'] or '' for a in aa}),
                    'control_keys': sorted({r['control_key'] for r in rs}),
                    'control_statuses': sorted({str(controls.get(r['control_key'], {}).get('status')) for r in rs})})
            # Simulation stricte par pièce : une égalité de total reste une piste,
            # jamais une affectation ni une preuve de ventilation individuelle.
            eligible_a = [a for a in aa if a['bap_status'] == 'Comptabilisé']
            a_sum, s_sum = total(eligible_a, 'total_sage_charges'), total(entries, 'amount')
            if eligible_a and len(eligible) == len(rs) and a_sum is not None and s_sum is not None and abs(a_sum-s_sum) <= Decimal('.01') and k not in balanced_keys and k not in cascade_keys:
                parties_a = {str(a.get('sage_third_party_code') or '').strip().upper() for a in eligible_a}
                parties_s = {str(e.get('third_party') or '').strip().upper() for e in entries}
                extra.append({'piece_key': k, 'atlas_ids': [a['source_id'] for a in eligible_a],
                              'sage_refs': sorted(refs), 'atlas_total': str(a_sum), 'sage_total': str(s_sum),
                              'party_equal_raw': parties_a == parties_s,
                              'dates_equal': {a['accounting_date'] for a in eligible_a} == {e['date'] for e in entries},
                              'mixed_signs': len({(money(e['amount']) > 0) - (money(e['amount']) < 0) for e in entries if money(e['amount'])}) > 1,
                              'already_partially_used': bool(refs & (balanced | cascade_refs | used))})
        results[typ] = {'sage_pieces': len(keys), 'sage_lines': sum(len(by_s[k]) for k in keys),
            'atlas_lines': sum(kind(a) == typ for a in atlas),
            'atlas_statuses': dict(Counter(a['bap_status'] for a in atlas if kind(a) == typ)),
            'piece_states': dict(states), 'same_document_other_project_or_year': absent_other_project,
            'pieces_with_matched_proposal_evidence': len(direct), 'pieces_fully_in_balanced_json_control': len(balanced_keys),
            'pieces_fully_consumed_worker_odg_simulation': len(cascade_keys),
            'pieces_fully_covered_json_or_worker_simulation': len(balanced_keys | cascade_keys),
            'pieces_fully_covered_current_worker_and_cascade': len(worker_keys | cascade_keys),
            'sage_pieces_with_same_document_atlas': sum(bool(by_a.get(k)) for k in keys),
            'sage_pieces_with_atlas_in_same_control': sum(any(controls.get(r['control_key'], {}).get('atlas_count', 0) for r in by_s[k]) for k in keys),
            'control_reasons_by_sage_line_nonexclusive': dict(reasons),
            'sage_currencies': dict(Counter(r['entry']['currency'] for k in keys for r in by_s[k])),
            'atlas_currencies': dict(Counter(a.get('currency') for a in atlas if kind(a) == typ)),
            'same_document_complete_signed_total_candidates': len(extra)}
        simulations[typ] = extra
    report = {'json_counts': data['counts'], 'sha256': data['sha256'], 'footer': data['footer'],
              'year': data['header']['year'], 'generated_at': data['header']['generated_at'], 'types': results,
              'odg_worker_replay': {'stages': cascade['stages'], 'groups': len(cascade['matches']),
                'protected_atlas': len(protected), 'reserved_sage': len(reserved), 'remaining_atlas': len(cascade['unmatched']),
                'residual_trace_nonexclusive': dict(trace), 'aliases': cascade['aliases'],
                'risks_by_group': dict(Counter(r for g in cascade['matches'] for r in g['risks'])),
                'double_assignments': 0}, 'examples': examples}
    save(folder / 'audit.json', report)
    save(folder / 'simulations.json', {'notice': 'Pistes de groupes uniquement ; aucun moteur ni fichier importé modifié.',
                                    'document_signed_total': simulations, 'odg_worker_replay': cascade})
    print(json.dumps(results, ensure_ascii=True, indent=2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('data/outputs/campagne_04122026.jsonl'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reuse-cache', action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    data = json.loads((args.output / 'cache.json').read_text(encoding='utf-8')) if args.reuse_cache else extract(args.source, args.output)
    analyze(data, args.output)


if __name__ == '__main__':
    main()
