# JD 一页纸简历（jd-resume-1page）

一个豆包 / Claude 风格的对话技能：给一份原始简历和一份目标 JD，一次交付三样东西——能力比对画板（HTML）、匹配度分数、针对该 JD 的一页纸简历（PDF + 可编辑 docx）。

不在中途追问一遍遍补材料，直接出成品；改比问快。

## 它能做什么

- **拆 JD → 能力标签**：≤15 个标签，分硬技能 / 领域经验 / 软素质，标 `must` / `nice`，硬门槛单列。
- **拆简历 → 证据**：每个标签判命中 / 部分 / 缺口，**每条必须挂证据**，没证据的能力不进「我具备」。
- **算分出画板**：必须项 3 分 / 加分项 1.5 分，命中 1 / 部分 0.5 / 缺口 0，四档结论（脚本算，不手写）。
- **写一页纸简历**：按 JD 重写／轻改，**每一行都排满**，字号 10.5 → 7pt 自动压页，先收版式再收内容。
- **体检 JD 值不值得投**（可选）：JD 新鲜度、HR 活跃、回复率、招几人、已投多少人，缺数据就不显示、不瞎猜。

## 两条硬规矩

1. **经历不能编，数字可以估**。公司、职位、项目、学历、证书来自用户材料；成果数字没给时按材料量级写保守整数，并登记到 `数据待核对.md`，交付时点名让用户核。
2. **每一行必须写满**。排 1 行就写满 1 行，排 2 行就写满 2 行，不许出现「一行 + 两三个字」的残句。判定不靠感觉：把 docx 转成 PDF，用 pdfplumber 逐行量真实占宽，末行填充率 ≥ 90% 才算过。

## 目录

```
SKILL.md                       主流程（收输入 → 拆 JD → 拆简历 → 画板 → 改简历 → 压一页）
agents/doubao.yaml             豆包侧界面声明
agents/openai.yaml             OpenAI 侧界面声明
assets/board.css               画板样式
references/jd-taxonomy.md      标签分类、必须/加分判定、同义归一
references/jd-signals.md       JD 体检的六个信号
references/resume-writing.md   量化维度与 STAR 落地
references/output-spec.md      版式规范、字数对照表、满行口径
references/scoring.md          打分口径与四档结论
references/example-input.md    人造样例（不涉真实个人信息）
scripts/build_board.py         board.json → 画板 html / 分数图
scripts/build_docx.py          resume.json → docx，真渲染选字号与版式、逐行测满行
scripts/check_fill.py          单独复核 PDF 满行（逐行填充率）
scripts/extract_photo.py       从简历 PDF 裁右上角证件照
```

## 安装

**方式一：豆包 / 支持技能包的上传入口**
把本仓库的 `SKILL.md`、`agents/`、`references/`、`scripts/`、`assets/` 放在 ZIP **根目录**（不要套一层文件夹，否则会提示上传失败），在「上传技能」入口上传。

**方式二：直接用**
克隆到技能目录（例如 `~/.doubao/agent_mode/workspace/.user_skills/jd-resume-1page`），让 Agent 读 `SKILL.md` 即可。

## 依赖

```bash
pip install pdfplumber
```

```bash
# Debian/Ubuntu
sudo apt install poppler-utils libreoffice
```

- `poppler-utils` 提供 `pdftotext` / `pdfinfo` / `pdftoppm`：抽 PDF 文本、复核页数、裁照片。
- LibreOffice（`soffice`）：docx 转 PDF，用真实排版结果量满行。缺失时脚本退化为估算，并会提示「未做真实页数复核」。
- 中文排版建议装思源黑体 / 微软雅黑，否则预览可能发虚（docx 本身不受影响）。

## 用法

交给 Agent 一份简历（PDF / DOCX / 图片 / 纯文本）＋ 一份 JD（链接 / 截图 / 文本），直接说：

> 按这个 JD 给我改一版一页纸简历，顺便看看匹配度。

手工跑脚本：

```bash
python3 scripts/build_board.py   --in board.json --out 画板.html
python3 scripts/build_docx.py    --in resume.json --out "姓名-岗位.docx"
python3 scripts/check_fill.py    --pdf "姓名-岗位.pdf" --json resume.json
python3 scripts/extract_photo.py --pdf 原件.pdf --out photo.png
```

`build_docx.py` 输出的 JSON 里：`pages` 必须是 1，`fill_ok` 必须是 true，`give_up` 必须是 false；`bullet_warnings` 会逐条告诉你「这条差几个字」，改完重跑，通常 1–2 轮收敛。

## 交付方式

每次固定三件：`画板.html`、`姓名-岗位.pdf`、`姓名-岗位.docx`。`原始简历.md`（原稿原文）、`数据待核对.md`（估值清单）是内部留档，不交付。

## 关于隐私

仓库里只有规则、脚本和人造样例，**没有任何真实用户或客户信息**：`references/example-input.md` 里的人名、公司、数字均为虚构，仅用于自检跑通流程。

## 许可

MIT
