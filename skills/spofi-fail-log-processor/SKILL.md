---
name: spofi-fail-log-processor
description: 'Split CLASS SPOFI fail logs into per-pattern files with die-specific SORT lot, wafer and X/Y coordinates from UBE or a mapping CSV. Use for batch fail-log processing, SPOFI splitting, G5/G6 STUCKAT or TRANS logs, extensionless logs, compressed scan logs, or requests to use log filenames as Visual IDs. Includes record-integrity verification. Not for diagnosing the physical cause of a unit failure.'
---

# SPOFI Fail Log Processor

Use the bundled Python scripts to split logs, not manual transcription. Preserve
original inputs and retain separate output files for separate input occurrences.

## Inputs and Identity

- An explicitly selected input directory and original log files. Include
  extensionless logs as well as `.txt`, `.log`, `.itf`, `.scan` and gzip logs.
- An existing UBE or an explicitly supplied device-tracking mapping CSV.
- A NEW output directory inside the batch directory. Never mix with old outputs.
- Python 3.9 or newer, standard library only. Check the interpreter version;
  `python` may be absent and `py` may select Python 2 on Windows.
- Choose the identity policy explicitly in every invocation. When the user says
  to use filenames, use `--visual-id-source filename` throughout mapping,
  splitting and verification, ignoring embedded IDs. Never silently override
  that request. Otherwise use `log`, report filename disagreements and stop for
  a decision if the identity source is ambiguous. Filename identity is the
  alphanumeric prefix preceding the first `_` or `.`, or the whole file stem.

## Procedure

1. List the exact requested directory. Respect UNC access restrictions. Do not
   silently substitute a similarly named directory on another drive. Resolve an
   inaccessible path with the user before processing.
2. Select only ORIGINAL inputs. Do not recursively ingest previous outputs,
   summaries or mapping CSVs. Always pass repeated `--input-file` arguments,
   especially for extensionless files. Enumerate identities and pattern blocks;
   retain repeated occurrences. Missing patterns are not passing results.
3. Use [the UBE converter](./scripts/ube_to_sort_mapping.py) to obtain the exact
   selected identities' mappings. MDPOSITION determines die identity, not row
   order. The converter verifies PRODUCT CONFIG completeness, coordinate headers,
   EFUSE agreement and unique unit/die pairs. Never guess coordinates or reuse
   another unit's mapping. CCD0 maps to U1, CCD1 to U2, IOD0 to U0, IOD1 to U3,
   DDR0..3 to U4..7. The converter creates its CSV exclusively.
4. If UBE is unavailable, obtain a mapping CSV through the separately installed
   `aqua-cli` skill or the user. Do not invent server paths or credentials.
   Required columns are `Visual_ID`, `Substructure_ID`, `Testing_Type`,
   `Sort_Lot`, `Sort_Wafer_ID`, `Sort_X_Location`, `Sort_Y_Location`.
   Prefer validated UBE rows; reject missing, conflicting or placeholder values
   for required unit/die pairs. No UNIT or other-die fallback is permitted.
5. Run [the verifier](./scripts/verify_split.py) with `--preflight` first. It
   checks identities, exact mapping, attributed fail records, repeated blocks,
   contradictory NO_FAIL markers and counts before any production output write.
   If preflight rejects the input, do not bypass it or claim completeness.
6. Confirm the proposed output directory does not exist. Run
   [the splitter](./scripts/split_spofi.py), explicitly supplying the input files,
   identity source, mapping CSV and output directory. In a correction rerun,
   use a new directory and identify which prior result it supersedes.
7. Immediately run the verifier again without `--preflight`. It independently
   streams source and output records, checks SHA-256 with normalized line endings,
   order, counts, metadata and summary, then creates `validation.json` exclusively.
   Do not report completion unless verification passes. Leave failed outputs
   isolated; do not overwrite originals or automatically delete previous results.
8. Report output path, input/unit/output counts, raw fail total and identity
   policy. Mention identical payloads or absent patterns where relevant. Identical
   payloads do not invalidate a user's filename-based unit assignment. Summary
   `unique_fail_lines` is deduplicated across files for each pattern and MUST NOT
   be substituted for raw record totals.

## Commands

Resolve scripts relative to this skill directory. Replace angle-bracket values
with actual paths; use a fresh mapping CSV and output directory.

```powershell
& '<python3>' -B '<skill>/scripts/ube_to_sort_mapping.py' `
  '<source.ube>' '<new-mapping.csv>' --visual-id '<id1>' --visual-id '<id2>'

& '<python3>' -B '<skill>/scripts/verify_split.py' `
  --input-file '<log1>' --input-file '<log2>' --mapping-csv '<new-mapping.csv>' `
  --visual-id-source filename --output-dir '<new-output>' --preflight

& '<python3>' -B -u '<skill>/scripts/split_spofi.py' `
  --input-dir '<batch>' --input-file '<log1>' --input-file '<log2>' `
  --mapping-csv '<new-mapping.csv>' --visual-id-source filename `
  --output-dir '<new-output>'

& '<python3>' -B '<skill>/scripts/verify_split.py' `
  --input-file '<log1>' --input-file '<log2>' --mapping-csv '<new-mapping.csv>' `
  --visual-id-source filename --output-dir '<new-output>'
```

Use `log` instead of `filename` for explicit embedded-ID processing. Python's
`gzip.open` handles concatenated gzip members; do not substitute a reader that
only reads the first member. Preserve original test and pattern names, case,
fail-line whitespace and record order. File naming uses SORT lot/wafer/X/Y,
voltage corner and sanitized pattern; collisions get numeric suffixes rather
than merging inputs.

## Tests and Publication

Run the synthetic suite with:

```powershell
& '<python3>' -B '<skill>/tests/test_spofi.py'
```

Publish only generic skill documents, scripts and synthetic tests. Never commit
production logs, UBE files, mapping CSVs, validation reports, real unit IDs,
coordinates, internal server addresses or machine-specific defaults.