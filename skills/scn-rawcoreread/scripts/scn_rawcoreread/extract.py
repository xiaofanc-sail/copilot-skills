import csv
from collections import defaultdict
from dataclasses import dataclass
from itertools import chain
from pathlib import Path


MODULE = b"scn_core_ccd::"
MARKER = b"_rawcoreread"
TEST = b"2_tname_"
VALUE = b"2_strgval_"
HIGHER = (b"3_", b"4_", b"5_", b"6_", b"7_")
BOUNDARIES = {
    level + tag for level in HIGHER for tag in (b"lbeg", b"lsep", b"lend")
}
DIE_FIELDS = {
    b"wafxloc": "DieX", b"wafyloc": "DieY", b"siteid": "Site",
    b"partialwafid": "PartialWaferID", b"dvtststdt": "TestStart",
}


@dataclass(frozen=True)
class Reading:
    item: str
    raw_name: str
    value: str
    test_line: int
    value_line: int


def die_blocks(path: Path):
    lot = wafer = raw_name = item = ""
    metadata: dict[str, str] = {}
    readings: list[Reading] = []
    test_line = 0
    with path.open("rb") as source:
        for line_no, raw in enumerate(chain(source, (b"7_lend",)), 1):
            if raw_name:
                if raw.startswith(VALUE):
                    value = raw[len(VALUE):].rstrip(b"\r\n").decode("ascii")
                    if not value:
                        raise ValueError(f"{path.name}:{line_no}: empty RawCoreRead")
                    readings.append(Reading(item, raw_name, value, test_line, line_no))
                    continue
                if raw.startswith((TEST, *HIGHER, b"2_lsep", b"2_lend", b"2_lbeg")):
                    if not readings or readings[-1].test_line != test_line:
                        raise ValueError(f"{path.name}:{test_line}: no value for {raw_name}")
                    raw_name = ""
            if raw.startswith(TEST):
                if raw[len(TEST):len(TEST) + len(MODULE)].lower() == MODULE:
                    name = raw[len(TEST):].rstrip(b"\r\n")
                    marker_at = name.lower().find(MARKER, len(MODULE))
                    if marker_at >= 0:
                        item = name[len(MODULE):marker_at].decode("ascii")
                        raw_name = name.decode("ascii")
                        test_line = line_no
                continue
            if not raw.startswith(HIGHER):
                continue
            line = raw.rstrip(b"\r\n")
            if line in BOUNDARIES:
                if metadata or readings:
                    key = (lot, wafer, metadata.get("DieX", ""), metadata.get("DieY", ""))
                    if not all(key):
                        raise ValueError(f"{path.name}:{line_no}: incomplete die identity {key}")
                    yield key, metadata, readings
                metadata, readings = {}, []
                if line[:1] >= b"4":
                    wafer = ""
                if line[:1] >= b"6":
                    lot = ""
            elif line.startswith(b"6_lotid_"):
                lot = line.removeprefix(b"6_lotid_").decode("ascii")
            elif line.startswith(b"4_wafid_"):
                wafer = line.removeprefix(b"4_wafid_").decode("ascii")
            elif line.startswith(b"3_"):
                field, _, payload = line[2:].partition(b"_")
                if field in DIE_FIELDS:
                    metadata[DIE_FIELDS[field]] = payload.decode("ascii")


def value_info(value):
    positions = [str(index) for index, char in enumerate(value, 1) if char == "1"]
    return len(value), len(positions), ";".join(positions)


def write_table(path, header, rows):
    percent_columns = {index for index, name in enumerate(header) if name.endswith("YieldPercent")}
    with path.open("w", encoding="utf-8-sig", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(header)
        writer.writerows(
            [f"{float(value):.2f}%" if index in percent_columns and value not in ("", None)
             and not str(value).endswith("%") else value for index, value in enumerate(row)]
            for row in rows
        )


def export(paths: list[Path], output: Path) -> int:
    visits = defaultdict(list)
    die_readings = defaultdict(list)
    tests = defaultdict(list)
    details = []
    for path in paths:
        for key, metadata, readings in die_blocks(path):
            site = metadata.get("Site", "")
            partial_wafer = metadata.get("PartialWaferID", "")
            start = metadata.get("TestStart", "")
            visits[key].append((site, partial_wafer, path.name))
            die_readings[key].extend(readings)
            for reading in readings:
                tests[reading.item].append((key, reading.value))
                details.append((*key, reading.item, reading.value, *value_info(reading.value),
                                site, partial_wafer, start, len(visits[key]), path.name,
                                reading.test_line, reading.value_line, reading.raw_name))

    die_rows = []
    for key, events in visits.items():
        readings = die_readings[key]
        with_one = [reading for reading in readings if "1" in reading.value]
        sites, partial_wafers, sources = (
            ";".join(dict.fromkeys(values)) for values in zip(*events)
        )
        die_rows.append((*key, len(events), len({reading.item for reading in readings}),
                         len(readings), len(with_one), len(readings) - len(with_one),
                         len({reading.value for reading in readings}),
                         ";".join(dict.fromkeys(reading.item for reading in with_one)),
                         sites, partial_wafers, sources))

    test_rows, value_rows = [], []
    for item, observations in tests.items():
        by_value = defaultdict(list)
        for key, value in observations:
            by_value[value].append(key)
        with_one = [key for key, value in observations if "1" in value]
        measured = len({key for key, _ in observations})
        test_rows.append((item, measured, len(observations),
                          len(with_one), len(observations) - len(with_one), len(set(with_one)),
                          100 * len(set(with_one)) / measured if measured else "",
                          len(by_value), ";".join(str(size) for size in sorted({len(value) for value in by_value}))))
        for value, keys in sorted(by_value.items(), key=lambda pair: (-len(pair[1]), pair[0])):
            value_rows.append((item, value, *value_info(value), len(keys), len(set(keys)),
                               100 * len(set(keys)) / measured if measured else "", measured))

    output.mkdir(parents=True, exist_ok=True)
    die_id = ("Lot", "Wafer", "DieX", "DieY")
    value_columns = ("ValueLength", "OneCount", "OnePositionsInRaw_Left1Based")
    write_table(output / "die_readings.csv", (
        *die_id, "TestItem", "RawCoreRead", *value_columns, "Site", "PartialWaferID",
        "TestStart", "DieVisit", "SourceITF", "TestLine", "ValueLine", "RawTestName"), details)
    write_table(output / "die_summary.csv", (
        *die_id, "DieVisits", "TestItems", "Readings", "ReadingsWith1", "ReadingsWithout1",
        "DistinctValues", "TestItemsWith1", "Sites", "PartialWaferIDs", "SourceITFs"), die_rows)
    write_table(output / "test_summary.csv", (
        "TestItem", "DiesWithReadings", "Readings", "ReadingsWith1", "ReadingsWithout1",
        "DiesWith1", "DiesWith1YieldPercent", "DistinctValues", "ValueLengths"), test_rows)
    write_table(output / "test_value_summary.csv", (
        "TestItem", "RawCoreRead", *value_columns, "Readings", "Dies", "DiesYieldPercent", "DiesWithReadings"), value_rows)
    print(f"{len(details)} readings; {sum(bool(readings) for readings in die_readings.values())} "
          f"of {len(visits)} dies have readings; {len(test_rows)} tests; "
          f"{len(value_rows)} test/value combinations.")
    return len(visits)