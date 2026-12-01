<p align="center">
  <img src="assets/logo-doubao-v3.png" width="820" alt="豆包问需 · 买家问询洞察 Skill · 电商腿毛哥" />
</p>
<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB?logo=python&logoColor=white" alt="Python 3.11 / 3.12" />
  <img src="https://img.shields.io/badge/License-MIT-green" alt="MIT" />
  <img src="https://img.shields.io/badge/保留问句-142647-coral" alt="142647条保留问句" />
</p>

输入商品词，在随包提供的真实问询快照中匹配类目，生成可本地查看的 HTML 报告。适合整理商品页需要回答的问题、核对商品属性，以及查找相关类目的问法。

这是本地分析工具，不调用抖店接口，也不会自动上传数据。报告建议需要结合真实商品资料审阅，不能直接当作商品效果承诺。

## 数据与口径

| 项目 | 随包快照中的数量 |
|---|---:|
| 三级类目 | 2,425 |
| 类目维度实例 | 44,382 |
| 维度词条 | 14,661 |
| 保留问句记录 | 142,647 |
| 问句文本去重 | 142,318 |

来源材料说明：数据来自抖店后台「豆包运营」问询看板，快照日期为 **2026-11-03**。这些来源与日期是随包材料的声明，本项目的本地计数核验不等于平台来源认证。

看板内 `qsKeep=4`，每个维度最多保留4条问句。看板声明229,077条，实际保留142,647条，差86,430条。因此：

- 保留记录数不是买家人数、搜索量或成交量，也不代表完整问句频次。
- 覆盖率表示比较范围内多少个三级类目有该维度，不是有多少买家关心。通常比较同二级类目，数量不足3个时脚本提升到一级类目。
- P0/P1/P2沿用源数据标签，不证明缺少某项必然影响成交。
- 问句与维度排列不能还原同一买家的决策先后；没有连续会话、曝光或成交数据。
- 这些数量说明快照中的范围，不承诺覆盖平台当前所有类目或全部需求。

真实数据随仓库提供，不使用模拟数据。公开安排及数据许可边界见 [DATA_NOTICE.md](DATA_NOTICE.md)。

## 运行环境

使用 **Python 3.11 或3.12**，仅依赖标准库，无需 `pip install`。Python自带SQLite须启用FTS5，可检查：

```bash
python -c "import sqlite3; c=sqlite3.connect(':memory:'); c.execute('CREATE VIRTUAL TABLE t USING fts5(txt)'); print('FTS5 OK')"
```

从GitHub仓库页面复制实际clone地址：

```bash
git clone <仓库地址> doubao-buyer-insight
cd doubao-buyer-insight
```

首次运行自动从 `data/raw/data.json` 建立SQLite数据库。

## 先用高筋面粉看一遍

```bash
python scripts/doubao.py brief --product "高筋面粉" --out out/高筋面粉素材.md
python scripts/doubao.py report --product "高筋面粉" --out out/高筋面粉.html
```

本地快照中，“高筋面粉”匹配到「粮油干货/方便速食 / 五谷杂粮 / 麦类粉/面粉」，有20个维度、70条保留问句。匹配结果应人工核对；它是面粉大类，不是只包含高筋粉的独立样本。

`brief`输出问法、词语与维度材料，供阅读核对。自动报告可用于浏览数据，建议项不代表对你的商品做过验证。

如需加入自己的分析，先读原问句并写Markdown，再传入：

```bash
python scripts/doubao.py report --product "高筋面粉" --insight examples/insight-flour.md --out out/高筋面粉_检查建议.html
```

示例只是基于快照的商品页检查建议，不是任何特定SKU的成稿文案。蛋白含量、配料、执行标准、包装、效果等，只能引用真实商品证据；未知项应标记待核实。

## 命令速查

```bash
python scripts/doubao.py stats
python scripts/doubao.py search "商品词" --top 8
python scripts/doubao.py data --cat 1000009871
python scripts/doubao.py compare --cat 1000003515 --vs 1000003513
python scripts/doubao.py brief --product "高筋面粉" --out out/brief.md
python scripts/doubao.py report --product "高筋面粉" --cat 1000009871 --focus "高筋" --out out/report.html
python scripts/doubao.py alias list
```

`--cat`用于纠正自动匹配；`--focus`只控制高亮，不筛选或改变数据范围。`--compare`可为报告指定对照类目；对照对象要按业务人工选择，不把结构相似当作真实替代品。

## 作为Skill使用

整个项目目录包含 `SKILL.md`。可以放到支持本地Python执行的Agent技能目录，例如：

```text
~/.workbuddy/skills/doubao-buyer-insight/
~/.claude/skills/doubao-buyer-insight/
```

路径与技能发现方式取决于宿主。可给AI以下任务：

> 用豆包买家问询洞察分析高筋面粉。先核对匹配类目和快照口径，按用途、筋性、包装和储存整理原始问法，给出商品页检查建议。缺少商品资料时标待核实，不编参数、效果或买家决策顺序，不把类目覆盖率写成人数或搜索量。

本地命令验证与WorkBuddy内安装/触发是不同验证范围，请以当前宿主的实际执行结果为准。

## 导入自己的看板

```bash
python scripts/extract_from_html.py "原始看板.html"
python scripts/build_db.py
```

提取后显式建库可确认导入成功。更换数据后应核对报告范围和统计；原快照的2026-11-03日期不得套用到新文件，无法确认日期时标记未知。不要仅修改报告标题就把旧快照当作新数据。

## 报告与目录

报告包含数据基线、维度分布、检查建议、原始问法和类目对照等内容。字号及覆盖统计表示类目分布，不是用户热度。浏览器内可查看、编辑预览或通过打印另存为PDF，实际显示效果取决于浏览器。

```text
SKILL.md                  Agent任务规则
scripts/doubao.py         查询、素材与HTML报告
scripts/build_db.py       JSON转SQLite
scripts/extract_from_html.py  从本地看板提取DATA
data/raw/data.json        随包真实问询快照
data/aliases.json         商品词与类目的人工映射
data/concepts.json        跨类目概念对齐词典
examples/                 基于快照的检查建议与报告
```

别名与概念词典是项目的整理规则，不是平台官方分类标准。

## License

软件代码及项目文档采用 [MIT](LICENSE)，保留原署名。原始问询数据的来源说明与公开安排独立记录在 [DATA_NOTICE.md](DATA_NOTICE.md)，不将MIT软件许可解释为平台对数据的授权。
