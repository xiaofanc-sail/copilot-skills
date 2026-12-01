import argparse
import csv
import json
import re
from collections import Counter
from html import escape
from pathlib import Path

from scn_rawcoreread.core_pass_report import CORE, V2_STYLE, CoreReport, region_view
from scn_rawcoreread.extract import write_table
from scn_rawcoreread.one_count_report import (
    DISCLOSURE, STYLE, group_readings, yield_percent,
)


IDENTITY = ("Lot", "Wafer", "DieX", "DieY")
PAIRS = tuple(
    (f"{method}: {left_group}_{left_target} OR {right_group}_{right_target}",
     f"{method}_{left_group}_SCBD_K_BEGIN_N_X_NOM_X_{left_target}",
     f"{method}_{right_group}_SCBD_K_BEGIN_N_X_NOM_X_{right_target}")
    for method in ("CHAIN", "STUCKAT")
    for left_group, left_target, right_group, right_target in
    (("G1", "CPW", "G1", "CORE"), ("G1", "CACHE", "G3", "CH"))
)
COMBINED_PAIRS = (
    ("CHAIN OR STUCKAT: G1_CPW OR G1_CORE", PAIRS[0][0], PAIRS[2][0]),
    ("CHAIN OR STUCKAT: G1_CACHE OR G3_CH", PAIRS[1][0], PAIRS[3][0]),
)
GROUPS = PAIRS + COMBINED_PAIRS
REFERENCE_ITEMS = tuple(
    f"{method}_{group}_SCBD_K_BEGIN_N_X_NOM_X_{target}"
    for group, target in (("G3", "CH"), ("G1", "CPW"), ("G1", "CORE"), ("G1", "CACHE"))
    for method in ("CHAIN", "STUCKAT")
)
EVIDENCE_FIELDS = ("RawCoreRead", "SourceITF", "TestLine", "ValueLine", "TestStart", "DieVisit")


def load(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def identity(row):
    key = tuple(row[field] for field in IDENTITY)
    if not all(key):
        raise ValueError(f"Incomplete die identity: {key}")
    return key


def bitwise_or(left, right):
    if not re.fullmatch(r"X[01]{82}", left) or not re.fullmatch(r"X[01]{82}", right):
        raise ValueError("Both inputs must be X followed by exactly 82 binary bits")
    return "X" + "".join("1" if "1" in (left_bit, right_bit) else "0"
                         for left_bit, right_bit in zip(left[1:], right[1:]))


def merge(inventory, readings):
    dies = [identity(row) for row in inventory]
    if len(dies) != len(set(dies)):
        raise ValueError("Duplicate inventory die")
    die_set = set(dies)
    selected_items = {item for _, left, right in PAIRS for item in (left, right)}
    indexed = {}
    for row in readings:
        if row["TestItem"] not in selected_items:
            continue
        key = (identity(row), row["TestItem"])
        if key[0] not in die_set or key in indexed:
            raise ValueError(f"Unknown die or ambiguous repeated input: {key}")
        bitwise_or(row["RawCoreRead"], row["RawCoreRead"])
        indexed[key] = row
    evidence, merged = [], []
    for group, left_item, right_item in GROUPS:
        for die in dies:
            left = indexed.get((die, left_item))
            right = indexed.get((die, right_item))
            status = "Complete" if left and right else "MissingBoth" if not left and not right else "MissingLeft" if not left else "MissingRight"
            result = ""
            if status == "Complete":
                for field in ("SourceITF", "TestStart", "DieVisit"):
                    if not left.get(field) or left[field] != right.get(field):
                        raise ValueError(f"Inputs from unverified or different visits: {die}, {group}, {field}")
                result = bitwise_or(left["RawCoreRead"], right["RawCoreRead"])
                merged.append(dict(zip(IDENTITY, die), TestItem=group, RawCoreRead=result))
                indexed[die, group] = dict(zip(IDENTITY, die), TestItem=group, RawCoreRead=result,
                                          SourceITF=left["SourceITF"], TestStart=left["TestStart"],
                                          DieVisit=left["DieVisit"], TestLine="", ValueLine="")
            record = dict(zip(IDENTITY, die), Group=group, LeftTestItem=left_item,
                          RightTestItem=right_item, Status=status, MergedRawCoreRead=result,
                          OneCount=result.count("1") if result else "")
            for prefix, row in (("Left", left), ("Right", right)):
                record.update({prefix + field: row.get(field, "") if row else "" for field in EVIDENCE_FIELDS})
            evidence.append(record)
    return evidence, merged


def write_dicts(path, fields, rows):
    write_table(path, fields, ([row[field] for field in fields] for row in rows))


def format_csv_yields(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        fields = reader.fieldnames
        rows = list(reader)
    for row in rows:
        for field in fields:
            if field.endswith("YieldPercent") and row[field]:
                row[field] = f'{float(row[field].removesuffix("%")):.2f}%'
    write_dicts(path, fields, rows)


def run(source, output):
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError(f"Output must be new or empty: {output}")
    inventory = load(source / "die_summary.csv")
    readings = load(source / "die_readings.csv")
    evidence, merged = merge(inventory, readings)
    output.mkdir(parents=True, exist_ok=True)
    evidence_fields = (*IDENTITY, "Group", "LeftTestItem", "RightTestItem", "Status",
                       "MergedRawCoreRead", "OneCount",
                       *(prefix + field for prefix in ("Left", "Right") for field in EVIDENCE_FIELDS))
    write_dicts(output / "per_die_or.csv", evidence_fields, evidence)
    summaries, distributions = [], []
    for group, _, _ in GROUPS:
        records = [row for row in evidence if row["Group"] == group]
        statuses = Counter(row["Status"] for row in records)
        counts = Counter(row["OneCount"] for row in records if row["Status"] == "Complete")
        total = statuses["Complete"]
        summaries.append((group, len(records), total, statuses["MissingLeft"], statuses["MissingRight"], statuses["MissingBoth"]))
        distributions.extend((group, ones, counts[ones], yield_percent(counts[ones], total), total)
                             for ones in range(83))
    write_table(output / "pair_summary.csv", ("Group", "InventoryDies", "PairedDies", "MissingLeft", "MissingRight", "MissingBoth"), summaries)
    write_table(output / "one_count_distribution.csv", ("Group", "OneCount", "Dies", "YieldPercent", "PairedDies"), distributions)
    format_csv_yields(output / "one_count_distribution.csv")
    source_info = {"input_directory": str(source), "lots": sorted({row["Lot"] for row in inventory}),
                   "die_identity": list(IDENTITY), "pairs": GROUPS, "derived_groups": COMBINED_PAIRS,
                   "derived_evidence": "Derived inputs reference the original group rows in per_die_or.csv; line numbers are blank for computed strings",
                   "alignment": "Same left-to-right bit index after X; no bit remapping",
                   "denominator": "Distinct dies with both inputs in the same visit", "missing_policy": "Excluded, never zero-filled"}
    (output / "provenance.json").write_text(json.dumps(source_info, indent=2), encoding="utf-8")
    write_html(output, inventory, merged, summaries, source_info["lots"], readings)
    print(json.dumps({"report": str(output / "or_distribution.html"), "groups": summaries}, indent=2))


def write_html(output, inventory, merged, summaries, lots, reference_readings=()):
    references = [row for item in REFERENCE_ITEMS for row in reference_readings if row["TestItem"] == item]
    for row in references:
        bitwise_or(row["RawCoreRead"], row["RawCoreRead"])
    grouped, _ = group_readings([*merged, *references])
    reference_note = ""
    reference_link = ""
    if references:
        write_dicts(output / "reference_readings.csv", tuple(references[0]), references)
        reference_link = '<a href="reference_readings.csv" download>原始对照读数 CSV</a>'
        reference_note = ('<p class="method">OR 行之后追加 G3 CH 和 G1 CPW、CORE、CACHE 的 CHAIN/STUCKAT 原始对照行。'
                          '这些行未经 OR 运算，原串种数、die 数和百分比与 Core 报告一致；其分母为各原始测试项有读数的唯一 die 数。</p>')
    result = CoreReport()
    result.regions[CORE] = grouped
    distribution = region_view(result, CORE, output, pass_only_headers=True)
    if grouped:
        format_csv_yields(output / "core82_summary.csv")
    labels = ("总 die", "有效配对", "缺左输入", "缺右输入", "两项均缺测")
    summary_rows = "".join('<tr><th>' + escape(row[0]) + '</th>' + ''.join(
        f'<td class="num" data-label="{label}">{count}</td>' for label, count in zip(labels, row[1:])) + '</tr>'
        for row in summaries)
    lots = escape(" + ".join(lots))
    html = f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{lots} | 82 位 OR 合并分布</title><style>{STYLE}{V2_STYLE}</style></head><body>
<header><div><h1><strong>SCN_CORE_CCD</strong> · OR 合并 PASS / FAIL</h1><p>{lots}</p>
<div class="meta"><span><b>{len({identity(row) for row in merged})} / {len(inventory)}</b> 颗 die 至少一组合并有读数</span>
<span>82 位合并结果：<b>{len(merged)}</b> 条</span></div></div></header>
<main><nav class="jump"><a href="#core82">82 位合并读值</a><a href="#coverage">配对与缺测</a>
<a href="per_die_or.csv" download>逐 die 合并证据 CSV</a><a href="one_count_distribution.csv" download>OR 完整分布 CSV</a>{reference_link}<a href="provenance.json">数据来源</a></nav>
<p class="method">从 X 后第一位起，自左向右计位；0 = PASS，1 = FAIL。表头仅显示通过的位数，单元格是对应的 die 数。
按 Lot、Wafer、X、Y 在每档内去重；无读数不计入，未列出的档位为 0 颗。各类 yield = 该类 die 数 / 本行测试项或合并组有读数 die 数；FAIL 类 yield 是占比，不是通过率。</p>
<p class="method">前四行分别保留 CHAIN、STUCKAT 的两项逐位 OR 结果；第 5、6 行再将相同配对的 CHAIN 与 STUCKAT 结果逐位 OR，等价于四条原始位串取 OR。
仅合并同一 die、同一次访问的读数，不推定硬件位重映射。有读数 die 指该组全部输入均完整的唯一 die，缺任一输入不补零；每颗 die 在每个合并组只属于一个档位，舍入前各档占比合计为 100%。</p>
<p class="method">第 5、6 组的逐 die 证据引用前四组的计算结果；计算位串没有源行号，可按输入组名追溯至前四组中的原始文件和行号。</p>
{reference_note}
{distribution}
<section class="region" id="coverage"><div class="barhead"><h2>配对与缺测</h2><a href="pair_summary.csv" download>配对汇总 CSV</a></div>
<div class="tablewrap"><table><thead><tr><th>合并组</th><th>总 die</th><th>有效配对</th><th>缺左输入</th><th>缺右输入</th><th>两项均缺测</th></tr></thead><tbody>{summary_rows}</tbody></table></div></section>
</main><script>{DISCLOSURE}</script></body></html>'''
    (output / "or_distribution.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Pair per-die 82-bit RawCoreRead values by positional OR")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    run(arguments.source.resolve(), arguments.output.resolve())