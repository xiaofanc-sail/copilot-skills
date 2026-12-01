---
name: scn-rawcoreread
description: 'Analyze SCN_CORE_CCD RawCoreRead by lot number using database tracking and original logs, without user-supplied iTUFF. Use for 82/120-bit core PASS/FAIL, one-count distributions, per-die readings, sequential yield, G1 CPW/CORE or CACHE/G3 CH bitwise OR, CHAIN/STUCKAT combination, and combined HTML reports; also for RawCoreRead 分析、按 lot 查询、逐 die 读数、顺序良率、OR 合并报告.'
argument-hint: '[lot numbers] [optional operation/wafer/session]'
---

# SCN RawCoreRead

Analyze the specified lots using Python 3.10+ and the standard library. The user supplies lot numbers, not iTUFF files. This is a RawCoreRead workflow, not a generic bin/failure analysis. Keep all real inputs, tracking exports and generated reports outside the skill and its Git repository.

## Acquire the Data

1. Obtain exact lot numbers and optional operation, wafer and session. Query the environment's configured and verified database or AQUA client; do not guess servers, table names, credentials or share paths. If no lot is given, ask for it, not for an iTUFF upload.
2. Resolve tracking, operation, wafer, TP, session, timestamps and original log location. Include PASS and FAIL dies. If multiple scopes remain ambiguous, ask which to use. For AQUA queries returning no results, check the default `LotOperationValidFlag=Y` filter and retry with `BOTH` where needed. Inspect latest/session flags explicitly; never relabel a non-final record as final.
3. Use complete raw strings and execution evidence, not bins or counters as substitutes. If the database supplies only tracking or log indexes, retrieve the indexed original logs automatically. Do not mix merged logs with their component shards. Decompress concatenated `.ITF.gz` members with Python `gzip`; readers stopping at the first member are unsuitable.
4. Preserve query conditions and a mapping of local filenames to original locations. Source filenames must be unique because `SourceITF` identifies the source. Compare unique `(Lot, Wafer, DieX, DieY)` inventory against the selected tracking population, investigate missing/repeated visits and disclose any unresolved mismatch. Do not claim final-bin reconciliation unless actually performed.
5. The bundled analyzer accepts local decompressed `.itf` files, not lot numbers, database rows or gzip files directly. If only database records are available and no supported adapter exists, report that limitation; do not fabricate iTUFF or source line numbers. Missing tools, logs or permissions are blockers, not grounds to reuse old CSVs or ask the user to upload logs.

## Generate Reports

Use the actual installed skill path for `$skillRoot`. `$ituffPaths` is the explicit list resolved above, and all output paths are outside the skill. Analyze several lots together by passing all verified input files in one invocation; never average per-lot percentages.

```powershell
python (Join-Path $skillRoot 'scripts/analyze.py') @ituffPaths -o $coreOutput
python (Join-Path $skillRoot 'scripts/merge_core_or.py') $coreOutput $orOutput
python (Join-Path $skillRoot 'scripts/merge_html_reports.py') (Join-Path $coreOutput 'v2/core_pass_report.html') (Join-Path $orOutput 'or_distribution.html') $combinedHtml
```

- [analyze.py](./scripts/analyze.py) requires a new or empty output directory. Always pass explicit inputs; do not rely on its current-directory default. Add `--split-120` only for requested CPW/CT4 diagnostic split exports.
- Execution-order validation is strict by default. Never map an unknown test name or reorder a sequence silently. After confirming the incompatible sequence and explaining it, `--sequence-unavailable-reason "specific verified reason"` can generate item-level reports with sequential results explicitly unavailable. This is not a way to hide parser or data errors.
- [merge_core_or.py](./scripts/merge_core_or.py) consumes the analyzer's `die_summary.csv` and `die_readings.csv` and requires a new or empty output directory. Use it when OR analysis is requested, retaining both individual methods and the combined methods.
- [merge_html_reports.py](./scripts/merge_html_reports.py) creates one HTML page, not iframes, with Core and OR sections. Original Core contents remain intact. Rebuild it after either source report changes. It validates links, prefixes OR anchors and shares the matching embedded styles and disclosure script.
- When re-rendering OR with `write_html`, pass the original `die_readings.csv` records as `reference_readings`; omitting them drops the original reference rows. Prefer a temporary output directory, verify results, then replace generated artifacts only.

## Interpretation

- A die is `(Lot, Wafer, DieX, DieY)`. Keep repeated records, visit identity, raw strings and source line numbers in evidence. A die may appear in several buckets when readings differ; bucket counts are not necessarily additive.
- Ignore the leading `X`; read bits left to right. `0` is PASS and `1` is FAIL. Independent readings have 82 bits. G3 `CT4_CPW` has 120 bits: first 82 CPW, last 38 CT4. It remains one test for yield; `CH` is a separate 82-bit test. `ValueLength` includes `X`; `ReadBits` does not. Subtract one from `OnePositionsInRaw_Left1Based` to get the corresponding bit index.
- Show category counts as `25 (12.50%)`, never `25 (yield: 12.50%)`. Category percentage is unique dies in the category divided by unique dies with valid readings in that same item/width/stage, not inventory, read count, sum of buckets or prior survivors. FAIL percentages are failure-category shares, not their complements. Zero denominator is `N/A` in HTML and blank in CSV.
- CSV retains count columns and adjacent percentage columns plus the relevant denominator. All nonempty yield percentages use two decimals with a literal percent sign, such as `58.15%`. Compute from unrounded counts; do not normalize overlapping categories.
- Both Core and OR bucket tables use PASS-only headers, such as `82 PASS`, including the full 120-bit table. Expandable details may still describe PASS and FAIL counts. Keep one item/group per row with distinct strings, measured dies and bucket counts; retain expandable original strings and die details.
- Per-item all-pass yield counts dies with at least one all-zero reading. Sequential statistics instead treat any failing repeat as failure, never last-read-wins. Do not conflate these definitions.
- Missing readings are not PASS or FAIL. A multi-component stage fails if any observed component fails; it passes only with all required components present and passing. Otherwise it is unknown. A stage's category denominator is the union of dies with any valid component reading; a single item's denominator can be smaller.

## Sequential Yield

MISR SELFTEST is a precheck, excluded from the 11 steps. Use the exact supported names/order in [ordered_yield.py](./scripts/scn_rawcoreread/ordered_yield.py): G2 CHAIN/STUCKAT/ATSPEED; G3 CHAIN/STUCKAT, each combining CT4_CPW and CH; then G1 CPW, CORE and CACHE, each CHAIN/STUCKAT.

The starting cohort has at least one non-precheck reading. Conditional yield is prior survivors passing this step divided by prior survivors with a determinable result this step. Cumulative yield is all survivors so far divided by the starting cohort. Neither is the category-share formula. First/repeat failure shares use stage measured dies. Repeated consecutive records of the same item are allowed; a restart at an earlier stage requires separate visit analysis or an explicit sequence-unavailable result, not silent reordering.

## OR and Original Reference Rows

For each die, OR corresponding positions of valid 82-bit strings. Require both operands from the same `SourceITF`, `TestStart` and `DieVisit`; reject ambiguous repeated operands. Positional OR does not assert verified physical core remapping. Missing operands stay missing, never zero-filled. Derived operands have no invented source line numbers; retain their source-group lineage.

The OR table starts with these six rows:

1. CHAIN: G1 CPW OR G1 CORE.
2. CHAIN: G1 CACHE OR G3 CH.
3. STUCKAT: G1 CPW OR G1 CORE.
4. STUCKAT: G1 CACHE OR G3 CH.
5. CHAIN OR STUCKAT: G1 CPW OR G1 CORE.
6. CHAIN OR STUCKAT: G1 CACHE OR G3 CH.

Rows 5 and 6 OR the respective method-level results and require all four original operands. Each group's denominator is its own complete paired dies. Export coverage for `Complete`, `MissingLeft`, `MissingRight` and `MissingBoth` separately from distributions.

Append eight unchanged original reference items in this order: G3 CH, G1 CPW, G1 CORE, G1 CACHE, each CHAIN followed by STUCKAT. Exact names are `{CHAIN|STUCKAT}_{G3|G1}_SCBD_K_BEGIN_N_X_NOM_X_{CH|CPW|CORE|CACHE}` for those combinations. They use their own original denominators, not OR denominators. When all eight items are present the table has 14 rows. Never synthesize missing original records. Keep the six OR rows and their anchors first, and leave the original Core table unchanged.

The 82-bit summary CSV includes OR and reference rows. `reference_readings.csv` preserves the selected original evidence. The OR evidence, coverage and complete one-count distribution exports remain six-group data only.

## Deliver and Verify

- Core outputs: `v2/core_pass_report.html`, `one_count_report.html`, `die_readings.csv`, `die_summary.csv`, test/value/one-count summaries, `v2/raw_readings.csv`, `v2/all_core_pass_yield.csv`, `v2/sequence_yield.csv`, and relevant 82/120-bit summaries. Split exports are diagnostic only.
- OR outputs: `or_distribution.html`, `per_die_or.csv`, `pair_summary.csv`, `one_count_distribution.csv`, `core82_summary.csv`, `reference_readings.csv`, `provenance.json`.
- Prefer linking the combined HTML when OR was requested. Keep the neighboring report directories so relative CSV downloads remain valid; a standalone copied HTML retains inline tables but not those downloads.
- State lot scope, source, operation, wafer, TP, session, inventory, measured/missing dies and 82/120-bit read counts. Distinguish item category shares, sequential yield and final-bin yield. Do not report absent readings as failures.
- Check count/denominator arithmetic, `25/200 = 12.50%`, `0/200 = 0.00%`, zero-denominator handling, repeated-die deduplication, correct OR operands, missing-pair exclusion and unchanged original reference rows. Check PASS-only headers, percentage CSVs, unique HTML IDs, valid fragment/download links and preserved Core content. Report any lack of visual browser verification honestly.
- Run the bundled synthetic regression tests from this skill directory:

```powershell
python -m unittest discover -s tests -v
```