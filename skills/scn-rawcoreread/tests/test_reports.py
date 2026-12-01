import contextlib
import copy
import io
import re
import sys
import tempfile
import unittest
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from merge_core_or import GROUPS, IDENTITY, PAIRS, REFERENCE_ITEMS, load, merge, run
from merge_html_reports import combine
from scn_rawcoreread.core_pass_report import RAW_FIELDS, write_report
from scn_rawcoreread.extract import write_table
from scn_rawcoreread.one_count_report import count_with_yield, yield_percent
from scn_rawcoreread.ordered_yield import ITEM_ORDER, ordered_yields


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.ids = []
        self.links = []
        self.tags = Counter()
        self.headers = []
        self.in_header = False
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        self.tags[tag] += 1
        if "id" in attributes:
            self.ids.append(attributes["id"])
        if "href" in attributes:
            self.links.append(attributes["href"])
        if tag == "th":
            self.in_header = True

    def handle_endtag(self, tag):
        if tag == "th":
            self.in_header = False

    def handle_data(self, data):
        if self.in_header:
            self.headers.append(data)


def fixture():
    inventory = [dict(zip(IDENTITY, ("SYNTHETIC", "1", str(index), "0")))
                 for index in range(1, 5)]
    readings = []
    for die_index, die in enumerate(inventory[:3]):
        for item_index, item in enumerate(ITEM_ORDER):
            if die_index == 1 and item == REFERENCE_ITEMS[1]:
                continue
            width = 120 if item.endswith("_CT4_CPW") else 82
            value = (1 << item_index) if die_index == 0 else 0
            row = dict.fromkeys(RAW_FIELDS, "")
            row.update(die, TestItem=item, RawCoreRead="X" + format(value, f"0{width}b"),
                       SourceITF="synthetic.itf", TestStart="20000101000000", DieVisit="1",
                       TestLine=str(item_index * 2 + 1), ValueLine=str(item_index * 2 + 2))
            readings.append(row)
    return inventory, readings


class ReportTests(unittest.TestCase):
    def test_or_matches_independent_integer_or(self):
        inventory, readings = fixture()
        evidence, merged = merge(inventory, readings)
        self.assertEqual(len(evidence), 24)
        self.assertEqual(len(merged), 16)
        indexed = {(row["DieX"], row["TestItem"]): row["RawCoreRead"] for row in readings}
        for row in evidence:
            if row["Status"] == "Complete":
                operands = [indexed[row["DieX"], row[field]]
                            for field in ("LeftTestItem", "RightTestItem")]
                expected = int(operands[0][1:], 2) | int(operands[1][1:], 2)
                self.assertEqual(row["MergedRawCoreRead"], "X" + format(expected, "082b"))
                indexed[row["DieX"], row["Group"]] = row["MergedRawCoreRead"]
                if row["Group"] in (GROUPS[4][0], GROUPS[5][0]):
                    self.assertEqual(row["LeftTestLine"], "")
                    self.assertEqual(row["RightValueLine"], "")
            else:
                self.assertEqual(row["MergedRawCoreRead"], "")
                self.assertEqual(row["OneCount"], "")
        missing = [row for row in evidence if row["DieX"] == "2" and row["Status"] != "Complete"]
        self.assertEqual([row["Group"] for row in missing], [GROUPS[3][0], GROUPS[5][0]])
        self.assertTrue(all(row["Status"] == "MissingRight" for row in missing))

    def test_ambiguous_invalid_and_cross_visit_inputs_rejected(self):
        inventory, readings = fixture()
        selected = next(row for row in readings if row["TestItem"] == PAIRS[0][1])
        cases = [readings + [selected]]
        for field, value in (("SourceITF", "other.itf"), ("TestStart", "other"),
                             ("DieVisit", "2"), ("RawCoreRead", "X01"), ("Lot", "UNKNOWN")):
            changed = copy.deepcopy(readings)
            target = next(row for row in changed if row["TestItem"] == selected["TestItem"])
            target[field] = value
            cases.append(changed)
        for rows in cases:
            with self.subTest(rows=cases.index(rows)), self.assertRaises(ValueError):
                merge(inventory, rows)
        with self.assertRaises(ValueError):
            merge(inventory + [inventory[0]], readings)

    def test_percentages_and_zero_denominator(self):
        self.assertEqual(count_with_yield(25, 200), "25 (12.50%)")
        self.assertEqual(count_with_yield(0, 200), "0 (0.00%)")
        self.assertEqual(count_with_yield(0, 0), "0 (N/A)")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "percent.csv"
            write_table(path, ("Count", "YieldPercent"),
                        [(25, yield_percent(25, 200)), (0, yield_percent(0, 200)),
                         (0, yield_percent(0, 0)), (1, "58.15%")])
            self.assertEqual([row["YieldPercent"] for row in load(path)],
                             ["12.50%", "0.00%", "", "58.15%"])

    def test_sequence_repeats_missing_and_strict_order(self):
        _, readings = fixture()
        steps = ordered_yields(readings)
        self.assertEqual(len(steps), 11)
        self.assertTrue(all(step.measured == 3 for step in steps))
        self.assertEqual(len(steps[0].first), 1)
        self.assertEqual(len(steps[-1].repeat), 1)
        self.assertEqual(len(steps[-1].survivors), 1)
        self.assertEqual(len(steps[-1].unknown), 1)
        repeated = copy.deepcopy(readings[1])
        repeated["RawCoreRead"] = "X" + "0" * 82
        self.assertEqual(ordered_yields(readings[:2] + [repeated] + readings[2:]), steps)
        with self.assertRaises(ValueError):
            ordered_yields(readings + [readings[1]])

    def test_reports_references_headers_csv_and_combined_links(self):
        inventory, readings = fixture()
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            root = Path(directory)
            source, output = root / "core", root / "or"
            source.mkdir()
            write_table(source / "die_summary.csv", IDENTITY,
                        ([row[field] for field in IDENTITY] for row in inventory))
            write_table(source / "die_readings.csv", RAW_FIELDS,
                        ([row[field] for field in RAW_FIELDS] for row in readings))
            write_report(readings, len(inventory), [Path("synthetic.itf")], source / "v2")
            run(source, output)
            core_path = source / "v2/core_pass_report.html"
            original_core = core_path.read_bytes()
            destination = root / "combined.html"
            combine(core_path, output / "or_distribution.html", destination)
            self.assertEqual(core_path.read_bytes(), original_core)
            summary = load(output / "core82_summary.csv")
            self.assertEqual([row["TestItem"] for row in summary],
                             [group[0] for group in GROUPS] + list(REFERENCE_ITEMS))
            core_summary = {row["TestItem"]: row for row in load(source / "v2/core82_summary.csv")}
            for row in summary[6:]:
                original = core_summary[row["TestItem"]]
                for field, value in row.items():
                    self.assertEqual(value, original.get(field, "0.00%" if field.endswith("YieldPercent") else "0"))
            expected_references = [row for item in REFERENCE_ITEMS for row in readings if row["TestItem"] == item]
            self.assertEqual(load(output / "reference_readings.csv"), expected_references)
            self.assertEqual(len(load(output / "pair_summary.csv")), 6)
            self.assertEqual(len(load(output / "one_count_distribution.csv")), 6 * 83)
            for path in root.rglob("*.csv"):
                for row in load(path):
                    for field, value in row.items():
                        if field.endswith(("YieldPercent", "Yield")) and value:
                            self.assertRegex(value, r"^\d+\.\d{2}%$")
            self.assertIn("120 PASS", next(iter(load(source / "v2/g3_120_summary.csv"))))
            page = Page(destination)
            self.assertEqual(len(page.ids), len(set(page.ids)))
            self.assertEqual(page.tags["main"], 1)
            self.assertEqual(page.tags["script"], 1)
            self.assertEqual(page.tags["iframe"], 0)
            self.assertNotIn("FAIL", " ".join(header for header in page.headers if "PASS" in header))
            for index in range(1, 15):
                self.assertIn(f"or-core82-t{index}", page.ids)
            for link in page.links:
                if link.startswith("#"):
                    self.assertIn(link[1:], page.ids)
                elif not urlsplit(link).scheme:
                    self.assertTrue((root / unquote(urlsplit(link).path)).is_file(), link)
            with self.assertRaises(ValueError):
                run(source, output)

    def test_explicit_sequence_unavailable(self):
        inventory, readings = fixture()
        readings[1]["TestItem"] = "UNSUPPORTED_TEST"
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            output = Path(directory)
            with self.assertRaises(ValueError):
                write_report(readings, len(inventory), [], output)
            write_report(readings, len(inventory), [], output,
                         sequence_unavailable_reason="Synthetic unsupported test")
            self.assertEqual(load(output / "sequence_yield.csv"),
                             [{"Status": "N/A", "Reason": "Synthetic unsupported test"}])


if __name__ == "__main__":
    unittest.main()