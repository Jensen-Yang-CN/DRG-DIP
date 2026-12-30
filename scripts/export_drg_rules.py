"""Export CHS-DRG 3.0 workbook rules and the matching reference table.

Pure standard library (zipfile + xml.etree.ElementTree) so it runs without openpyxl.
Supports both the initial workbook (ADRG has a leading blank column A) and the
updated workbook (ADRG starts at column A) by resolving ADRG columns via header names.

Usage:
    python scripts/export_drg_rules.py [workbook_path]
"""

from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "source" / "按病组（DRG）付费3.0版分组方案配置信息（更新_医保办函2026-98号）.xlsx"
REFERENCE = ROOT / "data" / "source" / "chs_drg_30_reference.js"
DESTINATION = ROOT / "data" / "drg_rules.json"

NS = {
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}


def code(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "").upper())


def clean_rule(value: object) -> str:
    text = str(value or "").replace("_x000D_", "\r").replace("_x000A_", "\n")
    return text.strip()


def _col_index(cell_ref: str) -> int:
    idx = 0
    for ch in cell_ref:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - 64)
        else:
            break
    return idx - 1


def _read_sheets(path: Path) -> dict[str, list[tuple[int, list[str]]]]:
    with zipfile.ZipFile(path) as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sroot.findall("s:si", NS):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['s']}}}t")))
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rmap = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels}
        result: dict[str, list[tuple[int, list[str]]]] = {}
        for sh in wb.findall(".//s:sheet", NS):
            name = sh.attrib["name"]
            rid = sh.attrib[f"{{{NS['r']}}}id"]
            target = rmap[rid].lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            root = ET.fromstring(zf.read(target))
            rows: list[tuple[int, list[str]]] = []
            for row_el in root.findall(".//s:sheetData/s:row", NS):
                row_num = int(row_el.attrib.get("r", len(rows) + 1))
                vals: dict[int, str] = {}
                max_c = -1
                for c in row_el.findall("s:c", NS):
                    ci = _col_index(c.attrib.get("r", ""))
                    if ci < 0:
                        continue
                    ctype = c.attrib.get("t", "")
                    v_el = c.find("s:v", NS)
                    is_el = c.find("s:is", NS)
                    if ctype == "s" and v_el is not None:
                        val = shared[int(v_el.text)]
                    elif ctype == "inlineStr" and is_el is not None:
                        val = "".join(t.text or "" for t in is_el.iter(f"{{{NS['s']}}}t"))
                    elif v_el is not None and v_el.text is not None:
                        val = v_el.text
                    else:
                        val = ""
                    vals[ci] = val
                    if ci > max_c:
                        max_c = ci
                rows.append((row_num, [vals.get(i, "") for i in range(max_c + 1)]))
            result[name] = rows
        return result


def _cell(row: list[str], idx: int) -> str:
    return row[idx] if 0 <= idx < len(row) else ""


def _order(raw: str) -> int:
    text = str(raw or "").strip()
    if not text:
        return 999
    return int(float(text))


def _header_map(row: list[str]) -> dict[str, int]:
    return {str(val or "").strip(): idx for idx, val in enumerate(row) if str(val or "").strip()}


def export(source_path: Path = SOURCE, destination: Path | None = DESTINATION) -> dict:
    sheets = _read_sheets(source_path)

    sets: dict[str, set[str]] = defaultdict(set)
    diagnoses: dict[str, str] = {}
    operations: dict[str, str] = {}
    for _, r in sheets["集合"][1:]:
        set_id, raw_code = _cell(r, 0), _cell(r, 1)
        name = _cell(r, 2).strip()
        if not set_id or not raw_code:
            continue
        identifier, icd = str(set_id).strip(), code(raw_code)
        sets[identifier].add(icd)
        if identifier.startswith("DI_") and name:
            diagnoses.setdefault(icd, name)
        elif identifier.startswith("OP") and name:
            operations.setdefault(icd, name)

    mdc = [
        {
            "code": _cell(r, 0).strip(),
            "name": _cell(r, 1).strip(),
            "rule": clean_rule(_cell(r, 2)),
            "order": _order(_cell(r, 3)),
            "row": index,
        }
        for index, r in sheets["MDC"]
        if index >= 3 and _cell(r, 0).strip() and _cell(r, 0).strip() != "0000"
    ]

    # 按表头名定位 ADRG 列，兼容旧版（A 列为空白、ADRG编码在 B 列）与更新版（ADRG编码在 A 列）。
    adrg_rows = sheets["ADRG"]
    if not adrg_rows:
        raise ValueError("ADRG 工作表为空")
    ahdr = _header_map(adrg_rows[0][1])
    required_adrg = ("ADRG编码", "ADRG名称", "ADRG规则", "所属MDC编码", "MDC内排序")
    missing_adrg = [col for col in required_adrg if col not in ahdr]
    if missing_adrg:
        raise ValueError(f"ADRG 表头缺少必要列: {missing_adrg}，实际表头: {adrg_rows[0][1]}")
    c_code, c_name, c_rule, c_mdc, c_ord = (ahdr[col] for col in required_adrg)

    adrg = [
        {
            "code": _cell(r, c_code).strip(),
            "name": _cell(r, c_name).strip(),
            "rule": clean_rule(_cell(r, c_rule)),
            "mdc": _cell(r, c_mdc).strip(),
            "order": _order(_cell(r, c_ord)),
            "row": index,
        }
        for index, r in adrg_rows
        if index >= 2 and _cell(r, c_code).strip() and _cell(r, c_code).strip() != "000"
    ]

    drg_rows = sheets["DRG"]
    dhdr = _header_map(drg_rows[0][1])
    required_drg = ("DRG", "DRG名称", "DRG规则", "所属ADRG编码", "所属MDC编码", "排序")
    missing_drg = [col for col in required_drg if col not in dhdr]
    if missing_drg:
        raise ValueError(f"DRG 表头缺少必要列: {missing_drg}，实际表头: {drg_rows[0][1]}")
    d_code, d_name, d_rule, d_adrg, d_mdc, d_ord = (dhdr[col] for col in required_drg)

    drg = [
        {
            "code": _cell(r, d_code).strip(),
            "name": _cell(r, d_name).strip(),
            "rule": clean_rule(_cell(r, d_rule)),
            "adrg": _cell(r, d_adrg).strip(),
            "mdc": _cell(r, d_mdc).strip(),
            "order": _order(_cell(r, d_ord)),
            "row": index,
        }
        for index, r in drg_rows
        if index >= 2 and _cell(r, d_code).strip() and _cell(r, d_code).strip() != "0000"
    ]

    cc = {}
    for _, r in sheets["CC"][1:]:
        raw_code = _cell(r, 0)
        if not raw_code:
            continue
        icd = code(raw_code)
        name = _cell(r, 1).strip()
        exclusion = _cell(r, 2).strip()
        severity = _cell(r, 3).strip()
        cc[icd] = {"type": severity, "exclusion": exclusion}
        if name:
            diagnoses.setdefault(icd, name)

    exclusions: dict[str, set[str]] = defaultdict(set)
    for _, r in sheets["排除表"][1:]:
        set_id, raw_code = _cell(r, 0).strip(), _cell(r, 1)
        if set_id and raw_code:
            icd = code(raw_code)
            exclusions[set_id].add(icd)
            name = _cell(r, 2).strip()
            if name:
                diagnoses.setdefault(icd, name)

    ref_text = REFERENCE.read_text(encoding="utf-8")
    pattern = re.compile(
        r'\[\s*"([A-Z]{2}\d[A-Z0-9])"\s*,\s*"([^"]*)"\s*,\s*'
        r'"([\d.]*)"\s*,\s*"([\d.]*)"\s*,\s*"([^"]*)"\s*,?\s*\]'
    )
    reference = {
        drg_code: {"name": name, "weight": weight or None, "fee": fee or None, "label": label or None}
        for drg_code, name, weight, fee, label in pattern.findall(ref_text)
    }
    if len(reference) != 825:
        raise ValueError(f"CHS-DRG 3.0 reference table has {len(reference)} rows, expected 825")

    result = {
        "scheme": "chs_drg_30",
        "source": source_path.name,
        "mdc": sorted(mdc, key=lambda r: r["order"]),
        "adrg": sorted(adrg, key=lambda r: (r["mdc"], r["order"])),
        "drg": sorted(drg, key=lambda r: (r["adrg"], r["order"])),
        "sets": {key: sorted(values) for key, values in sorted(sets.items())},
        "cc": cc,
        "exclusions": {key: sorted(values) for key, values in sorted(exclusions.items())},
        "diagnosisNames": diagnoses,
        "operationNames": operations,
        "reference": reference,
    }
    if destination is not None:
        destination.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return result


if __name__ == "__main__":
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else SOURCE
    if not src.is_file():
        raise SystemExit(f"Workbook not found: {src}")
    data = export(src)
    print(f"Exported from {src.name}: {len(data['mdc'])} MDC, {len(data['adrg'])} ADRG, "
          f"{len(data['drg'])} DRG, {len(data['sets'])} sets, {len(data['cc'])} CC, "
          f"{len(data['reference'])} reference rows")
