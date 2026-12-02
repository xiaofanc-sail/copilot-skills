import argparse
import csv
import gzip
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

TOKEN_RE = re.compile(r"^\s*\d+_([A-Za-z0-9]+)_(.*)\s*$")
INDEX_FAIL_RE = re.compile(r"^\s*\d+\s+\d+\s+\S+")
PIPE_FAIL_RE = re.compile(r"^\s*\d+\s*\|\s*\d+\s*\|\s*\d+\s*\|\s*[^|\s][^|]*\|\s*[^|\s][^|]*\|\s*[^|\s][^|]*$")
VISUAL_ID_RE = re.compile(r"^([A-Za-z0-9]+)[_.]")


def sanitize_name(s: str, max_len: int = 140) -> str:
    s = (s or "NA").strip().replace(" ", "_")
    s = re.sub(r'[<>:"/\\|?*]', "_", s)
    return s[:max_len] if s else "NA"


def parse_token(line: str):
    m = TOKEN_RE.match(line)
    if not m:
        return None, None
    return m.group(1).lower(), m.group(2).strip()


def extract_instance_part(tname_val: str) -> str:
    if "::" in tname_val:
        return tname_val.split("::", 1)[1].strip()
    return tname_val.strip()


def extract_voltage_corner(instance_part: str) -> str:
    parts = instance_part.split("_")
    return parts[7] if len(parts) >= 8 else "UNKNOWN"


def extract_die(instance_part: str) -> str:
    parts = instance_part.split("_")
    if not parts:
        return "UNKNOWN_DIE"
    die = parts[-1].strip().upper()
    die_alias = {
        "IOD0": "U0",
        "IOD1": "U3",
        "CCD0": "U1",
        "CCD1": "U2",
        "DDR0": "U4",
        "DDR1": "U5",
        "DDR2": "U6",
        "DDR3": "U7",
    }
    return die_alias.get(die, parts[-1])


def parse_dt(text: str):
    if not text:
        return datetime.min
    t = text.strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(t)
    except ValueError:
        return datetime.min


def get_visual_id_from_filename(path: Path) -> str:
    m = VISUAL_ID_RE.match(path.name)
    return m.group(1) if m else path.stem


def open_class_log(path: Path):
    if path.suffix.lower() == ".gz":
        return gzip.open(path, "rt", encoding="utf-8-sig")
    return path.open("r", encoding="utf-8-sig")


def get_log_visual_ids(path: Path):
    visual_ids = set()
    with open_class_log(path) as stream:
        for raw in stream:
            key, value = parse_token(raw)
            if key == "visualid":
                if not re.fullmatch(r"[A-Za-z0-9]+", value):
                    raise ValueError(f"Invalid Visual ID in {path}: {value!r}")
                visual_ids.add(value)
    return visual_ids


def get_visual_id(path: Path) -> str:
    visual_ids = get_log_visual_ids(path)
    if len(visual_ids) > 1:
        raise ValueError(f"Multiple Visual IDs in {path}: {sorted(visual_ids)}")
    filename_id = get_visual_id_from_filename(path)
    if not visual_ids:
        return filename_id
    visual_id = visual_ids.pop()
    if visual_id != filename_id:
        print(f"Warning: {path.name}: using log Visual ID {visual_id}, not filename ID {filename_id}.")
    return visual_id


def run_aqua_device_tracking(exe_path: str, aqua_server: str, visual_ids, csv_path: Path):
    if not visual_ids:
        raise ValueError("No Visual IDs found; AQUA query was not submitted.")
    cmd = [
        exe_path,
        "-aquaServer",
        aqua_server,
        "-analysisType",
        "DEVICE_TRACKING",
        "-visualIds",
        ",".join(sorted(set(visual_ids))),
        "-outputFileName",
        str(csv_path),
    ]
    subprocess.run(cmd, check=True)
    if not csv_path.is_file() or csv_path.stat().st_size == 0:
        raise RuntimeError(
            f"AQUA {aqua_server} produced no non-empty device tracking CSV for "
            f"Visual IDs {', '.join(sorted(set(visual_ids)))}. "
            "Check AQUA data availability and filters, or provide a valid "
            f"--mapping-csv. Expected output: {csv_path}"
        )


def build_sort_mapping(csv_path: Path):
    rows = []
    # Retry to handle potential file lock issues after AQUA writes CSV
    for attempt in range(1, 4):
        try:
            with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                rows = list(reader)
            break  # Success
        except PermissionError:
            if attempt < 3:
                print(f"[retry {attempt}] CSV still locked, waiting 2 sec...")
                time.sleep(2)
            else:
                raise

    by_visual = {}
    for r in rows:
        vid = (r.get("Visual_ID") or "").strip()
        if not vid:
            continue
        by_visual.setdefault(vid, []).append(r)

    if not by_visual:
        raise ValueError(f"No device tracking records with Visual_ID found in: {csv_path}")

    result = {}
    for vid, recs in by_visual.items():
        # Prefer CLASS rows for die-specific data, fall back to SORT rows
        class_recs = [r for r in recs if (r.get("Testing_Type") or "").strip().upper() == "CLASS"]
        sort_recs = [r for r in recs if (r.get("Testing_Type") or "").strip().upper() == "SORT"]

        # Use CLASS rows if available, otherwise SORT rows, otherwise all rows
        candidate_recs = class_recs or sort_recs or recs
        candidate_recs = sorted(candidate_recs, key=lambda r: parse_dt(r.get("LOTS_End_Date_Time", "")), reverse=True)

        die_map = {}
        subs = set((r.get("Substructure_ID") or "").strip() for r in candidate_recs)
        for die in subs:
            if not die:
                continue
            exact = [r for r in candidate_recs if (r.get("Substructure_ID") or "").strip() == die]
            unit = [r for r in candidate_recs if (r.get("Substructure_ID") or "").strip() == "UNIT"]
            picked = (exact or unit or candidate_recs)[0]
            die_map[die] = {
                "lotid": (picked.get("Sort_Lot") or picked.get("Lot") or "NA").strip() or "NA",
                "wafid": (picked.get("Sort_Wafer_ID") or "NA").strip() or "NA",
                "wafxloc": (picked.get("Sort_X_Location") or "NA").strip() or "NA",
                "wafyloc": (picked.get("Sort_Y_Location") or "NA").strip() or "NA",
            }

        # Ensure UNIT fallback exists if it's in the data
        if "UNIT" not in die_map and candidate_recs:
            picked = candidate_recs[0]
            die_map["UNIT"] = {
                "lotid": (picked.get("Sort_Lot") or picked.get("Lot") or "NA").strip() or "NA",
                "wafid": (picked.get("Sort_Wafer_ID") or "NA").strip() or "NA",
                "wafxloc": (picked.get("Sort_X_Location") or "NA").strip() or "NA",
                "wafyloc": (picked.get("Sort_Y_Location") or "NA").strip() or "NA",
            }

        result[vid] = die_map

    return result


def resolve_sort_meta(mapping, visual_id: str, die: str):
    vmap = mapping.get(visual_id, {})
    # Only return metadata if the exact die exists in the mapping.
    # Do not fall back to UNIT if the requested die doesn't exist.
    return vmap.get(die) if die in vmap else None


def write_pattern_file(output_dir: Path, source_file: Path, visual_id: str, tname_raw: str, die: str, voltage_corner: str, pattern: str, fail_lines, sort_meta):
    lotid = sort_meta["lotid"]
    wafid = sort_meta["wafid"]
    wafxloc = sort_meta["wafxloc"]
    wafyloc = sort_meta["wafyloc"]

    file_name = (
        f"Lot_id-{sanitize_name(lotid)}_"
        f"WaferNo-{sanitize_name(wafid)}_"
        f"Xaddr-{sanitize_name(wafxloc)}_"
        f"Yaddr-{sanitize_name(wafyloc)}_"
        f"{sanitize_name(voltage_corner)}_"
        f"{sanitize_name(pattern)}.txt"
    )
    out_path = output_dir / file_name

    if out_path.exists():
        stem = out_path.stem
        suffix = out_path.suffix
        n = 2
        while (output_dir / f"{stem}_{n}{suffix}").exists():
            n += 1
        out_path = output_dir / f"{stem}_{n}{suffix}"

    with out_path.open("w", encoding="utf-8") as wf:
        wf.write(f"source_file={source_file}\n")
        wf.write(f"visual_id={visual_id}\n")
        wf.write(f"lotid={lotid}\n")
        wf.write(f"wafid={wafid}\n")
        wf.write(f"wafxloc={wafxloc}\n")
        wf.write(f"wafyloc={wafyloc}\n")
        wf.write(f"voltageCorner={voltage_corner}\n")
        wf.write(f"die={die}\n")
        wf.write(f"instanceName={tname_raw}\n")
        wf.write(f"pattern={pattern}\n")
        wf.write("\n=== FAIL LINES ===\n")
        for ln in fail_lines:
            wf.write(ln + "\n")


def process_class_file(file_path: Path, output_dir: Path, mapping, visual_id_source="log"):
    log_visual_ids = get_log_visual_ids(file_path) if visual_id_source == "log" else set()
    visual_id = None if log_visual_ids else get_visual_id_from_filename(file_path)

    tname_raw = "UNKNOWN_TNAME_LINE"
    instance_part = ""
    voltage_corner = "UNKNOWN"
    die = "UNIT"

    current_pattern = None
    current_fail_lines = []

    def flush_pattern():
        nonlocal current_pattern, current_fail_lines
        if current_pattern and current_fail_lines:
            sort_meta = resolve_sort_meta(mapping, visual_id, die)
            if sort_meta is None:
                raise ValueError(f"Missing unit/die mapping in {file_path}: {visual_id!r}/{die} for {current_pattern}")
            if sort_meta is not None:
                write_pattern_file(
                    output_dir=output_dir,
                    source_file=file_path,
                    visual_id=visual_id,
                    tname_raw=tname_raw,
                    die=die,
                    voltage_corner=voltage_corner,
                    pattern=current_pattern,
                    fail_lines=current_fail_lines,
                    sort_meta=sort_meta,
                )
        current_pattern = None
        current_fail_lines = []

    with open_class_log(file_path) as f:
        for raw in f:
            line = raw.rstrip("\n")
            key, val = parse_token(line)

            if line.strip() in {"2_lbeg", "2_lend"} or key == "visualid":
                flush_pattern()
                if key == "visualid":
                    if visual_id_source == "log":
                        visual_id = val
                elif log_visual_ids:
                    visual_id = None
                tname_raw = "UNKNOWN_TNAME_LINE"
                instance_part = ""
                voltage_corner = "UNKNOWN"
                die = "UNIT"
                continue

            if key == "tname":
                flush_pattern()
                tname_raw = line.strip() or "UNKNOWN_TNAME_LINE"
                instance_part = extract_instance_part(val)
                voltage_corner = extract_voltage_corner(instance_part)
                die = extract_die(instance_part)
                continue

            if line.startswith("2_pttrn_"):
                flush_pattern()
                _, pv = parse_token(line)
                current_pattern = pv or "UNKNOWN_PATTERN"
                continue

            if current_pattern is None:
                continue

            if line.strip() == "NO_FAIL":
                # Explicit no-fail marker for this pattern.
                current_fail_lines = []
                continue

            if line.lstrip().startswith("SCANS_") or INDEX_FAIL_RE.match(line) or PIPE_FAIL_RE.match(line):
                current_fail_lines.append(line)

    flush_pattern()


def iter_input_files(input_dir: Path):
    for p in input_dir.rglob("*"):
        if p.is_file() and (p.suffix.lower() in {".txt", ".log", ".itf", ".scan"} or p.name.lower().endswith((".txt.gz", ".log.gz", ".itf.gz", ".scan.gz"))):
            yield p


def read_output_summary(output_dir: Path):
    total_files = 0
    by_visual_id = {}
    by_die = {}
    by_pattern = {}

    for out_file in output_dir.glob("*.txt"):
        # Exclude generated summary file from statistics.
        if out_file.name == "summary_info.txt":
            continue

        total_files += 1
        visual_id = "UNKNOWN"
        die = "UNKNOWN"
        pattern = "UNKNOWN"
        fail_lines = set()
        in_fail_section = False

        with out_file.open("r", encoding="utf-8", errors="ignore") as f:
            for raw in f:
                line = raw.strip()
                if line.startswith("visual_id="):
                    visual_id = line.split("=", 1)[1].strip() or "UNKNOWN"
                elif line.startswith("die="):
                    die = line.split("=", 1)[1].strip() or "UNKNOWN"
                elif line.startswith("pattern="):
                    pattern = line.split("=", 1)[1].strip() or "UNKNOWN"
                elif line == "=== FAIL LINES ===":
                    in_fail_section = True
                elif in_fail_section and line:
                    fail_lines.add(line)

        by_visual_id[visual_id] = by_visual_id.get(visual_id, 0) + 1
        by_die[die] = by_die.get(die, 0) + 1
        stats = by_pattern.setdefault(pattern, {"files": 0, "unique_fail_lines_set": set()})
        stats["files"] += 1

        # Global dedup for the same pattern across different files.
        stats["unique_fail_lines_set"].update(fail_lines)

    for pattern, stats in by_pattern.items():
        stats["unique_fail_lines"] = len(stats.pop("unique_fail_lines_set"))

    return total_files, by_visual_id, by_die, by_pattern


def write_summary_file(output_dir: Path, total_files: int, by_visual_id, by_die, by_pattern):
    summary_path = output_dir / "summary_info.txt"

    lines = [f"output_files={total_files}"]
    lines.append("[by_visual_id]")
    for visual_id in sorted(by_visual_id):
        lines.append(f"{visual_id}={by_visual_id[visual_id]}")

    lines.append("[by_die]")
    for die in sorted(by_die):
        lines.append(f"{die}={by_die[die]}")

    lines.append("[by_pattern]")
    for pattern in sorted(by_pattern):
        stats = by_pattern[pattern]
        lines.append(f"{pattern}=files:{stats['files']},unique_fail_lines:{stats['unique_fail_lines']}")

    with summary_path.open("w", encoding="utf-8") as wf:
        wf.write("\n".join(lines) + "\n")

    return summary_path


def main():
    parser = argparse.ArgumentParser(description="Split Class SPOFI logs by pattern and enrich with sort metadata from AQUA.")
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--input-file", action="append", required=True, help="Process an explicit file; may be repeated and supports .scan.gz")
    parser.add_argument("--visual-id-source", choices=("log", "filename"), default="log", help="Use embedded Visual IDs by default, or explicitly use each input filename")
    parser.add_argument("--output-dir", required=True, help="New directory; existing directories are rejected")
    parser.add_argument("--mapping-csv", required=True, help="Validated UBE or device tracking CSV")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    if not args.input_file and not input_dir.exists():
        raise FileNotFoundError(f"Input dir not found: {input_dir}")

    output_dir = Path(args.output_dir)
    if output_dir.exists():
        raise FileExistsError(f"Refusing to mix existing outputs: {output_dir}")

    input_files = [Path(path) for path in args.input_file] if args.input_file else list(iter_input_files(input_dir))
    visual_ids = sorted({get_visual_id_from_filename(path) for path in input_files}) if args.visual_id_source == "filename" else sorted({visual_id for path in input_files for visual_id in (get_log_visual_ids(path) or {get_visual_id_from_filename(path)})})

    mapping_csv = Path(args.mapping_csv)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from verify_split import source_records, validate_mapping
    records = source_records(input_files, args.visual_id_source)
    validate_mapping(mapping_csv, records)
    mapping = build_sort_mapping(mapping_csv)
    output_dir.mkdir(parents=True, exist_ok=False)

    for f in input_files:
        print(f"Processing: {f.name}")
        process_class_file(f, output_dir, mapping, visual_id_source=args.visual_id_source)

    total_output_files, by_visual_id, by_die, by_pattern = read_output_summary(output_dir)
    summary_path = write_summary_file(output_dir, total_output_files, by_visual_id, by_die, by_pattern)

    print(f"Done. Input files={len(input_files)}, visual_ids={len(visual_ids)}, output_dir={output_dir}")
    print(f"Summary: output_files={total_output_files}")
    print(f"Summary by visual_id: {by_visual_id}")
    print(f"Summary by die: {by_die}")
    print(f"Summary by pattern: {by_pattern}")
    print(f"Summary file: {summary_path}")


if __name__ == "__main__":
    main()
