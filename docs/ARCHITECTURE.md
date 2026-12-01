# Architecture

This document explains how the pieces connect and why the boundaries are drawn
where they are.

## 1. Runtime topology

```text
Browser
  |
  |  form + files
  v
Next.js app (Node.js)
  |-- UI components: src/components
  |-- API routes:    src/app/api
  |
  |  child process
  v
Python pipeline
  |-- vision/   reading
  |-- engine/   deciding
  |-- docs/OPEN-AI-01/rules.v0.yaml   rulebook
  |-- data/     component + climate libraries
  v
report.json  ->  web UI / PDF report
```

The Node layer never runs model inference itself. It stores uploads, validates
requests, starts the Python pipeline, and returns the resulting report. This
keeps the web layer thin and lets the same Python entry point be used from the
CLI for reproducible evaluation.

## 2. Per-case lifecycle

1. **Intake.** The API writes uploads into `tmp/uploads/case-*/M1..M8`, gives
   them stable names, and stores applicant data in `case.json`.
2. **Dispatch.** `engine/pipeline.py` classifies each file by material type and
   builds recognition jobs. Photo materials go to the vision channel; M5 goes to
   the certificate channel; spreadsheets go to the equipment-list parser.
3. **Recognition.** Each channel returns structured observations with evidence:
   file, location on the image, quoted text, confidence and provider.
4. **Evaluation.** `engine/evaluator.py` applies the YAML rulebook and produces
   one decision per check: pass, attention, request more material, reject, or
   not applicable.
5. **Quantification.** Component model -> parameter library -> local climate ->
   capability ratio -> grade. Missing parameters are reported as unknown.
6. **Assembly.** `engine/report.py` builds the report object: overall decision,
   risk points, material summaries, quantification, audit trail.
7. **Delivery.** The API returns JSON to the web UI. The PDF endpoint runs the
   same report data through `scripts/build_pdf_report.py`.

## 3. Why the model does not decide

An LLM is probabilistic. Underwriting is not. The model is used for perception
(what is in this photo / document), and the rule engine is used for judgment
(does this fact trigger a rejection). This gives:

- determinism: the same facts produce the same decision;
- explainability: every decision names a rule and an evidence source;
- auditability: reviewers can trace a conclusion back to a photo and a rule.

Where rules cannot be applied (blurry image, missing field, model disagreement),
the case is routed to "request more material" instead of being forced to a
conclusion.

## 4. Model routing and failure handling

`vision/vlm.py` supports several model protocols behind one interface:

- OpenAI-compatible chat completions,
- Google Gemini `generateContent`,
- Anthropic Messages.

`vision/engine.py` defines three operating tiers:

| Tier | Intended use | Sampling |
| --- | --- | --- |
| fast | bulk first pass, cheap and quick | 1 |
| balanced | default production path | 1 |
| accurate | disputed or high-value cases | multiple samples |

Failures are handled in layers:

1. a dead or under-funded channel is marked unavailable for the process;
2. the caller falls back to the next configured channel;
3. if no channel is available, cached recognition results are used when
   available;
4. otherwise the material is reported as missing and the case becomes
   "request more material".

## 5. Recognition cache

The cache key combines:

- SHA-256 of the image content,
- recognition tier,
- prompt signature,
- model signature.

Including the model signature prevents a subtle failure: after switching models,
an old result cannot be returned as if it came from the new model.

## 6. Time budget

The API passes a 165-second deadline to the Python pipeline. Every model call
checks the remaining budget before starting. When the budget is exhausted, the
unfinished materials are marked missing and the conclusion degrades to "request
more material". This keeps the worst case bounded at roughly three minutes.

## 7. Evaluation

Evaluation is case-based, not single-image-based:

- 32 checks per case, all of them must be produced;
- rejection-scenario recall is the primary guardrail;
- precision is tracked on the rest;
- processing time is tracked per case;
- OCR accuracy is tracked on certificate fields.

The test set is human-labelled, and every disagreement is fed back into either
the rulebook or the prompt set. The product treats evaluation data as a
first-class asset, not an afterthought.
