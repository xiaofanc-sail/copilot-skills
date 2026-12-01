import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from html import escape
from pathlib import Path

from .extract import write_table
from .one_count_report import (DISCLOSURE, STYLE, Buckets, Report, bucket_dies,
                               count_with_yield, distinct_values, group_readings, item_dies,
                               member_list, yield_percent)
from .ordered_yield import ITEM_ORDER, ordered_yields, sequence_view


CORE = "core82"
WIDE = "wide"
WIDTH = {CORE: 82, WIDE: 120}
TITLES = {CORE: "82 位读值 · 82 个 core", WIDE: "G3 · CPW + CT4 完整 120 位读值"}
RAW_FIELDS = ("Lot", "Wafer", "DieX", "DieY", "TestItem", "RawCoreRead", "Site", "PartialWaferID",
              "TestStart", "DieVisit", "SourceITF", "TestLine", "ValueLine", "RawTestName")


@dataclass
class CoreReport:
    regions: dict[str, Report] = field(default_factory=lambda: {region: {} for region in WIDTH})
    read_counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(WIDTH, 0))


def classify(rows: Iterable[dict[str, str]]) -> CoreReport:
    result = CoreReport()
    for row in rows:
        item, raw = row["TestItem"], row["RawCoreRead"]
        die = (row["Lot"], row["Wafer"], row["DieX"], row["DieY"])
        width = len(raw) - 1
        if not item or not all(die) or width not in WIDTH.values() or not re.fullmatch(r"X[01]+", raw):
            raise ValueError(f"{row['SourceITF']}:{row['ValueLine']}: invalid die, test or RawCoreRead")
        expected = WIDTH[WIDE] if item.endswith("_CT4_CPW") else WIDTH[CORE]
        if item in ITEM_ORDER and width != expected:
            raise ValueError(f"{row['SourceITF']}:{row['ValueLine']}: {item} expects {expected} bits, got {width}")
        region = CORE if width == WIDTH[CORE] else WIDE
        counts = result.regions[region].setdefault(item, {})
        counts.setdefault(raw.count("1"), {}).setdefault(raw, set()).add(die)
        result.read_counts[region] += 1
    return result


@dataclass(frozen=True)
class ItemYield:
    item: str
    width: int
    measured: int
    all_pass: int

    @property
    def percent(self) -> str:
        return f"{self.all_pass / self.measured:.2%}" if self.measured else ""


def item_yields(result: CoreReport) -> list[ItemYield]:
    return [ItemYield(item, WIDTH[region], len(item_dies(buckets)), len(bucket_dies(buckets.get(0, {}))))
            for region, tests in result.regions.items() for item, buckets in tests.items()]


def yield_view(result: CoreReport, output: Path) -> str:
    table, csv_rows = [], []
    for row in sorted(item_yields(result), key=lambda summary: ITEM_ORDER.get(summary.item, len(ITEM_ORDER))):
        name = escape(row.item).replace('_', '_<wbr>')
        cells = [f'<th scope="row"><code>{name}</code></th>',
                 f'<td class="num" data-label="有效位数">{row.width}</td>',
                 f'<td class="num" data-label="有读数 die">{row.measured}</td>',
                 f'<td class="num" data-label="整项全 PASS die">{count_with_yield(row.all_pass, row.measured)}</td>',
                 f'<td class="num" data-label="整项 yield"><strong>{row.percent}</strong></td>']
        table.append(f'<tr data-bits="{row.width}">{"".join(cells)}</tr>')
        csv_rows.append((row.item, row.width, row.measured, row.all_pass,
                         yield_percent(row.all_pass, row.measured), row.percent))
    write_table(output / "all_core_pass_yield.csv", (
        "TestItem", "ReadBits", "MeasuredDies", "AllCorePassDies", "AllCorePassYieldPercent", "AllCorePassYield"), csv_rows)
    headers = ''.join(f'<th scope="col">{label}</th>' for label in ("测试项", "有效位数", "有读数 die", "整项全 PASS die", "整项 yield"))
    return ('<section class="region" id="yield"><div class="barhead"><h2>各测试项独立 yield</h2>'
            '<a href="all_core_pass_yield.csv" download>Yield CSV</a></div>'
            '<p class="method">整项 yield = 读到整串全 0 的 die 数 / 该测试项有读数的 die 数。按 Lot、Wafer、X、Y 去重，无读数不计入。'
            '120 位整项要求同一条读数的 CPW（前 82 位）和 CT4（后 38 位）同时全 PASS。</p>'
            f'<div class="tablewrap"><table aria-label="逐项 all-core PASS yield"><thead><tr>{headers}</tr></thead>'
            f'<tbody>{"".join(table)}</tbody></table></div></section>')


def pass_fail(region: str, failed: int) -> str:
    return f"{WIDTH[region] - failed} PASS / {failed} FAIL"


def fail_columns(tests: Report) -> list[int]:
    return sorted({0, 1, 2}.union(*(buckets.keys() for buckets in tests.values())))


def write_split_tables(rows: list[dict[str, str]], wide_tests: Report, output: Path) -> None:
    wide_rows = [row for row in rows if len(row["RawCoreRead"]) == WIDTH[WIDE] + 1]
    cpw = slice(1, 1 + WIDTH[CORE])
    ct4 = slice(cpw.stop, 1 + WIDTH[WIDE])
    identity = ("Lot", "Wafer", "DieX", "DieY", "TestItem", "RawCoreRead")
    evidence = ("SourceITF", "TestLine", "ValueLine")

    def split_records():
        for row in wide_rows:
            parts = (row["RawCoreRead"][cpw], row["RawCoreRead"][ct4])
            yield (*(row[key] for key in identity),
                   *(value for bits in parts for value in ("0b" + bits, bits.count("0"), bits.count("1"))),
                   *(row[key] for key in evidence))

    write_table(output / "readings_120_split.csv", (*identity, "CPW_Bits_1_82_0b", "CPW_PASS", "CPW_FAIL",
                "CT4_Bits_83_120_0b", "CT4_PASS", "CT4_FAIL", *evidence), split_records())
    for label, region in (("cpw", cpw), ("ct4", ct4)):
        width = region.stop - region.start
        tests, _ = group_readings({**row, "RawCoreRead": "X" + row["RawCoreRead"][region]} for row in wide_rows)
        failures = fail_columns(tests)
        write_table(output / f"{label}_summary.csv", ("TestItem", "120 位原串种数", "分段串种数", "有读数 die",
                    *(f"{width - failed} PASS / {failed} FAIL" for failed in failures)),
                    ((item, distinct_values(wide_tests[item]), distinct_values(buckets), len(item_dies(buckets)),
                      *(len(bucket_dies(buckets.get(failed, {}))) for failed in failures))
                     for item, buckets in tests.items()))


def marked_bits(raw: str) -> str:
    return re.sub(r"1+", r"<mark>\g<0></mark>", escape(raw))


def region_details(region: str, test_id: str, item: str, buckets: Buckets) -> str:
    measured = len(item_dies(buckets))
    parts = [f'<details class="test" id="{test_id}" data-test="{escape(item)}"><summary><code>{escape(item)}</code>'
             f'<small>{distinct_values(buckets)} 种原串 · {len(item_dies(buckets))} 颗 die</small></summary><div class="buckets">']
    for failed, values in sorted(buckets.items()):
        parts.append(f'<details class="bucket" id="{test_id}-f{failed}" data-fail="{failed}"><summary>'
                     f'<b>{pass_fail(region, failed)}</b><small>{len(values)} 种原串 · {count_with_yield(len(bucket_dies(values)), measured)} 颗 die</small>'
                     '</summary><ul class="values">')
        for raw, dies in sorted(values.items(), key=lambda entry: (-len(entry[1]), entry[0])):
            parts.append(f'<li class="value"><code class="raw">{marked_bits(raw)}</code>{member_list(dies, failed != 0, measured)}</li>')
        parts.append('</ul></details>')
    return ''.join(parts) + f'<a class="back" href="#{region}">返回本区总表</a></div></details>'


def region_view(result: CoreReport, region: str, output: Path, pass_only_headers: bool = False) -> str:
    tests = result.regions[region]
    if not tests:
        return f'<section id="{region}"><h3>{TITLES[region]}</h3><p>无读数</p></section>'
    failures = fail_columns(tests)
    bin_labels = {failed: f"{WIDTH[region] - failed} PASS" if pass_only_headers else pass_fail(region, failed)
                  for failed in failures}
    rows, details, csv_rows = [], [], []
    for index, (item, buckets) in enumerate(tests.items(), 1):
        test_id = f"{region}-t{index}"
        counts = {"原串种数": distinct_values(buckets), "有读数 die": len(item_dies(buckets))}
        cells = [f'<td class="num" data-label="{label}">{count}</td>' for label, count in counts.items()]
        sizes = [len(bucket_dies(buckets.get(failed, {}))) for failed in failures]
        for failed, size in zip(failures, sizes):
            label = bin_labels[failed]
            link = (f'<a aria-label="{escape(item)}，{label}，{size} 颗 die" href="#{test_id}-f{failed}">{count_with_yield(size, counts["有读数 die"])}</a>'
                    if size else f'<span class="empty">{count_with_yield(0, counts["有读数 die"])}</span>')
            cells.append(f'<td class="num bin" data-fail="{failed}" data-label="{label}">{link}</td>')
        name = escape(item).replace('_', '_<wbr>')
        rows.append(f'<tr><th scope="row"><a class="testlink" href="#{test_id}"><code>{name}</code></a></th>{"".join(cells)}</tr>')
        details.append(region_details(region, test_id, item, buckets))
        csv_rows.append((item, *counts.values(),
                 *(value for size in sizes for value in (size, yield_percent(size, counts["有读数 die"])))))
    headers = tuple(counts)
    csv_name = "g3_120_summary.csv" if region == WIDE else f"{region}_summary.csv"
    write_table(output / csv_name, ("TestItem", *headers,
                *(column for failed in failures for column in
                                    (bin_labels[failed], bin_labels[failed] + " YieldPercent"))), csv_rows)
    head = ''.join(f'<th scope="col">{name}</th>' for name in headers)
    bin_heads = ''.join(f'<th scope="col" class="binhead" aria-label="{bin_labels[failed]}">'
                       f'<span>{WIDTH[region] - failed} PASS</span>'
                       + ('' if pass_only_headers else f' <span>{failed} FAIL</span>')
                       + '</th>' for failed in failures)
    return (f'<section class="region" id="{region}"><div class="barhead"><h2>{TITLES[region]}</h2>'
            f'<a href="{csv_name}" download>汇总 CSV</a></div><div class="tablewrap"><table aria-label="{TITLES[region]}，各档 die 数">'
            f'<thead><tr><th scope="col">测试项</th>{head}{bin_heads}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
            f'<div class="detail-zone" aria-label="原值与 die 名单">{"".join(details)}</div></section>')


V2_STYLE = """
.region,#wide,#pairs{scroll-margin-top:14px}.region{margin:0 0 22px}.barhead h3,#wide>h2{margin:3px 0 12px}h3{font-size:17px}.jump{display:flex;flex-wrap:wrap;gap:6px 22px;border-bottom:1px solid var(--line);padding:0 0 12px;margin:0 0 12px}.barhead>a{font-size:14px}.parts{display:grid;grid-template-columns:minmax(0,2.16fr) minmax(0,1fr);gap:10px 20px;margin:6px 0;padding-left:10px;border-left:2px solid var(--line)}.parts b{font-size:13px}.parts .raw{margin-top:4px}.original{color:var(--ink)}mark{background:#ffedd3;color:#762f0a}.detail-zone{margin:12px 0 0}.detail-zone .test>summary{padding:6px 4px}.region tbody th{width:27%}.binhead span{display:block;white-space:nowrap}.binhead span:first-child{color:var(--teal)}.binhead span:last-child{color:var(--muted)}.region th,.region td{padding:7px 6px}.region .bin,.region .binhead{text-align:right}.bin[data-fail="0"]{background:#f1f7f4}.region .barhead{align-items:baseline}#wide{border-top:2px solid var(--teal);padding-top:16px}#pairs{border-top:1px solid var(--line);padding-top:12px}.paired-test>ul{padding-left:12px}
@media(max-width:760px){.region tbody tr{grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}.region tbody th{width:auto}.region th,.region td{padding:2px 0}.region .num,.region .bin{text-align:left;white-space:normal}.region .num::before{white-space:normal;font-size:12px;overflow-wrap:anywhere}.region .bin[data-fail="0"]{background:transparent}.parts{grid-template-columns:minmax(0,1fr)}.jump{gap:4px 16px}}
"""


def write_report(rows: list[dict[str, str]], inventory_size: int, inputs: list[Path], output: Path,
                 split_120: bool = False, sequence_unavailable_reason: str | None = None) -> None:
    if not rows:
        raise ValueError("No SCN_CORE_CCD RawCoreRead in the specified ITFs")
    result = classify(rows)
    steps = ordered_yields(rows) if not sequence_unavailable_reason else None
    output.mkdir(parents=True, exist_ok=True)
    write_table(output / "raw_readings.csv", (*RAW_FIELDS, "ReadBits", "PASS", "FAIL"),
                ((*(row[key] for key in RAW_FIELDS), len(row["RawCoreRead"]) - 1,
                  row["RawCoreRead"].count("0"), row["RawCoreRead"].count("1")) for row in rows))
    if split_120:
        write_split_tables(rows, result.regions[WIDE], output)
    views = {region: region_view(result, region, output, pass_only_headers=True) for region in WIDTH}
    dies = {die for tests in result.regions.values() for buckets in tests.values() for die in item_dies(buckets)}
    if steps is not None:
        sequence = sequence_view(steps, output)
    else:
        sequence = ('<section id="sequence"><h2>顺序 yield: N/A</h2>'
                    f'<p>{escape(sequence_unavailable_reason)}</p>'
                    '<p>未计算首次/重复 FAIL、条件及累计 yield；下方逐项和分档 yield 仍有效。</p></section>')
        write_table(output / "sequence_yield.csv", ("Status", "Reason"), [("N/A", sequence_unavailable_reason)])
    html = f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SCN_CORE_CCD | Core PASS / FAIL · V2</title><style>{STYLE}{V2_STYLE}</style></head><body>
<header><div><h1><strong>SCN_CORE_CCD</strong> · Core PASS / FAIL</h1><div class="meta"><span>RawCoreRead · V2</span>
<span><b>{len(dies)} / {inventory_size}</b> 颗 die 有读数</span><span>82 位：<b>{result.read_counts[CORE]:,}</b> 条</span>
<span>完整 120 位：<b>{result.read_counts[WIDE]:,}</b> 条</span></div></div></header><main>
<nav class="jump" aria-label="报告分区"><a href="#sequence">顺序 yield</a><a href="#yield">逐项 yield</a><a href="#core82">82 位读值</a><a href="#wide">G3 完整 120 位</a>
<a href="raw_readings.csv" download>原始读数 CSV</a></nav>
{sequence}{yield_view(result, output)}
<p class="method">从 X 后第一位起，自左向右计位；0 = PASS，1 = FAIL。表头仅显示通过的位数，单元格是对应的 die 数。
按 Lot、Wafer、X、Y 在每档内去重；无读数不计入，未列出的档位为 0 颗。各类 yield = 该类 die 数 / 本测试项有读数 die 数；FAIL 类 yield 是占比，不是通过率。类别可重叠，不要求各类 yield 相加为 100%。</p>{views[CORE]}{views[WIDE]}
<footer class="method">源 ITF：{' · '.join(escape(path.name) for path in inputs)}</footer>
</main><script>{DISCLOSURE}</script></body></html>'''
    (output / "core_pass_report.html").write_text(html, encoding="utf-8")
    print(f"V2: {result.read_counts[CORE]} standalone 82-bit and {result.read_counts[WIDE]} full 120-bit readings; {len(dies)} measured dies.")
