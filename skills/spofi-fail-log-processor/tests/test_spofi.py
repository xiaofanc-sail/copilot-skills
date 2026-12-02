import csv
import gzip
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from ube_to_sort_mapping import extract_mapping
from verify_split import source_records, validate_mapping, verify


class SpofiTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.names = ["UNITA", "UNITB", "UNITC"]
        self.ube = self.root / "synthetic.ube"
        lines = ["#PRODUCT CONFIG [U1] [U2]"]
        for index, name in enumerate(self.names):
            lines.append(f"UNIT,{name}")
            for die, location in [("U2", -2), ("U1", -1)]:
                coordinate = f"SYNTH001_1_{index:+03}_{location:+03}"
                lines.extend([coordinate + ":", f"WFR,SORT,EFUSE={coordinate},MDPOSITION={die}"])
        self.ube.write_text("\n".join(lines) + "\n", encoding="utf-8")
        rows = extract_mapping(self.ube, set(self.names))
        self.mapping = self.root / "mapping.csv"
        with self.mapping.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        self.logs = [self.root / name for name in self.names]
        blocks = "2_lbeg\n2_visualid_UNITB\n"
        for die, group in [("CCD0", "G5"), ("CCD1", "G5"), ("CCD1", "G6")]:
            blocks += (f"2_tname_SCN::STUCKAT_{group}_SPOFI_E_BEGIN_N_X_NOM_X_{die}\n"
                       f"2_pttrn_SYNTH:{die}_{group}\nSCANS_synthetic\n1 2 PIN\n1|2|3|PIN|0|1\n")
        self.content = blocks + "2_lend\n"
        for path in self.logs:
            path.write_text(self.content, encoding="utf-8")

    def split(self, mode="filename", logs=None, output=None):
        logs = self.logs if logs is None else logs
        output = self.root / "output" if output is None else output
        command = [sys.executable, "-B", str(SCRIPTS / "split_spofi.py"),
                   "--input-dir", str(self.root), "--output-dir", str(output),
                   "--mapping-csv", str(self.mapping), "--visual-id-source", mode]
        for path in logs:
            command.extend(["--input-file", str(path)])
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return output

    def test_filename_end_to_end_and_no_overwrite(self):
        output = self.split()
        report = verify(self.logs, "filename", self.mapping, output)
        self.assertEqual(report["output_files_by_visual_id"], {name: 3 for name in self.names})
        self.assertEqual(report["raw_fail_records"], 27)
        with self.assertRaises(FileExistsError):
            verify(self.logs, "filename", self.mapping, output)
        result = subprocess.run([sys.executable, "-B", str(SCRIPTS / "split_spofi.py"),
                                "--input-dir", str(self.root), "--input-file", str(self.logs[0]),
                                "--mapping-csv", str(self.mapping), "--output-dir", str(output)], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.logs[0].read_text(), self.content)

    def test_embedded_identity_and_repeated_occurrences(self):
        self.logs[0].write_text(self.content * 2, encoding="utf-8")
        output = self.split("log", self.logs[:1])
        report = verify(self.logs[:1], "log", self.mapping, output)
        self.assertEqual(report["output_files_by_visual_id"], {"UNITB": 6})
        self.assertEqual(report["raw_fail_records"], 18)

    def test_concatenated_gzip(self):
        path = self.root / "UNITA.scan.gz"
        path.write_bytes(gzip.compress(self.content.encode()) + gzip.compress(self.content.encode()))
        output = self.split(logs=[path])
        report = verify([path], "filename", self.mapping, output)
        self.assertEqual(report["output_files"], 6)

    def test_missing_mapping_and_efuse(self):
        with self.assertRaises(ValueError):
            extract_mapping(self.ube, {"MISSING"})
        self.ube.write_text(self.ube.read_text().replace("EFUSE=SYNTH001", "EFUSE=WRONG"))
        with self.assertRaises(ValueError):
            extract_mapping(self.ube, {"UNITA"})
        self.mapping.write_text("Visual_ID,Substructure_ID\nUNITA,UNIT\n")
        with self.assertRaises(ValueError):
            validate_mapping(self.mapping, source_records(self.logs, "filename"))

    def test_no_fail_and_contradiction(self):
        self.logs[0].write_text(self.content.replace("SCANS_synthetic\n1 2 PIN\n1|2|3|PIN|0|1", "NO_FAIL"))
        output = self.split(logs=self.logs[:1])
        self.assertEqual(verify(self.logs[:1], "filename", self.mapping, output)["output_files"], 0)
        self.logs[0].write_text(self.content.replace("SCANS_synthetic", "SCANS_synthetic\nNO_FAIL"))
        with self.assertRaises(ValueError):
            source_records(self.logs[:1], "filename")

    def test_tampering_detected(self):
        output = self.split()
        path = next(path for path in output.glob("*.txt") if path.name != "summary_info.txt")
        path.write_text(path.read_text().replace("1 2 PIN", "1 9 PIN"))
        with self.assertRaises(ValueError):
            verify(self.logs, "filename", self.mapping, output)


if __name__ == "__main__":
    unittest.main()