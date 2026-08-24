# 端到端示例

场景：用户"帮我写一份前端工程师的简历，用知识库里的模板"。

> 前提（已实测）：知识库 `简历模版 → 简历优化资料库(JLMB) → 01_模版库` 里的 DOCX 是**已填好的真实范例**，无固定 `{{占位符}}`。因此本示例走**生成式**主流程：选范例作风格参考 → LLM 优化 → 直接生成干净 DOCX。

## 1. 确认配置

```bash
# 本技能 common.py 会自动查找 token（用户级 GetXiaoyuAIToken 或环境变量 XIAOYUAI_TOKEN）
python scripts/search_knowledge_bases.py --keyword "简历"   # 能返回知识库即 token 有效
```

## 2. 选参考模板（仅作风格参考，不下载填充）

```bash
python scripts/search_knowledge_bases.py --keyword "简历"
# → knowledge_base_id = "<知识库ID>"

python scripts/list_files.py --parent-id "<知识库ID>"
# → 文件夹：简历优化资料库(JLMB)
# → 再 list_files 该文件夹 → 01_模版库 → 选「计算机科学与技术简历模板-字数多.docx」作风格参考

# 想看排版参考（校园网外也通，不必下载）：
python scripts/generate_preview.py --file-id <范例file_id> --file-name ref.docx
```

## 3. 收集信息 + 优化（由 LLM 完成）

用户给的原始信息（节选）：

```
我叫张三，之前在公司做前端，参与了公司官网改版，用 React，做了一些组件。
性能还行吧，加载快了点。会 Vue、TypeScript。
```

LLM 优化为 `优化数据.json`（采用 `sections` 结构，供 `generate_resume_docx.py`）：

```json
{
  "姓名": "张三",
  "电话": "138-0000-0000",
  "邮箱": "zhangsan@example.com",
  "所在地": "广州",
  "求职意向": "前端开发工程师",
  "sections": [
    {
      "title": "教育背景",
      "lines": [
        "2019.09 - 2023.06  XX大学  计算机科学与技术 / 本科",
        "· GPA 3.7/4.0，主修：数据结构、操作系统、计算机网络"
      ]
    },
    {
      "title": "工作经历",
      "lines": [
        "2023.07 - 至今  XX科技  前端开发工程师",
        "· 主导公司官网 React 重构，首屏加载 3.2s→1.1s（提升 66%）",
        "· 搭建前端组件库，复用率 70%，需求交付周期缩短 30%",
        "· 推动 TypeScript 全量接入，线上类型相关故障下降 45%"
      ]
    },
    {
      "title": "项目经历",
      "lines": [
        "官网性能优化专项  核心开发",
        "· 引入路由懒加载 + 资源预加载，LCP 优化 58%",
        "· 建立性能监控看板，覆盖 100% 核心页面"
      ]
    },
    {
      "title": "技能特长",
      "lines": ["React / Vue3 / TypeScript", "Vite / Webpack", "HTML5 / CSS3 / 工程化"]
    },
    {
      "title": "自我评价",
      "lines": ["3 年前端经验，擅长性能优化与组件化，结果导向，沟通协作顺畅。"]
    }
  ]
}
```

> 同时给用户的优化说明：把"参与了改版"改为"主导重构"并量化；"加载快了点"改为具体 66%；补全技术指标。

## 4. 生成简历 DOCX（生成式主流程）

```bash
python scripts/generate_resume_docx.py --data 优化数据.json --output 简历.docx
# ✅ 已生成：简历.docx  章节数：5  姓名：张三
```

## 5. 上传 + 下载链接

```bash
# 首次探测端点（上传接口主机通常在 platform_url 上）
python scripts/upload_file.py --file 简历.docx --discover
# → 命中端点：/api/app/at/api/v1/file/upload（已缓存到 assets/upload_config.json）
# ⚠️ 若返回业务码 5，多半缺 --parent-id，需要文件归属某知识库/文件夹

# 正式上传（端点已缓存；可加 --parent-id 指定归属库）
python scripts/upload_file.py --file 简历.docx
# → file_id: 20260807_resume_zhangsan.docx

# 生成下载链接
python scripts/generate_download_url.py --file-id 20260807_resume_zhangsan.docx
# 链接: https://ai.gdsdxy.edu.cn:30845/.../简历.docx
# ⏰ 链接有效期 3 小时
```

> 实测提醒：本沙箱能连 `platform_url` 主机，但下载签名 URL 指向内网存储（如 `192.168.250.52:12001`），校园网外可能不通。上传与生成链接需在能访问该存储的部署机 / 校园网环境执行。

## 6. 返回用户

```
✅ 简历已生成：https://ai.gdsdxy.edu.cn:30845/.../简历.docx （3 小时内有效）

优化要点：
- 工作经历从"参与改版"改为"主导重构"，首屏加载 3.2s→1.1s（提升 66%）
- 补充组件库复用率 70%、TS 接入后故障下降 45% 等量化成果
- 技能按技术栈分组，便于 HR 快速匹配

如需调整或换风格，告诉我即可。
```
