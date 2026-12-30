"""河北省按病种分值（DIP）付费病种目录库（2026版）独立分组引擎。

规则快照来源：data/hebei_dip_rules.json（由 scripts/export_hb_dip_rules.py 导出）。
完全独立于国家 DIP 3.0 与各省 DRG 模块；按河北省工作表顺序与新规则执行：
排除表（七/八）→ 先期分组（一）→ 诊断辅助细分（二～四）→ 并项（五）→ 基础规则（五）
→ 综合病种兜底（六，含 CP01-CP22 保守治疗组）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RULES_PATH = ROOT / "data" / "hebei_dip_rules.json"

SECTION_LABEL = {
    "xq": "先期分组",
    "fz_burn": "诊断辅助细分 · 烧伤",
    "fz_tumor": "诊断辅助细分 · 肿瘤",
    "fz_tb": "诊断辅助细分 · 结核",
    "bx": "并项规则",
    "jc": "基础规则",
    "comprehensive": "综合病种",
}

CP_RANGES = [
    ("CP01", "A00", "B99"), ("CP02", "C00", "D48"), ("CP03", "D50", "D89"),
    ("CP04", "E00", "E90"), ("CP05", "F00", "F99"), ("CP06", "G00", "G99"),
    ("CP07", "H00", "H59"), ("CP08", "H60", "H95"), ("CP09", "I00", "I99"),
    ("CP10", "J00", "J99"), ("CP11", "K00", "K93"), ("CP12", "L00", "L99"),
    ("CP13", "M00", "M99"), ("CP14", "N00", "N99"), ("CP15", "O00", "O99"),
    ("CP16", "P00", "P96"), ("CP17", "Q00", "Q99"), ("CP18", "R00", "R99"),
    ("CP19", "S00", "T98"), ("CP20", "U00", "U99"), ("CP21", "V01", "Y98"),
    ("CP22", "Z00", "Z99"),
]


def load_rules() -> dict:
    with RULES_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def norm(value) -> str:
    return re.sub(r"\s+", "", str(value or "").strip().upper())


def diagnosis_atom_matches(code: str, atom: str) -> bool:
    value, pattern = norm(code), norm(atom)
    if not value or not pattern:
        return False
    if pattern == "所有诊断":
        return True
    span = re.fullmatch(r"([A-Z][0-9]{2})-([A-Z][0-9]{2})", pattern)
    if span:
        cat = re.match(r"^[A-Z][0-9]{2}", value)
        return bool(cat and span[1] <= cat[0] <= span[2])
    if len(pattern) <= 5:
        return value == pattern or value.startswith(pattern + ".") or ("." in pattern and value.startswith(pattern))
    return value == pattern


def diagnosis_matches(code: str, expression: str) -> bool:
    pattern = norm(expression)
    return bool(pattern and any(
        all(diagnosis_atom_matches(code, atom) for atom in group.split("+"))
        for group in pattern.split("|")
    ))


def diagnosis_specificity(expression: str) -> int:
    value = norm(expression)
    if value == "所有诊断":
        return 0
    if "-" in value:
        return 1
    return min(10, max(map(len, value.split("|")), default=0))


def operation_matches(expression: str, codes: list[str]) -> bool:
    value = norm(expression)
    code_set = set(map(norm, codes))
    return bool(value and any(
        all(part in code_set for part in group.split("+"))
        for group in value.split("|")
    ))


def main_operation_matches(expression: str, main: str, all_codes: list[str]) -> bool:
    value, main = norm(expression), norm(main)
    if not value or not main:
        return False
    code_set = set(map(norm, all_codes))
    return any(
        (parts := group.split("+"))[0] == main and all(part in code_set for part in parts)
        for group in value.split("|")
    )


def count_requirements(expression: str) -> int:
    return max((len(group.split("+")) for group in norm(expression).split("|") if group), default=0)


def matched_operation_count(expression: str, codes: list[str], main: str | None = None) -> int:
    code_set = set(map(norm, codes))
    main = norm(main) if main is not None else None
    counts = []
    for group in norm(expression).split("|"):
        parts = group.split("+") if group else []
        if parts and all(part in code_set for part in parts) and (main is None or parts[0] == main):
            counts.append(len(parts))
    return max(counts, default=0)


def condition_count(*diagnosis_rules: str, operations=(), extra: int = 0) -> int:
    dx_cnt = sum(bool(norm(r) and norm(r) != "所有诊断") for r in diagnosis_rules)
    return dx_cnt + sum(matched_operation_count(expr, codes, main) for expr, codes, main in operations) + extra


def tie_score(diagnosis: str = "", main_operation: str = "", related_operation: str = "", *,
              main_weight: int = 0, related_weight: int = 0, main_bonus: int = 0, related_bonus: int = 0) -> int:
    return (
        100 + diagnosis_specificity(diagnosis)
        + count_requirements(main_operation) * main_weight
        + count_requirements(related_operation) * related_weight
        + (main_bonus if norm(main_operation) else 0)
        + (related_bonus if norm(related_operation) else 0)
    )


def _optional_number(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _kind_rank(kind: str) -> int:
    # 同条件数与同分时优先更具体的国家/本地核心，其次笼统核心。
    if kind == "国家核心":
        return 0
    if kind == "本地核心":
        return 1
    if kind == "本地核心-新技术":
        return 2
    return 3


def candidate_rank(hit: dict):
    return (-hit["conditionCount"], -hit["score"], _kind_rank(hit.get("diseaseKind", "")), int(hit["number"]))


def best(candidates: list[dict]):
    return min(candidates, key=candidate_rank) if candidates else None


def make_hit(section: str, item: dict, name: str, dx_rule: str, op_rule: str,
             aux_rule: str = "", score: int = 0, conditions: int = 0, key: str = "") -> dict:
    # 严格按 Excel 前两列「分类-序号」原文拼接；原表病种编码单独保留在 diseaseCode。
    cat = item.get("category") or ("综合" if section == "comprehensive" else SECTION_LABEL[section])
    return {
        "key": key or f"{cat}-{item['number']}",
        "diseaseCode": item.get("code", ""),
        "category": cat,
        "number": item["number"],
        "section": section,
        "sectionLabel": SECTION_LABEL[section],
        "row": item["row"],
        "name": name,
        "diagnosisRule": dx_rule,
        "operationRule": op_rule,
        "auxiliaryRule": aux_rule,
        "diseaseKind": item.get("kind", ""),
        "grassrootsLabel": item.get("grassroots", ""),
        "score": score,
        "conditionCount": conditions,
    }


def _cp_chapter(principal: str) -> str | None:
    cat = re.match(r"^[A-Z][0-9]{2}", norm(principal))
    if not cat:
        return None
    head = cat[0]
    for cp, lo, hi in CP_RANGES:
        if lo <= head <= hi:
            return cp
    return None


def _xq_candidates(rows: list[dict], case: dict) -> list[dict]:
    results = []
    for item in rows:
        if item["neonate"]:
            wr = re.search(r"(\d+)-(\d+)", item["weightRule"])
            if not wr or case["ageDays"] is None or case["ageDays"] >= 29 or case["birthWeight"] is None:
                continue
            if not any(diagnosis_matches(code, item["dx"]) for code in case["diagnoses"]):
                continue
            if not int(wr[1]) <= case["birthWeight"] <= int(wr[2]):
                continue
            results.append(make_hit(
                "xq", item, item["name"], item["dx"], "",
                f"{item['ageRule']}；{item['weightRule']}",
                tie_score(item["dx"]), condition_count(item["dx"], extra=2),
            ))
            continue
        if item["dx"] != "所有诊断" and not diagnosis_matches(case["principalDx"], item["dx"]):
            continue
        if not operation_matches(item["op"], case["operations"]):
            continue
        results.append(make_hit(
            "xq", item, item["name"], item["dx"], item["op"], item["note"],
            tie_score(item["dx"], item["op"], main_weight=10),
            condition_count(item["dx"], operations=((item["op"], case["operations"], None),)),
        ))
    return results


def _fz_candidates(data: dict, case: dict, resistant_set: set[str]) -> list[dict]:
    principal, other = case["principalDx"], case["otherDx"]
    main, operations = case["effectiveMainOperation"], case["effectiveOperations"]
    other_ops = operations[1:] if main else operations
    results = []
    for item in data["fz_burn"]:
        if not diagnosis_matches(principal, item["dx"]) or not any(diagnosis_matches(dx, item["otherDx"]) for dx in other):
            continue
        if item["op"] and not main_operation_matches(item["op"], main, [main] if main else []):
            continue
        if not item["op"] and main:
            continue
        if item["otherOp"]:
            if not operation_matches(item["otherOp"], other_ops):
                continue
        elif other_ops:
            continue
        name = f"{item['dxName']} · {item['otherDxName']}" + (f" · {item['opName']}" if item["opName"] else "")
        aux = f"其他诊断 {item['otherDx']}" + (f"；相关操作 {item['otherOp']}" if item["otherOp"] else "")
        results.append(make_hit(
            "fz_burn", item, name, item["dx"], item["op"], aux,
            tie_score(main_operation=item["op"], related_operation=item["otherOp"], main_weight=10, related_weight=5),
            condition_count(item["dx"], item["otherDx"], operations=((item["op"], [main] if main else [], main), (item["otherOp"], other_ops, None))),
        ))
    for item in data["fz_tumor"]:
        if not diagnosis_matches(principal, item["dx"]) or not any(diagnosis_matches(dx, item["otherDx"]) for dx in other):
            continue
        if not main_operation_matches(item["op"], main, operations):
            continue
        matched_cnt = matched_operation_count(item["op"], operations, main)
        if other_ops and matched_cnt < 2:
            continue
        name = f"{item['dxName']} · {item['otherDxName']} · {item['opName']}"
        results.append(make_hit(
            "fz_tumor", item, name, item["dx"], item["op"], f"其他诊断 {item['otherDx']}",
            tie_score(item["otherDx"], item["op"], main_weight=10),
            condition_count(item["dx"], item["otherDx"], operations=((item["op"], operations, main),)),
        ))
    drug_resistant = principal in resistant_set or any(diagnosis_matches(dx, "U84.300") for dx in other)
    for item in data["fz_tb"]:
        if not diagnosis_matches(principal, item["dx"]):
            continue
        if item["op"] and (not main_operation_matches(item["op"], main, [main] if main else []) or other_ops):
            continue
        if not item["op"] and main:
            continue
        if item["resistant"] != drug_resistant:
            continue
        name = f"{item['dxName']} · {item['opName'] or '保守治疗'} · {'耐药' if drug_resistant else '非耐药'}"
        results.append(make_hit(
            "fz_tb", item, name, item["dx"], item["op"], item["note"],
            tie_score(item["dx"], item["op"], main_weight=10),
            condition_count(item["dx"], operations=((item["op"], [main] if main else [], main),), extra=1),
        ))
    return results


def _s5_candidates(section: str, rows: list[dict], case: dict, open_fx_set: set[str]) -> list[dict]:
    principal = case["principalDx"]
    main = case["effectiveMainOperation"]
    operations = case["effectiveOperations"]
    is_open_fx = principal in open_fx_set
    other_ops = operations[1:] if main else operations
    results = []
    for item in rows:
        if not diagnosis_matches(principal, item["dx"]):
            continue
        if item["openFracture"] and not is_open_fx:
            continue
        if section == "bx":
            if not main_operation_matches(item["op"], main, [main] if main else []):
                continue
            if item["otherOp"]:
                if not operation_matches(item["otherOp"], other_ops):
                    continue
            elif other_ops:
                continue
            name = f"{item['dxName']} · {item['opName']}" + (f" · {item['otherOpName']}" if item["otherOp"] and item["otherOpName"] else "")
            aux_parts = []
            if item["otherOp"]:
                aux_parts.append(f"相关操作 {item['otherOp']}")
            if item["openFracture"]:
                aux_parts.append("开放性骨折（_KF 附表命中）")
            score = tie_score(item["dx"], item["op"], item["otherOp"], main_weight=5, related_weight=1, related_bonus=30)
            conds = condition_count(
                item["dx"],
                operations=((item["op"], [main] if main else [], main), (item["otherOp"], other_ops, None)),
                extra=1 if item["openFracture"] else 0,
            )
            results.append(make_hit(section, item, name, item["dx"], item["op"], "；".join(aux_parts), score, conds))
        else:
            if item["op"] and (not main_operation_matches(item["op"], main, [main] if main else []) or other_ops):
                continue
            if not item["op"] and main:
                continue
            name = f"{item['dxName']} · {item['opName'] or '保守治疗'}"
            aux = "开放性骨折（_KF 附表命中）" if item["openFracture"] else ""
            score = tie_score(item["dx"], item["op"], main_weight=1, main_bonus=20)
            conds = condition_count(
                item["dx"],
                operations=((item["op"], [main] if main else [], main),),
                extra=1 if item["openFracture"] else 0,
            )
            results.append(make_hit(section, item, name, item["dx"], item["op"] or "无有效主操作（保守治疗）", aux, score, conds))
    return results


def _comprehensive_lookup(rows: list[dict], principal: str, effective_main: str):
    if not effective_main:
        # 无有效主操作：确定走保守治疗组 BSZL，未命中细类时按 ICD-10 章兜底 CP01-CP22。
        bszl = [item for item in rows if item["suffix"] == "BSZL" and diagnosis_matches(principal, item["dx"])]
        if bszl:
            picked = max(bszl, key=lambda x: (diagnosis_specificity(x["dx"]), -x["number"]))
            return "matched", picked, []
        cp = _cp_chapter(principal)
        if cp:
            cp_row = next((item for item in rows if item["dx"] == cp and item["suffix"] == "BSZL"), None)
            if cp_row:
                return "matched", cp_row, []
        return "none", None, []
    # 有有效主操作但未附 SS/ZDXCZ/ZLXCZ 分类表时，返回同主诊断下最具体的候选综合组供参考。
    matched = [item for item in rows if item["suffix"] != "BSZL" and diagnosis_matches(principal, item["dx"])]
    if not matched:
        return "none", None, []
    max_spec = max(diagnosis_specificity(item["dx"]) for item in matched)
    best_group = sorted(
        (item for item in matched if diagnosis_specificity(item["dx"]) == max_spec),
        key=lambda x: x["number"],
    )
    return "pending", None, best_group


def _trace_step(state: str, title: str, detail: str) -> dict:
    return {"state": state, "title": title, "detail": detail, "description": detail}


def group_case(data: dict, raw_case: dict) -> dict:
    raw_dx = raw_case.get("diagnoses") or []
    raw_op = raw_case.get("operations") or []
    principal = norm(raw_dx[0]) if raw_dx else ""
    other = [norm(dx) for dx in raw_dx[1:] if norm(dx)]
    main = norm(raw_op[0]) if raw_op else ""
    related = [norm(op) for op in raw_op[1:] if norm(op)]
    operations = [norm(op) for op in raw_op if norm(op)]
    diagnoses = [principal, *other] if principal else other
    codes_meta = {
        "primaryDiagnosis": principal or None,
        "otherDiagnoses": other or None,
        "primaryProcedure": main or None,
        "relatedProcedures": related or None,
    }
    trace = []
    empty = {"scheme": "hb_dip", **codes_meta, "hit": None, "alternatives": [], "trace": trace, "grassroots": []}
    if not principal:
        trace.append(_trace_step("blocked", "输入检查", "请先录入主诊断编码。"))
        return {**empty, "status": "invalid", "message": "请先录入主诊断编码。"}

    ex_dx_map = {norm(item["code"]): item for item in data["excluded_dx"]}
    if principal in ex_dx_map:
        row = ex_dx_map[principal]
        trace.append(_trace_step("blocked", "七、主诊断排除检查",
                                 f"{principal} 命中排除表第 {row['row']} 行：{row['name']}"))
        return {**empty, "status": "excluded", "message": "主诊断属于不纳入分组的编码", "excluded": row}
    trace.append(_trace_step("passed", "七、主诊断排除检查", f"{principal} 未命中主诊断排除表"))

    ex_op_map = {norm(item["code"]): item for item in data["excluded_op"]}
    effective_main = main
    if main in ex_op_map:
        row = ex_op_map[main]
        note = row["note"]
        if note == "按保守治疗入组":
            effective_main = ""
            trace.append(_trace_step("info", "八、主操作处理",
                                     f"{main}：{note}（第 {row['row']} 行）。忽略其主操作作用，继续尝试先期、辅助细分、并项、基础与综合病种。"))
        elif note == "不可作为主要手术操作":
            trace.append(_trace_step("blocked", "八、主操作处理",
                                     f"{main}：{note}（第 {row['row']} 行）"))
            return {**empty, "status": "invalid_operation", "message": f"{main} 不可作为主要手术操作"}
        else:
            cond = re.fullmatch(r"(.+)作为主要诊断，可作为主要手术操作", note, flags=re.S)
            if not cond:
                trace.append(_trace_step("blocked", "八、主操作处理",
                                         f"{main} 的说明为「{note}」，暂无法自动判定。"))
                return {**empty, "status": "invalid_operation", "message": f"{main} 的主操作资格需人工核对"}
            allowed = diagnosis_matches(principal, cond[1])
            trace.append(_trace_step("passed" if allowed else "blocked", "八、主操作条件检查",
                                     f"{main}：主诊断 {principal}{'满足' if allowed else '不满足'}例外范围 {norm(cond[1])}（第 {row['row']} 行）"))
            if not allowed:
                return {**empty, "status": "invalid_operation", "message": f"{main} 在当前主诊断下不可作为主要手术操作"}
    else:
        trace.append(_trace_step("passed", "八、主操作处理",
                                 f"{main} 未命中操作排除表" if main else "未填写手术操作，按保守治疗路径查找"))

    case = {
        "principalDx": principal, "otherDx": other, "diagnoses": diagnoses,
        "mainOperation": main, "operations": operations,
        "effectiveMainOperation": effective_main,
        "effectiveOperations": operations if effective_main else [op for op in operations if op != main],
        "ageDays": _optional_number(raw_case.get("ageDays")),
        "birthWeight": _optional_number(raw_case.get("birthWeight")),
    }
    resistant_set = {norm(item["code"]) for item in data["tb_resistant"]}
    open_fx_set = {norm(item["code"]) for item in data["open_fracture"]}
    sheet_names = data["sheetNames"]

    stages = [
        ("xq", "一、先期分组", lambda: _xq_candidates(data["xq"], case)),
        ("fz", "二～四、诊断辅助细分", lambda: _fz_candidates(data, case, resistant_set)),
        ("bx", "五、并项规则", lambda: _s5_candidates("bx", data["bx"], case, open_fx_set)),
        ("jc", "五、基础规则", lambda: _s5_candidates("jc", data["jc"], case, open_fx_set)),
    ]
    for stage, title, find in stages:
        candidates = find()
        if candidates:
            hit = best(candidates)
            trace.append(_trace_step("passed", title,
                                     f"命中 {len(candidates)} 条候选，选用 {hit['key']}（{hit['conditionCount']} 项条件；{hit['diseaseKind']}；第 {hit['row']} 行）"))
            alternatives = sorted((c for c in candidates if c is not hit), key=candidate_rank)
            grassroots = ([{"number": hit["number"], "name": hit["grassrootsLabel"], "row": hit["row"]}]
                          if hit.get("grassrootsLabel") else [])
            return {
                "scheme": "hb_dip", "status": "matched", **codes_meta,
                "message": f"已匹配河北 DIP 2026 核心病种（{hit['diseaseKind'] or '核心病种'}）",
                "hit": hit, "alternatives": alternatives, "trace": trace,
                "grassroots": grassroots, "processed": case,
                "sourceSheetName": sheet_names[hit["section"]],
            }
        trace.append(_trace_step("neutral", title, "未匹配到符合全部条件的规则"))

    # 六、综合病种兜底
    comp_status, comp_row, comp_candidates = _comprehensive_lookup(data["comprehensive"], principal, effective_main)
    if comp_status == "matched" and comp_row:
        is_cp = comp_row["dx"].startswith("CP")
        hit = make_hit(
            "comprehensive",
            {**comp_row, "category": "综合", "kind": "综合病种", "grassroots": ""},
            f"{comp_row['dxName']} · {comp_row['typeName']}",
            comp_row["dx"], "无有效主操作（保守治疗）",
            "ICD-10 章兜底（CP01–CP22）" if is_cp else "按主诊断归入保守治疗综合组",
        )
        trace.append(_trace_step("passed", "六、综合病种",
                                 f"未命中核心病种，无有效主操作，兜底入组 {hit['key']}（原表编码 {comp_row['code']}；第 {comp_row['row']} 行）"))
        return {
            "scheme": "hb_dip", "status": "matched", **codes_meta,
            "message": "已匹配河北 DIP 2026 综合病种（保守治疗组）",
            "hit": hit, "alternatives": [], "trace": trace,
            "grassroots": [], "processed": case,
            "sourceSheetName": sheet_names["comprehensive"],
        }
    if comp_status == "pending":
        labels = " / ".join(c["code"] for c in comp_candidates)
        trace.append(_trace_step("info", "六、综合病种（待操作分类）",
                                 f"未命中核心病种；主诊断对应综合病种候选：{labels}（目录未附 SS/ZDXCZ/ZLXCZ 操作分类字典）"))
        return {
            "scheme": "hb_dip", "status": "comprehensive_pending", **codes_meta,
            "message": f"未命中核心病种；按主诊断对应综合病种候选：{labels}",
            "hit": None, "alternatives": [
                {"key": f"{c.get('category') or '综合'}-{c['number']}", "name": f"{c['code']} · {c['dxName']} · {c['typeName']}（第 {c['row']} 行）"}
                for c in comp_candidates
            ],
            "trace": trace, "grassroots": [], "processed": case,
            "sourceSheetName": sheet_names["comprehensive"],
        }
    trace.append(_trace_step("neutral", "六、综合病种", "未匹配到对应综合病种"))
    return {
        "scheme": "hb_dip", "status": "unmatched", **codes_meta,
        "message": "未命中河北 DIP 2026 核心或综合病种规则",
        "hit": None, "alternatives": [], "trace": trace, "grassroots": [], "processed": case,
    }


def _build_suggestions(data: dict, kind: str) -> list[dict]:
    entries: dict[str, dict] = {}

    def add(code: str, name: str):
        key = norm(code)
        if not key or any(ch in key for ch in "|+-_") or key == "所有诊断":
            return
        if key not in entries and name:
            entries[key] = {"code": key, "name": str(name).strip()}

    if kind == "dx":
        for item in data["excluded_dx"]:
            add(item["code"], item["name"])
        for sec in ("bx", "jc", "fz_tumor", "fz_tb"):
            for item in data[sec]:
                add(item["dx"], item.get("dxName", ""))
        for item in data["tb_resistant"]:
            add(item["code"], item["name"])
        for item in data["open_fracture"]:
            add(item["code"], item["name"])
    else:
        for item in data["excluded_op"]:
            add(item["code"], item["name"])
        for sec in ("xq", "bx", "jc", "fz_tumor", "fz_tb"):
            for item in data[sec]:
                op_str = item.get("op", "")
                name_str = item.get("opName", "")
                if not op_str:
                    continue
                codes = norm(op_str).split("|")
                names = str(name_str).split("|")
                if len(codes) == len(names):
                    for c, n in zip(codes, names):
                        add(c, n)
                else:
                    add(op_str, name_str)
    return list(entries.values())


def catalog(data: dict) -> dict:
    core = sum(len(data[k]) for k in ("xq", "fz_burn", "fz_tumor", "fz_tb", "bx", "jc"))
    grassroots = sum(1 for k in ("bx", "jc") for item in data[k] if item.get("grassroots"))
    return {
        "scheme": "hb_dip",
        "edition": data["edition"],
        "coreCount": core,
        "comprehensiveCount": len(data["comprehensive"]),
        "grassrootsCount": grassroots,
        "suggestions": {
            "dx": _build_suggestions(data, "dx"),
            "op": _build_suggestions(data, "op"),
        },
    }
