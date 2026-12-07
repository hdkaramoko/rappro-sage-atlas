"""Simulations distinctes du moteur : critères document, BAP, signe et date.

Aucune simulation ne produit d'autorisation de validation. Les totaux sont en
EUR (charges), les devises sources sont seulement des marqueurs de risque.
"""

from collections import Counter, defaultdict
from decimal import Decimal
import json
from pathlib import Path
import re

from reconciliation_contract import control_identity, digest, label, money
from reconciliation_contract.ods_party import party_scope
from examples.audit_piece_types import kind, total, save, proposal_refs


def party(value):
    raw = str(value or '').strip().upper()
    return '' if raw == 'NA' else raw


def main():
    folder = Path('.work_app/audit-pieces')
    data = json.loads((folder / 'cache.json').read_text(encoding='utf-8'))
    sim = json.loads((folder / 'simulations.json').read_text(encoding='utf-8'))
    groups = sim['odg_worker_replay']['matches']
    worker = json.loads((folder / 'worker_replay.json').read_text(encoding='utf-8'))
    balanced_keys = set(worker['matched_keys'])
    used_s = {r for g in groups for r in g['sage_refs']}
    used_s.update(proposal_refs(data))
    used_a = {tuple(a) for g in groups for a in g['atlas_ids']}
    residual_a, residual_s = [], []
    with party_scope(data['header'].get('ods_party_policy') == 'missing-equivalent-v1'):
        for a in data['atlas']:
            if a['bap_status'] != 'Comptabilisé':
                continue
            aid = (a['project_code'], a['fiscal_year'], a['source_id'])
            if digest(control_identity(a)) not in balanced_keys and aid not in used_a:
                residual_a.append(a)
    for r in data['sage']:
        if r['eligible'] and r['control_key'] not in balanced_keys and r['entry']['ref'] not in used_s:
            residual_s.append(r)
    summaries, candidates = {}, {}

    def key(row, strategy, sage=False, attributes=None):
        prefix = (kind(row, sage), row['project_code'], row['fiscal_year'])
        document = row.get('document' if sage else 'sage_document_number') or ''
        p = party(row.get('third_party' if sage else 'sage_third_party_code'))
        lbl = label(row.get('label' if sage else 'sage_label'))
        amount = money(row.get('amount' if sage else 'total_sage_charges'))
        date = str(row.get('date' if sage else 'accounting_date') or '')
        if amount is None:
            return None
        if strategy == 'document_signed_total':
            return prefix + (document,) if document else None
        if strategy == 'bap_party_signed_total':
            bap = str((attributes or {}).get('Référence') if sage else row.get('sage_bap_number') or '').strip().upper()
            return prefix + (bap, p) if bap.startswith('BAP') else None
        if not lbl:
            return None
        sign = (amount > 0) - (amount < 0)
        if strategy == 'party_label_sign':
            return prefix + (p, lbl, sign)
        if strategy == 'party_label_sign_month':
            return prefix + (p, lbl, sign, date[:7]) if len(date) >= 10 else None
        if strategy == 'party_label_punctuation_sign_month':
            return prefix + (p, re.sub(r'[^\w]+', '', lbl), sign, date[:7]) if len(date) >= 10 else None
        raise ValueError(strategy)

    for strategy in ('document_signed_total', 'bap_party_signed_total', 'party_label_sign',
                     'party_label_sign_month', 'party_label_punctuation_sign_month'):
        left, right = defaultdict(list), defaultdict(list)
        for a in residual_a:
            k = key(a, strategy)
            if k:
                left[k].append(a)
        for r in residual_s:
            k = key(r['entry'], strategy, True, r.get('attributes'))
            if k:
                right[k].append(r)
        rows = []
        for k, aa in left.items():
            rs = right.get(k, [])
            if not rs:
                continue
            ee = [r['entry'] for r in rs]
            ats, sts = total(aa, 'total_sage_charges'), total(ee, 'amount')
            if ats is None or sts is None or abs(ats-sts) > Decimal('.01'):
                continue
            dates_a, dates_s = {a['accounting_date'] for a in aa}, {e['date'] for e in ee}
            parties_a = {party(a.get('sage_third_party_code')) for a in aa}
            parties_s = {party(e.get('third_party')) for e in ee}
            refs = [e['ref'] for e in ee]
            ids = [(a['project_code'], a['fiscal_year'], a['source_id']) for a in aa]
            if len(set(refs)) != len(refs) or len(set(ids)) != len(ids):
                continue
            rows.append({'type': k[0], 'key': k, 'atlas_ids': ids, 'sage_refs': refs,
                'atlas_total': str(ats), 'sage_total': str(sts), 'atlas_lines': len(aa), 'sage_lines': len(ee),
                'same_dates': dates_a == dates_s, 'same_parties': parties_a == parties_s,
                'same_documents': {a['sage_document_number'] for a in aa} == {e['document'] for e in ee},
                'mixed_signs': len({(money(e['amount']) > 0) - (money(e['amount']) < 0) for e in ee if money(e['amount'])}) > 1,
                'zero_total': ats == 0})
        all_refs = [ref for row in rows for ref in row['sage_refs']]
        all_ids = [tuple(a) for row in rows for a in row['atlas_ids']]
        summaries[strategy] = {'groups': len(rows), 'by_type': dict(Counter(row['type'] for row in rows)),
            'atlas_lines': len(all_ids), 'sage_lines': len(all_refs),
            'double_sage_assignments_within_simulation': len(all_refs)-len(set(all_refs)),
            'double_atlas_assignments_within_simulation': len(all_ids)-len(set(all_ids)),
            'different_dates': sum(not row['same_dates'] for row in rows),
            'different_parties': sum(not row['same_parties'] for row in rows),
            'mixed_signs': sum(row['mixed_signs'] for row in rows), 'zero_total': sum(row['zero_total'] for row in rows)}
        candidates[strategy] = rows
    overlaps = {}
    for first, rows in candidates.items():
        refs = {ref for row in rows for ref in row['sage_refs']}
        for second, other in candidates.items():
            if first < second:
                overlaps[first + ' / ' + second] = len(refs & {ref for row in other for ref in row['sage_refs']})
    result = {'notice': 'Simulations indépendantes sur résiduels ; ne pas additionner leurs gains. Unicité de groupes, pas de ventilation individuelle démontrée.',
              'baseline': 'Consolidateur courant EQUILIBRE + cascade ODG rejouée, hors décisions humaines indisponibles pour cette campagne.',
              'residual_atlas_lines': len(residual_a), 'residual_sage_lines': len(residual_s),
              'summaries': summaries, 'overlapping_sage_refs_between_simulations': overlaps, 'candidates': candidates}
    save(folder / 'candidate_simulations.json', result)
    print(json.dumps({k: v for k, v in result.items() if k != 'candidates'}, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
