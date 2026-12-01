import argparse
import csv
from pathlib import Path
from tempfile import TemporaryDirectory

from scn_rawcoreread import core_pass_report, extract, one_count_report


def resolve_inputs(arguments: list[Path]) -> list[Path]:
    inputs: list[Path] = []
    names: set[str] = set()
    for argument in arguments or [Path.cwd()]:
        path = argument.expanduser().resolve()
        if path.is_dir():
            matches = sorted((entry for entry in path.iterdir() if entry.is_file() and entry.suffix.lower() == '.itf'),
                             key=lambda entry: (entry.name.casefold(), entry.name))
            if not matches:
                raise ValueError(f'No ITF files in {path}')
        elif path.is_file() and path.suffix.lower() == '.itf':
            matches = [path]
        else:
            raise ValueError(f'Expected an ITF file or directory: {path}')
        for match in matches:
            name = match.name.casefold()
            if name in names:
                raise ValueError(f'Duplicate SourceITF name: {match.name}; provide each source with a unique filename')
            names.add(name)
            inputs.append(match)
    return inputs


def run(inputs: list[Path], output: Path, split_120: bool, sequence_unavailable_reason: str | None = None) -> None:
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError(f'Output must be a new or empty directory: {output}')
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.rawcoreread-', dir=output.parent) as temporary:
        staging = Path(temporary)
        inventory_size = extract.export(inputs, staging)
        with (staging / 'die_readings.csv').open(encoding='utf-8-sig', newline='') as source:
            rows = list(csv.DictReader(source))
        core_pass_report.write_report(rows, inventory_size, inputs, staging / 'v2', split_120,
                          sequence_unavailable_reason)
        one_count_report.write_report(rows, staging)
        output.mkdir(exist_ok=True)
        for artifact in staging.iterdir():
            artifact.rename(output / artifact.name)
    print(f'Report: {output / "v2" / "core_pass_report.html"}')


def main() -> None:
    parser = argparse.ArgumentParser(description='Build SCN_CORE_CCD RawCoreRead HTML and CSV reports from ITFs.')
    parser.add_argument('inputs', nargs='*', type=Path, help='ITF files or directories; default: current directory')
    parser.add_argument('-o', '--output', type=Path, default=Path('scn_rawcoreread_report'),
                        help='New or empty output directory (default: scn_rawcoreread_report)')
    parser.add_argument('--split-120', action='store_true',
                        help='Also export CPW/CT4 diagnostic CSVs; does not change item or sequence yield')
    parser.add_argument('--sequence-unavailable-reason',
                        help='Generate item reports only, with this explicit reason instead of sequence yield')
    args = parser.parse_args()
    try:
        run(resolve_inputs(args.inputs), args.output.expanduser().resolve(), args.split_120,
            args.sequence_unavailable_reason)
    except (OSError, ValueError) as error:
        parser.exit(1, f'{parser.prog}: {error}\n')


if __name__ == '__main__':
    main()