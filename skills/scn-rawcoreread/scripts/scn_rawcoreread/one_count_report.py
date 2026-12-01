import re
from collections.abc import Iterable
from html import escape
from itertools import groupby
from pathlib import Path

from .extract import write_table


Die = tuple[str, str, str, str]
Values = dict[str, set[Die]]
Buckets = dict[int, Values]
Report = dict[str, Buckets]


def group_readings(rows: Iterable[dict[str, str]]) -> tuple[Report, int]:
    report: Report = {}
    readings = 0
    for row in rows:
        item, raw = row["TestItem"], row["RawCoreRead"]
        die = (row["Lot"], row["Wafer"], row["DieX"], row["DieY"])
        if not item or not all(die) or not re.fullmatch(r"X[01]+", raw):
            raise ValueError(f"Invalid test, die identity or RawCoreRead at input row {readings + 2}")
        count = raw.count("1")
        values = report.setdefault(item, {}).setdefault(count, {})
        values.setdefault(raw, set()).add(die)
        readings += 1
    return report, readings


def bucket_dies(values: Values) -> set[Die]:
    return {die for members in values.values() for die in members}


def item_dies(buckets: Buckets) -> set[Die]:
    return {die for values in buckets.values() for die in bucket_dies(values)}


def distinct_values(buckets: Buckets) -> int:
    return sum(len(values) for values in buckets.values())


def yield_percent(count: int, measured: int):
    return 100 * count / measured if measured else ""


def count_with_yield(count: int, measured: int) -> str:
    percentage = f"{yield_percent(count, measured):.2f}%" if measured else "N/A"
    return f"{count} ({percentage})"


def write_summary(path: Path, report: Report) -> None:
    counts = sorted({count for buckets in report.values() for count in buckets})
    header = ("TestItem", "DistinctValues", "DiesWithReadings",
              *(column for count in counts for column in (f"DiesWith_{count}_Ones", f"DiesWith_{count}_OnesYieldPercent")))
    rows = ((item, distinct_values(buckets), len(item_dies(buckets)),
             *(value for count in counts for value in
               (len(bucket_dies(buckets.get(count, {}))),
                yield_percent(len(bucket_dies(buckets.get(count, {}))), len(item_dies(buckets))))))
            for item, buckets in report.items())
    write_table(path, header, rows)


STYLE = """
:root{color-scheme:light;--ink:#202d31;--muted:#506168;--line:#d3dfdf;--teal:#126b59;--link:#165c86;--gold:#885315}
*{box-sizing:border-box}body{margin:0;background:#fff;color:var(--ink);font:15px/1.55 'Microsoft YaHei UI','PingFang SC','Noto Sans CJK SC',sans-serif;letter-spacing:0}
main,header>div{max-width:1440px;margin:auto;padding:22px 32px}header{border-top:4px solid var(--teal);border-bottom:1px solid var(--line);background:linear-gradient(110deg,#f0f7f4,#f7f9fb 75%)}
h1{font-size:29px;line-height:1.25;margin:0 0 8px}h1 strong{color:var(--teal)}h2{margin:0 0 12px;font-size:20px}p{margin:6px 0}.meta,small,.method{color:var(--muted)}.meta{display:flex;flex-wrap:wrap;gap:4px 24px;font-size:14px}.meta b{color:var(--ink)}
a{color:var(--link);text-underline-offset:3px}summary,a{touch-action:manipulation}a:focus-visible,summary:focus-visible{outline:2px solid var(--link);outline-offset:2px}.barhead{display:flex;align-items:baseline;justify-content:space-between;flex-wrap:wrap;gap:0 14px}.barhead nav{display:flex;gap:16px;font-size:14px}
.method{font-size:13px;margin:0 0 10px}code,.coords,.num,.pair{font-family:Consolas,'Cascadia Mono',monospace;font-variant-numeric:tabular-nums}code{font-size:.96em}.tablewrap{max-width:100%;overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:8px 10px;border-bottom:1px solid var(--line);text-align:right}thead th{font-weight:600;background:#edf3f3;white-space:nowrap}tbody tr:hover{background:#f5f9fa}th:first-child,th:last-child,tbody th,td:last-child{text-align:left}tbody th{font-weight:500;width:38%;overflow-wrap:anywhere}.testlink{color:var(--ink);text-decoration:none}.testlink:hover{text-decoration:underline}.num{white-space:nowrap}.zero{color:var(--teal)}meter{display:block;width:42px;height:5px;margin:3px 0 0 auto;border:0;background:#e1e8e6;appearance:none}meter::-webkit-meter-bar{height:5px;border:0;background:#e1e8e6;border-radius:0}meter::-webkit-meter-optimum-value{background:var(--teal)}meter::-moz-meter-bar{background:var(--teal)}
.pair{display:inline-block;white-space:nowrap;margin-right:10px;color:var(--gold)}.empty{color:var(--muted)}#by-test{margin-top:28px}.test{border-top:1px solid var(--line);scroll-margin-top:12px}.test:last-child{border-bottom:1px solid var(--line)}summary{cursor:pointer;overflow-wrap:anywhere}summary::marker{color:var(--teal)}.test>summary{padding:12px 4px;font-weight:600}.test summary small{font-weight:400;margin-left:10px}.buckets{margin:0 0 16px 16px;border-left:2px solid var(--line);padding-left:16px}.bucket{scroll-margin-top:12px;border-top:1px dotted var(--line)}.bucket>summary{padding:7px 0}.bucket>summary b{color:var(--link)}.values{list-style:none;margin:0;padding:0}.value{padding:10px 0;border-top:1px solid #e7eded}.raw{display:block;color:#233a4a;overflow-wrap:anywhere;word-break:break-all;line-height:1.4}.members{font-size:13px}.members>summary{color:var(--teal);padding:4px 0}.wafer{padding:4px 0 4px 12px;border-left:2px solid #dce7e2;margin:3px 0}.wafer strong{font-weight:600}.coords{display:flex;flex-wrap:wrap;gap:2px 12px;list-style:none;padding:0;margin:2px 0}.coords li{white-space:nowrap}.back{font-size:13px}
@media(max-width:760px){main,header>div{padding:16px}h1{font-size:23px}.tablewrap{overflow:visible}table,tbody{display:block}thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}tbody tr{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px 3px;padding:10px 0;border-top:1px solid var(--line)}tbody th,td{display:block;border:0;text-align:left;padding:0}tbody th{width:auto;grid-column:1/-1}.num::before,td.higher::before{content:attr(data-label);display:block;color:var(--muted);font:12px/1.5 'Microsoft YaHei UI',sans-serif}td.higher{grid-column:1/-1}.higher::before{display:inline!important;margin-right:8px}meter{margin-left:0}.buckets{margin-left:3px;padding-left:9px}.test summary small{display:block;margin-left:17px}}
"""

DISCLOSURE = """
function reveal(id) {
  const target = document.getElementById(id);
  if (!(target instanceof HTMLDetailsElement)) return;
  for (let node = target; node; node = node.parentElement?.closest('details')) node.open = true;
  target.scrollIntoView({block: 'start'});
}
document.addEventListener('click', event => {
  const link = event.target.closest('a[href^="#"]');
  if (link) reveal(link.hash.slice(1));
});
window.addEventListener('hashchange', () => reveal(location.hash.slice(1)));
reveal(location.hash.slice(1));
"""


def member_list(dies: set[Die], expanded: bool, measured: int | None = None) -> str:
    ordered = sorted(dies, key=lambda die: (die[0], die[1], int(die[2]), int(die[3])))
    label = count_with_yield(len(dies), measured) if measured is not None else str(len(dies))
    parts = [f'<details class="members"{" open" if expanded else ""}><summary>die 名单 · {label} 颗</summary>']
    for (lot, wafer), group in groupby(ordered, key=lambda die: die[:2]):
        coords = [f'<li>({escape(die_x)}, {escape(die_y)})</li>' for _, _, die_x, die_y in group]
        parts.append(f'<div class="wafer" data-lot="{escape(lot)}" data-wafer="{escape(wafer)}">'
                     f'Lot <strong>{escape(lot)}</strong> · Wafer <strong>{escape(wafer)}</strong> · {len(coords)} 颗'
                     f'<ul class="coords">{"".join(coords)}</ul></div>')
    return "".join(parts) + '</details>'


def count_label(count: int) -> str:
    return f"{count} 个 1" if count else "全 0"


def test_details(test_id: str, item: str, buckets: Buckets) -> str:
    measured = len(item_dies(buckets))
    parts = [f'<details class="test" id="{test_id}"><summary><code>{escape(item)}</code>'
             f'<small>{distinct_values(buckets)} 种原值 · {len(item_dies(buckets))} 颗 die</small></summary><div class="buckets">']
    for count, values in sorted(buckets.items()):
        parts.append(f'<details class="bucket" id="{test_id}-n{count}" data-ones="{count}"><summary><b>{count_label(count)}</b>'
                     f'<small>{len(values)} 种原值 · {count_with_yield(len(bucket_dies(values)), measured)} 颗 die</small></summary><ul class="values">')
        for raw, dies in sorted(values.items(), key=lambda entry: (-len(entry[1]), entry[0])):
            parts.append(f'<li class="value"><code class="raw">{escape(raw)}</code>{member_list(dies, count != 0, measured)}</li>')
        parts.append('</ul></details>')
    return "".join(parts) + '<a class="back" href="#overview">返回总表</a></div></details>'


def overview_row(test_id: str, item: str, buckets: Buckets) -> str:
    total = len(item_dies(buckets))
    title = escape(item).replace("_", "_<wbr>")
    parts = [f'<tr><th scope="row"><a class="testlink" href="#{test_id}"><code>{title}</code></a></th>'
             f'<td class="num" data-label="原值种数">{distinct_values(buckets)}</td>'
             f'<td class="num" data-label="有读数 die">{total}</td>']
    for count in range(3):
        size = len(bucket_dies(buckets.get(count, {})))
        label = count_label(count)
        entry = (f'<a href="#{test_id}-n{count}" aria-label="{escape(item)}，{label}，{size} 颗 die">{count_with_yield(size, total)}</a>'
             if size else f'<span class="empty">{count_with_yield(0, total)}</span>')
        meter = (f'<meter min="0" max="{total}" value="{size}" aria-label="全 0 die 占比"></meter>' if count == 0 else '')
        parts.append(f'<td class="num" data-label="{label}">{entry}{meter}</td>')
    higher = [f'<a class="pair" href="#{test_id}-n{count}" aria-label="{count_label(count)}，{len(bucket_dies(values))} 颗 die">'
              f'{count}:{count_with_yield(len(bucket_dies(values)), total)}</a>' for count, values in sorted(buckets.items()) if count >= 3]
    parts.append('<td class="higher" data-label="其他（1 的个数 : die 数）">' + (" ".join(higher) or '<span class="empty">无</span>') + '</td></tr>')
    return "".join(parts)


def render(report: Report, readings: int) -> str:
    total_dies = len({die for buckets in report.values() for die in item_dies(buckets)})
    raw_count = len({raw for buckets in report.values() for values in buckets.values() for raw in values})
    rows, sections = [], []
    for index, (item, buckets) in enumerate(report.items(), 1):
        test_id = f"t{index}"
        rows.append(overview_row(test_id, item, buckets))
        sections.append(test_details(test_id, item, buckets))
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SCN_CORE_CCD | RawCoreRead 读值分布</title><style>{STYLE}</style></head><body>
<header><div><h1><strong>SCN_CORE_CCD</strong> · RawCoreRead 读值分布</h1>
<div class="meta"><span><b>{len(report)}</b> 个测试项</span><span><b>{total_dies}</b> 颗有读数的 die</span>
<span><b>{readings:,}</b> 条读数</span><span><b>{raw_count}</b> 种原值（跨项去重）</span></div></div></header>
<main><section aria-labelledby="overview"><div class="barhead"><h2 id="overview">测试项总表</h2><nav aria-label="数据文件">
<a href="one_count_summary.csv" download>汇总 CSV</a><a href="die_readings.csv" download>逐条明细 CSV</a></nav></div>
<p class="method">全 0 指前缀 X 之后全部为 0。按 Lot、Wafer、X、Y 识别 die，每个分组内去重；无读数不计入。各类 yield = 该类 die 数 / 本测试项有读数 die 数；FAIL 类 yield 是占比，不是通过率。重复读数可使类别重叠，各类 yield 不保证相加为 100%。</p>
<div class="tablewrap"><table aria-label="每项的不同原值种数及按 1 的个数分组的 die 数"><thead><tr>
<th scope="col">测试项</th><th scope="col">原值种数</th><th scope="col">有读数 die</th><th class="zero" scope="col">全 0</th>
<th scope="col">1 个 1</th><th scope="col">2 个 1</th><th scope="col">其他（1 的个数 : die 数）</th>
</tr></thead><tbody>{''.join(rows)}</tbody></table></div></section>
<section id="by-test" aria-labelledby="detail-title"><h2 id="detail-title">原始串与 die 名单</h2>{''.join(sections)}</section>
</main><script>{DISCLOSURE}</script></body></html>'''


def write_report(rows: list[dict[str, str]], output: Path) -> None:
    report, readings = group_readings(rows)
    write_summary(output / "one_count_summary.csv", report)
    (output / "one_count_report.html").write_text(render(report, readings), encoding="utf-8")