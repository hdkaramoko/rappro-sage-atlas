"""Vérifie les champs utiles des deux extractions contre le cache JSONL, en lecture seule."""

import csv
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
from time import perf_counter

from openpyxl import load_workbook
from reconciliation_contract import text, money, entry_from_sage
from examples.audit_piece_types import FIELDS, TYPES, save


def canonical_amount(value):
    raw = str('' if value is None else value).replace('\u00a0', '').replace(' ', '').replace(',', '.')
    return money(raw)


def main():
    folder = Path('.work_app/audit-pieces')
    data = json.loads((folder / 'cache.json').read_text(encoding='utf-8'))
    exported_a = {str(a['source_id']): a for a in data['atlas']}
    exported_s = {r['entry']['ref']: r['entry'] for r in data['sage']}
    year = data['header']['year']
    del data
    sage_refs, atlas_ids = set(), set()
    sage_mismatch, atlas_mismatch, raw_counts, sheets = Counter(), Counter(), Counter(), []
    examples = []
    started = perf_counter()
    with Path('data/inputs/ZLISTPJT.csv').open(encoding='utf-8-sig', newline='') as stream:
        for raw in csv.DictReader(stream, delimiter=';'):
            raw_counts['sage_rows'] += 1
            if text(raw['Numéro pièce']).upper()[:3] not in TYPES:
                continue
            raw['Date comptable'] = datetime.strptime(raw['Date comptable'].strip(), '%d/%m/%Y').date().isoformat()
            raw['_charges_decimal'] = str(canonical_amount(raw['Charges (Dépenses)']))
            e = entry_from_sage(raw)
            if e['fiscal_year'] != year:
                continue
            raw_counts['sage_' + e['document'][:3]] += 1
            sage_refs.add(e['ref'])
            exported = exported_s.get(e['ref'])
            if exported is None:
                sage_mismatch['missing_in_json'] += 1
            else:
                for field in ('document', 'project_code', 'date', 'journal', 'third_party', 'label', 'currency', 'amount'):
                    same = money(e[field]) == money(exported[field]) if field == 'amount' else e[field] == exported[field]
                    if not same:
                        sage_mismatch[field] += 1
    print('CSV vérifié', dict(raw_counts), flush=True)
    book = load_workbook('data/inputs/JDD.xlsx', read_only=True, data_only=True)
    try:
        for sheet in book:
            rows = sheet.iter_rows(values_only=True)
            headers = next(rows, ())
            if 'Id' not in headers or 'Code projet' not in headers:
                continue
            indexes = {col: i for i, col in enumerate(headers) if col in FIELDS}
            counts = Counter()
            for number, values in enumerate(rows, 2):
                counts['rows'] += 1
                raw = {col: values[i] if i < len(values) else None for col, i in indexes.items()}
                if str(raw.get('N° pièce SAGE') or '').strip().upper()[:3] not in TYPES:
                    continue
                typ = str(raw['N° pièce SAGE']).strip().upper()[:3]
                if str(raw.get('Année') or '') != str(year):
                    counts[typ + '_outside_year'] += 1
                    continue
                counts[typ] += 1
                sid = str(raw['Id'])
                atlas_ids.add(sid)
                exported = exported_a.get(sid)
                if exported is None:
                    atlas_mismatch['missing_in_json'] += 1
                    if len(examples) < 10:
                        examples.append({'sheet': sheet.title, 'row': number, 'id': sid})
                    continue
                for col, field in FIELDS.items():
                    a, b = raw.get(col), exported.get(field)
                    if field in ('total_sage_charges', 'total_project_charges'):
                        same = canonical_amount(a) == money(b)
                    elif field == 'accounting_date':
                        same = (a.date().isoformat() if isinstance(a, datetime) else str(a or '')[:10]) == str(b or '')
                    elif field in ('project_code', 'sage_document_number', 'sage_third_party_code'):
                        same = text(a).upper() == text(b).upper()
                    else:
                        same = text(a) == text(b)
                    if not same:
                        atlas_mismatch[field] += 1
                        if len(examples) < 10:
                            examples.append({'sheet': sheet.title, 'row': number, 'id': sid, 'field': field,
                                             'source': str(a), 'json': b})
                if number % 100000 == 0:
                    print(f'{sheet.title} : {number:,} lignes', flush=True)
            sheets.append({'sheet': sheet.title, 'counts': dict(counts)})
            print(sheet.title, dict(counts), flush=True)
    finally:
        book.close()
    result = {'year': year, 'raw_counts': raw_counts, 'atlas_sheets': sheets,
              'sage_field_mismatches': sage_mismatch, 'atlas_field_mismatches': atlas_mismatch,
              'json_atlas_ids_missing_in_source': len(set(exported_a) - atlas_ids),
              'json_sage_refs_missing_in_source': len(set(exported_s) - sage_refs),
              'examples': examples, 'seconds': round(perf_counter()-started, 2)}
    save(folder / 'source_checks.json', result)
    print(json.dumps(result, ensure_ascii=True), flush=True)


if __name__ == '__main__':
    main()
