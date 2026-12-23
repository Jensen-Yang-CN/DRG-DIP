"""将《河北省按病种分值（DIP）付费病种目录库（2026版）》导出为独立 JSON 快照。

纯标准库实现（zipfile + xml.etree.ElementTree），按工作表语义名称与表头解析，
不依赖工作表位置，也不依赖 openpyxl。

用法：python scripts/export_hb_dip_rules.py <工作簿路径>
"""

from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WORKBOOK = ROOT / "data" / "source" / "河北省按病种分值（DIP）付费病种目录库（2026版）.xlsx"
OUTPUT = ROOT / "data" / "hebei_dip_rules.json"

NS = {
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}


def _col_index(cell_ref: str) -> int:
    idx = 0
    for ch in cell_ref:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - 64)
        else:
            break
    return idx - 1


def _cell_text(raw: str, ctype: str, shared: list[str]) -> str:
    if ctype == "s":
        return shared[int(raw)].strip() if raw != "" else ""
    text = raw.strip()
    if ctype in ("", "n") and text:
        try:
            num = float(text)
            if num.is_integer():
                return str(int(num))
        except ValueError:
            pass
    return text


def read_workbook(path: Path) -> dict[str, list[tuple[int, list[str]]]]:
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
                    if ctype == "inlineStr" and is_el is not None:
                        val = "".join(t.text or "" for t in is_el.iter(f"{{{NS['s']}}}t")).strip()
                    elif v_el is not None and v_el.text is not None:
                        val = _cell_text(v_el.text, ctype, shared)
                    else:
                        val = ""
                    vals[ci] = val
                    if ci > max_c:
                        max_c = ci
                rows.append((row_num, [vals.get(i, "") for i in range(max_c + 1)]))
            result[name] = rows
        return result


def get_col(row: list[str], idx: int) -> str:
    return row[idx].strip() if idx < len(row) else ""


def export(source: Path, output: Path = OUTPUT) -> dict:
    sheets = read_workbook(source)
    required = [
        "一、先期分组",
        "二、诊断辅助细分-烧伤类病种",
        "三、诊断辅助细分-肿瘤类病种",
        "四、诊断辅助细分-结核类病种",
        "五、并向、基础规则",
        "六、综合病种",
        "七、不纳入分组的主要诊断列表",
        "八、不纳入分组的主要手术操作列表",
        "附表-结核耐药诊断列表",
        "附表-开放性手术(_KF结尾病种)",
    ]
    missing = [name for name in required if name not in sheets]
    if missing:
        raise SystemExit(f"缺少工作表: {missing}")

    # 1. 先期分组（河北表为 7 列：分类, 序号, 主诊断编码, 分组名称, 主操作/天龄, 操作名称/体重, 说明）
    xq = []
    for rn, r in sheets["一、先期分组"]:
        if get_col(r, 0) != "先期" or not get_col(r, 1).isdigit():
            continue
        num = int(get_col(r, 1))
        if num >= 16:
            xq.append({
                "row": rn, "category": "先期", "number": num, "kind": "国家核心",
                "dx": get_col(r, 2), "name": get_col(r, 3),
                "ageRule": get_col(r, 4), "weightRule": get_col(r, 5),
                "note": get_col(r, 6), "neonate": True,
            })
        else:
            xq.append({
                "row": rn, "category": "先期", "number": num, "kind": "国家核心",
                "dx": get_col(r, 2), "name": get_col(r, 3),
                "op": get_col(r, 4), "opName": get_col(r, 5),
                "note": get_col(r, 6), "neonate": False,
            })

    # 2. 烧伤类
    fz_burn = []
    for rn, r in sheets["二、诊断辅助细分-烧伤类病种"]:
        if get_col(r, 0) != "烧伤" or not get_col(r, 1).isdigit():
            continue
        fz_burn.append({
            "row": rn, "category": "烧伤", "number": int(get_col(r, 1)), "kind": "国家核心",
            "dx": get_col(r, 2), "dxName": get_col(r, 3),
            "otherDx": get_col(r, 4), "otherDxName": get_col(r, 5),
            "op": get_col(r, 6), "opName": get_col(r, 7),
            "otherOp": get_col(r, 8), "otherOpName": get_col(r, 9),
        })

    # 3. 肿瘤类
    fz_tumor = []
    for rn, r in sheets["三、诊断辅助细分-肿瘤类病种"]:
        if get_col(r, 0) != "肿瘤" or not get_col(r, 1).isdigit():
            continue
        fz_tumor.append({
            "row": rn, "category": "肿瘤", "number": int(get_col(r, 1)), "kind": "国家核心",
            "dx": get_col(r, 2), "dxName": get_col(r, 3),
            "otherDx": get_col(r, 4), "otherDxName": get_col(r, 5),
            "op": get_col(r, 6), "opName": get_col(r, 7),
        })

    # 4. 结核类
    fz_tb = []
    for rn, r in sheets["四、诊断辅助细分-结核类病种"]:
        if get_col(r, 0) != "结核" or not get_col(r, 1).isdigit():
            continue
        fz_tb.append({
            "row": rn, "category": "结核", "number": int(get_col(r, 1)), "kind": "国家核心",
            "dx": get_col(r, 2), "dxName": get_col(r, 3),
            "op": get_col(r, 4), "opName": get_col(r, 5),
            "resistant": get_col(r, 6) == "是", "note": get_col(r, 7),
        })

    # 5. 五、并向、基础规则（按第 1 列拆分为 bx 与 jc；跳过无序号孤立行并记录）
    bx, jc, skipped_orphans = [], [], []
    for rn, r in sheets["五、并向、基础规则"]:
        cat = get_col(r, 0)
        seq = get_col(r, 1)
        code = get_col(r, 2)
        if not seq.isdigit():
            if code and code != "病种编码":
                skipped_orphans.append({"row": rn, "code": code})
            continue
        if cat not in ("并项", "基础规则"):
            continue
        item = {
            "row": rn, "category": cat, "number": int(seq), "code": code,
            "dx": get_col(r, 3), "dxName": get_col(r, 4),
            "op": get_col(r, 5), "opName": get_col(r, 6),
            "otherOp": get_col(r, 7), "otherOpName": get_col(r, 8),
            "grassroots": get_col(r, 10),
            "kind": get_col(r, 11) or "本地核心",
            "openFracture": code.endswith("_KF"),
        }
        (bx if cat == "并项" else jc).append(item)

    # 6. 六、综合病种
    comprehensive = []
    for rn, r in sheets["六、综合病种"]:
        seq = get_col(r, 1)
        if not seq.isdigit():
            continue
        code = get_col(r, 2)
        suffix = code.split(":")[-1] if ":" in code else ""
        comprehensive.append({
            "row": rn, "category": get_col(r, 0), "number": int(seq), "code": code,
            "dx": get_col(r, 3), "dxName": get_col(r, 4),
            "suffix": suffix, "typeName": get_col(r, 9),
        })

    # 7 & 8. 排除表与附表
    excluded_dx = [
        {"row": rn, "code": get_col(r, 0), "name": get_col(r, 1)}
        for rn, r in sheets["七、不纳入分组的主要诊断列表"]
        if get_col(r, 0) and get_col(r, 0) not in ("主要诊断编码", "七、不纳入分组的主要诊断列表")
    ]
    excluded_op = [
        {"row": rn, "code": get_col(r, 0), "name": get_col(r, 1), "note": get_col(r, 2)}
        for rn, r in sheets["八、不纳入分组的主要手术操作列表"]
        if get_col(r, 0) and get_col(r, 0) not in ("主要手术操作编码", "八、不纳入分组的主要手术操作列表")
    ]
    tb_resistant = [
        {"row": rn, "code": get_col(r, 0), "name": get_col(r, 1)}
        for rn, r in sheets["附表-结核耐药诊断列表"]
        if get_col(r, 0) and get_col(r, 0) not in ("主要诊断编码", "附表-结核耐药诊断列表")
    ]
    open_fracture = [
        {"row": rn, "code": get_col(r, 0), "name": get_col(r, 1)}
        for rn, r in sheets["附表-开放性手术(_KF结尾病种)"]
        if get_col(r, 0) and get_col(r, 0) not in ("编码", "附表-开放性手术(_KF结尾病种)")
    ]

    # 清理编码中的换行符（如胃肠镜例外说明里的 \n）
    for item in excluded_op:
        item["note"] = re.sub(r"\s*\n\s*", "", item["note"])

    payload = {
        "edition": "河北省 DIP 2026 版（冀医保函〔2026〕87号）",
        "source": source.name,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "skippedOrphans": skipped_orphans,
        "sheetNames": {
            "xq": "一、先期分组",
            "fz_burn": "二、诊断辅助细分-烧伤类病种",
            "fz_tumor": "三、诊断辅助细分-肿瘤类病种",
            "fz_tb": "四、诊断辅助细分-结核类病种",
            "bx": "五、并向、基础规则（并项）",
            "jc": "五、并向、基础规则（基础规则）",
            "comprehensive": "六、综合病种",
            "excluded_dx": "七、不纳入分组的主要诊断列表",
            "excluded_op": "八、不纳入分组的主要手术操作列表",
            "tb_resistant": "附表-结核耐药诊断列表",
            "open_fracture": "附表-开放性手术(_KF结尾病种)",
        },
        "xq": xq,
        "fz_burn": fz_burn,
        "fz_tumor": fz_tumor,
        "fz_tb": fz_tb,
        "bx": bx,
        "jc": jc,
        "comprehensive": comprehensive,
        "excluded_dx": excluded_dx,
        "excluded_op": excluded_op,
        "tb_resistant": tb_resistant,
        "open_fracture": open_fracture,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return payload


def main():
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_WORKBOOK
    if not source.is_file():
        raise SystemExit(f"Workbook not found: {source}")
    payload = export(source)
    print(f"Exported {OUTPUT} ({OUTPUT.stat().st_size:,} bytes)")
    for k in ("xq", "fz_burn", "fz_tumor", "fz_tb", "bx", "jc", "comprehensive",
              "excluded_dx", "excluded_op", "tb_resistant", "open_fracture"):
        print(f"  {k}: {len(payload[k])}")
    if payload["skippedOrphans"]:
        print(f"  skippedOrphans: {payload['skippedOrphans']}")


if __name__ == "__main__":
    main()
