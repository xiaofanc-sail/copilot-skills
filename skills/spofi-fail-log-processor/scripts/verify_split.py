import argparse
import csv
import gzip
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path


DIES = {"IOD0": "U0", "CCD0": "U1", "CCD1": "U2", "IOD1": "U3",
        "DDR0": "U4", "DDR1": "U5", "DDR2": "U6", "DDR3": "U7"}
SORT_FIELDS = {"lotid": "Sort_Lot", "wafid": "Sort_Wafer_ID",
               "wafxloc": "Sort_X_Location", "wafyloc": "Sort_Y_Location"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def is_fail(line):
    fields = line.split()
    pipes = [value.strip() for value in line.split("|")]
    return (line.lstrip().startswith("SCANS_")
            or (len(fields) >= 3 and all(value.isdecimal() for value in fields[:2]))
            or (len(pipes) == 6 and all(value.isdecimal() for value in pipes[:3])
                and all(pipes[3:])))


def source_records(paths, identity_source):
    require(len({path.resolve() for path in paths}) == len(paths), "Duplicate input paths")
    records = []
    for path in paths:
        filename_id = re.split(r"[_.]", path.name, maxsplit=1)[0]
        require(bool(re.fullmatch(r"[A-Za-z0-9]+", filename_id)), f"Invalid filename ID: {path}")
        visual_id = filename_id if identity_source == "filename" else None
        test = None
        current = None
        no_fail = False
        opener = gzip.open if path.suffix.lower() == ".gz" else open
        with opener(path, "rt", encoding="utf-8-sig") as stream:
            for raw in stream:
                line = raw.rstrip("\n")
                token = re.match(r"^\s*\d+_(visualid|tname|pttrn)_(.*)$", line)
                if line.strip() in {"2_lbeg", "2_lend"}:
                    current = None
                    test = None
                    if identity_source == "log":
                        visual_id = None
                if token:
                    kind, value = token.groups()
                    value = value.strip()
                    if kind == "visualid":
                        current = None
                        test = None
                        if identity_source == "log":
                            require(bool(re.fullmatch(r"[A-Za-z0-9]+", value)), "Invalid embedded ID")
                            visual_id = value
                    elif kind == "tname":
                        current = None
                        test = line.strip()
                    else:
                        require(line.startswith("2_pttrn_"), "Unsupported pattern marker")
                        require(visual_id and test and value, f"Unattributed pattern in {path}")
                        instance = test.split("_tname_", 1)[1].split("::")[-1].split("_")
                        require(len(instance) >= 8 and instance[-1] in DIES, f"Unknown die/corner: {test}")
                        current = {"source_file": str(path.resolve()), "visual_id": visual_id,
                                   "instanceName": test, "pattern": value, "die": DIES[instance[-1]],
                                   "voltageCorner": instance[7], "count": 0, "digest": hashlib.sha256()}
                        records.append(current)
                        no_fail = False
                if line.strip() == "NO_FAIL" and current is not None:
                    require(current["count"] == 0, "NO_FAIL contradicts preceding fail records")
                    no_fail = True
                if is_fail(line):
                    require(current is not None and not no_fail, f"Unattributed or contradictory fail in {path}")
                    current["count"] += 1
                    current["digest"].update((line + "\n").encode("utf-8"))
    require(bool(records), "No pattern blocks found")
    for record in records:
        record["sha256"] = record.pop("digest").hexdigest()
    return records


def validate_mapping(path, records):
    required = {(record["visual_id"], record["die"]) for record in records if record["count"]}
    mappings = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            identity = (row.get("Visual_ID", "").strip(), row.get("Substructure_ID", "").strip())
            if identity not in required:
                continue
            require(row.get("Testing_Type", "").strip().upper() in {"CLASS", "SORT"}, "Unsupported mapping type")
            values = {field: row.get(column, "").strip() for field, column in SORT_FIELDS.items()}
            require(all(value and value.upper() not in {"NA", "N/A", "UNKNOWN"} for value in values.values()),
                    f"Incomplete mapping values: {identity}")
            require(all(re.fullmatch(r"[+-]?\d+", values[field]) for field in ["wafid", "wafxloc", "wafyloc"]),
                    f"Non-numeric wafer/coordinates: {identity}")
            require(identity not in mappings or mappings[identity] == values, f"Conflicting mapping: {identity}")
            mappings[identity] = values
    require(required <= mappings.keys(), f"Missing exact unit/die mapping: {required - mappings.keys()}")
    return mappings


def signature(record):
    fields = ["source_file", "visual_id", "instanceName", "pattern", "die", "voltageCorner", "count", "sha256"]
    return tuple(record[field] for field in fields)


def verify(paths, identity_source, mapping_path, output):
    records = source_records(paths, identity_source)
    mappings = validate_mapping(mapping_path, records)
    expected = Counter(signature(record) for record in records if record["count"])
    actual = Counter()
    by_visual = Counter()
    by_die = Counter()
    by_pattern = Counter()
    unique = defaultdict(set)
    files = sorted(path for path in output.glob("*.txt") if path.name != "summary_info.txt")
    for path in files:
        metadata = {}
        digest = hashlib.sha256()
        count = 0
        marker = False
        with path.open(encoding="utf-8") as stream:
            for raw in stream:
                if raw.strip() == "=== FAIL LINES ===":
                    marker = True
                    break
                if "=" in raw:
                    key, value = raw.rstrip("\n").split("=", 1)
                    require(key not in metadata, f"Duplicate header in {path}")
                    metadata[key] = value
            require(marker, f"Missing fail section: {path}")
            for raw in stream:
                digest.update(raw.encode("utf-8"))
                count += 1
                unique[metadata["pattern"]].add(hashlib.sha256(raw.strip().encode("utf-8")).digest())
        identity = (metadata["visual_id"], metadata["die"])
        require(identity in mappings, f"Unexpected output identity: {identity}")
        require(all(metadata[field] == value for field, value in mappings[identity].items()), f"Coordinate mismatch: {path}")
        metadata["source_file"] = str(Path(metadata["source_file"]).resolve())
        metadata.update(count=count, sha256=digest.hexdigest())
        actual[signature(metadata)] += 1
        by_visual[metadata["visual_id"]] += 1
        by_die[metadata["die"]] += 1
        by_pattern[metadata["pattern"]] += 1
    require(actual == expected, "Output records differ from inputs (identity, count, content, order or occurrences)")
    summary = [f"output_files={len(files)}", "[by_visual_id]"]
    summary += [f"{key}={by_visual[key]}" for key in sorted(by_visual)]
    summary += ["[by_die]"] + [f"{key}={by_die[key]}" for key in sorted(by_die)]
    summary += ["[by_pattern]"]
    summary += [f"{key}=files:{by_pattern[key]},unique_fail_lines:{len(unique[key])}" for key in sorted(by_pattern)]
    require((output / "summary_info.txt").read_text(encoding="utf-8").splitlines() == summary, "Summary mismatch")
    report = {"status": "PASS", "visual_id_source": identity_source, "inputs": [str(path.resolve()) for path in paths],
              "output_files": len(files), "output_files_by_visual_id": dict(by_visual),
              "raw_fail_records": sum(record["count"] for record in records),
              "unique_fail_lines_by_pattern": {key: len(values) for key, values in unique.items()}, "records": records}
    report_path = output / "validation.json"
    with report_path.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    require(json.loads(report_path.read_text(encoding="utf-8")) == report, "Report round-trip mismatch")
    return report


def main():
    parser = argparse.ArgumentParser(description="Preflight or independently verify SPOFI outputs.")
    parser.add_argument("--input-file", type=Path, action="append", required=True)
    parser.add_argument("--visual-id-source", choices=["filename", "log"], required=True)
    parser.add_argument("--mapping-csv", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    if args.preflight:
        require(not args.output_dir.exists(), "Output directory already exists")
        records = source_records(args.input_file, args.visual_id_source)
        validate_mapping(args.mapping_csv, records)
        print(f"PASS preflight: {len(records)} pattern blocks, {sum(record['count'] for record in records)} raw fails")
    else:
        report = verify(args.input_file, args.visual_id_source, args.mapping_csv, args.output_dir)
        print(f"PASS: {report['output_files']} outputs, {report['raw_fail_records']} raw fail records")


if __name__ == "__main__":
    main()