# -*- coding: utf-8 -*-
"""
把抖店豆包运营导出的 data.json 建成 SQLite 库。

用法:
    python scripts/build_db.py [data.json] [输出.db]
    python scripts/build_db.py                          # 用默认路径

也被 doubao.py 自动调用（首次运行时数据库不存在会自动建）。
"""
import hashlib
import tempfile
import json
import os
import sqlite3
import sys

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(BASE, "data", "raw", "data.json")
DB = os.path.join(BASE, "data", "doubao.db")

SCHEMA = """
DROP TABLE IF EXISTS cats;
DROP TABLE IF EXISTS dims;
DROP TABLE IF EXISTS q;
DROP TABLE IF EXISTS queries;
DROP TABLE IF EXISTS meta;

CREATE TABLE cats (
  id      INTEGER PRIMARY KEY,
  l1      TEXT,
  l2      TEXT,
  l3      TEXT,
  path    TEXT
);

CREATE TABLE dims (
  id      INTEGER PRIMARY KEY,
  name    TEXT
);

CREATE TABLE q (
  cat_id  INTEGER,
  dim_id  INTEGER,
  pri     INTEGER,      -- 0=P0 核心决策 / 1=P1 重要 / 2=P2 其他
  rk      INTEGER,      -- 该类目内看板的「问询排名」序号（0 起，越小越热）
  txt     TEXT
);
CREATE INDEX idx_q_cat ON q(cat_id);
CREATE INDEX idx_q_dim ON q(dim_id);
CREATE INDEX idx_q_pri ON q(pri);

CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
"""

FTS = """
CREATE VIRTUAL TABLE queries USING fts5(txt, cat_id UNINDEXED, dim_id UNINDEXED, pri UNINDEXED, tokenize="unicode61");
"""

FTS_POPULATE = """
INSERT INTO queries(txt, cat_id, dim_id, pri)
SELECT txt, cat_id, dim_id, pri FROM q;
"""


def build(src=RAW, db=DB):
    """data.json → SQLite。返回统计 dict，供调用方打印或校验。"""
    if not os.path.exists(src):
        raise SystemExit(
            f"找不到数据文件: {src}\n"
            f"  如果你手上有看板 HTML，先运行:\n"
            f"    python scripts/extract_from_html.py <看板.html>"
        )

    with open(src, "rb") as source:
        raw = source.read()
    source_sha256 = hashlib.sha256(raw).hexdigest()
    d = json.loads(raw.decode("utf-8-sig"))

    if not isinstance(d, dict):
        raise ValueError("数据根节点必须是对象")
    for k in ("cats", "names", "fac"):
        if k not in d:
            raise SystemExit(f"❌ 数据文件缺少字段 `{k}`，不是标准的看板导出数据")

    names, cats, fac = d["names"], d["cats"], d["fac"]

    if not isinstance(cats, list) or not isinstance(names, list) or not isinstance(fac, dict):
        raise ValueError("cats/names必须为数组，fac必须为对象")
    if any(not isinstance(n, str) for n in names):
        raise ValueError("维度名称必须为字符串")
    ids = set()
    for c in cats:
        if not isinstance(c, list) or len(c) != 4 or type(c[0]) is not int or any(not isinstance(v, str) for v in c[1:]):
            raise ValueError("类目必须包含整数ID和三级名称")
        if c[0] in ids:
            raise ValueError("类目ID重复")
        ids.add(c[0])
    for cid, dims in fac.items():
        if int(cid) not in ids or not isinstance(dims, list):
            raise ValueError("问询引用未知类目或维度格式错误")
        seen = set()
        for r in dims:
            if not isinstance(r, list) or len(r) != 3:
                raise ValueError("问询维度应包含ID、优先级、问句数组")
            dim, pri, qs = r
            if type(dim) is not int or not 0 <= dim < len(names) or dim in seen:
                raise ValueError("维度ID无效或重复")
            seen.add(dim)
            if type(pri) is not int or pri not in (0, 1, 2) or not isinstance(qs, list) or any(not isinstance(q, str) for q in qs):
                raise ValueError("优先级或问句格式错误")

    os.makedirs(os.path.dirname(os.path.abspath(db)), exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".doubao-", suffix=".db", dir=os.path.dirname(os.path.abspath(db)))
    os.close(fd)
    try:
        return _populate(d, temporary, db, source_sha256)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def _populate(d, temporary, db, source_sha256):
    names, cats, fac = d["names"], d["cats"], d["fac"]
    con = sqlite3.connect(temporary)
    try:
        cur = con.cursor()
        cur.executescript(SCHEMA)

        cur.executemany(
            "INSERT INTO cats(id,l1,l2,l3,path) VALUES (?,?,?,?,?)",
            [(c[0], c[1], c[2], c[3], f"{c[1]} / {c[2]} / {c[3]}") for c in cats],
        )
        cur.executemany(
            "INSERT INTO dims(id,name) VALUES (?,?)",
            [(i, n) for i, n in enumerate(names)],
        )

        rows = []
        for cid_str, dimrows in fac.items():
            cid = int(cid_str)
            # dimrows 的顺序就是看板「问询排名（从多到少）」的顺序，必须存下来：
            # 问句条数被截断到 4 之后，这个排名是唯一还完整的真实热度信号
            for rk, (dim_id, pri, qs) in enumerate(dimrows):
                for q in qs:
                    rows.append((cid, dim_id, pri, rk, q))
        cur.executemany("INSERT INTO q(cat_id,dim_id,pri,rk,txt) VALUES (?,?,?,?,?)", rows)

        cur.executescript(FTS)
        cur.executescript(FTS_POPULATE)

        cur.executemany(
            "INSERT INTO meta(k,v) VALUES (?,?)",
            [
                ("source_sha256", source_sha256),
                ("total_cats", str(len(cats))),
                ("total_dims_inst", str(sum(len(dimrows) for dimrows in fac.values()))),
                ("total_q", str(len(rows))),
                ("total_dim_names", str(len(names))),
                ("declared_q", str((d.get("total") or {}).get("qs", ""))),
                ("qs_keep", str(d.get("qsKeep", ""))),
                ("source", "用户导入的问询快照"),
            ],
        )
        con.commit()

        stats = {
            "db": db,
            "cats": cur.execute("SELECT COUNT(*) FROM cats").fetchone()[0],
            "dims_inst": cur.execute(
                "SELECT COUNT(*) FROM (SELECT DISTINCT cat_id,dim_id FROM q)"
            ).fetchone()[0],
            "dim_names": cur.execute("SELECT COUNT(*) FROM dims").fetchone()[0],
            "q": cur.execute("SELECT COUNT(*) FROM q").fetchone()[0],
            "declared_q": (d.get("total") or {}).get("qs", ""),
        }
        con.close()
        os.replace(temporary, db)
        return stats
    finally:
        con.close()


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else RAW
    db = sys.argv[2] if len(sys.argv) > 2 else DB
    s = build(src, db)

    print(f"✅ 建库完成: {s['db']}")
    print(f"   类目: {s['cats']}")
    print(f"   维度实例: {s['dims_inst']}")
    print(f"   维度词条: {s['dim_names']}")
    print(f"   买家问句: {s['q']}")
    if s["declared_q"] and s["q"] < s["declared_q"]:
        print(f"   看板声明 {s['declared_q']} 条，实际存下 {s['q']} 条"
              f"（问句可能按导出配置截断，不能代表人数或搜索量）")


if __name__ == "__main__":
    main()
