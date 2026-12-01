# -*- coding: utf-8 -*-
"""
从抖店「豆包运营 · 用户问询探索看板」导出的 HTML 里，抽出内嵌的 DATA → data/raw/data.json

看板是单文件 HTML，所有数据压在 <script> 里的 `const DATA = {...}` 中。
这个脚本把那段 JSON 原样抠出来，交给 build_db.py 建库。

用法:
    python scripts/extract_from_html.py <看板.html> [输出路径]
    python scripts/extract_from_html.py 原始看板.html
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = os.path.join(BASE, "data", "raw", "data.json")

# 不同版本的看板可能用不同的赋值写法，按可能性从高到低试
ANCHORS = ("const DATA = ", "const DATA=", "var DATA = ", "let DATA = ",
           "window.DATA = ", "window.__DATA__ = ")


def find_json(text, anchor):
    """从 anchor 之后找到第一个 JSON 对象/数组，按括号配对截出完整片段。

    不能用正则：JSON 里有大量转义引号和嵌套，只有逐个字符扫 + 字符串状态机才可靠。
    """
    i = text.find(anchor)
    if i < 0:
        return None
    i += len(anchor)
    while i < len(text) and text[i] not in "{[":
        i += 1
    if i >= len(text):
        return None

    open_ch = text[i]
    close_ch = "}" if open_ch == "{" else "]"
    depth = 0
    in_str = False
    escaped = False

    for j in range(i, len(text)):
        ch = text[j]
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[i:j + 1]
    return None


def main():
    if len(sys.argv) < 2:
        raise SystemExit(
            "用法: python scripts/extract_from_html.py <看板.html> [输出路径]\n"
            "  例: python scripts/extract_from_html.py 原始看板.html"
        )
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUT

    if not os.path.exists(src):
        raise SystemExit(f"找不到文件: {src}")

    with open(src, encoding="utf-8", errors="replace") as f:
        text = f.read()

    raw, used = None, None
    for anchor in ANCHORS:
        raw = find_json(text, anchor)
        if raw:
            used = anchor.strip()
            break

    if not raw:
        raise SystemExit(
            "❌ 没在 HTML 里找到 DATA 数据。\n"
            "   可能这不是「豆包运营」导出的看板，或数据被拆分成了外部文件。\n"
            "   检查方式：在 HTML 里搜 `const DATA` 或 `\"fac\"`。"
        )

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise SystemExit(f"❌ 数据片段解析失败（{e}），可能导出时被截断了")

    for k in ("cats", "names", "fac"):
        if k not in data:
            raise SystemExit(f"❌ DATA 缺少必需字段 `{k}`，不是标准看板数据")

    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

    # ── 统计与口径校验 ──
    names, cats, fac = data["names"], data["cats"], data["fac"]
    n_dim_inst = sum(len(v) for v in fac.values())
    n_q = sum(len(r[2]) for v in fac.values() for r in v)
    kept = data.get("qsKeep")
    declared = (data.get("total") or {}).get("qs")

    print(f"✅ 已提取: {out}  ({os.path.getsize(out) / 1024 / 1024:.1f} MB)")
    print(f"   命中写法: {used}")
    print(f"   三级类目 {len(cats)} / 维度词条 {len(names)} / 维度实例 {n_dim_inst} / 问句 {n_q}")

    if kept:
        print(f"   qsKeep = {kept}（导出时每个维度最多保留 {kept} 条问句）")
    if declared and n_q < declared:
        print(f"   ⚠️ 看板声明 {declared} 条，实际存下 {n_q} 条 —— "
              f"被裁掉 {declared - n_q} 条（{(1 - n_q / declared) * 100:.0f}%）。")
        print("      内嵌数据与看板声明数量不同；这些是保留问句，不能换算买家人数或搜索量。")

    print("\n下一步: python scripts/build_db.py")


if __name__ == "__main__":
    main()
