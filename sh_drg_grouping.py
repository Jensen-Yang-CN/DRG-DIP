"""Shanghai DRG 2.0 rule evaluation against data/shanghai_drg/*.json (pure stdlib)."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data" / "shanghai_drg"
PRE_MDC_ORDER = ("MDCA", "MDCP", "MDCY", "MDCZ")


def _load(name: str):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def norm(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "").upper())


def _norm_dict_codes(mapping: dict) -> dict[str, str]:
    out = {}
    for k, v in mapping.items():
        if isinstance(v, dict):
            out[norm(k)] = str(v.get("name") or v.get("description") or "")
        else:
            out[norm(k)] = "" if v is None else str(v)
    return out


def _norm_code_list(items) -> list[str]:
    result = []
    for item in items or []:
        code = item.get("code") if isinstance(item, dict) else item
        nc = norm(code)
        if nc:
            result.append(nc)
    return result


# ------------------------------------------------------------------ Load data
MDC_LIST = _load("mdc_rules.json")
ADRG_LIST = _load("adrg_rules.json")
DRG_MAP = _load("drg.json")
DRG_RULES = _load("drg_rules.json")
MCC_RAW = _load("mcc_codes.json")
CC_RAW = _load("cc_codes.json")
CCE_RAW = _load("cce_codes.json")
ALL_PROCS_RAW = _load("all_procedure_codes.json")
QY_DIFF_RAW = _load("qy_diff_codes.json")
ZD_INVALID_RAW = _load("zd_invalid.json")
SS_INVALID_RAW = _load("ss_invalid.json")

MDC_BY_CODE = {}
MDCZ_DIAG_TO_CAT: dict[str, str] = {}
for _m in MDC_LIST:
    _code = norm(_m["code"])
    _entry = {
        "code": _code,
        "name": _m.get("name", ""),
        "id_dx": {norm(c) for c in _m.get("identifyingDiagnoses", [])},
    }
    if _code == "MDCZ" and isinstance(_m.get("mdczCategories"), dict):
        for cat_name, codes in _m["mdczCategories"].items():
            for c in codes:
                MDCZ_DIAG_TO_CAT[norm(c)] = cat_name
    MDC_BY_CODE[_code] = _entry

ADRG_BY_CODE = {}
ADRG_BY_MDC: dict[str, list[dict]] = defaultdict(list)
for _a in ADRG_LIST:
    _code = norm(_a["code"])
    _mdc_code = f"MDC{_code[0]}"
    _entry = {
        "code": _code,
        "name": _a.get("name", ""),
        "mdc": _mdc_code,
        "rule": _a.get("rule") or {},
    }
    ADRG_BY_CODE[_code] = _entry
    ADRG_BY_MDC[_mdc_code].append(_entry)

DRG_RULES_BY_ADRG: dict[str, list[dict]] = defaultdict(list)
for _r in DRG_RULES:
    DRG_RULES_BY_ADRG[norm(_r["adrgCode"])].append(_r)

# CC/MCC/CCE: keep exclusion id values verbatim (string/bool/int), normalize keys
MCC_MAP = {norm(k): v for k, v in MCC_RAW.items()}
CC_MAP = {norm(k): v for k, v in CC_RAW.items()}
CCE_MAP = {norm(k): v for k, v in CCE_RAW.items()}
QY_DIFF_SET = {norm(k) for k in QY_DIFF_RAW.keys()}
HAS_QY_DIFF = bool(QY_DIFF_SET)

# Search catalog built from Shanghai DRG rule/reference dictionaries
_DX_NAMES: dict[str, str] = {}
for _src in (ZD_INVALID_RAW, CC_RAW, MCC_RAW):
    for _k, _v in _src.items():
        _nk = norm(_k)
        if _nk not in _DX_NAMES:
            if isinstance(_v, dict):
                _DX_NAMES[_nk] = str(_v.get("name") or _v.get("description") or "")
            elif isinstance(_v, str) and not re.fullmatch(r"[A-Za-z0-9_]+", _v):
                _DX_NAMES[_nk] = _v
            else:
                _DX_NAMES[_nk] = ""
for _m in MDC_LIST:
    for _c in _m.get("identifyingDiagnoses", []):
        _DX_NAMES.setdefault(norm(_c), "")
for _c in MDCZ_DIAG_TO_CAT:
    _DX_NAMES.setdefault(_c, "")

_OP_NAMES: dict[str, str] = {}
for _k, _v in ALL_PROCS_RAW.items():
    _OP_NAMES[norm(_k)] = str(_v.get("name") or _v) if isinstance(_v, dict) else str(_v or "")
for _k, _v in SS_INVALID_RAW.items():
    _OP_NAMES.setdefault(norm(_k), str(_v) if isinstance(_v, str) else "")


# ------------------------------------------------------------------ Rule eval
def _classify_section(name: str) -> tuple[str | None, str]:
    if "诊断" in name:
        cat = "diagnosis"
    elif "手术" in name or "操作" in name:
        cat = "procedure"
    else:
        cat = None
    if "主要" in name:
        pos = "principal"
    elif "其他" in name:
        pos = "other"
    else:
        pos = "any"
    return cat, pos


def _get_section_codes(rule: dict, section_name: str, visited=None) -> list[str]:
    if visited is None:
        visited = set()
    if section_name in visited:
        return []
    visited.add(section_name)
    sections = rule.get("sections") or {}
    codes = sections.get(section_name)
    if codes:
        return [norm(c) for c in codes]
    aliases = rule.get("sectionAliases") or {}
    target = aliases.get(section_name)
    if target is not None:
        return _get_section_codes(rule, target, visited)
    return []


def _get_adrg_proc_codes(adrg_code: str) -> set[str]:
    adrg = ADRG_BY_CODE.get(norm(adrg_code))
    if not adrg or not adrg.get("rule"):
        return set()
    rule = adrg["rule"]
    out: set[str] = set()
    names = set((rule.get("sections") or {}).keys()) | set((rule.get("sectionAliases") or {}).keys())
    for sname in names:
        cat, _ = _classify_section(sname)
        if cat == "procedure":
            out.update(_get_section_codes(rule, sname))
    return out


def _match_section(rule: dict, sname: str, diagnoses: list[str], procedures: list[str]) -> bool:
    cat, pos = _classify_section(sname)
    codes = _get_section_codes(rule, sname)
    if not codes or cat is None:
        return False
    code_set = set(codes)
    patient_codes = diagnoses if cat == "diagnosis" else procedures
    min_matches = (rule.get("sectionMinimumMatches") or {}).get(sname, 1)
    min_occ = (rule.get("sectionMinimumOccurrences") or {}).get(sname, 1)
    required = max(min_matches, min_occ)
    if pos == "principal":
        return bool(patient_codes) and patient_codes[0] in code_set
    if min_occ > 1:
        start = 1 if pos == "other" else 0
        occ = sum(1 for c in patient_codes[start:] if c in code_set)
        return occ >= required
    target_set = set(patient_codes[1:]) if pos == "other" else set(patient_codes)
    return len(target_set & code_set) >= required


def _eval_rpn(rule: dict, diagnoses: list[str], procedures: list[str]) -> bool:
    rpn = rule.get("_logicRPN")
    if not rpn or rule.get("_logicCompileError"):
        return False
    cache: dict[str, bool] = {}

    def resolve(name: str) -> bool:
        if name not in cache:
            cache[name] = _match_section(rule, name, diagnoses, procedures)
        return cache[name]

    stack: list[bool] = []
    for tok in rpn:
        if isinstance(tok, dict):
            stack.append(resolve(tok["name"]))
        elif tok == "!":
            if len(stack) < 1:
                return False
            stack.append(not stack.pop())
        elif tok == "&&":
            if len(stack) < 2:
                return False
            r, l = stack.pop(), stack.pop()
            stack.append(l and r)
        elif tok == "||":
            if len(stack) < 2:
                return False
            r, l = stack.pop(), stack.pop()
            stack.append(l or r)
        else:
            return False
    return len(stack) == 1 and stack[0]


def _matches_all_proc(principal_proc: str | None) -> bool:
    return bool(principal_proc) and (not HAS_QY_DIFF or principal_proc not in QY_DIFF_SET)


def _matches_rule(rule: dict, diagnoses: list[str], procedures: list[str]) -> bool:
    if not rule:
        return False
    req_refs = rule.get("requiredReferencedADRGs")
    if req_refs:
        pset = set(procedures)
        return all(bool(_get_adrg_proc_codes(rc) & pset) for rc in req_refs)
    refs = rule.get("referencedADRGs")
    if refs:
        union_codes: set[str] = set()
        for rc in refs:
            union_codes.update(_get_adrg_proc_codes(rc))
        return bool(procedures) and procedures[0] in union_codes
    if rule.get("anyProcedureRequired"):
        return _matches_all_proc(procedures[0] if procedures else None)
    if rule.get("zeroProceduresRequired"):
        return True
    req_groups = rule.get("requiredProcedureGroups")
    if req_groups:
        pset = set(procedures)
        return all(bool({norm(c) for c in grp} & pset) for grp in req_groups)
    if rule.get("logic"):
        return _eval_rpn(rule, diagnoses, procedures)

    sections = rule.get("sections") or {}
    aliases = rule.get("sectionAliases") or {}
    all_names = list(dict.fromkeys([*sections.keys(), *aliases.keys()]))
    if not all_names:
        return False
    has_diag = has_proc = diag_ok = proc_ok = False
    for sname in all_names:
        cat, _ = _classify_section(sname)
        ok = _match_section(rule, sname, diagnoses, procedures)
        if cat == "diagnosis":
            has_diag = True
            diag_ok = diag_ok or ok
        elif cat == "procedure":
            has_proc = True
            proc_ok = proc_ok or ok
    return (diag_ok and proc_ok) if (has_diag and has_proc) else (diag_ok or proc_ok)


def _check_mdcp_weight(desc: str, birth_weight: int | None) -> bool:
    markers = list(re.finditer(r"(?:出生|入院)体重", desc))
    if not markers:
        return True
    if birth_weight is None:
        return False
    for i, m in enumerate(markers):
        end = markers[i + 1].start() if i + 1 < len(markers) else len(desc)
        seg = re.sub(r"[－—–]", "-", desc[m.start():end])
        rng = re.search(r"(\d{1,4})\s*-\s*(\d{1,4})", seg)
        if rng:
            if not (int(rng[1]) <= birth_weight <= int(rng[2])):
                return False
            continue
        bnd = re.search(r"(不超过|小于|以下|及以上|超过|大于|以上|[＜<≤＞>≥])\s*(\d{1,4})", seg)
        if not bnd:
            return False
        op, limit = bnd[1], int(bnd[2])
        if op in ("小于", "<", "＜"):
            if not (birth_weight < limit):
                return False
        elif op in ("以下", "不超过", "≤"):
            if not (birth_weight <= limit):
                return False
        elif op in ("大于", "超过", ">", "＞"):
            if not (birth_weight > limit):
                return False
        elif op in ("以上", "及以上", "≥"):
            if not (birth_weight >= limit):
                return False
        else:
            return False
    return True


def _calc_cc_status(diagnoses: list[str]) -> tuple[str, list[dict]]:
    if len(diagnoses) <= 1:
        return "none", []
    principal = diagnoses[0]
    excl_id = CCE_MAP.get(principal) or None
    secondary_trace = []
    has_mcc = has_cc = False
    for dx in diagnoses[1:]:
        mcc_val = MCC_MAP.get(dx)
        cc_val = CC_MAP.get(dx)
        if mcc_val:
            excluded = excl_id is not None and mcc_val == excl_id
            if not excluded:
                has_mcc = True
            secondary_trace.append({
                "state": "info",
                "title": f"其他诊断 · {dx}",
                "detail": f"MCC（排除表 {mcc_val}）；" + ("主诊断触发排除，不计入 MCC。" if excluded else "有效 MCC，可参与细分组判断。"),
            })
        elif cc_val:
            excluded = excl_id is not None and cc_val == excl_id
            if not excluded:
                has_cc = True
            secondary_trace.append({
                "state": "info",
                "title": f"其他诊断 · {dx}",
                "detail": f"CC（排除表 {cc_val}）；" + ("主诊断触发排除，不计入 CC。" if excluded else "有效 CC，可参与细分组判断。"),
            })
    status = "mcc" if has_mcc else "cc" if has_cc else "none"
    return status, secondary_trace


def _eval_drg_conditions(rule: dict, diagnoses: list[str], procedures: list[str],
                         patient: dict, cc_status: str) -> tuple[bool, str]:
    principal_dx = diagnoses[0] if diagnoses else ""
    principal_op = procedures[0] if procedures else ""
    dx_codes = set(_norm_code_list(rule.get("diagnosisCodes")))
    op_codes = set(_norm_code_list(rule.get("procedureCodes")))
    dx_prefixes = [norm(p) for p in rule.get("diagnosisPrefixes") or []]
    op_prefixes = [norm(p) for p in rule.get("procedurePrefixes") or []]

    for cond in rule.get("conditions") or []:
        if cond == "SPECIFIC_DIAGNOSIS":
            if not principal_dx or principal_dx not in dx_codes:
                return False, f"主诊断 {principal_dx} 不在指定列表"
        elif cond == "SPECIFIC_DIAGNOSIS_PREFIX":
            if not principal_dx or not any(principal_dx.startswith(p) for p in dx_prefixes):
                return False, f"主诊断 {principal_dx} 未匹配前缀 {dx_prefixes}"
        elif cond == "SPECIFIC_PROCEDURE":
            if not principal_op or principal_op not in op_codes:
                return False, f"主操作 {principal_op} 不在指定列表"
        elif cond == "SPECIFIC_PROCEDURE_PREFIX":
            if not principal_op or not any(principal_op.startswith(p) for p in op_prefixes):
                return False, f"主操作 {principal_op} 未匹配前缀 {op_prefixes}"
        elif cond == "WITH_MCC":
            if cc_status != "mcc":
                return False, f"CC 状态为 {cc_status}，非 MCC"
        elif cond == "WITH_CC":
            if cc_status == "none":
                return False, f"CC 状态为 {cc_status}，非 CC/MCC"
        elif cond == "NO_CC":
            pass
        elif cond == "ADRG_ONLY":
            pass
        elif cond == "DEATH":
            if not patient.get("death"):
                return False, "非死亡转归"
        elif cond == "NEW_TECHNIQUE":
            if not patient.get("newTechnique"):
                return False, "未使用新技术新项目"
        else:
            m = re.fullmatch(r"AGE_(LT|LE|GT|GE)_(\d+)", cond)
            if m:
                age = patient.get("age")
                if age is None:
                    return False, "未提供年龄"
                op, limit = m[1], int(m[2])
                ok = (
                    (op == "LT" and age < limit)
                    or (op == "LE" and age <= limit)
                    or (op == "GT" and age > limit)
                    or (op == "GE" and age >= limit)
                )
                if not ok:
                    return False, f"年龄 {age} 不满足 {cond}"
            else:
                return False, f"未识别条件 {cond}"
    return True, "全部条件命中"


def _integer(value, label: str, *, required: bool = False) -> int | None:
    if value in (None, ""):
        if required:
            raise ValueError(f"请填写{label}")
        return None
    text = str(value).strip()
    if not re.fullmatch(r"\d+", text):
        raise ValueError(f"{label}只能填写非负整数，不要附加单位")
    return int(text)


def group_case(payload: dict) -> dict:
    diagnoses = payload.get("diagnoses") or []
    operations = payload.get("operations") or []
    if not isinstance(diagnoses, list) or not diagnoses:
        raise ValueError("请先添加主要诊断")
    if not isinstance(operations, list):
        raise ValueError("手术操作必须是编码列表")
    diagnoses = [norm(x) for x in diagnoses]
    operations = [norm(x) for x in operations]
    if any(not re.fullmatch(r"[A-Z0-9.+*]+", x) for x in diagnoses + operations):
        raise ValueError("诊断或操作编码格式不正确")
    sex = {"男": 1, "女": 2}.get(payload.get("sex"))
    if sex is None:
        raise ValueError("请选择性别")
    age = _integer(payload.get("age"), "年龄", required=True)
    if age > 130:
        raise ValueError("年龄不能超过 130 岁")
    age_days = _integer(payload.get("ageDays"), "天龄", required=age == 0)
    weight = _integer(payload.get("admissionWeight", payload.get("birthWeight")), "出生体重")
    discharge_status = str(payload.get("dischargeStatus") or "").strip()
    is_death = discharge_status in ("死亡", "5", "death", "死亡转归") or bool(payload.get("isDeath"))
    new_technique = bool(payload.get("newTechnique"))

    patient = {
        "sex": sex,
        "age": age,
        "ageDays": age_days,
        "birthWeight": weight,
        "death": is_death,
        "newTechnique": new_technique,
    }
    trace: list[dict] = []
    if is_death:
        trace.append({"state": "info", "title": "上海特色字段 · 离院方式", "detail": "已标记为死亡转归，优先匹配含 DEATH 条件的细分组。"})
    if new_technique:
        trace.append({"state": "info", "title": "上海特色字段 · 新技术新项目", "detail": "已标记使用新技术新项目，优先匹配含 NEW_TECHNIQUE 条件的细分组。"})

    mdc = adrg = None
    # 1. Pre-MDC: MDCA -> MDCP -> MDCY -> MDCZ
    for pre_code in PRE_MDC_ORDER:
        m = MDC_BY_CODE.get(pre_code)
        if not m:
            continue
        applicable = True
        if pre_code == "MDCP":
            applicable = age_days is not None and age_days < 366
        elif pre_code == "MDCY":
            applicable = any(dx in m["id_dx"] for dx in diagnoses)
        elif pre_code == "MDCZ":
            principal_cat = MDCZ_DIAG_TO_CAT.get(diagnoses[0])
            cats = {MDCZ_DIAG_TO_CAT[dx] for dx in diagnoses if dx in MDCZ_DIAG_TO_CAT}
            applicable = principal_cat is not None and len(cats) >= 2
        if not applicable:
            continue
        for candidate in ADRG_BY_MDC[pre_code]:
            if pre_code == "MDCP":
                desc = candidate["name"]
                is_older = "29天≤出生年龄＜1周岁" in desc
                if (not is_older and age_days >= 29) or (is_older and age_days < 29):
                    continue
                if is_older and operations and (not HAS_QY_DIFF or operations[0] not in QY_DIFF_SET):
                    continue
                if not _check_mdcp_weight(desc, weight):
                    continue
            if _matches_rule(candidate["rule"], diagnoses, operations):
                mdc, adrg = m, candidate
                trace.append({
                    "state": "passed",
                    "title": f"先期分组 · {pre_code} {m['name']}",
                    "detail": f"命中 ADRG {adrg['code']} {adrg['name']}",
                })
                break
        if adrg:
            break

    # 2. Normal MDC lookup
    principal_dx = diagnoses[0]
    if not mdc:
        for m in MDC_LIST:
            code = norm(m["code"])
            if code in PRE_MDC_ORDER:
                continue
            if sex == 1 and code == "MDCN":
                continue
            if sex == 2 and code == "MDCM":
                continue
            if principal_dx in MDC_BY_CODE[code]["id_dx"]:
                mdc = MDC_BY_CODE[code]
                trace.append({
                    "state": "passed",
                    "title": f"MDC · {mdc['code']} {mdc['name']}",
                    "detail": f"主诊断 {principal_dx} 属于 {mdc['code']}",
                })
                break
    if not mdc:
        trace.append({"state": "blocked", "title": "MDC 未命中", "detail": f"主诊断 {principal_dx} 未匹配上海 DRG 2.0（chs-2.0）任何 MDC。"})
        return {
            "scheme": "sh_drg", "status": "unmatched", "hit": None,
            "message": "未能匹配到对应的 MDC 大类。",
            "path": {"mdc": None, "adrg": None, "drg": None},
            "trace": trace,
        }

    # 3. ADRG lookup within MDC
    if not adrg:
        no_principal_op = not operations
        for candidate in ADRG_BY_MDC[mdc["code"]]:
            if no_principal_op:
                sec = candidate["code"][1:2].upper()
                if sec < "R" or sec > "Z":
                    continue
            if _matches_rule(candidate["rule"], diagnoses, operations):
                adrg = candidate
                trace.append({
                    "state": "passed",
                    "title": f"ADRG · {adrg['code']} {adrg['name']}",
                    "detail": f"在 {mdc['code']} 中命中核心病组 {adrg['code']}",
                })
                break
    if not adrg:
        trace.append({"state": "blocked", "title": "ADRG 未命中", "detail": f"已进入 {mdc['code']}，但未匹配到对应 ADRG。"})
        return {
            "scheme": "sh_drg", "status": "unmatched", "hit": None,
            "message": f"已进入 {mdc['code']}，但未匹配到对应 ADRG。",
            "path": {"mdc": {"code": mdc["code"], "name": mdc["name"]}, "adrg": None, "drg": None},
            "trace": trace,
        }

    # 4. QY redirect when medical ADRG matched with a valid surgical principal procedure
    if operations and len(adrg["code"]) >= 2 and "Q" < adrg["code"][1].upper() <= "Z" and _matches_all_proc(operations[0]):
        qy_code = mdc["code"].replace("MDC", "") + "QY"
        trace.append({
            "state": "passed",
            "title": f"QY 分流 · {qy_code}",
            "detail": f"主操作 {operations[0]} 属于与主要诊断无关的手术，由 {adrg['code']} 重定向至 {qy_code}",
        })
        return {
            "scheme": "sh_drg", "status": "matched",
            "hit": {"code": qy_code, "name": "与主要诊断无关的手术", "weight": None, "fee": None, "label": "上海 DRG 2.0"},
            "path": {
                "mdc": {"code": mdc["code"], "name": mdc["name"]},
                "adrg": {"code": qy_code, "name": "与主要诊断无关的手术"},
                "drg": {"code": qy_code, "name": "与主要诊断无关的手术", "rule": "QY_REDIRECT"},
            },
            "trace": trace,
        }

    # 5. Shanghai DRG subgroup rules
    candidates = DRG_RULES_BY_ADRG.get(adrg["code"], [])
    needs_cc = any(
        c in ("WITH_MCC", "WITH_CC", "NO_CC")
        for r in candidates for c in (r.get("conditions") or [])
    )
    cc_status = "none"
    if needs_cc:
        cc_status, cc_trace = _calc_cc_status(diagnoses)
        trace = cc_trace + trace

    for rule in candidates:
        adrg_subrule = rule.get("adrgRule")
        if adrg_subrule and not _matches_rule(adrg_subrule, diagnoses, operations):
            continue
        ok, _reason = _eval_drg_conditions(rule, diagnoses, operations, patient, cc_status)
        if ok:
            code = rule["drgCode"]
            name = rule.get("drgName") or (DRG_MAP.get(code) or {}).get("description", "")
            conds = rule.get("conditions") or []
            rule_desc = " + ".join(conds) if conds else ("上海补充编码清单" if adrg_subrule else "默认组")
            if adrg_subrule and conds:
                rule_desc = f"补充清单 + {rule_desc}"
            trace.append({
                "state": "passed",
                "title": f"DRG · {code} {name}",
                "detail": f"命中上海细分组规则：{rule_desc}",
            })
            return {
                "scheme": "sh_drg", "status": "matched",
                "hit": {
                    "code": code, "name": name,
                    "weight": None, "fee": None,
                    "label": "上海 DRG 2.0（开源版不含权重）",
                },
                "path": {
                    "mdc": {"code": mdc["code"], "name": mdc["name"]},
                    "adrg": {"code": adrg["code"], "name": adrg["name"]},
                    "drg": {"code": code, "name": name, "rule": rule_desc},
                },
                "trace": trace,
            }

    trace.append({"state": "blocked", "title": "DRG 细分组未命中", "detail": f"已进入 {adrg['code']}，但未命中上海 DRG 2.0 细分组。"})
    return {
        "scheme": "sh_drg", "status": "unmatched", "hit": None,
        "message": f"已进入 {adrg['code']}，但未命中上海 DRG 2.0 细分组。",
        "path": {
            "mdc": {"code": mdc["code"], "name": mdc["name"]},
            "adrg": {"code": adrg["code"], "name": adrg["name"]},
            "drg": None,
        },
        "trace": trace,
    }


def catalog() -> dict:
    return {
        "scheme": "sh_drg",
        "mdcCount": len(MDC_LIST),
        "adrgCount": len(ADRG_LIST),
        "drgCount": len(DRG_RULES),
        "referenceCount": 0,
    }


def search_catalog(kind: str, query: str, limit: int = 10) -> list[dict]:
    names = _DX_NAMES if kind == "dx" else _OP_NAMES
    query = str(query or "").strip()
    if len(query) < 2:
        return []
    code_query = norm(query)
    exact, starts, contains = [], [], []
    for code, name in names.items():
        item = {"code": code, "name": name}
        if kind == "dx":
            if code in MCC_MAP:
                item["ccType"] = "MCC"
            elif code in CC_MAP:
                item["ccType"] = "CC"
        if code == code_query:
            exact.append(item)
        elif code.startswith(code_query):
            if len(starts) < limit:
                starts.append(item)
        elif code_query in code or (name and query in name):
            if len(contains) < limit:
                contains.append(item)
    return (exact + starts + contains)[:limit]
