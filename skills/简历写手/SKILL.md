---
name: 简历写手
description: Use this skill when the user wants to write/optimize a resume (简历) based on resume examples/templates stored in the XiaoyuAI (小禹AI中台) knowledge base, then get a DOCX resume. Triggers include "写简历", "帮我写简历", "根据模板生成简历", "优化我的简历", "简历模板", "resume writer", "简历优化". The skill picks reference templates from the KB, collects user info, optimizes it (LLM), and outputs a DOCX resume (via generate_resume_docx.py) plus a same-source Markdown (for downstream scoring/greeting); it does NOT output HTML.
---

# 简历写手（小禹简历生成子Agent）

根据**小禹AI中台知识库里的简历范例** + **用户提供的信息**，写简历、优化信息，并输出**一份可直接使用的 docx 简历**（本地 `generate_resume_docx.py` 真实生成）+ **同源 Markdown**（供岗位猎手评分、聊天小能手招呼语读取）。

> ✅ **主交付物是 docx（+ 同源 MD）**：由本地 `generate_resume_docx.py` 生成真实 docx 文件交付，同源 Markdown 落盘 `岗位猎手/assets/resume.live.md` 供下游读取。**HTML 能力保留但默认不输出**——交付后询问用户是否需要 HTML（需要→输出并引导豆包转 Word；不需要→感谢收尾）。

## 套件依赖简表

套件 7 目录须平级部署、目录名一字不差（脚本间通过 `skills/<目录名>/...` 互相查找 token / 登录态 / jobs.db）；完整全景见「求职管家」SKILL.md。

| 目录 | 方向 | 说明 |
|---|---|---|
| `求职管家` | 上游 | 主控路由写简历需求到本 SKILL |
| `GetXiaoyuAIToken` | 前置 | 模板检索前先跑拿 token（生成 docx 不需要 token） |
| `岗位猎手` | 下游+上游 | 评分读本 SKILL 落盘的 `resume.live.md`；`gap` 缺口报告回传本 SKILL 按缺口补全 |
| `聊天小能手` | 关联 | 招呼语引用简历信息（读 `resume.live.md`） |

> **首次使用顺序：先 GetXiaoyuAIToken 拿 token → 本 SKILL 才能检索模板范例。**（检索模板需要 token；生成 docx 本身不需要。）

## ⚠️ 关于知识库模板（重要前提）

该知识库（`简历模版` → `简历优化资料库(JLMB)` → `01_模版库`）里的 DOCX 文件是**已填好的真实范例简历 / 范文**（不含任何 `{{占位符}}`），并非空白占位符模板。

因此本技能的**主流程是「docx 生成式」**：
- **不依赖**模板里的 `{{字段}}` 占位符，而是把知识库模板当作**风格 / 写法参考**；
- 由 LLM 对用户信息做优化，整理成结构化数据；
- 用本地 `generate_resume_docx.py` **生成真实 docx 简历**交付，同源 Markdown 落盘 `岗位猎手/assets/resume.live.md` 供下游读取。

## 部署与安装（首次使用必做）

1. **平级放置**：套件 7 个目录整体放同一 skills 根目录（见「套件全景」），目录名一字不差——本 SKILL 读 `GetXiaoyuAIToken/assets/config.json` 拿 token。
2. **装依赖**：`pip install python-docx`（playwright 仅浏览器类 SKILL 需要，本 SKILL 不需要）。
3. **验证**：检索模板链路 `python scripts/search_knowledge_bases.py --keyword "简历"` 能返回知识库即可用；全套件验证见「求职管家」SKILL.md 部署小节。
4. **token 前置**：中台模板检索须先 `GetXiaoyuAIToken` 拿 token（或设环境变量 `XIAOYUAI_TOKEN`）。

## 依赖（前置）

- **GetXiaoyuAIToken** skill — 提供 `config.json`（platform_url + token）。缺 token 先跑它；也可设环境变量 `XIAOYUAI_TOKEN` 兜底。
- **python-docx**（仅本地分支用）— `generate_resume_docx.py` / `fill_docx.py` 依赖。安装：`pip install python-docx`。
- **本技能已自包含**：知识库检索 / 列文件 / 预览所需脚本（`search_knowledge_bases.py`、`list_files.py`、`generate_preview.py`）已随技能附带，**不再依赖 AutoXiaoyuAI**，项目级与独立部署均可直接运行。

## 工作流规则

### ① 确认配置（每次先做）

读 `GetXiaoyuAIToken/assets/config.json`，确认 `platform_url` + `token` 都在。
缺 token → 提示用户先 `GetXiaoyuAIToken`。

### ② 选参考模板（从知识库）

```bash
# 1) 找模板知识库
python scripts/search_knowledge_bases.py --keyword "简历"

# 2) 列里面的文件/文件夹
python scripts/list_files.py --parent-id <知识库ID>
```

把模板清单（名称 + file_id）呈现给用户挑选，或按「目标岗位/风格」自动选一个并说明原因（仅作**风格参考**，不需要下载下来填充）。
如需看模板内容作排版参考，可用 `generate_preview.py --file-id <id>` 取 Markdown 正文（注意：真实文件下载签名 URL 指向内网存储，校园网外可能不通，纯参考用预览即可）。

**模板选择规则**：用户在中台**明确选了**知识库模板 → 以所选模板的风格/版式为参照渲染（配色/字体/布局可跟随模板）；用户**未选模板**（或不选）→ **直接用默认版式规格**（见⑤：#003366 深蓝 / 微软雅黑 / 两栏式 / 技能表格），不再纠结模板。

### ③ 收集用户信息

向用户收集（缺什么追问，但不要一次轰炸太多；可分批）：

- 基本信息：姓名、电话、邮箱、所在地、求职意向
- 教育背景：学校、专业、学历、时间、GPA/主修课程（可选）
- 工作经历：公司、职位、时间、职责与成果
- 项目经历：项目名、角色、技术栈、成果
- 技能特长：语言/框架/工具
- 荣誉奖项、自我评价
- **目标岗位 / 目标行业**（用于优化方向）

### ④ 优化信息（本技能核心，由你 = LLM 完成）

把用户的**原始信息**改写成**优化后简历数据**，规则：

- 每条经历用**强动作动词**开头（主导 / 设计 / 搭建 / 优化 / 推动…），避免"负责、参与"等弱词
- **能量化就量化**：用数字体现影响（性能提升 30%、服务 10w+ 用户、成本降低 20%）
- 用 **STAR/PAR**：情境-任务-行动-结果，或问题-行动-结果
- 删除口语化、水词、主观夸大；保持一页/两页密度
- 按**目标岗位关键词**定制，突出最相关经历

**结构化中间数据（必做）**：生成 docx / 落盘 `resume.live.md` 前，把优化结果整理成如下 JSON（供本地 `generate_resume_docx.py` 使用）：

```json
{
 "姓名": "张三",
 "电话": "138-0000-0000",
 "邮箱": "zhangsan@example.com",
 "所在地": "广州",
 "求职意向": "前端开发工程师",
 "sections": [
 { "title": "教育背景", "lines": ["2021.09-2025.06 西安电子科技大学 计算机 / 本科", "· GPA 3.8/4.0，专业排名前 15%"] },
 { "title": "工作经历", "lines": ["2023.07-2023.09 字节跳动 软件研发实习生", "· 主导重构，首屏 3.2s→1.1s（-66%）"] },
 { "title": "项目经历", "lines": ["官网性能优化 核心开发", "· LCP 优化 58%"] },
 { "title": "技能特长", "lines": ["React / Vue3 / TypeScript", "Vite / Webpack"] },
 { "title": "自我评价", "lines": ["结果导向的前端工程师，注重性能与体验。"] }
 ]
}
```

- `sections` 是**有序章节数组**，每个章节由标题 `title` + 多行 `lines` 组成；`lines` 里以 `· `（圆点空格）开头的行会渲染为项目符号。
- 基本信息（姓名/电话/邮箱/所在地/求职意向）会渲染在顶部信息栏与标题。
- 同时产出一段**优化说明**给用户：改了什么、为什么、建议补充什么。

### ⑤ 生成 docx 简历（主流程 · docx 生成式）

把优化后的结构化数据（见④的 JSON 格式）用本地 `generate_resume_docx.py` 生成**真实 docx 简历**：

```bash
# 本地生成 docx + 同时落盘同源 Markdown（供岗位猎手评分/聊天小能手招呼语读取）
python scripts/generate_resume_docx.py --data @优化数据.json --output 简历.docx --output-md ../岗位猎手/assets/resume.live.md
```

**版式规格（docx 内置）**：

| 元素 | 规格 |
|------|------|
| 标题 | 简历标题固定为「个人简历」（居中加粗），不用姓名做标题 |
| 头部 | 姓名（加粗）与 `求职意向：xxx`、`电话：xxx`、`邮箱：xxx`、`学校：xxx` 同行内联（灰色小字，`|` 分隔） |
| 章节 | 教育背景 → 实习/项目经历（量化 bullet）→ 技能 → 获奖 → 自我评价 |
| 配色 | 主色深蓝 `#003366` / `#1F3A5F`；章节标题主色加粗 + 底部 2px 下划线 |
| 字体 | 微软雅黑；正文 11-12pt（docx 原生，可编辑） |

**输出结尾固定附一句**（可个性化）：`✅ 简历 docx 已生成：<文件路径>，可直接使用；同源 Markdown 已同步（供岗位匹配评分与招呼语读取）。`

**同源 Markdown**：`generate_resume_docx.py --output-md` 已同步落盘（首行 `# 姓名`，**第二行 `求职意向：xxx | 所在地：xxx`**——供岗位猎手评分做"求职意向核对/城市核对"维度、聊天小能手招呼语读取），见下方「简历联动」。

**HTML 可选输出（用户需要时才给）**：HTML 生成能力保留，但**默认不输出**——交付 docx 后询问用户（见⑥），用户明确需要 HTML 时才把同一份内容渲染成带版式 HTML 代码块（```html``` 包裹），并提醒去豆包点「快速」→「切换工作任务」→「HTML 转 Word」转 Word。

> 💡 **结尾必问（最后一步）**：交付后主动询问——"**需要我按招聘条件把这版简历优化成针对不同岗位的多份版本吗（几个岗位几份简历）？**你提供目标岗位列表或岗位猎手的缺口报告即可。"（详细流程见「⑧ 按招聘条件定制多岗位简历」）

> **📤 简历联动（投递链路，docx 生成时自动落盘 Markdown）**：`generate_resume_docx.py --output-md` 已把同一份内容渲染成 Markdown 写到共享路径（docx 与 MD 内容同源）：
>
> ```bash
> # 用 generate_resume_docx.py 的 --output-md 落盘 Markdown（只落盘 MD，不输出 DOCX）
> python scripts/generate_resume_docx.py --data 优化数据.json --output-md ../岗位猎手/assets/resume.live.md
> ```
>
> - 落盘后，岗位猎手 `config.profile.resume_path`（默认 `assets/resume.live.md`）与聊天小能手 `config.profile.resume_path`（默认 `../岗位猎手/assets/resume.live.md`）自动指向它，**无需再改配置**；
> - 之后岗位猎手评分、聊天小能手打招呼、`upload_resume.py` 投递附件简历，用的都是这份**真实简历**；
> - 每次改简历 → 重新生成并覆盖 `resume.live.md` 即可刷新全链路。

### ⑥ 交付与返回（含 HTML 判断）

- 把**生成的 docx 文件路径 + 优化说明 + 参考模板名**返回用户；
- 引导用户：**docx 已生成在本地**（如 `简历.docx`），可直接使用；同源 Markdown 已同步到 `岗位猎手/assets/resume.live.md`；
- **询问是否需要 HTML（核心判断）**：交付后问一句——"**需要 HTML 版吗？**（可用豆包等工具转成 Word，或用于在线投递）"
  - **用户需要 HTML** → 输出同一份内容的带版式 HTML 代码块（```html``` 包裹），提醒："**请复制上方 HTML，到豆包点「快速」→「切换工作任务」→「HTML 转 Word」附上发送**，即可得到 Word 版简历"；
  - **用户不需要** → 感谢并收尾："好的，docx 已可直接使用，如需调整随时告诉我。"（不再输出 HTML）
- **主动询问（最后一步）**：无论是否给 HTML，交付后都问一句——"需要我按招聘条件把这版简历优化成针对不同岗位的多份版本吗（几个岗位几份简历）？你提供目标岗位列表或岗位猎手的缺口报告即可"（见「⑧ 按招聘条件定制多岗位简历」）。

> 平台 Agent 说明：若运行环境无法本地执行 `generate_resume_docx.py`（如纯平台 Agent 无本地通道），如实告知"需在本地运行该命令生成 docx"，并给出完整命令；此时若用户需要 HTML，可先输出 HTML 应急（引导豆包转 Word）。

### ⑦ 岗位缺口补全（接收岗位猎手建议）

当用户提供「岗位猎手」`gap` 生成的**简历缺口分析报告**（`data/resume_gap_report.md`，含 `【必须/重要/加分】缺什么 + 对应岗位要求 + 补全建议`）时，执行本流程：

1. **解读缺口**：把每个岗位的缺口清单读一遍，按重要性排序（必须 > 重要 > 加分），合并多岗位的**高频缺口**（报告文末的「高频缺口汇总」即最常缺的内容，优先补）。
2. **逐条向用户收集**：每一条缺口对应向用户询问缺失信息（如"该岗位要求 3 年 Java 经验，简历里没有——你有相关经历吗？能补充时间段和成果吗？"）。**缺什么问什么，一次别轰炸太多，可分批；用户没有的经历绝不虚构**。
3. **回填重写**：把用户补充的真实信息按「④优化信息」规则（强动作动词/量化/STAR）融入，重新执行 ⑤ 生成 docx + ⑥ 交付（含同源 Markdown 落盘 `岗位猎手/assets/resume.live.md`）。
4. **无法补全的缺口**：用户明确没有/不愿提供的（如学历门槛、必须证书），**保留为缺口并如实告知**"该项无法通过简历补全"，可建议用户调整投递目标（换要求更匹配的岗位），**绝不编造学历/证书**。
5. **输出对照**：交付时附一句缺口对照说明——"本次已补：xxx；仍缺：xxx（原因）"，让用户清楚哪些岗位条件已满足。

> 数据来源：`岗位猎手/scripts/collect.py gap`（只分析 approved 岗位，走小禹AI中台，需先 GetXiaoyuAIToken）。本 SKILL 不直接跑 gap，只接收其报告做补全。

### ⑧ 按招聘条件定制多岗位简历（交付后主动询问）

**每次交付后主动询问**："是否需要按招聘条件把这版简历优化成针对不同岗位的多份版本——**几个岗位几份简历**？"用户确认后：

1. **收集岗位清单**：让用户提供 N 个目标岗位（标题 + JD/岗位要求，或岗位猎手采集的岗位清单 / 缺口报告）。
2. **逐岗定制**：为每个岗位单独优化——基于**同一份真实信息**，突出该岗位 JD 要求的关键词/经历/技能（如岗位 A 突出 Java，岗位 B 突出前端），每岗输出**一份 docx + 一份同源 Markdown**（可命名为 `简历_岗位名.docx/md`）。
3. **对照说明**：交付时附「岗位 → 简历版本」对照表，说明每份版本突出什么、为什么。
4. **诚实边界**：内容必须全部真实——同一份经历在不同版本**只改变突出侧重与措辞，绝不新增虚构经历/头衔/学历**；用户信息不足的岗位版本，如实标注"该岗位的 X 项暂缺，建议按⑦补全或换投递目标"。
5. **与⑦的关系**：⑦是"按缺口报告补全"（用户已有缺口清单）；⑧是"按岗位批量定制"（为不同岗位各出一版）。两者可叠加——先按⑦补全，再按⑧逐岗定制。

## 故障排除

| 问题 | 解决 |
|------|------|
| 缺 token | 先跑 GetXiaoyuAIToken |
| 模板列不出来 | search_knowledge_bases 确认库名；list_files 用知识库/文件夹 ID 作 --parent-id |
| 下载模板超时 / 连不通 | 签名 URL 指向内网存储（192.168.250.52），校园网外/跨网段不通；纯风格参考用 `generate_preview.py` 取 Markdown 即可，不必下载 |
| 想要 Word 版式简历 | 本 SKILL 直接用 `generate_resume_docx.py` 生成 docx 交付（不输出 HTML） |
| 上传简历到中台失败（code:5 / 无权限） | **学生账号无知识库权限，上传链路不可用**。改为本地交付 docx 或 HTML 转豆包；不依赖上传/下载链接 |
| 岗位猎手给了缺口报告，怎么补 | 走「⑦ 岗位缺口补全」：按重要性逐条向用户收集缺失信息 → 回填重写 → 重新生成 docx + MD；用户没有的经历/学历/证书绝不虚构 |

## 简历隐私说明（重要）

- **默认交付物是 docx 文件**：由本地 `generate_resume_docx.py` 生成（路径如 `简历.docx`），不经过平台存储，不产生下载链接。
- 同源 Markdown（`resume.live.md`）**只在你本地**，供岗位猎手（评分）与聊天小能手（招呼语）读取，不会自动公开到中台知识库。
- **严禁**：把简历/文件转发给无关第三方；招呼语/自动回复中不得泄露简历里的隐私信息（电话/地址/身份证号等）。
- 投递链路共享的 `resume.live.md` 是**本地文件**，仅岗位猎手（评分）与聊天小能手（招呼语）读取，不参与中台上传。
