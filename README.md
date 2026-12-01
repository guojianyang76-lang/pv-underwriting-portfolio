# Distributed PV Property Insurance AI Underwriting Platform

An end-to-end underwriting workbench that turns photos, certificates and
equipment lists into a traceable underwriting decision in under three minutes.

Built as a product case study for AI product management: the interesting part is
not "an LLM reads a photo", but how to make an unreliable model safe enough for
an industry where a missed rejection is expensive.

> **Core principle:** the model reads, the rule engine decides, a human confirms.

---

## The problem

Property insurers underwrite distributed rooftop solar projects. Before a policy
is issued, an underwriter has to review:

- site photos (often with watermark, company name, address, timestamp, GPS),
- project filing certificates and grid-connection documents,
- equipment lists (module model, inverter model, quantity, capacity),
- and then check 30+ underwriting rules.

A single case takes 30-60 minutes, the quality depends on the reviewer's
experience, and a missed high-risk environment (water, farmland, mountain) can
lead to a large claim later.

## What this system does

```text
Upload materials
      |
      v
Auto-classify into M1-M8 material types
      |
      v
Multimodal models read photos, certificates, nameplates
      |
      v
Deterministic rule engine evaluates 32 checks
      |
      v
Risk quantification: component capability vs local wind / snow / hail demand
      |
      v
Underwriting report + evidence + supplement-material list
```

Key capabilities:

- **Auto intake.** Upload a mixed pile of files; the system classifies them into
  eight material types and normalizes file names.
- **Photo understanding.** Watermark, company name, address, timestamp, GPS and
  equipment nameplates are extracted and located on the image.
- **Certificate OCR.** PDF certificates are rendered to images and parsed into
  project name, insured party, address and capacity, then cross-checked against
  photo metadata.
- **32-rule engine.** Rules live in YAML, not in code, so business users can
  change the rulebook without touching the pipeline.
- **Risk quantification.** Component model -> public mechanical parameters ->
  local climate demand -> capability grade and expected loss risk.
- **Traceability.** Every finding points back to a rule, a source and an
  evidence photo or document.
- **Human-in-the-loop.** Low-confidence findings become "request more
  material" instead of guesses; hard rejections cannot be silently overridden.
- **PDF report.** A print-ready report generated from the same report data as
  the web UI.

## Architecture

```mermaid
flowchart LR
    U[Underwriter] -->|upload + form| FE[Next.js workbench]
    FE -->|POST /api/underwrite| API[Next.js route handler]
    API -->|save files, case.json| FS[(tmp/uploads/case-*)]
    API -->|execFile| PY[Python pipeline]
    PY --> V[Vision channels<br/>multimodal models]
    PY --> X[Equipment-list parser<br/>Excel / CSV]
    PY --> R[YAML rule engine<br/>32 checks]
    PY --> Q[Component + climate<br/>quantification]
    V --> PY
    X --> PY
    R --> PY
    Q --> PY
    PY -->|report.json| API
    API --> FE
    FE -->|render| UI[Decision / risks / evidence / supplements]
    PY -->|build_pdf_report.py| PDF[PDF underwriting report]
```

The web layer and the AI layer are deliberately separated. Next.js handles
uploads and UI; Python owns recognition, rules, quantification and report
generation. The same Python entry point is used by the web API and by the CLI,
so a reviewer can reproduce a result without opening a browser.

## Design decisions

### 1. The model is not allowed to make the final decision

The model describes what it sees. The rule engine decides. This is slower to
build than "let the LLM output approve/reject", but it gives determinism,
explainability and auditability - all mandatory for insurance.

### 2. Low confidence becomes a request for material, not a guess

If a photo is blurry, if two models disagree, or if a required field cannot be
read, the case moves to "request more material". The system never invents a
value to keep the pipeline moving.

### 3. Multiple models, explicitly routed

Different tasks need different models. The client supports several protocols
(OpenAI-compatible chat, Google Gemini, Anthropic Messages), tiered routing
(fast / balanced / accurate), health checks and fallback channels. A dead or
under-funded channel is marked unavailable inside the process instead of being
retried for every photo.

### 4. Caching is part of the product

Images are compressed to a 1600px long edge, hashed by content, and cached by
image hash + prompt + model signature. Re-running the same material package is
fast and does not re-spend model budget. The cache key includes the model
signature so an old model's output cannot masquerade as a new model's result.

### 5. Performance has a hard budget

The pipeline sets a 165-second deadline. Anything not finished by then is
reported as missing material and the conclusion falls back to "request more
material". The system never hangs indefinitely on a model call.

## Evaluation

The numbers below come from a controlled evaluation set with human-labelled
photos, not from production traffic.

| Metric | Result |
| --- | --- |
| Rule checks per case | 32 |
| Rejection-scenario recall | 0 missed rejections on 89 labelled photos |
| Precision | 91.7% |
| End-to-end time | <= 3 minutes per case |
| Cold start, 14 new photos | 86 seconds |
| Warm cache | roughly 5-22 seconds |

The project was built for the ZhongAn AI Coding Challenge and advanced to the
final as the second-place team in the preliminary round.

## Tech stack

- **Frontend:** Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS
- **Backend:** Python 3.11, PyYAML, openpyxl, pandas, Pillow, pypdfium2, reportlab
- **AI:** multimodal LLM APIs with multi-channel routing and fallback
- **Data:** YAML rulebook, component parameter library, GB 50009-2012 climate
  stations, content-hash recognition cache

## Quick start

```bash
# 1. Install Node dependencies
pnpm install

# 2. Install Python dependencies
python -m pip install -r requirements.txt

# 3. Configure model channels (optional for cached demo data)
copy .env.example .env.local

# 4. Build and start
pnpm run build
pnpm run start
```

Open `http://localhost:3000`.

To run the pipeline without the web UI:

```bash
python -X utf8 scripts/run_case.py <case-directory> --out report.json
```

Run the test suite:

```bash
python -X utf8 -m pytest tests
```

## Project structure

```text
src/            Next.js workbench (UI + API routes)
engine/         Rules, evaluation, quantification, report assembly
vision/         Photo / certificate / nameplate / equipment-list parsing
scripts/        CLI runners, data importers, report and PDF builders
tests/          Unit and regression tests
samples/        Synthetic case fixtures
public/         Static assets consumed by the web app
docs/OPEN-AI-01 Rulebook and design notes
```

## Data and privacy

This public repository contains **code, methodology and synthetic samples
only**. Real customer photos, company names, addresses, underwriting reports and
competition-internal documents are not included. Model keys are never committed;
`.env.local` is ignored and `.env.example` contains empty placeholders.

## My role

I owned the product definition, rulebook design, evaluation criteria and
iteration loop: deciding what "good enough" means, where the AI boundary sits,
and how failures are handled. I also built most of the prototype with AI coding
tools and worked with a finance-domain reviewer to validate the underwriting
rules.

## Limitations

- This is a competition prototype plus a controlled pilot, not a production
  system at scale.
- Recognition quality still depends on photo quality and model availability.
- Component parameter coverage and climate coverage are finite; missing data is
  reported honestly rather than estimated.
- Large-scale online A/B testing and commercial pricing were out of scope.

---

## 中文简介

这是一个面向分布式光伏财产险的 AI 核保工作台：上传照片、备案证和设备
清单后，系统自动完成材料归类、字段识别、32 项规则判定、灾害风险量化和
核保报告生成。核心设计是"模型负责看清楚，规则负责做判断，人负责兜底"，
看不清就转建议补材，不硬给结论。公开仓库只包含代码、方法论和合成样例，
不含真实客户资料和比赛内部材料。
