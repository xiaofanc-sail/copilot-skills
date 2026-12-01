from collections import defaultdict
from dataclasses import dataclass
from html import escape
from pathlib import Path

from .extract import write_table
from .one_count_report import Die, count_with_yield, member_list, yield_percent


def stage(group: str, method: str, *targets: str) -> tuple[str, tuple[str, ...]]:
    name = f"{group} {targets[0]} {method}" if group == "G1" else f"{group} {method}"
    mode = "VMIN" if method == "ATSPEED" else "SCBD"
    return name, tuple(f"{method}_{group}_{mode}_K_BEGIN_N_X_NOM_X_{target}" for target in targets)


SELFTEST = "MISR_CORE_SCBD_K_BEGIN_N_X_NOM_X_SELFTEST"
STAGES = (
    *(stage("G2", method, "CPW") for method in ("CHAIN", "STUCKAT", "ATSPEED")),
    *(stage("G3", method, "CT4_CPW", "CH") for method in ("CHAIN", "STUCKAT")),
    *(stage("G1", method, target) for target in ("CPW", "CORE", "CACHE") for method in ("CHAIN", "STUCKAT")),
)
ITEM_ORDER = {item: index for index, item in enumerate((SELFTEST, *(item for _, items in STAGES for item in items)))}


@dataclass
class StepYield:
    name: str
    items: tuple[str, ...]
    first: set[Die]
    repeat: set[Die]
    entering: int
    decided: int
    survivors: set[Die]
    unknown: set[Die]
    missing: dict[str, set[Die]]
    measured: int


def ordered_yields(rows: list[dict[str, str]]) -> list[StepYield]:
    measured: dict[str, set[Die]] = defaultdict(set)
    failed: dict[str, set[Die]] = defaultdict(set)
    last_rank: dict[Die, int] = {}
    for row in rows:
        item = row["TestItem"]
        if item == SELFTEST:
            continue
        die = (row["Lot"], row["Wafer"], row["DieX"], row["DieY"])
        if item not in ITEM_ORDER or ITEM_ORDER[item] < last_rank.get(die, -1):
            raise ValueError(f"{row['SourceITF']}:{row['TestLine']}: unexpected test or order for {die}: {item}")
        last_rank[die] = ITEM_ORDER[item]
        measured[item].add(die)
        if "1" in row["RawCoreRead"]:
            failed[item].add(die)

    cohort = set(last_rank)
    survivors = cohort
    ever_failed: set[Die] = set()
    steps = []
    for name, items in STAGES:
        step_failed = set.union(*(failed[item] for item in items))
        step_passed = set.intersection(*(measured[item] for item in items)) - step_failed
        first, repeat = step_failed - ever_failed, step_failed & ever_failed
        entering = len(survivors)
        decided = len(survivors & (step_passed | step_failed))
        survivors = survivors & step_passed
        ever_failed.update(step_failed)
        missing = {item: cohort - measured[item] for item in items if measured[item] != cohort}
        steps.append(StepYield(name, items, first, repeat, entering, decided, survivors,
                               cohort - ever_failed - survivors, missing,
                               len(set.union(*(measured[item] for item in items)))))
    return steps


def rate(passed: int, denominator: int) -> str:
    return f"{passed / denominator:.2%}" if denominator else ""


def sequence_view(steps: list[StepYield], output: Path) -> str:
    cohort = steps[0].entering
    final = steps[-1]
    failures = sum(len(step.first) for step in steps)
    repeated = len(set.union(*(step.repeat for step in steps)))
    labels = ("测试顺序", "有读数 die", "本步 FAIL", "首次 FAIL", "此前已 FAIL", "条件 yield", "累计全 PASS", "累计 yield", "累计待判定")
    records, table, lists, notes = [], [], [], []
    for index, step in enumerate(steps, 1):
        name = escape(step.name)
        subtotal = len(step.first) + len(step.repeat)
        passed = len(step.survivors)
        conditional, cumulative = rate(passed, step.decided), rate(passed, cohort)
        cells = [f'<th scope="row">{index:02d} · {name}</th>',
                 f'<td class="num" data-label="有读数 die">{step.measured}</td>',
                 f'<td class="num" data-label="本步 FAIL">{count_with_yield(subtotal, step.measured)}</td>']
        groups = []
        for suffix, label, dies in (("first", labels[3], step.first), ("repeat", labels[4], step.repeat)):
            target = f"seq-{index}-{suffix}"
            count = count_with_yield(len(dies), step.measured)
            if dies:
                count = f'<a href="#{target}" aria-label="{name}，{label}，{count} 颗 die">{count}</a>'
                groups.append(f'<details class="bucket" id="{target}"><summary>{label} · {count_with_yield(len(dies), step.measured)} 颗</summary>'
                              f'{member_list(dies, True, step.measured)}</details>')
            cells.append(f'<td class="num" data-label="{label}">{count}</td>')
        ratios = (f'{conditional or "N/A"} <small>({passed}/{step.decided})</small>', passed, cumulative or "N/A", len(step.unknown))
        cells.extend(f'<td class="num" data-label="{label}">{value}</td>' for label, value in zip(labels[5:], ratios))
        table.append(f'<tr data-step="{index}">{"".join(cells)}</tr>')
        if groups:
            lists.append(f'<details class="test"><summary>{index:02d} · {name}<small>FAIL 名单</small></summary>'
                         f'<div class="buckets">{"".join(groups)}</div></details>')
        for item, absent in step.missing.items():
            sibling_failed = len(absent & (step.first | step.repeat))
            notes.append(f'<p class="method"><code>{escape(item)}</code>：{len(absent)} 颗无读数；'
                         f'其中 {sibling_failed} 颗在本步其他子项已 FAIL。缺测不算 PASS。</p>')
        records.append((index, step.name, ";".join(step.items), cohort, step.entering, step.decided, step.measured,
                        subtotal, yield_percent(subtotal, step.measured),
                        len(step.first), yield_percent(len(step.first), step.measured),
                        len(step.repeat), yield_percent(len(step.repeat), step.measured),
                        passed, conditional, cumulative, len(step.unknown)))
    write_table(output / "sequence_yield.csv", (
        "Step", "Stage", "TestItems", "CohortDies", "EnteringAllPassDies", "EnteringWithDecision", "StageMeasuredDies",
        "StageFailDies", "StageFailYieldPercent", "FirstFailDies", "FirstFailYieldPercent",
        "PreviouslyFailedDies", "PreviouslyFailedYieldPercent", "CumulativeAllPassDies", "ConditionalYield", "CumulativeYield",
        "CumulativeUnknownDies"), records)
    heads = ''.join(f'<th scope="col">{label}</th>' for label in labels)
    return (f'<section class="region" id="sequence"><div class="barhead"><h2>11 步顺序 yield</h2>'
            '<a href="sequence_yield.csv" download>顺序 yield CSV</a></div>'
            f'<p class="outcome"><b>{len(final.survivors)}/{cohort} · {rate(len(final.survivors), cohort) or "N/A"}</b> 全程全 PASS。'
            f'{failures} 颗至少 FAIL 一步，其中 {failures - repeated} 颗只 FAIL 一步，{repeated} 颗在多步 FAIL。</p>'
            '<p class="method">条件 yield 只看此前全 PASS 且本步可判定的 die；累计 yield 以起始队列为分母。'
            '本步、首次及此前已 FAIL 数后的百分比，以本阶段至少一个子项有读数的唯一 die 数为分母。'
            'G3 CHAIN、STUCKAT 各含 CT4_CPW（完整 120 位）和 CH（独立 82 位）两个子项，任一子项含 1 即本步 FAIL，同一 die 只计一次。'
            'MISR 是预检，不占这 11 步。</p>'
            f'<div class="tablewrap"><table aria-label="按测试顺序统计首次与重复 FAIL"><thead><tr>{heads}</tr></thead>'
            f'<tbody>{"".join(table)}</tbody></table></div>{"".join(notes)}<div class="detail-zone">{"".join(lists)}</div></section>')