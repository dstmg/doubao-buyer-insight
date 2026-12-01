# -*- coding: utf-8 -*-
"""
抖店豆包买家问询洞察 · 查询工具
=====================================
子命令:
  search   按商品词找候选类目（含打分与理由）
  brief    输出判断素材包（写结论前的原料，最推荐先跑这条）
  data     导出某类目的完整问询数据（供分析）
  compare  横向对比：大盘标配缺项 / 本品低覆盖维度 / 候选对比类目
  report   生成 HTML 洞察报告
  stats    全局数据画像

示例:
  python doubao.py brief --product "高筋粉"
  python doubao.py search "高筋粉"
  python doubao.py data --cat 1000009871
  python doubao.py compare --cat 1000003515
  python doubao.py report --cat 1000003515 --product "止汗露" --compare 1000003513,1000003517 --out out.html
"""
import argparse
import hashlib
from contextlib import closing
import html as HTML
from urllib.parse import urlsplit
import json
import math
import os
import re
import sqlite3
import sys

sys.stdout.reconfigure(encoding="utf-8")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(BASE, "data", "doubao.db")
REPORTS = os.path.join(BASE, "data", "reports")
ALIASES = os.path.join(BASE, "data", "aliases.json")
CONCEPTS = os.path.join(BASE, "data", "concepts.json")

PRI_LABEL = {0: "P0", 1: "P1", 2: "P2"}
PRI_NAME = {0: "来源 P0 标签", 1: "重要", 2: "其他"}

# 常见维度 → 详情页可执行动作
ACTION_HINTS = {
    "品牌": "写清品牌 + 产地，别只写“正品”；买家在比“哪个牌子安全/实惠”",
    "适用场景": "列出具体场景清单（做吐司/做馒头/包饺子/炸油条…），按真实商品资料核对适用性",
    "材质": "写清材质全称与等级（如 304 不锈钢 / 100% 精梳棉），不要用“优质材料”",
    "适用人群": "写明适用与不适用人群（儿童/孕婴/三高/敏感肌），并标注禁忌",
    "产品类型": "标题与首图直接给出类型词，别让买家猜",
    "使用场景": "同「适用场景」，用买家原话的场景词",
    "尺寸": "给具体厘米数 + 对照参照物（可放 A4 纸对比图）",
    "尺寸规格": "给完整规格表，标清长宽高与公差",
    "包装形式": "写清袋装/罐装/真空/独立分装，标是否可重复封口",
    "包装规格": "给出每包克重 + 每箱包数 + 整箱重量",
    "净含量规格": "标最小规格与最大规格，方便买家按需选择",
    "容量": "给毫升/升数 + 实际可用容量",
    "保质期": "写清生产日期口径 + 保质月数 + 临期政策",
    "产地": "产地写到省市/产区（如新疆奇台、河套），产区本身就是卖点",
    "配料成分": "配料表原文照贴，不要只写“无添加”",
    "营养成分": "给每 100g 的蛋白/脂肪/碳水/钠数值",
    "储存条件": "写常温/冷藏/冷冻 + 开封后保存天数",
    "安全性": "给检测报告编号或认证（3C/质检/食品级）",
    "耐用性": "给使用寿命/耐磨次数/质保时长",
    "防水性能": "给防水等级（IPX 或实测水深时长）",
    "供电方式": "写电池型号/续航小时/是否可充电",
    "安装方式": "给安装步骤图或视频，标是否免打孔",
    "颜色": "给色卡实拍，注明显示器色差",
    "重量": "给净重与毛重，注明是否含包装",
    "面粉筋度": "写蛋白质含量区间 + 湿面筋值 + 适合做哪些具体面点（欧包/吐司/饼干）",
    "面团操作性能": "写明揉面手感、出膜难度、发酵容错率，按“新手友好度”分级",
    "面粉品类": "写清是高筋/中筋/低筋/全麦，以及它与雪晶粉、雪花粉等俗称的对应关系",
    "食用口感": "给口感描述（筋道/松软/麦香）+ 适合的具体做法",
    "原料麦种": "写清小麦品种与产地，讲清与普通小麦粉的差异",
    "增白剂添加情况": "依据真实配料表与产品证据说明添加情况，不编造零添加承诺",
    "执行标准": "核对商品实际执行标准后展示准确标准号，不套用示例标准",
    "独立分装": "强调每袋克重与独立密封，这是小家庭买家的核心诉求",
    "加工研磨工艺": "写石磨/低温研磨等工艺，并解释它带来的口感差异",
    "筋道度": "用“筋道”这个买家词，配拉面/饺子实拍",
    "延展性": "写可擀到多薄不断，配饺子皮/拉条实拍",
    "吸水性": "给吸水率百分比，说明和面加水比例",
    "耐糖类型": "高糖/低糖型必须标清，标错会直接导致发酵失败退货",
    "发酵性能": "写发酵时间与温度条件，只展示商家实际支持的售后条款",
    "酵母形态": "干酵母/鲜酵母/颗粒/块状标清，附换算比例",
    "适用制作品类": "列出能做的具体品类清单",
    "操作便捷性": "依据真实操作说明展示步骤，不作零失败承诺",
    "成品口感风味": "给风味描述 + 成品图",
    "耐温性能": "给耐受温度区间，讲清夏季运输是否失活",
    "祛味净味效果": "给实测时长（如 48 小时），别只写“持久”",
    "止汗效果": "给止汗时长与适用出汗强度（日常/运动/重度）",
    "产品剂型": "写清走珠/喷雾/膏体/贴片，剂型直接影响使用场景",
}


def action_for(name):
    if name in ACTION_HINTS:
        return ACTION_HINTS[name]
    # 包含关系兜底：如「原料产地」命中「产地」、「包装份量」命中「净含量规格」
    for k in sorted(ACTION_HINTS, key=lambda x: -len(x)):
        if len(k) >= 2 and k in name:
            return ACTION_HINTS[k]
    for k in sorted(SYNONYM, key=lambda x: -len(x)):
        if k in name:
            return action_for(SYNONYM[k])
    return f"在详情页明确写出「{name}」的具体值或等级，不要只写“优质/很好”"


# 买家换个叫法就匹配不上了，先归一到已有词条再取建议
SYNONYM = {
    "原料产地": "产地",
    "包装份量": "净含量规格",
    "单包规格": "净含量规格",
    "产品形态": "产品类型",
    "商品类型": "产品类型",
    "剂型": "产品剂型",
    "香型": "颜色",
    "口味": "食用口感",
    "风味": "食用口感",
}
# 改哪里 + 改造成本。成本 1=改一行文案；2=要补图/补数据/查报告；3=要动产品、包装或 SKU
DIM_POS = {
    "品牌": ("标题 · 主图", 1),
    "产地": ("详情页首屏", 1),
    "执行标准": ("详情页首屏", 1),
    "增白剂添加情况": ("详情页+配料表图", 2),
    "配料成分": ("详情页+配料表图", 2),
    "营养成分": ("详情页", 2),
    "保质期": ("详情页", 1),
    "储存条件": ("详情页", 1),
    "食用口感": ("详情页+成品图", 2),
    "适用场景": ("标题 · 主图", 1),
    "适用人群": ("详情页", 1),
    "产品类型": ("标题 · 主图", 1),
    "产品剂型": ("标题 · 主图", 1),
    "面粉品类": ("标题 · 主图", 1),
    "面粉筋度": ("详情页", 2),
    "面团操作性能": ("详情页", 2),
    "原料麦种": ("详情页", 2),
    "加工研磨工艺": ("详情页", 2),
    "包装形式": ("包装 / SKU", 3),
    "独立分装": ("包装 / SKU", 3),
    "净含量规格": ("SKU", 3),
    "包装规格": ("SKU", 3),
    "尺寸": ("详情页+尺寸图", 2),
    "尺寸规格": ("详情页+尺寸图", 2),
    "材质": ("详情页", 1),
    "重量": ("详情页", 1),
    "颜色": ("主图色卡", 2),
    "安全性": ("详情页+检测报告", 2),
    "耐用性": ("详情页", 2),
    "防水性能": ("详情页", 2),
    "供电方式": ("详情页", 1),
    "安装方式": ("详情页+安装图", 2),
    "止汗效果": ("详情页", 2),
    "祛味净味效果": ("详情页", 2),
    "耐糖类型": ("标题 · 详情页", 1),
    "发酵性能": ("详情页", 1),
    "酵母形态": ("标题 · 主图", 1),
}
PLACE_DEFAULT = ("详情页", 2)
# P0 为来源优先级标签，权重必须明显压过 P1，否则会出现「覆盖率高的 P1 排在 P0 前面」
PRI_WEIGHT = {0: 1.6, 1: 1.0, 2: 0.45}
EFFORT_NAME = {1: "改文案", 2: "补内容", 3: "动产品"}


def cov_cell(cov, base):
    """覆盖类目展示：只出现在本类目的维度，1/N 会误导成「没人问」，标成「专属」"""
    if cov <= 1:
        return '<span class="own" title="只有本类目定义了这个属性，兄弟类目没有对应维度">本类目单列</span>'
    return f"{cov}/{base}"


def dim_pos(name):
    return DIM_POS.get(name, PLACE_DEFAULT)


def build_actions(cats_data):
    """把 P0/P1 维度排成一张能照着做的清单：覆盖率越高、成本越低 = 越该先做"""
    seen, rows = set(), []
    base = max((c.get("cov_base") or 0) for c in cats_data) or 1
    for c in cats_data:
        for d in c["dims"]:
            if d["pri"] == 2 or d["name"] in seen:
                continue
            seen.add(d["name"])
            cov = d["cov"] or 0
            pct = cov / float(base) * 100
            place, effort = dim_pos(d["name"])
            # 成本做 0.6 次幂：让「成本」有影响但不至于压过 P0——P0 为来源标签
            score = pct * PRI_WEIGHT.get(d["pri"], 0.45) / (effort ** 0.6)
            rows.append(
                {
                    "name": d["name"],
                    "pri": d["pri"],
                    "cov": cov,
                    "base": base,
                    "pct": pct,
                    "place": place,
                    "effort": effort,
                    "score": score,
                    "action": action_for(d["name"]),
                }
            )
    # P0 是「必须做」，不能拿覆盖率打折；P1 才是「有余力再做」，按 ROI 排
    p0 = [r for r in rows if r["pri"] == 0]
    p1 = [r for r in rows if r["pri"] != 0]
    p0.sort(key=lambda x: (-x["pct"], x["effort"]))
    p1.sort(key=lambda x: -x["score"])
    rows = p0 + p1
    for i, r in enumerate(rows, 1):
        r["rank"] = i
        # 成本决定节奏，比「立刻/本周」这种含糊词实在
        r["band"] = {1: "今天可改", 2: "本周", 3: "需排期"}.get(r["effort"], "本周")
    return rows


def auto_insight(cats_data, focus=None):
    """Summarize retained evidence without inferring behavior or outcomes."""
    if not cats_data:
        return "未选择类目。"
    c = cats_data[0]
    dims = sorted(c["dims"], key=lambda d: d["rk"])
    lines = [f"> **一句话**：{c['cat']['l3']}保留了 {c['n_q']} 条问句、{c['n_dims']} 个维度。",
             "统计仅描述当前保留样本和类目覆盖，不代表搜索量、人数、决策顺序或成交效果。",
             "", "## 保留问句涉及的维度"]
    for d in dims[:6]:
        lines.append(f"- {d['name']}：来源标签 {PRI_LABEL[d['pri']]}，源数组位置 {d['rk'] + 1}，覆盖 {d.get('cov', 0)}/{c.get('cov_base', 0)} 个类目。")
    if focus:
        hits = sum(any(f in q for f in focus) for d in dims for q in d['qs'])
        lines.append(f"所选类目的 {c['n_q']} 条保留问句中，包含指定词的记录为 {hits} 条；这不是搜索频次。")
    lines += ["", "## 商品页待核对项目", "以下为检查建议，必须结合真实商品资料确认，不能据此编造参数或效果。"]
    for d in dims[:3]:
        lines.append(f"- {d['name']}：{action_for(d['name'])}")
    lines += ["", "## 保留问句参考"]
    for d in dims[:5]:
        if d['qs']:
            lines.append(f"- {d['qs'][0]}")
    return "\n".join(lines)


# ═══════════════════ 判断素材包（brief）═══════════════════
# 报告第 03 节的价值不在数据，在判断和动作。判断得由读得懂原话的人来下，
# 脚本只负责把"下判断要用到的证据"一次给全，不用再去翻库。
ASK_TAGS = [
    ("问标准 · 资质", r"执行标准|标准|GB|LS/T|认证|检测|检验|资质|3C|SC|报告"),
    ("问安全 · 添加", r"添加|防腐|香精|色素|激素|有害|安全|刺激|过敏|孕妇|宝宝|婴儿|儿童|有毒|甲醛"),
    ("问材质 · 成分", r"材质|材料|面料|填充|成分|工艺|木头|实木|塑料|玻璃|不锈钢|棉|绒"),
    ("问价格 · 优惠", r"多少钱|价格|贵|便宜|优惠|活动|包邮|运费|性价比|划算"),
    ("问包装 · 份量", r"包装|袋装|罐装|盒装|独立|分装|密封|小包|大包|份量|斤装|整箱|箱装"),
    ("问参数 · 规格", r"多少|几克|几斤|几厘米|几毫米|比例|含量|数值|尺寸|重量|容量|规格"
                    r"|\d+\s*(g|kg|克|斤|公斤|ml|毫升|l|升|cm|厘米|mm|毫米|度|%)"),
    ("问属性 · 程度", r"大不大|好不好|高不高|强不强|够不够|怎么样|行不行|是不是|有啥区别|什么区别|如何"),
    ("问功能 · 配置", r"功能|过热|定时|自动|静音|功率|档位|智能|遥控|预约|控温|恒温|防水|续航"),
    # 「有没有 / 想要 / 帮我找」是找货句式，必须排在做法前面 —— 否则「空气炸锅有没有过热保护」会被「炸」抢走
    ("问有无 · 找货", r"有没有|有卖|哪里有|哪里买|求推荐|帮我找|帮找|找一款|找几款|想要|想买|求个"),
    # 单字烹饪动词（炸/烤/蒸/煮/洗）会把「空气炸锅」「洗衣机」这类品类词当成动作，一律不收
    ("问做法 · 用途", r"做|揉|发酵|擀|包饺子|包包子|拉面|拉条|摊|拌|冲|泡"
                    r"|用来|适合|怎么用|能做什么|可以做|能做|什么用"),
    ("问对比 · 选购", r"哪个好|哪个牌子|牌子|品牌|排名|前十|榜单|推荐|区别|差别|对比|哪个更|选哪个"
                    r"|选什么|选哪种|怎么选|怎么挑|挑什么|比较好|好用|值得|入手|买哪种|还是"),
    ("问效果 · 时长", r"效果|管用|有用|多久|几天|多长时间|持久|保持|维持|有效|去除|去味|除臭"
                    r"|味道|臭味|异味|真的|会不会"),
    ("问售后 · 物流", r"发货|快递|物流|退货|退款|售后|保质|临期|破损"),
]
# 买家自己的用词，不是维度名 —— 维度是后台分类，这些才是他会打进搜索框的字
HOT_WORDS = ["做", "适合", "能", "可以", "推荐", "区别", "哪个", "小包", "独立", "分装",
             "添加", "标准", "安全", "味道", "颜色", "价格", "便宜", "包邮", "发货", "保质",
             "新手", "失败", "发不起来", "断", "粘", "筋道", "硬", "软", "含量", "比例",
             "尺寸", "重量", "耐用", "清洗", "异味", "过敏", "孕妇", "儿童", "正品", "产地"]


def ask_tag(txt):
    """一条问句归一类。按 ASK_TAGS 顺序取第一个命中 —— 顺序即优先级：
    「面粉多少钱一袋」要算价格，不能被后面的『袋』抢成包装。"""
    for tag, pat in ASK_TAGS:
        if re.search(pat, txt):
            return tag
    return "其他 · 未归类"


def ask_profile(cats_data):
    """买家在问什么：按问法归类，而不是按后台的维度分类"""
    bucket = {}
    for c in cats_data:
        for d in c["dims"]:
            for q in d["qs"]:
                bucket.setdefault(ask_tag(q), []).append(q)
    total = sum(len(v) for v in bucket.values()) or 1
    rows = sorted(bucket.items(), key=lambda kv: -len(kv[1]))
    return [{"tag": k, "n": len(v), "pct": len(v) / total * 100, "qs": v[:3]} for k, v in rows], total


def hot_words(cats_data, top=16):
    texts = [q for c in cats_data for d in c["dims"] for q in d["qs"]]
    hits = [(w, sum(1 for t in texts if w in t)) for w in HOT_WORDS]
    hits = [x for x in hits if x[1] >= 2]
    hits.sort(key=lambda x: -x[1])
    return hits[:top]


def focus_words(product, extra):
    """高亮词：太短或纯数字/字母的词会误伤，先过一遍"""
    ws = [x for x in re.split(r"[\s,，、/]+", product or "") if len(x) >= 3]
    if extra:
        ws += [x for x in re.split(r"[\s,，、/]+", extra) if len(x) >= 2]
    ws = [re.sub(r"^\d+|\d+$|[a-zA-Z]+$", "", x) or x for x in ws]
    return list(dict.fromkeys(ws))


# 商品名末尾的品类字：买家问「高筋」不问「高筋粉」，剥掉一层才是他真会打的字
CAT_SUFFIX = r"(粉|露|砂|膏|液|片|剂|霜|油|米|茶|垫|窝|箱|杯|锅|机|器|包|棒|贴)$"


def focus_stem(w):
    return re.sub(CAT_SUFFIX, "", w) or w


def count_txt(con, w):
    return con.execute("SELECT COUNT(DISTINCT txt) FROM q WHERE txt LIKE ?", (f"%{w}%",)).fetchone()[0]


def cmd_brief(args):
    """Export evidence with explicit denominators and review boundaries."""
    con = conn()
    try:
        ids = [int(x) for x in str(args.cat).split(",")] if args.cat else auto_match(con, args.product)
        cats_data = [fetch_cat(con, cid) for cid in ids]
        lines = [f"# 判断素材包 · {args.product}", "", auto_insight(cats_data, focus_words(args.product, args.focus)), "",
                 "## 问法分类（规则匹配）", "占比的分母为所选类目的保留问句记录数；分类不是买家连续行为或市场需求占比。"]
        rows, total = ask_profile(cats_data)
        for row in rows:
            lines.append(f"- {row['tag']}：{row['n']}/{total} 条（{row['pct']:.1f}%）")
        lines += ["", "## 保留样本用词"]
        lines += [f"- {word}：{count} 条记录包含该词" for word, count in hot_words(cats_data)]
        lines += ["", "## 写分析时的边界", "区分来源记录、规则统计与分析建议。给出数字的分母和样本范围；不得推断买家提问先后、推荐机制、搜索量、人数、成交或退货影响。商品参数、规格、标准和效果须有实际商品资料支持。覆盖低或未单列维度不代表没有需求。"]
        out = "\n".join(lines)
        if args.out:
            os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
            with open(args.out, "w", encoding="utf-8") as f:
                f.write(out)
            print(f"✅ 素材包已写入: {args.out}")
        else:
            print(out)
    finally:
        con.close()



# 买家问句里出现这些形态，说明他要的不是形容词，而是可核对的具体答案
ANS_PATTERNS = [
    ("标准号", r"GB\s*/?\s*T?\s*\d{3,5}|LS\s*/?\s*T|QB\s*/?\s*T|标准号|执行标准",
     "直接报出标准号，别只写“符合国家标准”"),
    ("具体百分比", r"\d+(?:\.\d+)?\s*%|百分之",
     "给出确切百分比，别写“含量高/很低”"),
    ("重量/容量", r"\d+(?:\.\d+)?\s*(?:kg|KG|g|克|千克|公斤|斤|ml|mL|毫升|升)",
     "列出可选规格，并说明每档适合几个人/用多久"),
    ("具体时长", r"\d+\s*(?:小时|天|分钟|周|个月)",
     "给可验证的时长（实测口径），别写“持久”"),
    ("配料表", r"配料表|成分表|配料|添加剂|香精|防腐剂",
     "贴配料表原文或实拍图，逐项说清有没有"),
    ("检测/认证", r"检测报告|质检|认证|3C|食品级|备案",
     "给报告编号或证书图，比一句“安全”有用"),
    ("对比选择", r"区别|差别|不一样|有什么不同|哪个好|哪个更|选哪|还是",
     "做一张对比表，把差异点列成行"),
    ("要明确结论", r"能不能|可不可以|可以吗|会不会|是不是|有没有|算不算",
     "先给是/否或能/不能，再补条件，别绕"),
    ("要推荐清单", r"推荐|推荐几款|哪些|求推荐|有啥",
     "给 3 款以内的明确推荐，附带适用条件"),
    ("要使用方法", r"怎么用|怎么选|如何|怎么保存|用法|教程|步骤",
     "给分步说明或实拍步骤图"),
    ("人群适配", r"敏感|孕妇|宝宝|儿童|老人|宠物|哺乳|过敏",
     "明说适用与不适用人群，附禁忌"),
]


def answer_styles(qs, limit=3):
    """从提问方式反推买家想要的答案形态：他问「有没有标准号」，你就得报号"""
    import re as _re

    hits = []
    for label, pat, tip in ANS_PATTERNS:
        matched = [q for q in qs if _re.search(pat, q)]
        if matched:
            hits.append((label, tip, len(matched), matched[0]))
    hits.sort(key=lambda x: -x[2])
    return hits[:limit]


def _lcs_len(a, b):
    """最长公共子串长度——比集合交集更能识别「麦类粉」和「米类粉」是一家人"""
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def _name_sim(a, b):
    """类目名相似度：让「麦类粉/面粉」优先匹配「米类粉/豆类粉/杂粮粉」，而不是「燕麦」「藜麦」"""
    pa = [x for x in a.replace("/", " ").split() if x] or [a]
    pb = [x for x in b.replace("/", " ").split()] or [b]
    best = 0.0
    for x in pa:
        for y in pb:
            n = _lcs_len(x, y)
            if n:
                best = max(best, n / float(max(len(x), len(y))))
    return best


def sibling_quotes(con, cat, own_dims=None, limit=14, max_sib=3):
    """同二级类目下、**名字最相近的**兄弟三级类目的高频问句 —— 补文案素材用。

    单类目每维度只有 4 条采样，问法覆盖不全；兄弟类目里往往有更地道的说法。
    只取最像的 3 个类目、总量压到 14 条 —— 宁可少给，也不要拿「买什么糙米」
    这种牛头不对马嘴的问句来凑数。
    """
    rows_all = con.execute(
        "SELECT id, l3 FROM cats WHERE l1=? AND l2=? AND id!=?",
        (cat["l1"], cat["l2"], cat["id"]),
    ).fetchall()
    if not rows_all:
        return [], 0, []
    ranked = sorted(rows_all, key=lambda r: -_name_sim(cat["l3"], r[1]))[:max_sib]
    ids = [r[0] for r in ranked]
    ph = ",".join("?" * len(ids))
    rows = con.execute(
        f"""SELECT q.txt, d.name, q.pri, c.l3
            FROM q JOIN dims d ON d.id=q.dim_id JOIN cats c ON c.id=q.cat_id
            WHERE q.cat_id IN ({ph}) AND q.pri=0
            ORDER BY q.txt""",
        ids,
    ).fetchall()

    # 本类目已经有的问句不重复给
    own = {r[0] for r in con.execute("SELECT txt FROM q WHERE cat_id=?", (cat["id"],))}
    by_dim, seen_txt = {}, set()
    for txt, dim, pri, l3 in rows:
        if txt in own or txt in seen_txt:
            continue
        seen_txt.add(txt)
        by_dim.setdefault(dim, []).append((txt, l3))

    # 本类目也有的维度排在前面、每维给 2 条；其余维度只给 1 条兜底，不让无关内容占版面
    hit, extra = [], []
    for dim, items in by_dim.items():
        if own_dims and dim in own_dims:
            for txt, l3 in items[:2]:
                hit.append({"q": txt, "dim": dim, "from": l3})
        else:
            for txt, l3 in items[:1]:
                extra.append({"q": txt, "dim": dim, "from": l3})
    hit.sort(key=lambda x: len(x["q"]))
    extra.sort(key=lambda x: len(x["q"]))
    out = hit + extra
    return out[:limit], len(ids), [r[1] for r in ranked]


def load_aliases():
    if not os.path.exists(ALIASES):
        return {}
    with open(ALIASES, encoding="utf-8") as f:
        return json.load(f).get("aliases", {})


def save_aliases(al):
    with open(ALIASES, "w", encoding="utf-8") as f:
        json.dump({"_说明": "商品词 → 三级类目ID 别名词典。用 alias add 命令追加。", "aliases": al},
                  f, ensure_ascii=False, indent=2)


def conn():
    raw = os.path.join(BASE, "data", "raw", "data.json")
    if not os.path.exists(raw):
        raise SystemExit(f"找不到原始数据: {raw}。请先导入有权使用的 data.json。")
    with open(raw, "rb") as source:
        source_hash = hashlib.sha256(source.read()).hexdigest()
    current_hash = None
    if os.path.exists(DB):
        try:
            with closing(sqlite3.connect(DB)) as existing:
                row = existing.execute("SELECT v FROM meta WHERE k='source_sha256'").fetchone()
                current_hash = row[0] if row else None
        except sqlite3.DatabaseError:
            current_hash = None
    if current_hash != source_hash:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import build_db
        build_db.build(raw, DB)
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


# ─────────────────────────── search ───────────────────────────
def _terms(word):
    """整词 + 中文二元组，避免「高筋粉」匹不上「高筋面粉」"""
    word = word.strip()
    t = [(word, 3.0)]
    if len(word) >= 3:
        for i in range(len(word) - 1):
            bg = word[i : i + 2]
            if bg not in (x[0] for x in t):
                t.append((bg, 1.0))
    return t


def search_cats(con, keyword, top=8):
    """按商品词给类目打分 —— search 命令与 report 的自动匹配共用
    返回 [(cid, score, reasons)]，按得分降序，reasons 是已排序的 list"""
    cur = con.cursor()
    words = [w for w in re.split(r"[\s,，、/]+", keyword) if w]
    aliases = load_aliases()

    score = {}
    reason = {}

    # 0) 别名词典优先——类目名里没有的说法靠它兜底
    for w in words:
        for term, wt in _terms(w):
            for cid in aliases.get(term, []):
                score[cid] = score.get(cid, 0) + 500 * wt
                reason.setdefault(cid, set()).add(f"品类别名「{term}」")

    for w in words:
        for term, wt in _terms(w):
            # 1) 类目名命中
            for r in cur.execute(
                "SELECT id,l1,l2,l3 FROM cats WHERE l3 LIKE ? OR l2 LIKE ? OR l1 LIKE ?",
                (f"%{term}%", f"%{term}%", f"%{term}%"),
            ):
                bonus = 0
                if r["l3"] == term:
                    bonus = 700
                elif term in r["l3"]:
                    bonus = 240 if len(term) >= len(w) else 90
                elif r["l2"] == term:
                    bonus = 300
                elif term in r["l2"]:
                    bonus = 90 if len(term) >= len(w) else 35
                elif term in r["l1"]:
                    bonus = 30 if len(term) >= len(w) else 10
                score[r["id"]] = score.get(r["id"], 0) + bonus * wt
                if bonus >= 30:
                    reason.setdefault(r["id"], set()).add(f"类目名含「{term}」")

            # 2) 买家问句命中（P0 问句权重更高，反映决策强度）
            for r in cur.execute(
                """SELECT cat_id,
                          SUM(CASE pri WHEN 0 THEN 3.0 WHEN 1 THEN 1.6 ELSE 1.0 END) w,
                          COUNT(*) c
                   FROM q WHERE txt LIKE ? GROUP BY cat_id""",
                (f"%{term}%",),
            ):
                score[r["cat_id"]] = score.get(r["cat_id"], 0) + min(r["w"], 40) * wt
                if r["c"] >= 3:
                    reason.setdefault(r["cat_id"], set()).add(f"问句含「{term}」×{r['c']}")

            # 3) 维度名命中
            for r in cur.execute(
                "SELECT DISTINCT cat_id FROM q WHERE dim_id IN "
                "(SELECT id FROM dims WHERE name LIKE ?)",
                (f"%{term}%",),
            ):
                score[r["cat_id"]] = score.get(r["cat_id"], 0) + 12 * wt
                if term == w:
                    reason.setdefault(r["cat_id"], set()).add(f"维度名含「{term}」")

    if not score:
        return []

    ranked = sorted(score.items(), key=lambda x: -x[1])[:top]
    return [(cid, sc, sorted(reason.get(cid, []))) for cid, sc in ranked]


def cmd_search(args):
    con = conn()
    cur = con.cursor()
    ranked = search_cats(con, args.keyword, args.top)
    if not ranked:
        print("❌ 没匹配到任何类目，换个更贴近类目名的说法试试（如「面粉」而非「高筋粉」）")
        return

    print(f"\n【{args.keyword}】候选类目 TOP{len(ranked)}\n" + "─" * 78)
    for i, (cid, sc, rs) in enumerate(ranked, 1):
        c = cur.execute("SELECT * FROM cats WHERE id=?", (cid,)).fetchone()
        st = cur.execute(
            "SELECT COUNT(DISTINCT dim_id) d, COUNT(*) q, SUM(pri=0) p0 FROM q WHERE cat_id=?",
            (cid,),
        ).fetchone()
        p0r = (st["p0"] / st["q"] * 100) if st["q"] else 0
        print(f"{i}. [{cid}] {c['path']}")
        print(
            f"   得分 {sc:.0f} | 维度 {st['d']} | 问句 {st['q']} | P0问句 {st['p0']} ({p0r:.1f}%)"
        )
        if rs:
            print(f"   命中理由: {'; '.join(rs[:4])}")
        tops = cur.execute(
            """SELECT dm.name, q.pri, COUNT(*) c FROM q
               JOIN dims dm ON dm.id=q.dim_id
               WHERE q.cat_id=? AND q.pri=0
               GROUP BY q.dim_id ORDER BY c DESC LIMIT 4""",
            (cid,),
        ).fetchall()
        if tops:
            print(f"   核心P0维度: {' / '.join(t['name'] for t in tops)}")
        print()

    print("─" * 78)
    print("👉 选定类目后执行: python doubao.py data --cat <ID>   或   report --cat <ID>")


# ─────────────────────────── data ───────────────────────────
def coverage_map(con, cat):
    """统计当前快照同一比较范围内单列维度的类目数，不代表平台全部需求。"""
    ids = [
        r[0]
        for r in con.execute(
            "SELECT id FROM cats WHERE l1=? AND l2=?", (cat["l1"], cat["l2"])
        )
    ]
    level = "l2"
    if len(ids) < 3:  # 二级类目太单薄，抬到一级才有比较意义
        ids = [r[0] for r in con.execute("SELECT id FROM cats WHERE l1=?", (cat["l1"],))]
        level = "l1"
    if not ids:
        return {}, 0, level
    ph = ",".join("?" * len(ids))
    rows = con.execute(
        f"SELECT dim_id, COUNT(DISTINCT cat_id) c FROM q "
        f"WHERE cat_id IN ({ph}) GROUP BY dim_id",
        ids,
    ).fetchall()
    return {r[0]: r[1] for r in rows}, len(ids), level


def fetch_cat(con, cid):
    cur = con.cursor()
    cat = cur.execute("SELECT * FROM cats WHERE id=?", (cid,)).fetchone()
    if not cat:
        raise SystemExit(f"类目 {cid} 不存在")
    rows = cur.execute(
        """SELECT q.dim_id, d.name, q.pri, q.rk, q.txt FROM q
           JOIN dims d ON d.id=q.dim_id
           WHERE q.cat_id=? ORDER BY q.rk""",
        (cid,),
    ).fetchall()
    cov, cov_base, cov_level = coverage_map(con, cat)
    dims = {}
    for r in rows:
        k = r["dim_id"]
        if k not in dims:
            dims[k] = {
                "dim_id": k,
                "name": r["name"],
                "pri": r["pri"],
                "rk": r["rk"],
                "qs": [],
                "cov": cov.get(k, 0),
            }
        dims[k]["qs"].append(r["txt"])
    # 排序：先优先级分组（报告结构需要），组内按源数组顺序（q.rk）
    dim_list = sorted(
        dims.values(), key=lambda x: (x["pri"], x["rk"], -x["cov"], x["name"])
    )
    nq = len(rows)
    np0 = sum(1 for r in rows if r["pri"] == 0)
    return {
        "cat": dict(cat),
        "n_dims": len(dim_list),
        "n_q": nq,
        "n_p0": np0,
        "p0_rate": round(np0 / nq * 100, 1) if nq else 0,
        "dims": dim_list,
        "cov_base": cov_base,
        "cov_level": cov_level,
    }


def cmd_data(args):
    con = conn()
    for cid in [int(x) for x in str(args.cat).split(",")]:
        d = fetch_cat(con, cid)
        print("=" * 78)
        print(f"{d['cat']['path']}   (id={cid})")
        print(
            f"维度 {d['n_dims']} / 问句 {d['n_q']} / P0问句 {d['n_p0']} ({d['p0_rate']}%)"
        )
        print("=" * 78)
        for x in d["dims"]:
            print(f"\n[{PRI_LABEL[x['pri']]}] {x['name']}  ({len(x['qs'])}问)")
            for q in x["qs"]:
                print(f"    - {q}")
        print()


# ─────────────────────────── stats ───────────────────────────
def cmd_stats(args):
    con = conn()
    cur = con.cursor()
    print("\n抖店豆包买家问询库 · 数据画像")
    print("─" * 60)
    for r in cur.execute("SELECT k,v FROM meta"):
        print(f"  {r['k']:<16} {r['v']}")
    print(f"  {'实际问句':<16} {cur.execute('SELECT COUNT(*) FROM q').fetchone()[0]}")
    print(f"  {'去重问句':<16} {cur.execute('SELECT COUNT(DISTINCT txt) FROM q').fetchone()[0]}")
    print("\n一级类目（按三维类目数）")
    print("─" * 60)
    for r in cur.execute(
        """SELECT l1, COUNT(*) n FROM cats GROUP BY l1 ORDER BY n DESC"""
    ):
        print(f"  {r['l1']:<22} {r['n']:>4} 个三级类目")
    print()


# ─────────────────────────── compare ───────────────────────────
def cmd_compare(args):
    """横向对比的文字版：先看大盘标配与本品门槛，再挑对比类目。"""
    con = conn()
    cat = con.execute("SELECT * FROM cats WHERE id=?", (int(args.cat),)).fetchone()
    if not cat:
        raise SystemExit(f"❌ 类目 {args.cat} 不存在，先 search 确认 ID")

    vs = [int(x) for x in re.split(r"[,，\s]+", args.vs) if x.strip()] if args.vs else []
    b = compare_bundle(con, cat, vs)
    main, umb = b["main"], b["umb"]

    print("\n" + "=" * 78)
    print(f"{cat['path']}   (id={cat['id']})")
    print(f"维度 {main['n_dims']} / P0 {main['n_p0']} / 分母 {main['base']} 个三级类目")
    print("=" * 78)

    if umb:
        print(f"\n【大盘对标】{umb['level'].upper()}「{umb['name']}」共 {umb['n_cats']} 个三级类目")
        print("─" * 78)
        print("① 同范围维度差异（大盘 ≥40% 类目在问，本品没有对应维度）")
        if b["miss"]:
            for d in b["miss"]:
                print(f"   {d['pct']:>5.1f}%  {d['name']:<16} 大盘 {d['cov']}/{umb['base']} 类目在问")
        else:
            print("   （无：大盘标配项本品都覆盖到了）")
        print("\n② 本品低覆盖维度（这个概念只有 ≤2 个类目在问，兄弟类目没这个说法）")
        if b["own"]:
            for d in b["own"]:
                print(f"   {PRI_LABEL[d['pri']]}  {d['name']:<16} {d['kcov']}/{main['base']} 类目")
        else:
            print("   （无：本品属性全是行业通用项）")

    print(f"\n【可选对比类目】同二级类目「{cat['l2']}」下，按名字同族 + 属性重合排序")
    print("─" * 78)
    print("   ⚠️ 只做排序不做判断；替代形态要按类目名自己挑，别把排序当结论")
    for i, c in enumerate(compare_candidates(con, cat, top=args.top), 1):
        feat = "/".join(c["feat"][:4]) or "—"
        only = "/".join(c["only"][:3])
        print(f"{i:>2}. [{c['id']}] {c['l3']:<14} 重合 {c['n_inter']:>2} 项 | 共同特征 {feat}")
        if only:
            print(f"    它有本品没有: {only}")

    if vs:
        print(f"\n【对照矩阵】本品 × {len(b['cols'])} 个对比类目")
        print("─" * 78)
        heads = ["本品 " + main["cat"]["l3"]] + [c["cat"]["l3"] for c in b["cols"]]
        print("   " + " | ".join(h[:10] for h in heads))
        for r in b["rows"]:
            cells = [f"{x['kpct']:.0f}%" if x else "—" for x in r["cells"]]
            tag = {"both": "", "main": "  ← 对比类目未单列",
                   "other": "  ← 它有、本品未单列"}[r["kind"]]
            # 同一个概念在不同类目叫法不同，标出来才能直接借文案
            base_name = r["cells"][0]["name"] if r["cells"][0] else None
            alias = ""
            if base_name:
                for x in r["cells"][1:]:
                    if x and x["name"] != base_name:
                        alias = f"  （它叫「{x['name']}」）"
                        break
            nm = r["cells"][0]["name"] if r["cells"][0] else r["label"]
            print(f"   {nm:<12} " + " | ".join(f"{c:>6}" for c in cells) + tag + alias)
        print(f"\n👉 生成带这一节的报告: report --cat {cat['id']} --compare "
              + ",".join(str(x) for x in vs))
    else:
        print(f"\n👉 挑好对比对象后: python doubao.py compare --cat {cat['id']} --vs ID1,ID2")
    print()


# ─────────────────────────── alias ───────────────────────────
def cmd_alias(args):
    con = conn()
    cur = con.cursor()
    al = load_aliases()

    if args.action == "list":
        print(f"\n品类别名词典 · 共 {len(al)} 条\n" + "─" * 60)
        for k, ids in sorted(al.items()):
            names = []
            for i in ids:
                r = cur.execute("SELECT path FROM cats WHERE id=?", (i,)).fetchone()
                names.append(f"{i}({r['path'] if r else '❌不存在'})")
            print(f"  {k:<10} → {'; '.join(names)}")
        print()
        return

    if args.action == "add":
        if not args.cat:
            raise SystemExit("add 需要 --cat 参数")
        cid = int(args.cat)
        r = cur.execute("SELECT path FROM cats WHERE id=?", (cid,)).fetchone()
        if not r:
            raise SystemExit(f"❌ 类目 {cid} 不存在，先 search 确认正确的 ID")
        for w in [x for x in re.split(r"[\s,，、/]+", args.keyword) if x]:
            al.setdefault(w, [])
            if cid not in al[w]:
                al[w].append(cid)
            print(f"✅ {w} → {cid} ({r['path']})")
        save_aliases(al)
        return

    if args.action == "del":
        for w in [x for x in re.split(r"[\s,，、/]+", args.keyword) if x]:
            if w in al:
                al.pop(w)
                print(f"🗑  已删除 {w}")
            else:
                print(f"⚠️  {w} 不在词典里")
        save_aliases(al)


# ───────────────────────── 词云 (SVG) ─────────────────────────
# 单类目里每个维度最多只有 4 条采样，字号会拉不开差别；
# 因此词云按「同一二级类目下的全部三级类目」聚合，字号才有真实高低差，
# 语义也对得上原看板的「覆盖 N 个三级类目 · M 个问询维度」。
CLOUD_COLORS = {0: "#2F6FED", 1: "#D4822F", 2: "#A3AEBE"}


def cloud_data(con, l1, l2, top=46):
    """字号口径 = 该维度被多少个三级类目问到（仅描述当前快照的类目覆盖）。

    原始看板按问句数定字号，但我们的问句被截断过、同类目内会挤成一排同样大的字；
    「覆盖类目数」既不缺斤少两，语义也更准——它回答的是「多少类目的买家都关心这件事」。
    """
    ids = [r[0] for r in con.execute("SELECT id FROM cats WHERE l1=? AND l2=?", (l1, l2))]
    if not ids:
        return [], 0, 0, 0
    ph = ",".join("?" * len(ids))
    cov = {
        r[0]: r[1]
        for r in con.execute(
            f"SELECT dim_id, COUNT(DISTINCT cat_id) c FROM q "
            f"WHERE cat_id IN ({ph}) GROUP BY dim_id",
            ids,
        )
    }
    rows = con.execute(
        "SELECT q.dim_id, d.name, q.pri, COUNT(*) c FROM q JOIN dims d ON d.id=q.dim_id "
        f"WHERE q.cat_id IN ({ph}) GROUP BY q.dim_id, q.pri",
        ids,
    ).fetchall()
    agg = {}
    for did, name, pri, c in rows:
        cur = agg.setdefault(did, {"name": name, "n": 0, "pri": {}})
        cur["n"] += c
        cur["pri"][pri] = cur["pri"].get(pri, 0) + c
    words = []
    for did, v in agg.items():
        pri = max(v["pri"].items(), key=lambda kv: kv[1])[0]  # 取问句最多的一档当代表
        words.append((v["name"], cov.get(did, 0), pri, v["n"]))
    words.sort(key=lambda x: (-x[1], -x[3]))
    return words[:top], len(ids), len(words), len(ids)


def _tw(s, size):
    w = 0.0
    for ch in s:
        if ord(ch) > 127:
            w += 1.0
        elif ch.isdigit() or ch.isupper():
            w += 0.62
        else:
            w += 0.54
    return w * size


def render_cloud(words, W=900, H=420):
    """确定性的螺旋排布：从中心向外找一个不重叠的位置，放不下就缩字号再试"""
    import html as H_

    if not words:
        return "", 0
    ws = [w[1] for w in words]
    wlo, whi = min(ws), max(ws)

    def fsize(w):
        if whi == wlo:
            return 30.0
        t = (w - wlo) / float(whi - wlo)
        return 14.0 + 56.0 * (t ** 0.62)

    placed, parts = [], []
    cx, cy = W / 2.0, H / 2.0
    ax = (W / float(H)) * 0.5

    for name, w, pri, _nq in words:
        base = fsize(w)
        done = False
        for sh in range(5):
            s = base * (0.85 ** sh)
            if s < 11:
                break
            tw_, th_ = _tw(name, s), s * 1.32
            for i in range(1600):
                ang = i * 0.33
                rad = 2.4 * (i ** 0.74)
                x = cx + rad * math.cos(ang) * ax
                y = cy + rad * math.sin(ang) * 0.9
                if (x - tw_ / 2 < 2 or x + tw_ / 2 > W - 2
                        or y - th_ / 2 < 2 or y + th_ / 2 > H - 2):
                    continue
                if any(
                    abs(x - px) < (tw_ + pw) / 2 + 6 and abs(y - py) < (th_ + ph) / 2 + 5
                    for px, py, pw, ph in placed
                ):
                    continue
                placed.append((x, y, tw_, th_))
                parts.append((name, x, y, s, pri))
                done = True
                break
            if done:
                break

    body = "".join(
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{s:.1f}" '
        f'fill="{CLOUD_COLORS.get(p, "#A3AEBE")}" text-anchor="middle" '
        f'dominant-baseline="central">{H_.escape(n)}</text>'
        for n, x, y, s, p in parts
    )
    svg = (
        f'<svg viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="问询维度覆盖词云" preserveAspectRatio="xMidYMid meet">{body}</svg>'
    )
    return svg, len(parts)


def cloud_mobile(words, n=20):
    """窄屏下 46 个词缩到 350px 会糊成一片，改用分级字号的彩色词条 + 覆盖类目数"""
    import html as H_

    if not words:
        return ""
    picked = words[:n]
    base = max((w[1] for w in words), default=1) or 1
    out = []
    for i, (name, cov, pri, _nq) in enumerate(picked):
        size = 17 if i < 3 else (14.5 if i < 8 else 12.5)
        out.append(
            f'<span style="font-size:{size}px;color:{CLOUD_COLORS.get(pri, "#A3AEBE")}">'
            f"{H_.escape(name)}"
            f'<em style="font-style:normal;font-size:11px;color:#A3AEBE;margin-left:3px">'
            f"{cov}/{base}</em></span>"
        )
    return "".join(out)


# ─────────────────── 跨类目概念对齐（横向对比的地基） ───────────────────
# 不同三级类目对同一件事叫法不一样：止汗露叫「产品剂型」，身体喷雾叫「产品类型」，
# 身体乳叫「成分」、爽身粉叫「配方成分」。不先归一到同一个概念，横向对比会全是「对不上」。
_CONC = {}

SUFFIX_DEFAULT = ["效果", "功效", "性能", "表现", "属性", "情况", "能力", "特点",
                  "程度", "体验", "感受", "速度"]


def load_concepts():
    if "d" in _CONC:
        return _CONC["d"]
    d = {"concepts": [], "common": set(), "suffix": SUFFIX_DEFAULT}
    if os.path.exists(CONCEPTS):
        try:
            with open(CONCEPTS, encoding="utf-8") as f:
                j = json.load(f)
            d["concepts"] = [(c["id"], c["label"], c["kw"]) for c in j.get("concepts", [])]
            d["common"] = set(j.get("common", []))
            d["suffix"] = list(j.get("_后缀归一") or SUFFIX_DEFAULT)
        except Exception as e:  # 词典坏了不能拖垮整个报告
            print(f"⚠️ 概念词典读取失败（{e}），横向对比降级为字面匹配")
    _CONC["d"] = d
    return d


def concept_of(name):
    """维度名 → (概念ID, 概念中文名)。取最长关键词命中，「产品细分类型」不会被「产品类型」抢走"""
    best, bl, blab = None, 0, None
    for cid, lab, kws in load_concepts()["concepts"]:
        for k in kws:
            if k in name and len(k) > bl:
                best, bl, blab = cid, len(k), lab
    return best, blab


def core_of(name):
    """剥掉效果/功效/性/度这类后缀：「止汗效果」和「止汗功效」是同一件事"""
    for s in sorted(load_concepts()["suffix"], key=len, reverse=True):
        if name.endswith(s) and len(name) - len(s) >= 2:
            return name[: -len(s)]
    for s in ("度", "性", "感"):
        if name.endswith(s) and len(name) >= 3:
            return name[:-1]
    return name


def dim_key(name):
    cid, _ = concept_of(name)
    return cid or ("·" + core_of(name))


def key_label(key):
    if not key.startswith("·"):
        for cid, lab, _k in load_concepts()["concepts"]:
            if cid == key:
                return lab
    return key[1:]


def cat_profile(con, cat):
    """单个类目的属性画像：概念键 + 覆盖率（当前比较范围内的类目分母）

    cov  = 这个**维度**被几个类目单列（同 dim_id 口径）
    kcov = 这个**概念**被几个类目问到（跨类目对齐后口径，比 cov 大也更真实）
    例：止汗露的「香型」按维度算只有 2 个类目，按概念算爽身粉的「香味」、
    身体乳的「香味属性」都算进来 —— 后者才是「这件事有多少类目关心」。
    """
    cov, base, level = coverage_map(con, cat)
    umb = umbrella_profile(con, cat)
    kcov = {d["key"]: d["cov"] for d in (umb["dims"] if umb else [])}
    rows = con.execute(
        """SELECT q.dim_id, d.name, MIN(q.pri) pri, COUNT(*) n
           FROM q JOIN dims d ON d.id=q.dim_id WHERE q.cat_id=? GROUP BY q.dim_id""",
        (cat["id"],),
    ).fetchall()
    dims = []
    for r in rows:
        c = cov.get(r["dim_id"], 0)
        k = dim_key(r["name"])
        kc = kcov.get(k, c)
        dims.append(
            {
                "dim_id": r["dim_id"], "name": r["name"], "key": k,
                "pri": r["pri"], "nq": r["n"], "cov": c,
                "pct": (c / float(base) * 100) if base else 0.0,
                "kcov": kc, "kpct": (kc / float(base) * 100) if base else 0.0,
            }
        )
    dims.sort(key=lambda x: (x["pri"], -x["kpct"], x["name"]))
    return {
        "cat": dict(cat), "dims": dims, "base": base, "level": level,
        "n_dims": len(dims), "n_p0": sum(1 for d in dims if d["pri"] == 0),
    }


_UCOV = {}


def umbrella_profile(con, cat):
    """上位大盘：同二级类目下所有三级类目的维度并集 —— 回答「行业标配写了什么」

    **按概念聚合**，不是按维度名聚合：包装形式/包装份量/独立分装都归「包装」，
    去重后算「多少个类目关心包装」，否则一个概念散成三行、每行热度都被摊薄。
    """
    ck = (cat["l1"], cat["l2"])
    if ck in _UCOV:
        return _UCOV[ck]
    ids = [r[0] for r in con.execute(
        "SELECT id FROM cats WHERE l1=? AND l2=?", (cat["l1"], cat["l2"]))]
    level, name = "l2", cat["l2"]
    if len(ids) < 3:  # 二级类目太单薄，抬到一级才有统计意义
        ids = [r[0] for r in con.execute("SELECT id FROM cats WHERE l1=?", (cat["l1"],))]
        level, name = "l1", cat["l1"]
    if not ids:
        _UCOV[ck] = None
        return None
    ph = ",".join("?" * len(ids))
    rows = con.execute(
        f"""SELECT d.name, q.cat_id, MIN(q.pri) pri
            FROM q JOIN dims d ON d.id=q.dim_id WHERE q.cat_id IN ({ph})
            GROUP BY d.id, q.cat_id""",
        ids,
    ).fetchall()
    agg = {}
    for r in rows:
        k = dim_key(r["name"])
        a = agg.setdefault(k, {"cats": set(), "names": {}, "pri": r["pri"]})
        a["cats"].add(r["cat_id"])
        a["names"][r["name"]] = a["names"].get(r["name"], 0) + 1
        a["pri"] = min(a["pri"], r["pri"])
    base = len(ids)
    dims = []
    for k, a in agg.items():
        top_name = max(a["names"].items(), key=lambda kv: kv[1])[0]
        dims.append({"key": k, "name": top_name, "aliases": a["names"],
                     "cov": len(a["cats"]), "pri": a["pri"],
                     "pct": len(a["cats"]) / float(base) * 100})
    dims.sort(key=lambda x: (-x["cov"], x["name"]))
    out = {"name": name, "level": level, "base": base, "n_cats": base, "dims": dims}
    _UCOV[ck] = out
    return out


def compare_candidates(con, cat, top=8):
    """同二级类目下可做对比的对象。

    ⚠️ 排序只按「属性结构相似度」，方便浏览，**不是语义判断**：
    同细分里的类目属性结构高度同质（品牌/人群/场景/成分人人都有），
    算不出「谁是真正的替代形态」。对口与否要看类目名，由人（或 AI）挑。
    """
    common = load_concepts()["common"]
    mkeys = {d["key"] for d in cat_profile(con, cat)["dims"]}
    rows = con.execute(
        "SELECT id, l3, path FROM cats WHERE l1=? AND l2=? AND id!=?",
        (cat["l1"], cat["l2"], cat["id"]),
    ).fetchall()
    out = []
    for r in rows:
        ds = con.execute(
            "SELECT DISTINCT d.id, d.name FROM q JOIN dims d ON d.id=q.dim_id WHERE q.cat_id=?",
            (r["id"],),
        ).fetchall()
        if not ds:
            continue
        ckeys = {dim_key(x["name"]) for x in ds}
        inter, union = mkeys & ckeys, mkeys | ckeys
        if not union:
            continue

        def w(k):
            # 通用概念权重压到 0.35：品牌/保质期/产地人人都有，不该主导相似度
            return 1.0 if k in common else 3.0

        sc = sum(w(k) for k in inter) / sum(w(k) for k in union)
        feat = [key_label(k) for k in inter if k not in common]
        # 它有、本品没有的：用原始维度名，过滤掉剥后缀后只剩两三个字的残词（「核心」「使用体」）
        only, seen = [], set()
        for x in ds:
            k = dim_key(x["name"])
            if k in mkeys or k in seen or (k.startswith("·") and len(k) <= 3):
                continue
            seen.add(k)
            only.append(x["name"])
        out.append(
            {"id": r["id"], "l3": r["l3"], "path": r["path"], "score": sc,
             "n_inter": len(inter), "feat": feat, "only": only, "n_dims": len(ds),
             # 名字共词根是最强的「同族」信号：麦类粉 之于 米类粉/杂粮粉
             "nsim": _name_sim(cat["l3"], r["l3"])}
        )
    # 纯按属性重合数排会把「芝麻/红豆」排到「米类粉」前面——名字共词根要参与进来。
    # 属性相似度用加权 Jaccard（通用项权重已压低），比裸计数更能反映「属性结构像不像」。
    for c in out:
        c["rank_score"] = 0.55 * c["nsim"] + 0.45 * c["score"]
    out.sort(key=lambda x: -x["rank_score"])
    return out[:top]


def _match_key(k, mset):
    """把对比类目的键落到「本品已有的键」上：先精确，再容忍「净味 ⊂ 祛味净味」这类叫法差"""
    if k in mset:
        return k
    if not k.startswith("·"):
        return None  # 概念键（英文）不做模糊，模糊会串味
    kk = k[1:]
    if len(kk) < 2:
        return None
    best, bl = None, 0
    for m in mset:
        if not m.startswith("·"):
            continue
        mm = m[1:]
        if len(mm) >= 2 and (kk in mm or mm in kk) and min(len(kk), len(mm)) > bl:
            best, bl = m, min(len(kk), len(mm))
    return best


def compare_rows(main, others, max_other=6):
    """把本品与对比类目的维度摊成一行行对照：同概念 / 本品独有 / 对方独有

    覆盖率一律用 kpct（概念级）：按维度算的话，「香型」只有 1-2 个类目单列，
    看上去像没人问；按概念算才知道爽身粉的「香味」、身体乳的「香味属性」问的是同一件事。
    """
    mg = {}
    for d in main["dims"]:
        mg.setdefault(d["key"], d)
    # 去重：本品可能有两个维度落到同一个概念（香型 + 留香时长 → scent），只留一行
    mkeys = list(dict.fromkeys(d["key"] for d in main["dims"]))
    mset = set(mkeys)
    cols = []
    for o in others:
        by_key, extra = {}, []
        for d in o["dims"]:
            k = _match_key(d["key"], mset)
            if k is None:
                extra.append(d)
            elif k not in by_key or d["kpct"] > by_key[k]["kpct"]:
                by_key[k] = d
        cols.append({"prof": o, "by_key": by_key, "extra": extra})

    rows = []
    for k in mkeys:  # 本品的顺序（P0 在前、覆盖率降序）就是阅读顺序
        cells = [mg[k]] + [c["by_key"].get(k) for c in cols]
        rows.append({"key": k, "label": key_label(k), "cells": cells,
                     "kind": "both" if any(cells[1:]) else "main"})
    extra_rows = {}
    for ci, c in enumerate(cols):
        for d in c["extra"]:
            r = extra_rows.setdefault(
                d["key"], {"key": d["key"], "label": key_label(d["key"]),
                           "cells": [None] * (len(cols) + 1), "kind": "other"})
            if r["cells"][ci + 1] is None or d["kpct"] > r["cells"][ci + 1]["kpct"]:
                r["cells"][ci + 1] = d
    er = sorted(extra_rows.values(), key=lambda r: -max(
        (x["kpct"] for x in r["cells"][1:] if x), default=0))
    # 对方独有的只留最热几条，否则矩阵会拖到四五十行
    return rows + er[:max_other]


def compare_bundle(con, cat, vs_ids=None, top=6):
    """横向对比所需的一切：大盘标配缺项 / 本品低覆盖维度 / 指定类目对照矩阵"""
    main = cat_profile(con, cat)
    umb = umbrella_profile(con, cat)
    mkeys = {d["key"] for d in main["dims"]}

    # ① 同范围维度差异：大盘里一半以上类目在问、而本品压根没有对应维度
    miss = []
    if umb:
        for d in umb["dims"]:
            if d["pct"] < 40 or d["key"] in mkeys:
                continue
            miss.append(d)
        miss = miss[:top]

    # ② 本品低覆盖维度：这个概念被 ≤2 个类目问到（兄弟类目都没这个说法）
    own = []
    for d in main["dims"]:
        if d["kcov"] > 2:
            continue
        r = con.execute(
            "SELECT txt FROM q WHERE cat_id=? AND dim_id=? ORDER BY pri, length(txt) LIMIT 1",
            (cat["id"], d["dim_id"]),
        ).fetchone()
        own.append(dict(d, qs=[r["txt"]] if r else []))
        if len(own) >= top:
            break

    others = []
    for cid in vs_ids or []:
        c = con.execute("SELECT * FROM cats WHERE id=?", (cid,)).fetchone()
        if not c:
            print(f"⚠️ 对比类目 {cid} 不在库里，已跳过")
            continue
        others.append(cat_profile(con, c))
    rows = compare_rows(main, others) if others else []
    return {"main": main, "umb": umb, "cols": others, "rows": rows,
            "miss": miss, "own": own}


# ─────────────────────────── report ───────────────────────────
CSS = """
:root{
  --ink:#1C2029; --sub:#5B6472; --faint:#8A93A3; --line:#E7EAEF;
  --bg:#FFFFFF; --soft:#F7F8FA; --blue:#2F6FED; --blue-weak:#EDF3FE;
  --p0:#E5484D; --p0-bg:#FDF0F0; --p1:#D97B0A; --p1-bg:#FCF4E6; --p2:#8A93A3; --p2-bg:#F4F5F7;
}
*{box-sizing:border-box;margin:0;padding:0;-webkit-text-size-adjust:100%}
body{background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;font-size:15px;line-height:1.75;letter-spacing:.01em}
.wrap{max-width:960px;margin:0 auto;padding:56px 28px 120px}
.eyebrow{font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--faint);font-weight:600;margin-bottom:14px}
h1{font-size:34px;line-height:1.25;font-weight:700;letter-spacing:-.02em;margin-bottom:12px}
h1 span{color:var(--blue)}
.lead{font-size:16px;color:var(--sub);max-width:640px}
.meta-row{display:flex;flex-wrap:wrap;gap:10px;margin:26px 0 0}
.pill{background:var(--soft);border:1px solid var(--line);border-radius:999px;padding:5px 14px;font-size:13px;color:var(--sub)}
.pill b{color:var(--ink);font-weight:600}
hr.sep{border:0;border-top:1px solid var(--line);margin:44px 0}
h2{font-size:21px;font-weight:700;letter-spacing:-.01em;margin-bottom:6px}
h2 .num{color:var(--faint);font-weight:600;margin-right:8px;font-variant-numeric:tabular-nums}
.h2sub{font-size:14px;color:var(--faint);margin-bottom:22px}
h3{font-size:16px;font-weight:700;margin:26px 0 10px;color:var(--ink)}
p{margin-bottom:12px;color:var(--sub)}
p.strong{color:var(--ink)}
ul,ol{margin:0 0 14px 22px;color:var(--sub)}
li{margin-bottom:7px}
li b,strong{color:var(--ink);font-weight:600}
blockquote{border-left:3px solid var(--blue);background:var(--blue-weak);padding:14px 18px;border-radius:0 8px 8px 0;margin:16px 0;color:var(--ink);font-size:14.5px}
blockquote p{margin:0;color:var(--ink)}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:8px 0 4px}
.stat{border:1px solid var(--line);border-radius:14px;padding:18px 16px}
.stat .v{font-size:28px;font-weight:700;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.stat .k{font-size:12.5px;color:var(--faint);margin-top:4px}
.stat.p0 .v{color:var(--p0)}
table{width:100%;border-collapse:collapse;font-size:14px;margin:6px 0 4px}
thead th{text-align:left;font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--faint);font-weight:600;padding:10px 12px;border-bottom:1px solid var(--line);white-space:nowrap}
tbody td{padding:13px 12px;border-bottom:1px solid var(--line);vertical-align:top;color:var(--sub)}
tbody td:first-child{color:var(--ink);font-weight:600;width:28%}
.tbwrap{overflow-x:auto;-webkit-overflow-scrolling:touch;margin:6px 0 4px}
/* 行动清单 */
table.act td:first-child{width:34px;text-align:center}
table.act .rk{color:var(--faint);font-variant-numeric:tabular-nums;font-size:12.5px}
table.act td:nth-child(2){white-space:nowrap}
table.act td:nth-child(4),table.act td:nth-child(5){white-space:nowrap;font-size:13px}
/* 数据说明里的口径表 */
table.cut td:nth-child(2){white-space:nowrap;font-variant-numeric:tabular-nums;font-weight:600;color:var(--ink)}
table.cut td:first-child{width:24%}
.pri{display:inline-block;font-size:10.5px;font-weight:700;letter-spacing:.05em;
  color:var(--blue);background:#EEF4FF;border-radius:4px;padding:0 5px;margin-left:6px;
  vertical-align:1px;font-variant-numeric:tabular-nums}
.band{display:inline-block;font-size:10.5px;font-weight:700;letter-spacing:.06em;padding:1px 7px;border-radius:5px;margin-top:5px}
.band.b0{background:#EAF2FF;color:var(--blue)}
.band.b1{background:#F4F6F9;color:#6B7480}
.band.b2{background:#F7F8FA;color:#9AA4B2}
table.act .grow td{background:#FAFBFD;font-size:12px;font-weight:700;color:var(--blue);
  letter-spacing:.02em;padding:9px 12px;border-bottom:1px solid var(--line)}
table.act .grow td:first-child{text-align:left;width:auto;font-weight:700;color:var(--blue)}
.cv{font-variant-numeric:tabular-nums;white-space:nowrap;font-size:13px}
.own{font-size:11.5px;color:#9AA4B2;letter-spacing:.02em}
.cbar{display:block;height:3px;border-radius:2px;background:#EDF0F4;margin-top:5px;overflow:hidden;width:64px}
.cbar i{display:block;height:100%;background:var(--blue);opacity:.55;border-radius:2px}
.ans{display:inline-block;font-size:11.5px;color:var(--blue);background:#F2F7FF;border-radius:5px;padding:1.5px 7px;margin:0 4px 4px 0;white-space:nowrap}
.ans.dim2{color:var(--faint);background:var(--soft)}
/* 兄弟类目 */
.sib{display:grid;grid-template-columns:1fr 1fr;gap:6px 26px;margin-top:4px}
.sib-g h4{font-size:13px;font-weight:700;color:var(--ink);margin:14px 0 6px}
.sib-g ul{margin:0;padding:0;list-style:none}
.sib-g li{position:relative;padding:5px 0 5px 13px;font-size:13.2px;color:var(--sub);line-height:1.6;border-bottom:1px solid #F2F4F7}
.sib-g li:before{content:"";position:absolute;left:2px;top:13px;width:3px;height:3px;border-radius:50%;background:#CBD3DF}
.sib-g .from{display:inline-block;font-size:11px;color:#A9B2BF;margin-left:7px}
.tag{display:inline-block;font-size:11px;font-weight:700;padding:2px 8px;border-radius:6px;letter-spacing:.04em;flex:none}
.tag.P0{background:var(--p0-bg);color:var(--p0)}
.tag.P1{background:var(--p1-bg);color:var(--p1)}
.tag.P2{background:var(--p2-bg);color:var(--p2)}
.dim{border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin-bottom:12px}
.dim-h{display:flex;align-items:center;gap:10px;margin-bottom:4px;flex-wrap:wrap}
.dim-h .nm{font-size:15.5px;font-weight:700;color:var(--ink)}
.dim-h .rkn{font-size:11.5px;font-weight:700;color:#8FA6CE;font-variant-numeric:tabular-nums;
  background:var(--soft);border-radius:4px;padding:1px 6px;letter-spacing:.02em}
.dim-h .ct{font-size:12px;color:var(--faint);margin-left:auto}
.qlist{margin:8px 0 0;padding:0;list-style:none}
.qlist li{margin:0;padding:9px 0 9px 16px;border-top:1px dashed var(--line);position:relative;color:var(--sub);font-size:14px}
.qlist li:before{content:"";position:absolute;left:2px;top:19px;width:4px;height:4px;border-radius:50%;background:#CBD1DB}
.qlist li:first-child{border-top:0}
.hl{font-style:normal;font-weight:700;color:var(--ink);background:#FFF3C4;border-radius:3px;padding:0 2px}
.check{list-style:none;margin-left:0}
.check li{display:flex;gap:10px;align-items:flex-start;padding:11px 0;border-bottom:1px solid var(--line)}
.check li:last-child{border-bottom:0}
/* 横向对比 */
table.cmp{table-layout:fixed;width:100%}
table.cmp td{text-align:center;font-variant-numeric:tabular-nums;white-space:nowrap}
table.cmp td:first-child{width:26%;text-align:left;white-space:normal}
table.cmp thead th{text-align:center}
table.cmp thead th:first-child{text-align:left}
table.cmp.t-miss td:last-child{text-align:left;white-space:normal;font-size:12.5px;color:var(--faint);font-weight:400}
table.cmp tr.is-main td{background:#FCFDFF}
table.cmp tr.is-other td:first-child{color:var(--sub);font-weight:500}
table.cmp td.v-hi{color:var(--ink);font-weight:600}
table.cmp td.v-mid{color:#6C7686}
table.cmp td.v-lo{color:#9AA4B2}
table.cmp tr.dull td{font-size:12px;color:var(--faint);text-align:left;background:#FBFCFD;white-space:normal}
.mb{display:block;height:3px;border-radius:2px;background:#EDF0F4;margin:4px auto 0;overflow:hidden;width:44px}
.mb b{display:block;height:100%;background:var(--blue);opacity:.45;border-radius:2px}
.mb.hi b{opacity:.85}
.na{color:#CBD2DE;letter-spacing:.1em}
.ali{display:block;font-size:10.5px;color:#A9B2BF;margin-top:2px;font-weight:400}
.ownlist{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:8px 0 4px}
.owc{border:1px solid var(--line);border-radius:12px;padding:13px 15px}
.owc .h{display:flex;align-items:baseline;gap:8px;margin-bottom:4px}
.owc .h b{font-size:14px;color:var(--ink);font-weight:700}
.owc .h em{font-style:normal;font-size:11.5px;color:var(--faint);margin-left:auto;white-space:nowrap}
.owc p{font-size:12.8px;color:var(--sub);margin:0;line-height:1.6}
.owc p:before{content:"“";color:#C6CDD8}
.owc p:after{content:"”";color:#C6CDD8}
.check .box{width:16px;height:16px;border:1.5px solid #C3CAD5;border-radius:4px;flex:none;margin-top:5px}
.foot{margin-top:56px;padding-top:22px;border-top:1px solid var(--line);font-size:12.5px;color:var(--faint);line-height:1.9}
.note{background:var(--soft);border-radius:12px;padding:16px 18px;font-size:13.5px;color:var(--sub);margin-top:14px}
details{border:1px solid var(--line);border-radius:12px;padding:0 18px;margin-top:12px}
details summary{cursor:pointer;padding:15px 0;font-weight:600;color:var(--ink);font-size:14.5px;list-style:none}
details summary::-webkit-details-marker{display:none}
details summary:before{content:"▸ ";color:var(--faint)}
details[open] summary:before{content:"▾ "}
details .inner{padding:0 0 14px}

/* ✏️ 修改按钮 */
#editBtn{position:fixed;right:20px;bottom:20px;z-index:9998;display:flex;align-items:center;gap:7px;
  background:#fff;border:1px solid var(--line);border-radius:999px;padding:11px 18px;font-size:14px;font-weight:600;
  color:var(--ink);cursor:pointer;box-shadow:0 6px 24px rgba(20,28,45,.13);font-family:inherit;transition:transform .15s,box-shadow .15s}
#editBtn:hover{transform:translateY(-2px);box-shadow:0 10px 30px rgba(20,28,45,.18)}
#editPanel{position:fixed;inset:0;z-index:9999;background:#fff;display:none;flex-direction:column}
#editPanel.show{display:flex}
#editPanel .bar{display:flex;align-items:center;gap:12px;padding:12px 18px;border-bottom:1px solid var(--line);flex:none}
#editPanel .bar .t{font-weight:700;font-size:15px}
#editPanel .bar .hint{font-size:12.5px;color:var(--faint);margin-left:auto}
#editPanel button{font-family:inherit;font-size:13.5px;font-weight:600;padding:8px 16px;border-radius:8px;cursor:pointer;border:1px solid var(--line);background:#fff;color:var(--ink)}
#editPanel button.primary{background:var(--ink);color:#fff;border-color:var(--ink)}
#editPanel .bd{flex:1;display:flex;min-height:0}
#editPanel textarea{flex:1;border:0;border-right:1px solid var(--line);padding:18px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12.5px;line-height:1.7;resize:none;outline:none;color:#1C2029;background:#FCFCFD;min-width:0}
#editPanel iframe{flex:1;border:0;min-width:0;background:#fff}

@media (max-width:720px){
  .wrap{padding:36px 18px 100px}
  h1{font-size:26px}
  .lead{font-size:15px}
  .stats{grid-template-columns:repeat(2,1fr);gap:10px}
  .stat .v{font-size:23px}
  h2{font-size:18px}
  table{font-size:13px}
  thead th,tbody td{padding:10px 9px}
  tbody td:first-child{width:34%}
  .dim{padding:15px 16px}
  #editPanel .bd{flex-direction:column}
  #editPanel textarea{flex:0 0 45%;border-right:0;border-bottom:1px solid var(--line)}
  .tbwrap:after{content:"";display:block}
  #editBtn{right:14px;bottom:14px;padding:10px 16px;font-size:13px}
}

/* ══════════ v2：左侧目录 + 蓝色标题层级 + 导出 PDF ══════════ */
html{scroll-behavior:smooth}
body{font-size:15px;line-height:1.78;-webkit-font-smoothing:antialiased}
.shell{max-width:1240px;margin:0 auto;display:grid;grid-template-columns:220px minmax(0,1fr);gap:56px;padding:0 40px}
.toc{position:sticky;top:0;align-self:start;max-height:100vh;overflow-y:auto;padding:60px 0 40px}
.toc .lab{font-size:11px;letter-spacing:.14em;color:var(--faint);font-weight:600;margin:0 0 14px 12px}
.toc nav a{display:block;padding:7px 12px;margin:1px 0;border-radius:6px;color:var(--sub);font-size:13px;text-decoration:none;transition:background .16s,color .16s}
.toc nav a .n{font-variant-numeric:tabular-nums;color:#B4BECC;margin-right:9px;font-size:11.5px;transition:color .16s}
.toc nav a:hover{background:var(--soft);color:var(--ink)}
.toc nav a:hover .n{color:var(--faint)}
.toc nav a.active{background:var(--blue-weak);color:var(--blue);font-weight:600}
.toc nav a.active .n{color:var(--blue);opacity:.62}
.toc nav .sub{margin:0 0 4px 20px;padding-left:10px;border-left:1px solid var(--line)}
.toc nav .suba{display:block;padding:4px 8px;font-size:12px;color:#8A93A3;text-decoration:none;border-radius:5px}
.toc nav .suba:hover{color:var(--blue);background:var(--soft)}
.toc nav .suba.on{color:var(--blue)}
.toc .fn{font-size:11px;color:var(--faint);margin:28px 12px 0;line-height:1.9}
.toc .fn b{color:var(--sub);font-weight:600}
.content{min-width:0;max-width:860px;padding:60px 0 130px}
.hero{padding-bottom:38px;border-bottom:1px solid var(--line)}
.sec{padding:44px 0;scroll-margin-top:20px}
.sec+.sec{border-top:1px solid var(--line)}
h1{font-size:33px;line-height:1.28;margin-bottom:14px}
.lead{font-size:15.5px;line-height:1.85}
h2{font-size:22px;color:var(--blue);margin:0 0 6px}
h2 .num{color:#A7BADD;font-size:15px;margin-right:11px;font-weight:600}
.h2sub{font-size:13.5px;color:var(--faint);margin:0 0 22px}
h3{font-size:15.5px;margin:26px 0 8px}
.insight h2{font-size:17px;color:var(--ink);margin:32px 0 8px;letter-spacing:0}
.insight h2:first-child{margin-top:0}
.insight blockquote:first-child{margin-top:0}
code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12.5px;background:var(--soft);border:1px solid var(--line);border-radius:4px;padding:1px 5px;color:#3A4A63;white-space:nowrap}
blockquote{margin:4px 0 18px;padding:15px 20px;border-radius:0 8px 8px 0;font-size:14.5px}
.stats{gap:12px}
.stat{border-radius:10px;padding:16px 16px 14px}
.stat .v{font-size:27px;line-height:1.2}
.stat .k{font-size:12px}
table{font-size:13.5px;margin:4px 0}
thead th{padding:9px 12px;border-bottom:1px solid #C9D0DC;font-size:11.5px;letter-spacing:.05em}
tbody td{padding:12px;font-size:13.5px}
tbody td:first-child{width:26%}
tbody tr:last-child td{border-bottom:0}
.grp{display:flex;align-items:baseline;gap:10px;font-size:15.5px;font-weight:700;color:var(--ink);margin:32px 0 12px}
.grp .lv{font-size:11px;font-weight:700;letter-spacing:.1em;color:var(--blue);opacity:.8;font-variant-numeric:tabular-nums}
.dim{border-radius:10px;padding:16px 18px 6px;margin-bottom:12px}
.dim-h{align-items:baseline;margin-bottom:2px}
.dim-h .nm{font-size:14.5px}
.dim-h .ct{font-size:11.5px;font-variant-numeric:tabular-nums}
.qlist{margin:6px 0 0}
.qlist li{padding:8px 0 8px 15px;border-top:1px solid #F1F3F7;font-size:13.8px;line-height:1.72}
.qlist li:before{top:17px;width:3px;height:3px;background:#C9D0DA}
.qlist li:first-child{border-top:0}
.foot{margin-top:44px}
.cloud{margin:8px 0 12px}
.cloud svg{width:100%;height:auto;display:block}
.cloud text{font-family:inherit;font-weight:600;letter-spacing:.02em}
.cloud-lg{display:flex;align-items:center;gap:18px;font-size:12px;color:var(--faint);flex-wrap:wrap}
.cloud-lg span{display:inline-flex;align-items:center;gap:6px}
.cloud-lg i{width:8px;height:8px;border-radius:2px;display:inline-block}
.cloud-lg em{font-style:normal;margin-left:auto}
.cloud-m{display:none;flex-wrap:wrap;gap:4px 14px;align-items:baseline;margin:2px 0 12px}
.cloud-m span{line-height:1.6;font-weight:600;letter-spacing:.02em}

/* 右下角按钮组 */
.tools{position:fixed;right:20px;bottom:20px;z-index:9998;display:flex;gap:9px}
.fbtn{display:inline-flex;align-items:center;gap:6px;background:#fff;border:1px solid var(--line);border-radius:999px;padding:10px 17px;font-size:13.5px;font-weight:600;color:var(--ink);cursor:pointer;font-family:inherit;box-shadow:0 4px 18px rgba(20,28,45,.1);transition:transform .15s,box-shadow .15s,border-color .15s}
.fbtn:hover{transform:translateY(-1px);box-shadow:0 8px 26px rgba(20,28,45,.16);border-color:#D2D8E2}
.fbtn.ghost{color:var(--blue);border-color:#CFDDFA;background:#F7FAFF}
#editBtn{position:static;padding:10px 17px;font-size:13.5px;border-radius:999px;gap:6px;box-shadow:0 4px 18px rgba(20,28,45,.1)}

@media (max-width:1080px){
  .shell{grid-template-columns:1fr;gap:0;padding:0 20px}
  .toc{position:static;max-height:none;overflow:visible;padding:20px 0 16px;border-bottom:1px solid var(--line)}
  .toc .lab{margin:0 0 10px}
  .toc nav{display:grid;grid-template-columns:1fr 1fr;gap:0 6px}
  .toc nav a{padding:6px 8px;font-size:12.5px}
  .toc nav .sub{display:none}   /* 手机上子项会撑破两列网格，藏掉 */
  .toc .fn{display:none}
  .content{padding:30px 0 110px;max-width:none}
}
@media (max-width:720px){
  h1{font-size:25px}
  h2{font-size:18.5px}
  h2 .num{font-size:13px}
  .stats{grid-template-columns:repeat(2,1fr);gap:10px}
  .stat .v{font-size:22px}
  table{font-size:12.8px}
  thead th,tbody td{padding:9px 8px}
  tbody td{font-size:12.8px}
  tbody td:first-child{width:32%}
  .dim{padding:14px 15px 4px}
  .qlist li{font-size:13.2px}
  .tools{right:14px;bottom:14px;gap:7px}
  .fbtn,#editBtn{padding:9px 14px;font-size:12.5px}
  .cloud{display:none}
  .cloud-m{display:flex}
  .cloud-lg em{margin-left:0;width:100%}
  /* 对照矩阵窄屏硬压缩会挤成一坨，给个最小宽度让它横滑；缺项表要能换行，不能滑 */
  table.cmp.t-mat{min-width:440px}
  table.cmp td:first-child{width:30%}
  .ownlist{grid-template-columns:1fr}
}

/* 打印 / 导出 PDF */
@media print{
  @page{size:A4;margin:15mm 14mm}
  .toc,.tools,#editPanel{display:none!important}
  html,body{background:#fff}
  .shell{display:block;max-width:none;padding:0}
  .content{max-width:none;padding:0}
  *{-webkit-print-color-adjust:exact;print-color-adjust:exact}
  h1{font-size:21pt;margin-bottom:8pt}
  .hero{padding-bottom:14pt}
  h2{font-size:13.5pt;break-after:avoid}
  .h2sub{break-after:avoid}
  h3,.grp{break-after:avoid}
  .sec{padding:16pt 0;break-inside:auto}
  .stat,.dim,blockquote,.note{break-inside:avoid}
  thead{display:table-header-group}
  tr,li{break-inside:avoid}
  .foot{margin-top:20pt}
  a{color:inherit;text-decoration:none}
}
"""

EDITOR_JS = """
(function(){
  var btn=document.getElementById('editBtn');
  if(!btn) return;
  var panel=document.getElementById('editPanel');
  var ta=document.getElementById('editSrc');
  var fr=document.getElementById('editPrev');
  var opened=false, timer=null;
  var IDS=['tools','editPanel','editScript'];

  /* 用 DOM 克隆剔除编辑器节点，避免预览把编辑器自己也嵌进去（无限递归） */
  function grab(){
    var clone=document.documentElement.cloneNode(true);
    IDS.forEach(function(id){
      var n=clone.querySelector('#'+id);
      if(n&&n.parentNode) n.parentNode.removeChild(n);
    });
    return '<!DOCTYPE html>\\n'+clone.outerHTML;
  }
  /* 下载时把编辑器补回去，保证导出的文件仍带「修改」按钮 */
  function block(){
    var out='';
    IDS.forEach(function(id){
      var el=document.getElementById(id);
      if(!el) return;
      if(id==='editScript') out+='<script id="editScript">'+el.textContent+'<\\/script>\\n';
      else out+=el.outerHTML+'\\n';
    });
    return out;
  }
  function show(){
    ta.value=grab(); fr.srcdoc=ta.value;
    panel.classList.add('show'); opened=true;
    document.body.style.overflow='hidden';
  }
  function hide(){ panel.classList.remove('show'); opened=false; document.body.style.overflow=''; }
  btn.addEventListener('click',function(){ opened?hide():show(); });
  document.getElementById('editClose').addEventListener('click',hide);
  document.getElementById('editRedo').addEventListener('click',function(){ fr.srcdoc=ta.value; });
  document.getElementById('editSave').addEventListener('click',function(){
    var out=ta.value;
    if(out.indexOf('id="editPanel"')<0){
      out=out.replace('</body>', block()+'</body>');
    }
    var blob=new Blob([out],{type:'text/html;charset=utf-8'});
    var a=document.createElement('a');
    a.href=URL.createObjectURL(blob);
    a.download='report-edited.html';
    a.click();
    setTimeout(function(){URL.revokeObjectURL(a.href);},3000);
  });
  ta.addEventListener('input',function(){
    clearTimeout(timer);
    timer=setTimeout(function(){ fr.srcdoc=ta.value; },450);
  });
  document.addEventListener('keydown',function(e){
    if(e.key==='Escape'&&opened) hide();
  });
})();
"""


MAIN_JS = """
(function(){
  var links=[].slice.call(document.querySelectorAll('.toc nav a.top'));
  var secs=links.map(function(a){return document.getElementById(a.getAttribute('href').slice(1));});
  var ticking=false;
  function upd(){
    var y=window.pageYOffset+150, act=0;
    for(var i=0;i<secs.length;i++){
      if(secs[i] && secs[i].offsetTop<=y) act=i;
    }
    for(var j=0;j<links.length;j++){
      if(j===act) links[j].classList.add('active');
      else links[j].classList.remove('active');
    }
    ticking=false;
  }
  window.addEventListener('scroll',function(){
    if(!ticking){ticking=true;requestAnimationFrame(upd);}
  },{passive:true});
  window.addEventListener('resize',upd);
  upd();

  /* 目录二级项：点了高亮，滚动到对应位置 */
  var subs=[].slice.call(document.querySelectorAll('.toc nav a.suba'));
  subs.forEach(function(a){
    a.addEventListener('click',function(){
      subs.forEach(function(x){x.classList.remove('on');});
      a.classList.add('on');
    });
  });

  var pb=document.getElementById('pdfBtn');
  if(pb) pb.addEventListener('click',function(){ window.print(); });
})();
"""


def md2html(md):
    """极简 Markdown → HTML，够用即可"""
    import html as H

    lines = md.replace("\r\n", "\n").split("\n")
    out, buf, mode = [], [], None

    def flush():
        nonlocal buf, mode
        if not buf:
            mode = None
            return
        if mode == "ul":
            out.append("<ul>" + "".join(f"<li>{x}</li>" for x in buf) + "</ul>")
        elif mode == "ol":
            out.append("<ol>" + "".join(f"<li>{x}</li>" for x in buf) + "</ol>")
        elif mode == "bq":
            out.append("<blockquote><p>" + "<br>".join(buf) + "</p></blockquote>")
        elif mode == "p":
            out.append("<p>" + "<br>".join(buf) + "</p>")
        buf, mode = [], None

    def inline(s):
        s = H.escape(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
        def link(match):
            label, escaped_url = match.groups()
            url = HTML.unescape(escaped_url).strip()
            if any(ord(ch) < 32 or ord(ch) == 127 for ch in url):
                return label
            try:
                parsed = urlsplit(url)
            except ValueError:
                return label
            if parsed.scheme.lower() not in ("", "http", "https", "mailto") or url.startswith(("//", "\\")):
                return label
            if not parsed.scheme and ":" in url.split("/", 1)[0]:
                return label
            return '<a href="' + H.escape(url, quote=True) + '">' + label + '</a>'
        s = re.sub(r"\[(.+?)\]\((.+?)\)", link, s)
        return s

    for raw in lines:
        ln = raw.rstrip()
        if not ln.strip():
            flush()
            continue
        if ln.startswith("#### "):
            flush(); out.append(f"<h4>{inline(ln[5:])}</h4>"); continue
        if ln.startswith("### "):
            flush(); out.append(f"<h3>{inline(ln[4:])}</h3>"); continue
        if ln.startswith("## "):
            flush(); out.append(f"<h2>{inline(ln[3:])}</h2>"); continue
        if ln.startswith("> "):
            if mode != "bq":
                flush(); mode = "bq"
            buf.append(inline(ln[2:]))
            continue
        if re.match(r"^[-*] ", ln):
            if mode != "ul":
                flush(); mode = "ul"
            buf.append(inline(ln[2:]))
            continue
        if re.match(r"^\d+\. ", ln):
            if mode != "ol":
                flush(); mode = "ol"
            buf.append(inline(re.sub(r"^\d+\. ", "", ln)))
            continue
        if mode not in (None, "p"):
            flush()
        mode = "p"
        buf.append(inline(ln))
    flush()
    return "\n".join(out)


def hl(text, terms):
    """高亮商品相关词，让买家问句里和本品相关的部分一眼可见"""
    import html as H

    s = H.escape(text)
    for t in sorted([x for x in (terms or []) if len(x) >= 2], key=len, reverse=True):
        t2 = H.escape(t)
        if t2 in s:
            s = s.replace(t2, f'<em class="hl">{t2}</em>', 1)
    return s


def build_html(product, cats_data, insight_md, extra_note="", focus=None, cloud=None, cmp=None):
    # 汇总
    total_dims = sum(c["n_dims"] for c in cats_data)
    total_q = sum(c["n_q"] for c in cats_data)
    total_p0 = sum(c["n_p0"] for c in cats_data)
    p0_rate = round(total_p0 / total_q * 100, 1) if total_q else 0
    paths = "、".join(c["cat"]["path"] for c in cats_data)

    # 高亮词里剔除类目名自带的通用词（如「面粉」），否则满屏都是高亮
    catblob = "".join(c["cat"]["l3"] for c in cats_data)
    if focus:
        focus = [t for t in focus if t not in catblob]

    parts = []
    parts.append(f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{HTML.escape(str(product))} · 豆包买家问询洞察</title>
<style>{CSS}</style>
</head>
<body>
<div class="shell">
<aside class="toc">
  <p class="lab">目录 · 按需查阅</p>
  <nav><!--TOC--></nav>
  <p class="fn">类目 <b>{HTML.escape(str(paths))}</b><br>数据日期 <b>以导入来源为准</b><br>来源 见导入文件与 README<br><br>导出 PDF：点右下角按钮，目标选「另存为 PDF」。</p>
</aside>
<main class="content">
<div class="hero">
<div class="eyebrow">抖店豆包运营 · 买家问询洞察</div>
<h1>{HTML.escape(str(product))}<br><span>买家在豆包里到底问什么</span></h1>
<p class="lead">基于本地问询快照整理保留问法、来源标签和类目覆盖，供核对商品信息参考。</p>
<div class="meta-row">
  <span class="pill">类目 <b>{HTML.escape(str(paths))}</b></span>
  <span class="pill">维度 <b>{total_dims}</b></span>
  <span class="pill">问句 <b>{total_q}</b></span>
</div>
</div>

<section class="sec" id="s1" data-label="数据基线">
<h2><span class="num">01</span>数据基线</h2>
<div class="h2sub">所选类目的保留记录数与来源标签分布</div>
<div class="stats">
  <div class="stat"><div class="v">{total_dims}</div><div class="k">问询维度</div></div>
  <div class="stat"><div class="v">{total_q}</div><div class="k">买家问句</div></div>
  <div class="stat p0"><div class="v">{total_p0}</div><div class="k">P0 标签问句</div></div>
  <div class="stat"><div class="v">{p0_rate}%</div><div class="k">P0 浓度</div></div>
</div>
""")

    has_cloud = bool(cloud and cloud.get("svg"))
    sec = 1

    if has_cloud:
        sec += 1
        lg = "".join(
            f'<span><i style="background:{CLOUD_COLORS[k]}"></i>{v}</span>'
            for k, v in ((0, "来源 P0 标签"), (1, "重要"), (2, "其他"))
        )
        parts.append(f"""
</section>
<section class="sec" id="s{sec}" data-label="维度覆盖">
<h2><span class="num">{sec:02d}</span>维度覆盖</h2>
<div class="h2sub">{HTML.escape(str(cloud['l2']))} 覆盖 {cloud['n_subs']} 个三级类目、{cloud['n_dims']} 个问询维度，图中为覆盖最多的 {cloud['n_used']} 个</div>
<figure class="cloud">{cloud['svg']}</figure>
<div class="cloud-m">{cloud['mobile']}</div>
<div class="cloud-lg">{lg}<em>字号越大 = 问这个属性的类目越多</em></div>
""")

    if insight_md and insight_md.strip():
        sec += 1
        parts.append(
            f'\n</section>\n<section class="sec" id="s{sec}" data-label="核心结论">\n'
            f'<h2><span class="num">{sec:02d}</span>核心结论</h2>\n'
            '<div class="insight">\n'
            + md2html(insight_md)
            + "\n</div>\n"
        )

    # ── 行动清单：把「买家在问什么」翻译成「今天改哪一行」 ──
    actions = build_actions(cats_data)
    if actions:
        sec += 1
        abase = actions[0]["base"]
        lvl_name = "二级类目" if cats_data[0].get("cov_level") == "l2" else "一级类目"
        parts.append(f"""
</section>
<section class="sec" id="s{sec}" data-label="行动清单">
<h2><span class="num">{sec:02d}</span>行动清单</h2>
<div class="h2sub">按来源标签、类目覆盖和预设工作量排序；排序为检查建议，不代表人数或效果</div>
<div class="tbwrap"><table class="act">
<thead><tr><th>#</th><th>维度</th><th>覆盖类目</th><th>改哪里</th><th>成本</th><th>现在做什么</th></tr></thead>
<tbody>
""")
        cur_pri = None
        for r in actions:
            bar = min(r["pct"], 100)
            if r["pri"] != cur_pri:
                cur_pri = r["pri"]
                n_in = len([x for x in actions if x["pri"] == cur_pri])
                lab = (
                    f"来源 P0 标签 · 待核对项目，{n_in} 项"
                    if cur_pri == 0
                    else f"来源 P1 标签 · 待核对项目，{n_in} 项按规则排序"
                )
                parts.append(f'<tr class="grow"><td colspan="6">{lab}</td></tr>')
            parts.append(
                f'<tr><td class="rk">{r["rank"]}</td>'
                f'<td><b>{HTML.escape(str(r["name"]))}</b><span class="pri">{PRI_LABEL[r["pri"]]}</span>'
                f'<br><span class="band b{r["effort"] - 1}">{r["band"]}</span></td>'
                f'<td class="cv">{cov_cell(r["cov"], abase)}'
                f'<span class="cbar"><i style="width:{bar:.0f}%"></i></span></td>'
                f'<td>{HTML.escape(str(r["place"]))}</td>'
                f'<td>{EFFORT_NAME.get(r["effort"], "补内容")}</td>'
                f'<td>{HTML.escape(str(r["action"]))}</td></tr>'
            )
        parts.append("</tbody></table></div>")
        parts.append(
            f'<div class="note">覆盖率 = 同一{lvl_name}下共有 {abase} 个三级类目，其中有多少个的买家问过这个属性——'
            "这是当前快照中单列该维度的类目数，不代表问询人数、频次或需求比例。<br>"
            "P0/P1/P2 是来源标签；工作量为预设建议，需结合真实商品资料核对。<br>"
            "本类目单列只说明当前比较范围内的维度记录差异，不代表独占需求。</div>"

        )

    # P0 维度表
    p0_rows, seen = [], set()
    for c in cats_data:
        for d in c["dims"]:
            if d["pri"] != 0 or d["name"] in seen:
                continue
            seen.add(d["name"])
            p0_rows.append(d)

    multi = len(cats_data) > 1
    sec += 1
    p0base = cats_data[0].get("cov_base") or 1
    parts.append(f"""
</section>
<section class="sec" id="s{sec}" data-label="P0 标签维度">
<h2><span class="num">{sec:02d}</span>P0 标签维度</h2>
<div class="h2sub">这 {len(p0_rows)} 个维度带来源 P0 标签，按源数组顺序展示，不代表成交影响或提问先后</div>
<div class="tbwrap"><table>
<thead><tr><th>维度</th><th>覆盖类目</th><th>买家原话</th><th>他要的答案</th><th>页面怎么写</th></tr></thead>
<tbody>
""")
    for d in p0_rows:
        rep = d["qs"][0] if d["qs"] else "—"
        cov = d.get("cov") or 0
        styles = answer_styles(d["qs"], limit=2)
        ans = (
            "".join(f'<span class="ans">{s[0]}</span>' for s in styles)
            if styles
            else '<span class="ans dim2">明确结论</span>'
        )
        parts.append(
            f'<tr><td><b>{HTML.escape(str(d["name"]))}</b></td>'
            f'<td class="cv">{cov_cell(cov, p0base)}</td>'
            f"<td>“{HTML.escape(str(rep))}”</td>"
            f"<td>{ans}</td>"
            f"<td>{HTML.escape(str(action_for(d['name'])))}</td></tr>"
        )
    if not p0_rows:
        parts.append('<tr><td colspan="5">该类目无 P0 维度</td></tr>')
    parts.append("</tbody></table></div>")
    if multi:
        parts.append(
            '<div class="note">本报告合并了多个三级类目，维度按出现顺序去重，'
            "实际投放时以商品所在的末级类目为准。</div>"
        )

    # 全维度问句
    sec += 1
    parts.append(f"""
</section>
<section class="sec" id="s{sec}" data-label="买家原话清单">
<h2><span class="num">{sec:02d}</span>买家原话清单</h2>
<div class="h2sub">按来源标签分组，组内按源数组顺序排列；保留问句可作检查参考，不代表全量需求</div>
""")
    for ci, c in enumerate(cats_data):
        for lvl in (0, 1, 2):
            ds = [d for d in c["dims"] if d["pri"] == lvl]
            if not ds:
                continue
            parts.append(
                f'<h3 class="grp" id="g{lvl}x{ci}"><span class="lv">{PRI_LABEL[lvl]}</span>'
                f"{PRI_NAME[lvl]} · {len(ds)}/{len(c['dims'])} 个维度</h3>"
            )
            for d in ds:
                qs = d["qs"]
                if focus:
                    qs = sorted(qs, key=lambda q: 0 if any(t in q for t in focus) else 1)
                lis = "".join(f"<li>{hl(q, focus)}</li>" for q in qs)
                parts.append(
                    f'<div class="dim"><div class="dim-h">'
                    f'<span class="rkn">#{d.get("rk", 0) + 1}</span>'
                    f'<span class="nm">{HTML.escape(str(d["name"]))}</span>'
                    f'<span class="ct">{len(d["qs"])} 条</span></div>'
                    f'<ul class="qlist">{lis}</ul></div>'
                )

    if extra_note:
        parts.append(f'<div class="note">{HTML.escape(str(extra_note))}</div>')

    # ── 横向对比：大盘标配缺什么、你有哪些是专业门槛 ──
    if cmp and (cmp.get("miss") or cmp.get("cols")):
        sec += 1
        umb = cmp["umb"] or {}
        lv = "二级类目" if umb.get("level") == "l2" else "一级类目"
        cols = cmp["cols"]
        head = "".join(f"<th>{HTML.escape(str(c['cat']['l3']))}</th>" for c in cols)
        sub = (f"跟同{lv}「{HTML.escape(str(umb.get('name', '')))}」下 {umb.get('n_cats', 0)} 个三级类目逐个对照"
               if cols else
               f"跟同{lv}「{HTML.escape(str(umb.get('name', '')))}」下 {umb.get('n_cats', 0)} 个类目的整体水平比")
        parts.append(f"""
</section>
<section class="sec" id="s{sec}" data-label="横向对比">
<h2><span class="num">{sec:02d}</span>横向对比</h2>
<div class="h2sub">{sub} —— 比较类目维度记录，不代表商品页实际内容</div>
""")
        if cmp["miss"]:
            parts.append(
                "<h3>同范围维度差异</h3>"
                f"<p>当前比较范围中四成以上的类目单列这些概念，所选类目未单列。"
                f"<b>先确认是不是同一件事</b>：检查概念对齐和商品适用性后再决定是否补充。</p>"
                '<div class="tbwrap"><table class="cmp t-miss">'
                "<thead><tr><th>属性</th><th>大盘覆盖</th><th>本品</th><th>建议怎么写</th></tr></thead><tbody>"
            )
            for d in cmp["miss"]:
                parts.append(
                    f'<tr><td><b>{HTML.escape(str(d["name"]))}</b></td>'
                    f'<td>{d["cov"]}/{umb["base"]}'
                    f'<span class="mb"><b style="width:{min(d["pct"], 100):.0f}%"></b></span></td>'
                    f'<td><span class="na">未单列</span></td>'
                    f"<td>{HTML.escape(str(action_for(d['name'])))}</td></tr>"
                )
            parts.append("</tbody></table></div>")

        if cmp["own"]:
            parts.append(
                "<h3>本品低覆盖维度</h3>"
                f"<p>这些属性在当前范围的「{HTML.escape(str(umb.get('name', '')))}」里只有一两个类目单列，其他类目未单列同名维度。"
                "覆盖率低只说明单列该概念的类目少，不能推出独占需求。</p>"
                '<div class="ownlist">'
            )
            for d in cmp["own"]:
                q = d.get("qs", [""])[0] if d.get("qs") else ""
                parts.append(
                    f'<div class="owc"><div class="h"><b>{HTML.escape(str(d["name"]))}</b>'
                    f'<em>{PRI_LABEL[d["pri"]]} · {d["kcov"]}/{cmp["main"]["base"]}</em></div>'
                    f"<p>{HTML.escape(str(q))}</p></div>"
                )
            parts.append("</div>")

        if cols:
            parts.append(
                "<h3>对照矩阵</h3>"
                "<p>数字是「这个概念在同二级类目里被多少比例的类目问到」。"
                "同一个概念叫法不一样时，格子下面会用小字标出对方的叫法；这些不是跨平台搜索量证据。</p>"
                f'<div class="tbwrap"><table class="cmp t-mat">'
                f"<thead><tr><th>属性</th><th>本品 {HTML.escape(str(cmp['main']['cat']['l3']))}</th>{head}</tr></thead><tbody>"
            )
            dull = []
            for r in cmp["rows"]:
                # 三列都是高覆盖且差得不多 = 行业通用属性，展开只占版面
                vals = [x["kpct"] for x in r["cells"] if x]
                if (r["kind"] == "both" and len(vals) == len(r["cells"])
                        and min(vals) >= 60 and max(vals) - min(vals) <= 12):
                    dull.append(r["label"])
                    continue
                cls = "is-main" if r["kind"] == "main" else (
                    "is-other" if r["kind"] == "other" else "")
                tip = ("本品单列" if r["kind"] == "main"
                       else ("本品未单列" if r["kind"] == "other" else ""))
                p0 = r["cells"][0]
                nm = p0["name"] if p0 else r["label"]
                first = (f'<td><b>{HTML.escape(str(nm))}</b>'
                         + (f'<span class="pri">{PRI_LABEL[p0["pri"]]}</span>' if p0 else "")
                         + (f'<span class="ali">{tip}</span>' if tip else "") + "</td>")
                tds = []
                base_name = r["cells"][0]["name"] if r["cells"][0] else None
                for x in r["cells"]:
                    if not x:
                        tds.append('<td><span class="na">—</span></td>')
                        continue
                    al = ""
                    if base_name and x["name"] != base_name:
                        al = f'<span class="ali">{HTML.escape(str(x["name"]))}</span>'
                    # 4% 的条形只有 2px 宽，等于没画；改用字色深浅表达量级
                    lvl = "hi" if x["kpct"] >= 40 else ("mid" if x["kpct"] >= 15 else "lo")
                    tds.append(f'<td class="v-{lvl}">{x["kpct"]:.0f}%{al}</td>')
                parts.append(f'<tr class="{cls}">{first}{"".join(tds)}</tr>')
            if dull:
                parts.append(
                    f'<tr class="dull"><td colspan="{len(cols) + 2}">'
                    f"另有 {len(dull)} 项行业通用属性三列几乎一致，不展开："
                    f"{HTML.escape(str('、'.join(dull)))}</td></tr>"
                )
            parts.append("</tbody></table></div>")

        parts.append(
            '<div class="note">对比靠「概念对齐」：不同类目对同一件事叫法不同（止汗效果/止汗功效、'
            "成分配方/成分组成/配方成分），先归到同一概念再比，否则会满屏「对不上」。"
            "对齐词典是 <b>data/concepts.json</b>，遇到对不上的可以往里加。<br>"
            "覆盖率分母是各自二级类目下的三级类目数，各列只作维度记录的描述性比较，分母范围须同时查看；"
            "但数字小不代表没人问，只代表「把这个属性单列出来的类目少」。"
            "一个属性被写成 P0 还是 P2，各类目的口径本来就不统一。</div>"
        )

    # ── 兄弟类目补素材 ──
    sib, nsib, sib_names = ([], 0, [])
    own_dims = {d["name"] for c in cats_data for d in c["dims"]}
    if cats_data:
        with closing(conn()) as sibling_con:
            sib, nsib, sib_names = sibling_quotes(
                sibling_con, cats_data[0]["cat"], own_dims=own_dims
            )
    if sib:
        sec += 1
        # 按维度归组
        grp = {}
        for x in sib:
            grp.setdefault(x["dim"], []).append(x)
        sib_txt = "、".join(sib_names[:5])
        parts.append(f"""
</section>
<section class="sec" id="s{sec}" data-label="同类买家还会问">
<h2><span class="num">{sec:02d}</span>同类买家还会问</h2>
<div class="h2sub">同二级类目下名字最相近的 {nsib} 个兄弟类目（{HTML.escape(str(sib_txt))}）的买家原话 —— 你的类目里没采到、但买家可能在问的说法</div>
<div class="sib">
""")
        for dim, items in grp.items():
            parts.append(f'<div class="sib-g"><h4>{HTML.escape(str(dim))}</h4><ul>')
            for x in items:
                parts.append(
                    f'<li>{hl(x["q"], focus)}<span class="from">{HTML.escape(str(x["from"]))}</span></li>'
                )
            parts.append("</ul></div>")
        parts.append("</div>")
        parts.append(
            '<div class="note">这些问句来自兄弟类目，不能照搬到你的商品上，'
            "但它们的<b>提问方式</b>可以直接借——买家怎么问，你就怎么答。</div>"
        )

    sec += 1
    parts.append(f"""
</section>
<section class="sec" id="s{sec}" data-label="数据说明">
<h2><span class="num">{sec:02d}</span>数据说明</h2>
<p>数据来自本地导入的问询快照。随附数据说明见 README；自行导入的来源与日期以原文件为准。</p>
<p>本报告所选类目保留 {total_q} 条问句记录、{total_dims} 个维度。发行版快照每维度最多保留 4 条问句；记录条数不代表搜索量、人数或成交量。</p>
<p>覆盖率统计当前比较范围内单列某维度的类目比例，不证明平台全量覆盖。P0/P1/P2 为来源标签，排列为保留数组顺序，不代表用户决策先后。</p>
<p>分析建议与预置操作提示须结合真实商品资料核对；不承诺推荐展示或经营效果。自定义分析由提供者负责核实。</p>
<div class="foot">本报告由本地问询快照生成；具体原话与元数据以导入文件为准。</div>
</section>
</main>
</div>

<div class="tools" id="tools">
  <button id="pdfBtn" class="fbtn ghost" type="button">导出 PDF</button>
  <button id="editBtn" class="fbtn" type="button">✏️ 修改</button>
</div>
<div id="editPanel">
  <div class="bar">
    <span class="t">编辑源码</span>
    <span class="hint">改完点「重新预览」，满意后「下载」</span>
    <button id="editRedo">重新预览</button>
    <button id="editSave" class="primary">下载</button>
    <button id="editClose">关闭</button>
  </div>
  <div class="bd">
    <textarea id="editSrc" spellcheck="false"></textarea>
    <iframe id="editPrev" sandbox></iframe>
  </div>
</div>
<script id="editScript">{EDITOR_JS}</script>
<script id="mainScript">{MAIN_JS}</script>
</body>
</html>""")

    html = "\n".join(parts)
    # 目录：按生成顺序回填；原话清单下面挂 P0/P1/P2 子项
    items = re.findall(r'<section class="sec" id="(s\d+)" data-label="([^"]+)">', html)
    nav_parts = []
    for i, (sid, lab) in enumerate(items, 1):
        nav_parts.append(
            f'<a class="top" href="#{sid}"><span class="n">{i:02d}</span>{lab}</a>'
        )
        if lab == "买家原话清单":
            subs = re.findall(
                r'<h3 class="grp" id="(g\d+x\d+)"><span class="lv">(P\d)</span>([^·<]+)', html
            )
            if subs:
                nav_parts.append(
                    '<div class="sub">'
                    + "".join(
                        f'<a class="suba" href="#{gid}">{lv} {txt.strip()}</a>'
                        for gid, lv, txt in subs
                    )
                    + "</div>"
                )
    return html.replace("<!--TOC-->", "".join(nav_parts))


def auto_match(con, product):
    """没给 --cat 时，用商品词自动定类目 —— 让「输入商品名 → 直接出报告」成立"""
    ranked = search_cats(con, product, top=5)
    if not ranked:
        raise SystemExit(
            f"❌ 库里没有跟「{product}」对得上的类目。\n"
            f"   换个更贴近类目名的说法（如「面粉」而非「高筋粉」），"
            f"或用 --cat 指定类目ID（先 search 查）。"
        )
    cid, sc, rs = ranked[0]
    if sc < 60:  # 只有稀疏的问句命中，属于「看着像其实不对」，不许硬套
        raise SystemExit(
            f"❌ 「{product}」没有对口的类目（最高分只有 {sc:.0f}）。\n"
            f"   命中理由: {'; '.join(rs[:3]) or '无'}\n"
            f"   换个说法，或用 --cat 指定类目ID（先 search 查）。"
        )
    row = con.execute("SELECT path FROM cats WHERE id=?", (cid,)).fetchone()
    print(f"🔎 自动匹配类目: [{cid}] {row['path']}  (得分 {sc:.0f})")
    if sc < 300:  # 名字没直接命中、只靠问句兜上来的，提醒核对
        print("   ⚠️ 得分偏低，只是问句里出现过这个词，务必核对类目路径是否真是这个商品")
    if len(ranked) > 1:
        alt = "、".join(
            f"{con.execute('SELECT l3 FROM cats WHERE id=?', (c,)).fetchone()[0]}"
            f"[{c}]"
            for c, _, _ in ranked[1:3]
        )
        print(f"   次选: {alt}    ← 不对就用 --cat 换")
    return [cid]


def cmd_report(args):
    con = conn()
    if args.cat:
        ids = [int(x) for x in str(args.cat).split(",")]
    else:
        ids = auto_match(con, args.product)
    cats_data = [fetch_cat(con, cid) for cid in ids]

    # 需要高亮的商品相关词（由报告生成时显式传入，勿自动扩展，否则会误伤「低筋面粉」）
    focus = focus_words(args.product, args.focus)

    insight = ""
    if args.insight:
        # 传了路径却静默跳过，等于让人以为用了自己的结论、实际是自动版 —— 必须报错
        if not os.path.exists(args.insight):
            raise SystemExit(
                f"❌ --insight 指向的文件不存在: {args.insight}\n"
                f"   可从 examples/insight-flour.md 复制一份改写，或去掉 --insight 用自动归纳版。"
            )
        with open(args.insight, encoding="utf-8") as f:
            insight = f.read()
        if not insight.strip():
            raise SystemExit(f"❌ --insight 文件是空的: {args.insight}")
    auto_made = False
    if not insight:
        insight = auto_insight(cats_data, focus)
        auto_made = True

    # 词云：按同一二级类目聚合（单类目内每维只有 ≤4 条采样，字号拉不开）
    cloud = None
    if cats_data:
        l1 = cats_data[0]["cat"].get("l1")
        l2 = cats_data[0]["cat"].get("l2")
        if l1 and l2:
            words, nsubs, ndims, cbase = cloud_data(con, l1, l2)
            svg, used = render_cloud(words)
            if svg:
                cloud = dict(
                    svg=svg, l2=l2, n_subs=nsubs, n_dims=ndims,
                    n_used=used, mobile=cloud_mobile(words), base=cbase,
                )

    # 横向对比：大盘对标恒定生成（不需要用户指定对象），--compare 才追加指定类目矩阵
    cmp = None
    if cats_data:
        vs = [int(x) for x in re.split(r"[,，\s]+", args.compare) if x.strip()] if args.compare else []
        cmp = compare_bundle(con, cats_data[0]["cat"], vs)

    html = build_html(args.product, cats_data, insight, args.note or "", focus, cloud, cmp)

    os.makedirs(REPORTS, exist_ok=True)
    out = args.out
    if not os.path.isabs(out):
        out = os.path.join(os.getcwd(), out)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    size = os.path.getsize(out) / 1024
    print(f"✅ 报告已生成: {out}  ({size:.0f} KB)")
    print(f"   商品: {args.product}")
    print(f"   类目: {'、'.join(c['cat']['path'] for c in cats_data)}")
    print(f"   维度 {sum(c['n_dims'] for c in cats_data)} / 问句 {sum(c['n_q'] for c in cats_data)}")
    if auto_made:
        print("   核心结论: 由数据自动归纳，只有事实没有判断 —— "
              "要判断和动作，先跑 brief --product，写完 md 再 --insight 注入")


# ─────────────────────────── main ───────────────────────────
def main():
    ap = argparse.ArgumentParser(
        description="抖店豆包买家问询洞察工具",
        epilog="示例：\n"
               "  # ① 先拿判断素材（写结论用，最推荐）\n"
               "  python scripts/doubao.py brief --product \"高筋粉\"\n"
               "\n"
               "  # ② 回填你自己写的结论，出报告\n"
               "  python scripts/doubao.py report --product \"高筋粉\" --insight my.md --out out/report.html\n"
               "\n"
               "  # 只想快速看数据（结论由脚本兜底，没有判断）\n"
               "  python scripts/doubao.py report --product \"高筋粉\" --out out/report.html\n"
               "\n"
               "  # 先看候选类目、再手动指定\n"
               "  python scripts/doubao.py search \"高筋粉\"\n"
               "  python scripts/doubao.py report --product \"高筋粉\" --cat 1000009871 --out out/r.html\n"
               "\n"
               "  # 横向对比：跟相邻品类逐个属性对照\n"
               "  python scripts/doubao.py compare --cat 1000003515 --vs 1000003513,1000003517",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    # 不给子命令时打印帮助而不是报错 —— 开源后别人第一步就是这么试的
    sub = ap.add_subparsers(dest="cmd")

    s = sub.add_parser("search", help="按商品词找候选类目")
    s.add_argument("keyword")
    s.add_argument("--top", type=int, default=8)
    s.set_defaults(func=cmd_search)

    d = sub.add_parser("data", help="导出类目完整问询数据")
    d.add_argument("--cat", required=True, help="类目ID，多个用逗号分隔")
    d.set_defaults(func=cmd_data)

    b = sub.add_parser("brief", help="输出判断素材包（写 insight.md 前的原料，最推荐先跑这条）")
    b.add_argument("--product", required=True, help="商品名；不给 --cat 时用它自动匹配类目")
    b.add_argument("--cat", default="", help="类目ID，可选")
    b.add_argument("--focus", default="", help="额外统计的商品特征词，逗号分隔")
    b.add_argument("--out", default="", help="写入文件路径（不给就打印到屏幕）")
    b.set_defaults(func=cmd_brief)

    r = sub.add_parser("report", help="生成 HTML 洞察报告")
    r.add_argument("--product", required=True, help="商品名；不给 --cat 时用它自动匹配类目")
    r.add_argument("--cat", default="", help="类目ID，多个用逗号分隔（可选，不给就自动匹配）")
    r.add_argument("--insight", default="", help="核心结论 markdown 文件路径")
    r.add_argument("--note", default="", help="附加说明")
    r.add_argument("--focus", default="", help="额外高亮词，逗号分隔")
    r.add_argument("--compare", default="", help="横向对比的类目ID，逗号分隔（可选）")
    r.add_argument("--out", default="report.html", help="输出路径")
    r.set_defaults(func=cmd_report)

    st = sub.add_parser("stats", help="全局数据画像")
    st.set_defaults(func=cmd_stats)

    cp = sub.add_parser("compare", help="横向对比：大盘对标 + 挑对比类目")
    cp.add_argument("--cat", required=True, help="本品三级类目ID")
    cp.add_argument("--vs", default="", help="对比类目ID，逗号分隔；不给则只列候选")
    cp.add_argument("--top", type=int, default=8, help="列几个候选类目")
    cp.set_defaults(func=cmd_compare)

    al = sub.add_parser("alias", help="管理品类别名词典")
    al.add_argument("action", choices=["list", "add", "del"])
    al.add_argument("keyword", nargs="?", default="")
    al.add_argument("--cat", default="")
    al.set_defaults(func=cmd_alias)

    args = ap.parse_args()
    if not getattr(args, "cmd", None):
        ap.print_help()
        return
    args.func(args)


if __name__ == "__main__":
    main()
