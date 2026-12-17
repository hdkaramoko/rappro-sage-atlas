"""Inspecte uniquement les schémas sources, sans afficher de données métier."""
import json
from pathlib import Path

from openpyxl import load_workbook


def main():
    workbook = load_workbook(Path("data/inputs/JDD.xlsx"), read_only=True, data_only=True)
    sheet = workbook.active
    print("JDD", workbook.sheetnames, sheet.max_row, sheet.max_column)
    print("headers", json.dumps(next(sheet.iter_rows(values_only=True)), ensure_ascii=False))
    workbook.close()
    with Path("data/outputs/campagne_06122026.jsonl").open(encoding="utf-8") as source:
        header = json.loads(next(source))
        print("campaign", {key: header.get(key) for key in (
            "schema_version", "capabilities", "amount_field", "year")})
        for line in source:
            record = json.loads(line)
            if record.get("type") == "inventory":
                print("inventory_keys", list(record["atlas"]))
                break


if __name__ == "__main__":
    main()
