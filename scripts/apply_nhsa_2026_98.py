"""按《医保办函〔2026〕98号》为国家 CHS-DRG 3.0 与 CHS-DIP 3.0 打补丁。

纯 Python 标准库实现（zipfile + xml.etree.ElementTree），无需安装 openpyxl：
1. 保留原始 .xlsx 不动，在 data/source/ 下另存两份已更新的 .xlsx（保留原有全部样式、列宽、筛选与公式）：
   - 按病组（DRG）付费3.0版分组方案配置信息（更新_医保办函2026-98号）.xlsx
   - 按病种分值（DIP）付费3.0版分组方案（医保办函2026-98号）.xlsx
2. 同步更新运行快照 data/drg_rules.json（从新 DRG 工作簿语义导出校验）与 data/rules.json。
3. 脚本幂等，可重复执行。

用法：python scripts/apply_nhsa_2026_98.py
"""

from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "data" / "source"
ARCHIVE_DIR = ROOT.parent / "历史版本_DRG-DIP3.0原表"
DRG_DST = SOURCE_DIR / "按病组（DRG）付费3.0版分组方案配置信息（更新_医保办函2026-98号）.xlsx"
DIP_DST = SOURCE_DIR / "按病种分值（DIP）付费3.0版分组方案（医保办函2026-98号）.xlsx"
DRG_SRC = next(
    (p for p in (
        ARCHIVE_DIR / "按病组（DRG）付费3.0版分组方案配置信息（更新）.xlsx",
        SOURCE_DIR / "按病组（DRG）付费3.0版分组方案配置信息（更新）.xlsx",
        DRG_DST,
    ) if p.exists()),
    DRG_DST,
)
DIP_SRC = next(
    (p for p in (
        ARCHIVE_DIR / "按病种分值（DIP）付费3.0版分组方案.xlsx",
        SOURCE_DIR / "按病种分值（DIP）付费3.0版分组方案.xlsx",
        DIP_DST,
    ) if p.exists()),
    DIP_DST,
)
DRG_JSON = ROOT / "data" / "drg_rules.json"
DIP_JSON = ROOT / "data" / "rules.json"

from xml.sax.saxutils import escape

NS_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"s": NS_S, "r": NS_R}


def _register_xml_namespaces(xml_bytes: bytes) -> None:
    text = xml_bytes[:4096].decode("utf-8", errors="ignore")
    for prefix, uri in re.findall(r'xmlns(?::([A-Za-z0-9_]+))?="([^"]+)"', text):
        ET.register_namespace(prefix or "", uri)


def _serialize_sheet(xml_bytes: bytes, root: ET.Element) -> bytes:
    _register_xml_namespaces(xml_bytes)
    orig_text = xml_bytes.decode("utf-8")
    m_orig = re.search(r"<worksheet\b[^>]*>", orig_text)
    body = ET.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8")
    if m_orig:
        body = re.sub(r"<worksheet\b[^>]*>", m_orig.group(0), body, count=1)
    return body.encode("utf-8")

PATCH_TAG = "医保办函〔2026〕98号"

# ── 附件 1：DRG 3.0 调整清单 ─────────────────────────────────────────────
RECTAL_OP_MAP = {
    "48.3600x001": ("48.3200x004", "内镜下直肠病损氩离子凝固术"),
    "48.3600x002": ("48.3508", "内镜下直肠病损切除术"),
    "48.3600x003": ("48.3509", "内镜下直肠黏膜下剥离术(ESD)"),
    "48.3600x004": ("48.3510", "内镜下直肠黏膜切除术(EMR)"),
    "48.3600x005": ("48.3511", "内镜下直肠病损光动力治疗术(PDT)"),
    "48.3600x006": ("48.3512", "内镜下经黏膜下隧道直肠病损切除术(STER)"),
    "48.3600x007": ("48.3513", "经肛门内镜下直肠病变微创手术[TEM]"),
}

DRG_SET_ADDITIONS = [
    ("DI_G00", "K43.900", "腹疝，不伴有梗阻或坏疽（上腹的）", "DI"),
    ("DI_GZ1", "K43.900", "腹疝，不伴有梗阻或坏疽（上腹的）", "DI"),
    ("OP_GK3", "45.4200", "内镜下大肠息肉切除术", "OP"),
    ("OP_RA2", "45.4200", "内镜下大肠息肉切除术", "OP"),
    ("OP_RA4", "45.4200", "内镜下大肠息肉切除术", "OP"),
    ("OP_VJ1", "45.4200", "内镜下大肠息肉切除术", "OP"),
    ("OP_ZJ1", "45.4200", "内镜下大肠息肉切除术", "OP"),
    ("OP1_HC1", "51.8800", "内镜去除胆管结石", "OP"),
    ("OP_HC2", "51.8800", "内镜去除胆管结石", "OP"),
]

DRG_EXCLUSION_ADDITIONS = [
    ("EX_62", "K43.900", "腹疝，不伴有梗阻或坏疽（上腹的）"),
]

# ── 附件 3：DIP 3.0 重复手术操作删除 / 去重 ──────────────────────────────
# delete: 删除指定编码（及对应名称）；dedup: 保留首次出现，删除后续重复项。
DIP_DEDUP_RULES = {
    "107": ("delete", "50.3x05"),
    "326": ("delete", "83.3900x017"),
    "361": ("delete", "68.2912"),
    "722": ("dedup", "39.5004"),
    "740": ("dedup", "39.5004"),
    "923": ("delete", "53.1200x001"),
    "931": ("delete", "53.1200x001"),
    "1033": ("dedup", "51.8800x009"),
    "1143": ("delete", "26.1100x001"),
    "1231": ("dedup", "77.6501"),
}

DIP_RECTAL_OP_MAP = {k: v[0] for k, v in RECTAL_OP_MAP.items() if k != "48.3600x007"}


def _col_letters(ref: str) -> str:
    return "".join(ch for ch in ref if ch.isalpha())


def _sheet_targets(zf: zipfile.ZipFile) -> dict[str, str]:
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    rmap = {el.attrib["Id"]: el.attrib["Target"] for el in rels}
    out = {}
    for sh in wb.findall(".//s:sheets/s:sheet", NS):
        rid = sh.attrib[f"{{{NS_R}}}id"]
        tgt = rmap[rid].lstrip("/")
        if not tgt.startswith("xl/"):
            tgt = "xl/" + tgt
        out[sh.attrib["name"]] = tgt
    return out


class SharedStrings:
    def __init__(self, xml_bytes: bytes):
        self.orig_text = xml_bytes.decode("utf-8")
        root = ET.fromstring(xml_bytes)
        self.items: list[str] = []
        self.index: dict[str, int] = {}
        self.appended: list[str] = []
        for i, si in enumerate(root.findall("s:si", NS)):
            txt = "".join(t.text or "" for t in si.iter(f"{{{NS_S}}}t"))
            self.items.append(txt)
            self.index.setdefault(txt, i)

    def get_or_add(self, text: str) -> int:
        if text in self.index:
            return self.index[text]
        idx = len(self.items)
        self.items.append(text)
        self.index[text] = idx
        sp = ' xml:space="preserve"' if (text.startswith(" ") or text.endswith(" ") or "  " in text) else ""
        self.appended.append(f'<si><t{sp}>{escape(text)}</t></si>')
        return idx

    def to_bytes(self) -> bytes:
        text = self.orig_text
        if self.appended:
            end_idx = text.rfind("</sst>")
            if end_idx == -1:
                raise ValueError("Invalid sharedStrings.xml: missing </sst>")
            text = text[:end_idx] + "".join(self.appended) + text[end_idx:]
            text = re.sub(r'uniqueCount="\d+"', f'uniqueCount="{len(self.items)}"', text, count=1)
            m_cnt = re.search(r'count="(\d+)"', text)
            if m_cnt and int(m_cnt.group(1)) < len(self.items):
                text = re.sub(r'count="\d+"', f'count="{len(self.items)}"', text, count=1)
        return text.encode("utf-8")


def _cell_text(cell: ET.Element, ss: SharedStrings) -> str:
    t = cell.attrib.get("t", "")
    if t == "inlineStr":
        return "".join(el.text or "" for el in cell.iter(f"{{{NS_S}}}t"))
    v = cell.find("s:v", NS)
    if v is None or v.text is None:
        return ""
    if t == "s":
        return ss.items[int(v.text)]
    return v.text


def _set_cell_str(cell: ET.Element, text: str, ss: SharedStrings) -> None:
    for child in list(cell):
        cell.remove(child)
    cell.set("t", "s")
    v = ET.SubElement(cell, f"{{{NS_S}}}v")
    v.text = str(ss.get_or_add(text))


def _update_dimension(sheet_root: ET.Element, max_row: int) -> None:
    dim = sheet_root.find("s:dimension", NS)
    if dim is None:
        return
    ref = dim.attrib.get("ref", "")
    m = re.fullmatch(r"([A-Z]+\d+):([A-Z]+)(\d+)", ref)
    if m and max_row > int(m.group(3)):
        dim.set("ref", f"{m.group(1)}:{m.group(2)}{max_row}")


def _make_appended_row(template_row: ET.Element, row_num: int, col_values: list[tuple[str, str]], ss: SharedStrings) -> ET.Element:
    styles = {_col_letters(c.attrib.get("r", "")): c.attrib.get("s") for c in template_row.findall("s:c", NS)}
    row_el = ET.Element(f"{{{NS_S}}}row", {"r": str(row_num)})
    if "ht" in template_row.attrib:
        row_el.set("ht", template_row.attrib["ht"])
    for col, val in col_values:
        c = ET.SubElement(row_el, f"{{{NS_S}}}c", {"r": f"{col}{row_num}"})
        if styles.get(col):
            c.set("s", styles[col])
        _set_cell_str(c, val, ss)
    return row_el


def _apply_dip_dedup(code_str: str, name_str: str, mode: str, target: str) -> tuple[str, str, int]:
    codes = code_str.split("|")
    names = name_str.split("|")
    if len(codes) != len(names):
        raise ValueError(f"代码与名称数量不一致: {len(codes)} vs {len(names)} ({code_str})")
    t_low = target.lower()
    new_codes, new_names = [], []
    seen = False
    removed = 0
    for c, n in zip(codes, names):
        is_target = c.strip().lower() == t_low
        if mode == "delete" and is_target:
            removed += 1
            continue
        if mode == "dedup" and is_target:
            if seen:
                removed += 1
                continue
            seen = True
        new_codes.append(c)
        new_names.append(n)
    return "|".join(new_codes), "|".join(new_names), removed


def _replace_dip_rectal_codes(code_str: str) -> tuple[str, int]:
    if not code_str:
        return code_str, 0
    count = 0
    out = []
    for part in code_str.split("|"):
        key = part.strip().lower()
        if key in DIP_RECTAL_OP_MAP:
            out.append(DIP_RECTAL_OP_MAP[key])
            count += 1
        else:
            out.append(part)
    return "|".join(out), count


def patch_drg_workbook() -> dict:
    with zipfile.ZipFile(DRG_SRC, "r") as z:
        entries = {info.filename: (info, z.read(info.filename)) for info in z.infolist()}
        targets = _sheet_targets(z)
    ss = SharedStrings(entries["xl/sharedStrings.xml"][1])
    set_path = targets["集合"]
    excl_path = targets["排除表"]

    # Patch 集合
    set_root = ET.fromstring(entries[set_path][1])
    sheet_data = set_root.find("s:sheetData", NS)
    rows = sheet_data.findall("s:row", NS)
    existing_pairs = set()
    replaced_ops = 0
    has_op_all = False
    max_row = 0
    template_row = rows[1]
    for r in rows:
        rn = int(r.attrib["r"])
        if rn > max_row:
            max_row = rn
        cells = {_col_letters(c.attrib["r"]): c for c in r.findall("s:c", NS)}
        if rn == 1 or "A" not in cells or "B" not in cells:
            continue
        s_code = _cell_text(cells["A"], ss).strip()
        icd = _cell_text(cells["B"], ss).strip()
        if s_code == "OP_ALL":
            has_op_all = True
        low = icd.lower()
        if low in RECTAL_OP_MAP:
            new_code, _ = RECTAL_OP_MAP[low]
            _set_cell_str(cells["B"], new_code, ss)
            icd = new_code
            replaced_ops += 1
        existing_pairs.add((s_code, icd.upper()))

    add_list = list(DRG_SET_ADDITIONS)
    if has_op_all:
        add_list.extend([
            ("OP_ALL", "45.4200", "内镜下大肠息肉切除术", "OP"),
            ("OP_ALL", "51.8800", "内镜去除胆管结石", "OP"),
        ])
    added_sets = 0
    for s_code, icd, name, kind in add_list:
        if (s_code, icd.upper()) in existing_pairs:
            continue
        max_row += 1
        sheet_data.append(_make_appended_row(template_row, max_row, [("A", s_code), ("B", icd), ("C", name), ("D", kind)], ss))
        existing_pairs.add((s_code, icd.upper()))
        added_sets += 1
    _update_dimension(set_root, max_row)

    # Patch 排除表
    excl_root = ET.fromstring(entries[excl_path][1])
    ex_data = excl_root.find("s:sheetData", NS)
    ex_rows = ex_data.findall("s:row", NS)
    ex_pairs = set()
    ex_max_row = 0
    ex_template = ex_rows[1]
    for r in ex_rows:
        rn = int(r.attrib["r"])
        if rn > ex_max_row:
            ex_max_row = rn
        cells = {_col_letters(c.attrib["r"]): c for c in r.findall("s:c", NS)}
        if rn == 1 or "A" not in cells or "B" not in cells:
            continue
        ex_pairs.add((_cell_text(cells["A"], ss).strip(), _cell_text(cells["B"], ss).strip().upper()))

    added_excl = 0
    for s_code, icd, name in DRG_EXCLUSION_ADDITIONS:
        if (s_code, icd.upper()) in ex_pairs:
            continue
        ex_max_row += 1
        ex_data.append(_make_appended_row(ex_template, ex_max_row, [("A", s_code), ("B", icd), ("C", name)], ss))
        ex_pairs.add((s_code, icd.upper()))
        added_excl += 1
    _update_dimension(excl_root, ex_max_row)

    updates = {
        "xl/sharedStrings.xml": ss.to_bytes(),
        set_path: _serialize_sheet(entries[set_path][1], set_root),
        excl_path: _serialize_sheet(entries[excl_path][1], excl_root),
    }
    with zipfile.ZipFile(DRG_DST, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for fname, (info, raw) in entries.items():
            zout.writestr(info, updates.get(fname, raw))

    return {
        "drg_xlsx": str(DRG_DST),
        "replaced_rectal_set_rows": replaced_ops,
        "added_set_rows": added_sets,
        "added_exclusion_rows": added_excl,
        "has_op_all_sheet_rows": has_op_all,
    }


def export_drg_json_from_patched() -> dict:
    sys.path.insert(0, str(ROOT / "scripts"))
    import export_drg_rules
    export_drg_rules.export(DRG_DST, DRG_JSON)
    data = json.loads(DRG_JSON.read_text(encoding="utf-8"))
    data["nhsaPatch"] = PATCH_TAG
    DRG_JSON.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return {
        "drg_json_sets": len(data["sets"]),
        "drg_json_ex62_len": len(data["exclusions"]["EX_62"]),
        "drg_json_has_k43900": "K43.900" in data["sets"]["DI_GZ1"],
        "drg_json_has_454200": "45.4200" in data["sets"]["OP_GK3"],
        "drg_json_has_518800": "51.8800" in data["sets"]["OP1_HC1"] and "51.8800" in data["sets"]["OP_HC2"],
    }


def patch_dip_workbook() -> dict:
    with zipfile.ZipFile(DIP_SRC, "r") as z:
        entries = {info.filename: (info, z.read(info.filename)) for info in z.infolist()}
        targets = _sheet_targets(z)
    ss = SharedStrings(entries["xl/sharedStrings.xml"][1])
    bx_path = targets["二、并项规则下的核心病种"]
    jc_path = targets["四、基础规则下的核心病种"]

    rectal_replaced = 0
    dedup_removed = 0
    dedup_rows_hit = []

    def patch_sheet(path: str, is_bx: bool) -> bytes:
        nonlocal rectal_replaced, dedup_removed
        sh_root = ET.fromstring(entries[path][1])
        sd = sh_root.find("s:sheetData", NS)
        for r in sd.findall("s:row", NS):
            rn = int(r.attrib["r"])
            if rn <= 2:
                continue
            cells = {_col_letters(c.attrib["r"]): c for c in r.findall("s:c", NS)}
            seq = _cell_text(cells["B"], ss).strip() if "B" in cells else ""
            if is_bx and seq in DIP_DEDUP_RULES and "E" in cells and "F" in cells:
                mode, target = DIP_DEDUP_RULES[seq]
                new_e, new_f, rem = _apply_dip_dedup(_cell_text(cells["E"], ss), _cell_text(cells["F"], ss), mode, target)
                if rem:
                    _set_cell_str(cells["E"], new_e, ss)
                    _set_cell_str(cells["F"], new_f, ss)
                    dedup_removed += rem
                    dedup_rows_hit.append(f"BX-{seq}")
            for col in (("E", "G") if is_bx else ("E",)):
                if col not in cells:
                    continue
                old_val = _cell_text(cells[col], ss)
                new_val, cnt = _replace_dip_rectal_codes(old_val)
                if cnt:
                    _set_cell_str(cells[col], new_val, ss)
                    rectal_replaced += cnt
        return _serialize_sheet(entries[path][1], sh_root)

    updates = {
        bx_path: patch_sheet(bx_path, True),
        jc_path: patch_sheet(jc_path, False),
        "xl/sharedStrings.xml": ss.to_bytes(),
    }
    with zipfile.ZipFile(DIP_DST, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for fname, (info, raw) in entries.items():
            zout.writestr(info, updates.get(fname, raw))

    return {
        "dip_xlsx": str(DIP_DST),
        "rectal_replaced": rectal_replaced,
        "dedup_removed": dedup_removed,
        "dedup_rows": dedup_rows_hit,
    }


def patch_dip_json() -> dict:
    data = json.loads(DIP_JSON.read_text(encoding="utf-8"))
    sheets = data["sheets"]
    rectal_replaced = 0
    dedup_removed = 0
    for sec in ("bx", "jc"):
        for row in sheets[sec]["rows"]:
            v = row["v"]
            seq = str(v[1]).strip() if len(v) > 1 else ""
            if sec == "bx" and seq in DIP_DEDUP_RULES and len(v) > 5:
                mode, target = DIP_DEDUP_RULES[seq]
                new_e, new_f, rem = _apply_dip_dedup(str(v[4]), str(v[5]), mode, target)
                if rem:
                    v[4], v[5] = new_e, new_f
                    dedup_removed += rem
            for idx in ((4, 6) if sec == "bx" else (4,)):
                if len(v) > idx and v[idx]:
                    new_val, cnt = _replace_dip_rectal_codes(str(v[idx]))
                    if cnt:
                        v[idx] = new_val
                        rectal_replaced += cnt
    data["nhsaPatch"] = PATCH_TAG
    data["patched_at"] = datetime.now(timezone.utc).isoformat()
    DIP_JSON.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return {
        "dip_json_rectal_replaced": rectal_replaced,
        "dip_json_dedup_removed": dedup_removed,
    }


def main():
    drg_xlsx_stat = patch_drg_workbook()
    drg_json_stat = export_drg_json_from_patched()
    dip_xlsx_stat = patch_dip_workbook()
    dip_json_stat = patch_dip_json()
    print(json.dumps({
        "drg_workbook": drg_xlsx_stat,
        "drg_json": drg_json_stat,
        "dip_workbook": dip_xlsx_stat,
        "dip_json": dip_json_stat,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
