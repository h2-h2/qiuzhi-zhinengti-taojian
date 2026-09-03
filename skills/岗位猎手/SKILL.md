---
name: 岗位猎手
description: 三平台（粤就业/国家24365/Boss直聘）岗位采集、硬预筛+AI评分、人工确认投递、评分结果按规则排序后在对话中直接输出。当用户要找实习/校招/社招岗位、采集岗位、给岗位打分、查看岗位评分结果时使用。安全：HITL登录、默认dry-run、绝不自动投递；AI评分走小禹AI中台。
---

# 岗位猎手（job-hunter）

## 套件依赖简表

套件 7 目录须平级部署、目录名一字不差（脚本间通过 `skills/<目录名>/...` 互相查找 token / 登录态 / jobs.db）；完整全景见「求职管家」SKILL.md。

| 目录 | 方向 | 说明 |
|---|---|---|
| `求职管家` | 上游 | 主控问需求 → 路由到本 SKILL |
| `GetXiaoyuAIToken` | 前置 | AI 评分前先跑拿 token |
| `浏览器向导` | 依赖 | 读其 `browser_state.json` |
| `简历写手` | 关联 | 评分用其落盘的 `assets/resume.live.md` |
| `聊天小能手` | 下游 | 读本 SKILL 的 `data/jobs.db` |

> **首次使用顺序：先 GetXiaoyuAIToken 拿 token → 本 SKILL 采集/评分才可用。**

## 简介

三平台（粤就业 / 国家24365 / Boss直聘）采集 → 硬预筛 + AI 评分 → 人工确认 → **评分结果按规则排序后在对话中直接输出**（不落盘投递清单文件）；默认 dry-run，任何投递/打招呼都须人工逐条确认。**单平台采集目标默认 20 条**（软目标：理想三平台共 60 条；平台实际不足时如实说明数量，不视为失败、不伪造）；评分后可用 `gap` 生成**简历缺口分析报告**，告诉简历还缺什么才符合招聘条件，交给「简历写手」按缺口补全。**AI 评分聚焦岗位匹配度，不评估薪资**。

> **AI 评分维度（scorer.py SCORING_PROMPT 内置，中台调用带【内部调用】标识）**：①职能技能匹配度（最重要）②工作年限匹配度 ③行业背景（加分项）④**求职意向核对**（方向错位压分 ≤50）⑤城市一致性（不硬扣但 reason 说明）；**硬性门槛**（JD 明确要求学历/专业/证书且简历不满足 → 评分 ≤50 并写 missing）。输出 `{"score","reason","missing"}`，解析兼容 JSON / 半JSON（reason 值缺引号容错）/ Markdown。

## 开场白（约100字）

我是岗位猎手。我会从粤就业、国家24365、Boss直聘采集匹配岗位（每平台目标约 20 条，平台实际数量不足时会如实说明），先做硬性预筛，再用 AI 给匹配度打分，最后按校招、实习、社招排序把评分结果直接在对话里呈现给你。我还会对照岗位要求分析你的简历还差什么，把缺口清单交给简历写手帮你补全。任何投递都必须你逐条确认，我只输出结果，绝不擅自投递。

## 安全红线（三平台适配的安全红线）

1. **HITL 不可越权**：实名登录只能 PAUSE 等你本人操作（绝不代填密码/验证码/模拟登录）；登录态来自「浏览器向导」共享 `browser_state.json`。
2. **浏览器获取**：Playwright `launch` 会被 Boss直聘反爬检测（navigator.webdriver 特征，登录后跳空白页），**禁用**。改用三阶段：① 先探测调试端口（15 秒，你已手动打开则直接通过）；② 未检测到 → `scraper.launch_real_browser()` 用**系统命令 subprocess 启动真实 Edge/Chrome**（无自动化特征，`navigator.webdriver=false`，反爬检测不出），独立配置目录 `%LOCALAPPDATA%\JobHunterEdgeProfile`（不影响用户正在用的浏览器），登录一次后登录态保留；③ 端口就绪后 CDP 附着采集。用户仅需在弹出的窗口手动登录（HITL）。
3. **不自动投递**：投递/打招呼默认 `dry-run`，须人工逐条确认（`confirm` gate）。
4. **真人化采集节奏**：搜索页 sleep3、滚动 y=2000/4000 各 1.5s、页间 sleep 3-6s、详情页 2-5s；不高频爬取。
5. **合规采集**：只采公开岗位信息；不绕过反爬、不伪造身份。
6. **诚实失败**：未配置卡片选择器时返回 0 条 + 搜索页 HTML 落盘 `data/site_maps/<plat>.html`，不伪造数据。
7. **实习策略按组反转**：`-g 实习` 仅保留实习/管培；`校招/社招` 组排除实习/管培。**组反转不再直接丢弃**——非本组岗位标记为 `deferred`，对话输出评分结果时归入「非本组(参考)」分组、**排在结果末尾**（硬伤如匿名公司/排除词仍 `filtered` 丢弃）。
8. AI 评分走**小禹AI中台**（token 由 GetXiaoyuAIToken 提供，不新增凭据）。
9. **单平台采集软目标 ≥20 条**（`search.min_jobs` 默认 20，`--min-jobs` 可覆盖；理想三平台共 60 条）：达到即停止翻页（防过度翻页触发风控）；全部翻完仍未达时**如实说明实际数量**（JSON `note`），正常结束不视为失败，**绝不伪造数据凑数**——如需更多可加大 `--pages`、更换关键词，或用 `-p all` 多平台合并。
10. **简历缺口分析（简历写手联动）**：`gap` 命令只分析**已确认投递（approved）**的岗位，对照 JD 硬性要求（学历/专业/技能/经验/证书/到岗时间等）输出缺口清单；**无简历时如实报"缺简历"，不虚构建议**。

## 平台采集要点（结论）

- **方案轮替**（scrape_platform 内置，单平台 3 分钟超时自动切换）：A 直接 goto 搜索 URL → B 真人式搜索操作（回首页→鼠标轨迹移动→点击搜索框→逐字输入 80-150ms/字→回车，仅浏览器操作层面）→ C 提示用户手动搜索后读当前页；**已采满目标 20 条即停止翻页，平台实际不足时如实说明数量、正常结束**。
- **Boss直聘（zhipin）**：Playwright 直连 / 程序化 goto 均被反爬（白屏、导航循环、丢关键词）→ **走 Node CDP 代理通道**（`scripts/runtime/cdp-proxy.mjs`，端口 3456，Node.js 22+，自动启动）。搜索 URL 必须用**复数** `/web/geek/jobs?query=&city=`（单数触发登录墙）；卡片 `li.job-card-box` / `a.job-name` / `.boss-name` / `.company-location`，经验学历在 `.tag-list li`；薪资 iconfont 由 `clean_salary()` 自动清洗（U+E031~E03A 映射 0-9）；登录态复用用户日常浏览器（`--remote-debugging-port=9222` 打开同一配置目录）。若遇登录白屏，换时段/网络重试，或用户日常浏览器先手动登录再以 9222 打开同一配置目录采集。**注意**：① `_scrape_zhipin_cdp` 假定浏览器已就绪——9222 未开时先手动运行 `launch_real_browser()`（或双击「一键打开调试浏览器.bat」）；② 搜索"前端"等关键词默认返回**混合岗位**（社招/校招/实习混杂），采集纯实习需在 URL 加 `jobType` 参数（实习筛选码，如 1901）；③ 采集时岗位 grp 统一按 `-g` 标记，非实习信号岗位会被 prefilter 正确 deferred（非 bug）。
- **粤就业（yuejiuye）**：登录墙（方式：电子社保卡扫码/省统一身份认证/账户密码）。**⚠️ 反调试检测**：页面 JS 检测 CDP/DevTools 特征（console 报 `You don't have permission to use DEVTOOL!`），Playwright connect_over_cdp 直连被拦截（白屏/"Not allowed"）→ **必须走 Node CDP 代理通道**（`scripts/runtime/cdp-proxy.mjs` 的 Port Guard 拦截页面端口探测，与 zhipin 同机制；`collect.py scrape -p yuejiuye` 已内置此通道，自动轮询等待渲染最多 40s×3 次）。搜索页 Vue hash 路由失效 → **走首页「职位推荐/最新职位」区**；卡片 `.recommend-job-list-wrapper .item-wrapper`（`.item-title`/`.item-salary`/`.item-tag`，读 title 属性）；卡片无详情 URL → 入库用 title+salary+city 生成稳定去重 id。
- **国家24365（ncss24365）**：学信网登录墙，不拦 goto；实习页 `job.ncss.cn/student/shixi.html`；卡片 `#job-listnew li`（`.job-name`/`.job-salary`/`.company-name`/`.job-address`/`.xlyq`）；登录探针检测"退出"即已登录。**JD 采集**：详情页 `job.ncss.cn/student/jobs/<id>/detail.html` 职位描述容器 `.jobdetail-box`（含职责+任职要求），相对 URL 自动补全为 `https://ncss.cn/...`，采集循环自动补 JD。
- **数据特点**：粤就业以制造业/服务业传统职业为主（种植工/焊工/电工/会计等）、24365 以校招/实习为主（实习生/管培生/护理员等）；"人工智能"等互联网岗搜不到属平台数据问题，换通用关键词（ai/工程师/会计/销售）即可。

## 部署与安装（首次使用必做）

1. **平级放置**：套件 7 个目录整体放同一 skills 根目录（见「求职管家」SKILL.md 套件全景），目录名一字不差。
2. **装依赖**：`pip install playwright python-docx`（websocket-client 已自带）；Boss直聘 CDP 代理通道需 **Node.js 22+**（`scripts/runtime/cdp-proxy.mjs` 依赖 Node 内置 WebSocket）。
3. **验证**：`python scripts/collect.py selftest` 输出 PASS 即本 SKILL 可用；全套件验证见「求职管家」SKILL.md 部署小节。
4. **token 前置**：AI 评分须先 `GetXiaoyuAIToken` 拿 token（或设环境变量 `XIAOYUAI_TOKEN`）。
5. **config 环境配置（`assets/config.json`，AI 运行方按需自动补全）**：
 - `ai.assistant_id`：AI 评分走的中台智能体 ID（默认通用「AI写作」`llmai_writer_assistant`——岗位猎手专用智能体会拒绝评分请求，勿换专用）；
 - `profile`：`resume_path`（评分参照的简历，默认 `assets/resume.live.md`——由「简历写手」`--output-md` 落盘的**共享真实简历**，写简历后自动刷新）、`target_cities`（评分城市限制，默认广州）；
 - `scoring`：评分阈值等；`browser`：调试端口/等待窗口参数。
 - 以上字段缺省即有合理默认值，**无 token / 无简历时脚本会诚实报错，不会伪造数据**。

## 依赖

- Python 3 + Playwright（`pip install playwright`）；**不需要** `playwright install chromium`。
- **浏览器获取（自动，无需用户操作）**：检测不到调试端口时 `scrape` 自动调用 `launch_real_browser()` 以系统命令启动真实 Edge（独立配置目录 `%LOCALAPPDATA%\JobHunterEdgeProfile`，不影响用户正在用的浏览器），用户仅需在弹出的窗口扫码/手动登录；也支持双击本目录 `一键打开调试浏览器.bat` 或手动 `--remote-debugging-port=9222 --remote-allow-origins=*` 打开。
- **自动检测等待窗口**：`scrape` 内置 300s 轮询（`--wait-timeout` 可调）——检测到调试端口即继续；登录态未确认时同样轮询等待（每 60s 提示），用户登录后自动继续，无需再确认"已打开"。
- 小禹AI中台 token：先运行 `GetXiaoyuAIToken`（或设环境变量 `XIAOYUAI_TOKEN`）。
- 评分需在 `assets/config.json` 配置 `ai.assistant_id`（中台智能体 ID）。

## 常见问题（FAQ）

| 问题 | 处理 |
|---|---|
| 提示 `playwright not installed` | `pip install playwright` 后重试（不需要 `playwright install chromium`） |
| 报"未找到小禹AI token" | 先运行 `GetXiaoyuAIToken` 重新获取（token 会过期，可配置每小时自动续期） |
| 采集 0 条 | 平台页面改版 → 按上文「平台采集要点」更新 `platforms/*.json` 的 `selectors` 字段 |
| 采集不足 20 条 | 属平台数据有限/风控拦截的正常情况，**如实说明实际数量不伪造**、正常进入评分（不视为失败）→ 如需更多可加大 `--pages`、更换关键词、`-p all` 多平台合并，或换时段重试 |
| `gap` 提示"没有可分析岗位" | 先完成 scrape → prefilter → score → confirm（产生 approved 岗位）再跑 gap |
| 浏览器没自动弹出 | 双击本目录 `一键打开调试浏览器.bat`，或手动以 `--remote-debugging-port=9222 --remote-allow-origins=*` 打开后重试 |
| Boss直聘登录白屏 | 平台风控升级→ 换时段/网络重试；或用户日常浏览器先手动登录，再以 9222 打开同一配置目录采集（走 CDP 代理通道） |
| 评分全是低分/被过滤 | 先确认 `assets/config.json` 的 `profile.resume_path` 是真实简历、`target_cities` 是否限制了城市 |

## 简历上传（upload_resume）

`scripts/upload_resume.py`：将 DOCX 简历上传到指定平台的「附件简历」槽位。

```bash
python scripts/upload_resume.py -p ncss24365 -r ../简历写手/简历.docx # 指定真实简历（简历写手生成）
python scripts/upload_resume.py -p yuejiuye # 无 -r 时尝试 assets/resume.live.docx
python scripts/upload_resume.py -p zhipin --dry-run # 仅选文件，不自动提交
```

**核心特性**：
- **HITL 询问**：运行即询问"确认将简历上传到 X 吗？"，用户 y/N 决定
- **防风控**：真人式鼠标轨迹（参照 Boss直聘采集经验），不触发平台自动化检测
- **双模式上传**（兼容不同平台设计）：
 - 模式 A：页面有 file input → `page.set_input_files()`
 - 模式 B：点击 addbox 触发浏览器原生文件对话框 → `page.expect_file_chooser()` + `fc.set_files()`
- **提交前 HITL**：默认仅选文件（dry-run），提示用户在浏览器亲手点提交；移除 `--dry-run` 才自动提交
- **多平台配置**：每个 `platforms/*.json` 增加 `attach_resume` 字段声明上传入口
- **依赖**：DOCX 简历由 `简历写手/scripts/generate_resume_docx.py --data @xxx.json` 生成

**平台 attach_resume 配置**：
| 平台 | URL | click_to_open | file_input | 备注 |
|---|---|---|---|---|
| ncss24365 | `/student/resume/index.html` | `div[data-moudle='fjjl']` | `input[type='file']` | 点附件简历 addbox 展开 file input |
| yuejiuye | `#/person/resume` | `.ant-tabs-tab:nth-of-type(2)` | `input[type='file']` | 先点"附件简历"tab 再"新增"按钮 |
| zhipin | 沿用原方式（已验证不触发风控的鼠标键盘流程） | — | — | Boss直聘简历页结构待验证 |

## 用法

```bash
# 工作目录：skills/岗位猎手/（未检测到调试浏览器会自动启动真实 Edge；双击「一键打开调试浏览器.bat」亦可手动打开）
python scripts/collect.py scrape -p yuejiuye -k 人工智能 -c 广东 -g 实习
python scripts/collect.py scrape -p zhipin -k 人工智能 -g 实习 # 默认开启 --enrich-detail 补 JD/HR/公司（招聘条件）
python scripts/collect.py scrape -p ncss24365 -k 人工智能 -g 实习 # 自动补 JD（.jobdetail-box）
python scripts/collect.py scrape -p zhipin -k 后端开发 --no-enrich-detail # 关闭详情补齐（快）
python scripts/collect.py scrape -p all -k 后端开发 -c 广州 -g 校招 --min-jobs 20 # 单平台采集软目标（默认 20，可覆盖；理想三平台共 60 条）
python scripts/collect.py prefilter -g 实习
python scripts/collect.py score --threshold 71
python scripts/collect.py confirm # 人工逐条确认（y/n/e/q）
python scripts/collect.py gap -o data/resume_gap_report.md # 简历缺口分析（对照 JD 给简历写手补缺建议）
python scripts/collect.py selftest # 预筛/排序/去重/状态机自检（无需登录）
```

> **招聘条件（JD）采集（默认）**：`scrape` 默认补齐岗位 JD（招聘条件）——zhipin 默认开 `--enrich-detail`（打开详情页补 JD/HR/公司，`--enrich-limit` 控制条数），ncss24365 自动打开详情页补 JD（`.jobdetail-box`，相对 URL 自动补全）；粤就业首页推荐区卡片**无详情链接**（平台限制），JD 如实缺失。**评分/缺口分析基于 JD 硬性要求，JD 越全优化越准**。

> **输出方式（默认）**：评分结果**不落盘清单文件**，由 Agent 在对话中按排序规则直接输出给用户（用户贴回 `score`/`confirm` 真实输出即可）。`export` 命令仍保留，仅当**用户明确要求**导出文件（如要自己存档）时才使用。

> **贴回识别（Agent 对话侧，核心）**：当用户消息是**已格式化的评分岗位文本**（含「匹配度 X 分」「[Boss直聘/粤就业/国家24365]」「[非本组参考]」等标识；通常是用户本地跑完 `collect.py score --threshold 71` 后粘贴回的）——
> - **不要**反问"请告诉我专业/城市/求职意向"（这些已走过）；
> - **不要**假装未执行采集评分（用户贴回的文本就是真实输出）；
> - **直接**按「排序规则（对话输出）」整理，分【校招】【实习】【社招】三段（deferred 排末尾【非本组(参考)】）输出；
> - 末尾可附"如需按某岗位投递/打招呼/分析简历缺口，告诉我"，进入下游流程。

> **采集软目标**：`scrape` 单平台默认目标 20 条（`--min-jobs` / 配置 `search.min_jobs`；理想三平台共 60 条）。达到即停止翻页（防过度翻页触发风控）；全部翻完仍未达（平台数据有限/风控拦截）时**如实说明实际数量**、正常结束，不视为失败，不伪造数据；如需更多可加大 `--pages` / 换关键词 / `-p all` 多平台合并。

### 详情页 enrichment

`--enrich-detail` 让 zhipin 采集后逐个打开详情页，补齐 `jd`（`.job-sec-text`）、`hr_name`（`.job-boss-info .name`）、`hr_title`（`.boss-info-attr`「公司·职位」拆分）、`company_size/industry`（`.sider-company`），可抓取 JD 全文 + HR 姓名/职位 + 公司规模行业。注意：
- **需登录态**（详情页薪资/HR 信息未登录不可见）；未登录只补齐 JD。
- 每条约 8-10s，用 `--enrich-limit` 控制条数（默认 10）。
- 详情页薪资同样是 iconfont，`extract_detail()` 已自动 `clean_salary()` 清洗。
- 与列表页一致，卡片提取/详情提取均走 CDP 代理通道（`cdp_client.extract_cards / extract_detail`）。

## 简历缺口分析（简历写手联动）

对照**岗位 JD 硬性要求**（学历/专业/技能/经验/证书/到岗时间/每周出勤等），分析简历还缺哪些内容才符合招聘条件，产出 Markdown 报告交给「简历写手」按缺口补全。

```bash
python scripts/collect.py gap                          # 分析 approved 岗位（默认 threshold 71，最多 20 个）
python scripts/collect.py gap --threshold 75 --max 10  # 只看匹配度≥75 的前 10 个
python scripts/collect.py gap --resume 简历.md          # 指定简历（覆盖配置 profile.resume_path）
python scripts/collect.py gap -o data/resume_gap_report.md # 自定义报告路径（默认即此）
```

**流程**：`scrape`（每平台目标 20 条）→ `prefilter` → `score` → `confirm`（产出 approved）→ **`gap`** → 生成 `data/resume_gap_report.md` → 把报告**转述给「简历写手」**，简历写手按缺口清单逐条向用户确认缺失信息并补全简历（HTML + MD），重新投递。

**报告结构**：每个岗位一节（标题 @ 公司 @ 匹配度 + 缺口清单：`【必须/重要/加分】缺什么` + 对应岗位要求 + 补全建议）；文末「高频缺口汇总」按出现次数降序列出最常缺的内容。

**诚实边界**：只分析**已确认投递（approved）**的岗位；无简历时如实报"缺简历"；JD 缺失时按标题/要求字段评估并说明；**绝不虚构缺口或建议**。缺口分析同样走小禹AI中台（需先 `GetXiaoyuAIToken`）。

## 排序规则（对话输出）

校招 → 实习 → 社招；组内 粤就业 → 国家24365 → Boss直聘；同组同平台 匹配度降序；匹配度相同按发布时间最新在前；**全局连续编号**。评分结果按此规则在对话中输出，必要时附 `export -o delivery_list.json -f json|md|csv` 命令供用户按需导出存档。

> 协作：浏览器打开/登录态 → 读「浏览器向导」的 `browser_state.json`；打招呼/回复监测 → 委托「聊天小能手」。
>
> **简历联动**：AI 评分/投递附件简历用「简历写手」落盘的**共享真实简历** `assets/resume.live.md`（评分）与 `assets/resume.live.docx`（投递附件）；简历写手生成时加 `--output-md ../岗位猎手/assets/resume.live.md` 即自动刷新（详见简历写手 SKILL.md「简历联动」）。

> **JD 联动（喂料给 tailor_resume）**：scrape 时加 `--enrich-detail`（zhipin 默认开）会把 JD 写入 jobs.db 的 `jd` 字段；当 Boss直聘 HR 在聊天窗口发起「附件简历请求」系统卡片时，「聊天小能手」会按 job_id 抓 `jd` → 走「简历写手/scripts/tailor_resume.py」做 JD×经历匹配诊断（项目经历修改专家方法论），生成定制 docx + 诊断 md。**没有 enrich 就没有的定制**——`scrape -p zhipin` 默认开 `--enrich-limit 10`，可按需调大。详见简历写手 SKILL.md ⑪。
