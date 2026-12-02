import argparse
import csv
import re
from pathlib import Path


COORDINATE = re.compile(r"([A-Za-z0-9]+)_(\d+)_([+-]?\d+)_([+-]?\d+):")


def extract_mapping(source, visual_ids):
    rows = {}
    visual_id = None
    coordinate = None
    expected_dies = None
    with source.open(encoding="utf-8-sig", newline="") as stream:
        for line_number, raw in enumerate(stream, 1):
            line = raw.strip()
            if line.startswith("#PRODUCT CONFIG"):
                expected_dies = set(re.findall(r"\[(U\d+)\]", line))
            if line.startswith("UNIT,"):
                visual_id = next(csv.reader([line]))[1].strip()
                coordinate = None
                continue
            if visual_id not in visual_ids:
                continue
            match = COORDINATE.fullmatch(line)
            if match:
                coordinate = match.groups()
                coordinate_line = line_number
                continue
            if not line.startswith("WFR,SORT,"):
                continue
            if coordinate is None:
                raise ValueError(f"Missing coordinate header at line {line_number}")
            fields = next(csv.reader([line]))[2:]
            attributes = {}
            for field in fields:
                key, separator, value = field.partition("=")
                if separator and key in {"EFUSE", "MDPOSITION"}:
                    if key in attributes and attributes[key] != value:
                        raise ValueError(f"Conflicting {key} at line {line_number}")
                    attributes[key] = value
            die = attributes.get("MDPOSITION", "")
            efuse = "_".join(coordinate)
            if not expected_dies or die not in expected_dies:
                raise ValueError(f"Missing or unknown MDPOSITION at line {line_number}: {die!r}")
            if attributes.get("EFUSE") != efuse:
                raise ValueError(f"EFUSE/header mismatch at line {line_number}")
            lot, wafer, x_location, y_location = coordinate
            row = {
                "Visual_ID": visual_id,
                "Substructure_ID": die,
                "Testing_Type": "SORT",
                "Sort_Lot": lot,
                "Sort_Wafer_ID": wafer,
                "Sort_X_Location": str(int(x_location)),
                "Sort_Y_Location": str(int(y_location)),
                "EFUSE": efuse,
                "Source_File": str(source),
                "Source_Line": coordinate_line,
            }
            identity = (visual_id, die)
            if identity in rows:
                raise ValueError(f"Duplicate unit/die: {identity}")
            rows[identity] = row
            coordinate = None
    for visual_id in sorted(visual_ids):
        actual_dies = {die for unit, die in rows if unit == visual_id}
        if not expected_dies or actual_dies != expected_dies:
            raise ValueError(f"Incomplete mapping for {visual_id}: {sorted(actual_dies)}")
    return [rows[identity] for identity in sorted(rows)]


def main():
    parser = argparse.ArgumentParser(description="Extract explicit UBE die positions into a sort mapping CSV.")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--visual-id", action="append", required=True)
    args = parser.parse_args()
    rows = extract_mapping(args.source, set(args.visual_id))
    with args.output.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} die mappings for {len(set(args.visual_id))} units: {args.output}")


if __name__ == "__main__":
    main()