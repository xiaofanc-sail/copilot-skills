# copilot-skills

## SCN RawCoreRead

[scn-rawcoreread](skills/scn-rawcoreread/SKILL.md) analyzes SCN_CORE_CCD RawCoreRead by lot number, using verified database tracking to obtain original logs without requiring user-uploaded iTUFF. It provides 82/120-bit distributions, per-item and sequential yield, six positional OR groups, eight unchanged original reference rows, and a single combined HTML with expandable die details. Category counts include percentages; CSV yield values include `%` and bucket headers show PASS counts only. Missing inputs are never zero-filled.

Copy `skills/scn-rawcoreread` into `~/.copilot/skills/scn-rawcoreread` for personal use, or `.github/skills/scn-rawcoreread` for a project. Reload or start a new agent session. Python 3.10+ and access to your configured tracking/log sources are required; no third-party Python packages are needed. Acquisition is an agent-guided workflow, not a bundled database client. The Python CLI accepts verified, decompressed local ITF paths.

Run its synthetic regression tests from the repository root:

```powershell
python -m unittest discover -s skills/scn-rawcoreread/tests -v
```

Keep real lot inputs and generated reports outside this repository. Preserve neighboring CSV directories when sharing combined reports.

## Scan Yield Analyzer

[scan-yield-analyzer](skills/scan-yield-analyzer/SKILL.md) analyzes lot-level scan yield using local AQUA tracking, raw iTUFF and verified TP definitions. It produces separate KILL and EDC tables, FB mapping, final-kill die locations (lot, wafer, X/Y and final bins), other-failure counter details, CSV exports and a reusable JSON cache. KILL locations are available as expandable HTML details, structured JSON and a separate per-die CSV, including when re-rendering an existing cache with complete die evidence.

To install for personal use in Copilot, copy `skills/scan-yield-analyzer` into `~/.copilot/skills/scan-yield-analyzer`. To use it in a project, copy it into `.github/skills/scan-yield-analyzer`. Reload or start a new agent session to discover the skill. The script requires Python 3.10+ and no third-party packages.

Run its synthetic tests from the repository root:

```powershell
python -m unittest discover -s skills/scan-yield-analyzer/tests -v
```

Real analysis inputs and generated reports should remain outside this repository. See the skill for acquisition steps, supported input formats, validation rules and command examples.
