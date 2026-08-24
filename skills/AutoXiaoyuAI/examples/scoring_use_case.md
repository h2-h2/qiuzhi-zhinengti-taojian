# 使用示例：根据评分标准对作品知识库进行评分

## 用户提问

> "我想根据某某路径下的评分标准，对作品知识库中的文件进行评分"

## 任务分析

### 完整链路

```
评分标准（用户提供）
    ↓
GetXiaoyuAIToken → 获取 token，写入共享配置
    ↓
AutoXiaoyuAI → 搜索知识库 → 列举文件
    ↓
AutoXiaoyuAI → 文件预览（步骤7）→ 直接获得 Markdown 全文 + 图片
    ↓
file_reader/docx skill → 提取评分标准内容
    ↓
LLM → 按评分标准逐项匹配证据 → 打分 → 输出评分表
```

**也可以走下载链路**（需要原始文件时）：

```
GetXiaoyuAIToken → AutoXiaoyuAI 搜索知识库 → 列举文件
    → 生成下载链接 → curl 下载到本地 → pdf/docx/pptx skill 提取内容
    → 读取评分标准 → LLM 评分
```

### 步骤分解

#### 第 1 步：获取 token → GetXiaoyuAIToken skill

```bash
# 运行脚本，弹出浏览器等待用户登录
python skills/GetXiaoyuAIToken/scripts/get_token.py

# 获取成功后自动写入 skills/GetXiaoyuAIToken/assets/config.json
# 其他 skill（如 AutoXiaoyuAI）直接读取此配置
```

#### 第 2 步：搜索作品知识库 → AutoXiaoyuAI skill

```bash
# 搜索"作品"知识库
python skills/AutoXiaoyuAI/scripts/search_knowledge_bases.py --keyword "作品"
# → 得到 knowledge_base_id
```

输出示例：

```
序号    知识库名称                         知识库ID
1      作品                              2026052213_fd29b5cbd8ff39037a89b8e5fa1d294780874_lv0
```

#### 第 3 步：递归列举文件 → AutoXiaoyuAI skill

```bash
# 列举知识库顶层
python skills/AutoXiaoyuAI/scripts/list_files.py --parent-id 2026052213_fd29b5cbd8ff39037a89b8e5fa1d294780874_lv0

# 发现有子文件夹，继续钻取
python skills/AutoXiaoyuAI/scripts/list_files.py --parent-id <文件夹ID>
```

输出示例：

```
序号    文件名                                      类型      大小        文件ID
1      🎬 20260XXXX_作品演示视频_XXXX.mp4           mp4      442.1 MB    2026052214_b3duophatcwyy_lv0.mp4
2      📄 20260XXXX_作品信息概要_XXXX.pdf           pdf      129.0 KB    2026052214_b3duopzqpcwyy_lv0.pdf
3      📝 20260XXXX_作品报告_XXXX.docx              docx     2.6 MB      2026052214_b3duoc5utcwyy_lv0.docx
4      📝 20260XXXX_智能体访问方式_XXXX.docx         docx     321.5 KB    2026052214_b3duocszjcwyy_lv0.docx
5      📊 20260XXXX_答辩ppt_XXXX.pptx              pptx     17.3 MB     2026052214_b3duo8ue7cwyy_lv0.pptx
```

#### 第 4 步：文件预览获取内容（推荐） → AutoXiaoyuAI 步骤 7

**一条命令直接拿到 Markdown 全文和所有嵌入图片**，无需下载原始文件再解析：

```bash
# 批量预览所有作品文件
python skills/AutoXiaoyuAI/scripts/generate_preview.py --file-info '[
  ["2026052214_b3duopzqpcwyy_lv0.pdf", "作品信息概要.pdf"],
  ["2026052214_b3duoc5utcwyy_lv0.docx", "作品报告.docx"],
  ["2026052214_b3duocszjcwyy_lv0.docx", "智能体访问方式.docx"],
  ["2026052214_b3duo8ue7cwyy_lv0.pptx", "答辩ppt.pptx"]
]' --save
```

输出：

```text
preview_output/
├── 作品信息概要.md          # PDF 解析后的 Markdown
├── 作品报告.md              # Word 解析后的 Markdown
├── 智能体访问方式.md
├── 答辩ppt.md               # PPT 解析后的 Markdown
└── images/                  # 所有文件中嵌入的图片
    ├── xxx.jpg
    └── ...
```

#### 第 4 步（备选）：下载原始文件 → 步骤 6 + curl

如果需要原始文件（如视频无法预览、需要本地编辑等），走下载链路：

```bash
# 批量生成下载链接
python skills/AutoXiaoyuAI/scripts/generate_download_url.py --file-ids \
  2026052214_b3duophatcwyy_lv0.mp4 \
  2026052214_b3duopzqpcwyy_lv0.pdf \
  2026052214_b3duoc5utcwyy_lv0.docx

# curl 下载
curl -o "作品报告.docx" "<signatureUrl>"
```

#### 第 5 步：读取内容

**走了步骤 7 预览链路时：** Markdown 文件已经保存好，直接 `read_file` 读取即可，无需其他解析 skill。

**走了步骤 6 下载链路时：** 用对应 skill 解析原始文件：
- PDF → pdf skill
- Word → docx skill
- PPT → pptx skill
- 视频文件可查看元数据或关键帧

#### 第 6 步：读取评分标准

- 如果是本地文件路径 → 用 file_reader / docx / pdf skill 读取
- 如果用户直接贴文本 → 直接使用

#### 第 7 步：LLM 逐项评分

将评分标准 + 作品内容组合，让 LLM：
- 逐项匹配证据
- 打分并写扣分依据
- 生成评语
- 输出评分表

### 能力覆盖分析

| 步骤 | 工具 | 状态 |
|------|------|------|
| 获取 token | GetXiaoyuAIToken | ✅ 已有 |
| 搜索知识库 | AutoXiaoyuAI search_knowledge_bases | ✅ 已有 |
| 递归列举文件 | AutoXiaoyuAI list_files | ✅ 已有 |
| **文件预览（推荐）** | **AutoXiaoyuAI generate_preview** | **✅ 步骤7，一步拿 Markdown** |
| 生成下载链接 | AutoXiaoyuAI generate_download_url | ✅ 备选方案 |
| 下载文件到本地 | curl / wget | ✅ 备选方案 |
| 读取文件内容 | pdf / docx / pptx skill | ✅ 备选（预览链路直接 read_file） |
| 读取评分标准 | file_reader / docx / pdf skill | ✅ 已有 |
| 按标准逐项评分 | LLM 评分逻辑 | ✅ 智能体自身能力 |
