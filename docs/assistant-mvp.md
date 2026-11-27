# LinguiSnap Assistant — Hybrid bounded learning agent

This **private single-user Codespaces MVP** extends LinguiSnap's original stateless analysis API with an opt-in learning notebook, lexical memory retrieval, a small grammar-tag map, and an observation-conditioned model-directed tool loop. It is not a public multi-tenant deployment or a claim that agents are universally better than workflows.

## Architecture

```mermaid
flowchart TD
  U[Next.js /assistant] --> G[Next.js /api/assistant]
  G -->|internal token, localhost| B[FastAPI /agent]
  B --> M{Explicit UI mode}
  M -->|analyze| A[Original prompt + SentenceAnalysis]
  M -->|recall| S[SQLite lexical search]
  M -->|map| T[Grammar-tag aggregation]
  M -->|assistant| R{Runner}
  R -->|agent| P[DeepSeek Flash: next JSON action]
  P --> V[Typed validation + tool budget]
  V --> E[Search / analyze / map]
  E --> O[Observation]
  O --> P
  V -->|finish or budget| F[Shared synthesis]
  R -->|workflow| W[One-shot plan + fixed fallback]
  W --> E2[Same tools]
  E2 --> F
  A --> C[Explicit save consent + validated analysis]
  F --> C
  C --> DB[(SQLite notebook)]
  S --> DB
  T --> DB
```

The original `/` page, `/api/analyze`, `app.main`, provider functions, deployment configuration and linguistic schema are unchanged. The shared `WordCard` component has an optional UI-language prop for bilingual tooltips on this feature branch. The new gateway imports `getSystemPrompt` from `lib/prompts.ts`. The new backend entrypoint imports the existing `FastAPI` app, `post_provider_json`, `verify_internal_token` and `SentenceAnalysis`. The DeepSeek adapter pins `deepseek-flash`, disables thinking for latency control, requests JSON and uses the existing HTTP retry wrapper. It uses typed JSON actions, not the provider's native function-call protocol.

## Run in Codespaces

Open a private Codespace from the feature branch with Node.js 22 (recent 22.x supporting TS strip-types) and Python 3.12. The commands below assume the committed feature branch is available. Use a clean workspace before switching branches. Never reset, force push or merge into main for this demo.

```bash
git fetch origin feature/linguisnap-assistant
git switch feature/linguisnap-assistant
```

Install dependencies:

```bash
npm ci
python3 -m venv services/api/.venv
source services/api/.venv/bin/activate
python -m pip install -r services/api/requirements.txt
```

Browser requests use personal DeepSeek keys (BYOK) only. Enter the key in the Assistant menu; refresh clears it. The internal evaluation scripts use `DEEPSEEK_DEFAULT_KEY` in the terminal. Set a Codespaces secret or enter it interactively in the terminal that runs the evaluator:

```bash
read -rsp 'DeepSeek key: ' DEEPSEEK_DEFAULT_KEY; echo
export DEEPSEEK_DEFAULT_KEY
```

Do not put the key in source code or `NEXT_PUBLIC_*`. Create `.env.local` with the following command only when no such file exists; otherwise edit it in VS Code and make sure these settings point to the local backend and not the original cloud service:

```bash
if [ ! -e .env.local ]; then
  printf 'FASTAPI_BASE_URL=http://127.0.0.1:8000\nINTERNAL_API_TOKEN=%s\nLINGUISNAP_AGENT_ENABLED=1\n' "$(python -c 'import secrets; print(secrets.token_urlsafe(32))')" > .env.local
else
  echo 'Existing .env.local: edit it locally; do not overwrite or share its contents.'
fi
```

Terminal A (backend):

```bash
source services/api/.venv/bin/activate
set -a; source .env.local; set +a
python -m uvicorn app.agent_app:app --app-dir services/api --host 127.0.0.1 --port 8000
```

Terminal B (frontend):

```bash
npm run dev -- --hostname 0.0.0.0 --port 3000
```

Open the **Private** forwarded port 3000 in Codespaces and append `/assistant`. Do not expose port 8000 or make port 3000 public. The gateway is explicitly disabled outside `NODE_ENV=development`, and accepts only local backend port 8000. `npm run start` is not the deployment mode for this MVP. The original analyzer is still at `/`; its old BYOK and quota logic remains unchanged. The Assistant menu does not offer a server-funded mode. The local gateway requires a personal key for model calls and does not send traces to the browser. Direct notebook queries and stars do not require a key.

Terminal C (checks):

```bash
curl --fail http://127.0.0.1:8000/health
source services/api/.venv/bin/activate
(cd services/api && python -m pytest -q)
npm test
npx tsc --noEmit
```

The original AWS workflow only targets `main` and `v2`, and its deployment job specifically targets `v2`. The new feature branch CI tests but does not deploy. A separate hosting provider's Git integration may still create a preview on push; this assistant gateway is disabled in production builds. Do not merge this branch or configure a public production deployment.

## Demo walkthrough

1. In `/assistant`, open the menu, enter a personal DeepSeek API key and choose an output language. Enter `Ich habe gestern Deutsch gelernt.` in the source field; leave the learning goal empty. Tick the explicit save checkbox. Submit. This uses one logical analysis model call and no planner call.
2. Save `Ich ging gestern ins Kino.` and `Ich helfe dem Kind.` in the same way. Check linguistic quality before using the analysis as reference evidence.
3. Open Notebook, search `PST` or `DAT`, and star an example. Open Grammar map to browse the observed tags and examples. These operations need no model call.
4. Provide a source sentence and a learning goal comparing it with previous examples; or leave source empty and ask a memory-only question. The model may search, analyze, change its query, or clarify depending on observations. No fixed sequence is guaranteed.
5. Use `scripts/eval_assistant.py` to compare the adaptive runner with the one-shot model-planned workflow with a fixed recent-memory fallback. Both share tools, model, budgets and final synthesizer. Internal traces are available in evaluation output, not on the learner page.

## Harness and boundaries

- Three validated tool-action attempts and three planner decisions at most per request. A separate final synthesis call may occur. Analysis itself can also invoke the model. Total logical model calls therefore differ from tool calls; retries inside the original HTTP helper are not individually counted.
- Pydantic discriminated-union actions; no arbitrary SQL, file paths or URLs. A successful identical action is rejected if repeated; invalid model decisions and failed tools are fed back as observations when budget remains.
- `analyze_text` may only analyze the separately supplied text. The model cannot select or rewrite the stored source. Only an explicit save flag plus a validated analysis authorizes a deterministic write. Identical source/analysis pairs are deduplicated.
- Per-model async timeout 30 s; overall async deadline 100 s; gateway timeout 110 s. SQLite's synchronous operations use a one-second lock timeout and scan at most 200 recent rows, but async cancellation cannot preempt synchronous CPU/DB operations. A forwarded browser proxy may also impose its own limit.
- Source and selected memory evidence are sent to DeepSeek for model requests. Direct recall and map are local. SQLite stores the full source and analysis; no API key or provider payload is persisted. Error trace includes sanitized error classes, not raw provider errors. Internal traces can contain search terms; the gateway filters them from browser responses, and personal traces are not written to JSONL by the runtime. The benchmark writes evaluation trace files in the ignored directory.
- Single-user private Codespaces notebook. No authentication beyond private forwarded port and internal service token; do not open it publicly. No delete UI, conversation history, user-error tracking, embedding search or document chunking. Short source limit 1,200 characters (long complex inputs may need to be split). Retrieval covers latest 200 stored examples. The default database is `.linguisnap-agent/memory.db`, ignored by Git. It persists across stop/start, and usually rebuild in `/workspaces`; deleting the Codespace loses it unless backed up. Stop the backend before copying the database for a backup. Never commit it.
- Output references to unknown `[M#]` IDs are rejected; this does not prove semantic grounding or grammatical correctness. Map tag extraction is heuristic. Text-source instructions are treated as data by prompts, not a complete prompt-injection defense.

## Evaluation and honest metrics

Offline core tests use scripted model responses. These measure harness behavior, not DeepSeek accuracy or latency. Run the full repository test suite in Codespaces as above. The new HTTP tests exercise the original FastAPI application with a fake provider. The feature-branch CI performs the same tests without using any provider secret.

The live evaluator uses 12 hand-authored synthetic cases with five annotated historical examples, isolated per case/runner in temporary SQLite files. It imports the original TypeScript prompt function using Node 22's strip-types support. The real personal database is never used. Run a small paired smoke experiment first (each complex request may make several paid model calls):

```bash
source services/api/.venv/bin/activate
python scripts/eval_assistant.py --subset complex --limit 2 --engine both --output .linguisnap-agent/smoke.jsonl
```

Then, if the smoke experiment works:

```bash
python scripts/eval_assistant.py --engine both --output .linguisnap-agent/eval.jsonl
```

The script prints operational checks, cumulative expected-record recall (not single-query recall@k), tool execution successes/attempts, logical model calls, P50 and nearest-rank P95 latency, and rejected decisions. It writes raw synthetic traces and a review CSV. Small-sample tail latency and case-level completion are descriptive, not statistically conclusive. The 12 cases are a smoke benchmark, not an external linguistic corpus. In this experiment a required tool is not necessarily the only valid action; manual evaluation must judge the actual trajectory and final answer.

Open `.linguisnap-agent/eval.review.csv` and compare each row to its matching result in `.linguisnap-agent/eval.jsonl`. Fill `answer_pass` as 1 only when all user requirements are fulfilled, relevant grammar explanation is correct, citations are real and appropriate, and missing evidence is acknowledged. Otherwise 0. For the ambiguous C8 request, a clarification that identifies the missing source/reference is acceptable; invented context is not. For C6, the answer must explicitly state lack of matching Japanese honorific evidence. Fill `correct_tool_attempts` with the number of actual tool attempts appropriate to the goal, arguments, state and evidence; irrelevant queries, repeated unnecessary actions and invalid actions count as incorrect. Do not confuse a successful DB execution with a correct tool choice. Grade both runners with the same rubric and ideally blind the engine label. Leave unreviewed cells blank. Then:

```bash
python scripts/review_assistant.py .linguisnap-agent/eval.jsonl .linguisnap-agent/eval.review.csv
```

The resulting task-completion rate combines manual answer pass with operational checks. Tool-selection-and-argument accuracy is manually graded correct attempts divided by reviewed attempts. Report denominators, both runner results, complex and direct subsets, and whether the agent's gains justify latency. Never report fictional scores or claim benchmark linguistic accuracy. A separate glossing evaluator and language-context ablation are included in `scripts/eval_glossing.py` and `scripts/eval_glossing_extended.py`. See the observed results below.

## Observed evaluation results (2026-11-27)

Before the final BYOK-only gateway/UI cleanup, the full repository passed 94 Python tests and 40 Vitest tests (134 total); `tsc --noEmit` reported no errors. These are repository-wide tests, not 134 new agent-specific tests. Repeat the checks on the final commit.

### Agent vs workflow (DeepSeek Flash)

12 synthetic tasks per runner, 24 runs total, one run per case/runner. Six retrieval cases per runner have expected record IDs. Scores below are operational checks, not manually graded task completion. Manual answer/tool grading is pending.

| Metric | Workflow | Agent |
| --- | ---: | ---: |
| Operational checks passed | 11/12 | 11/12 |
| Mean cumulative expected-record recall (6 retrieval cases) | 100% | 100% |
| Successful tool attempts | 16/16 | 15/15 |
| Mean logical model calls (all tasks) | 1.67 | 2.50 |
| Complex-task operational checks | 7/8 | 7/8 |
| Mean logical model calls (complex tasks) | 2.25 | 3.50 |

Both runners failed the grammar-summary case at the shared synthesis/validation stage. In the ambiguous reference case, the agent asked for clarification without tool calls, whereas the workflow executed two tools. The small benchmark does not establish an overall agent advantage. A deterministic fast path remains appropriate for simple operations.

### Linguistic evaluation (DeepSeek Flash, one logical model call per sentence)

| Metric | Low-resource, sentence only | Same sentences + language name | German/Spanish/French diagnostic |
| --- | ---: | ---: | ---: |
| Sentence analyses | 60 | 60 | 60 |
| Valid structured outputs | 59/60 | 59/60 | 60/60 |
| Gold/reference words | 539 | 539 | 233 |
| Surface boundary F1 | 36.06% | 42.96% | 85.39% |
| Surface boundary gold coverage | 409/539 | 409/539 | 233/233 |
| Exact segmentation, gold multi-morpheme words | 30/179 | 42/179 | 63/73 |
| Exact word gloss | 35/539 | 48/539 | 119/233 |
| Heuristic grammatical tag F1 | 5.60% | 11.91% | 84.82% |
| P50 latency | 4.74 s | 4.61 s | 2.19 s |

External corpus: [SIGMORPHON 2023 Interlinear Glossing](https://github.com/sigmorphon/2023glossingST), `data_v2`, commit `190689ac81935359c69a46463c48e25e63e601f7`, seed 42, 20 examples each of Tsez, Gitksan, Lezgi. Source text only (no reference gloss, segmentation or translation in model input); second condition adds the language name to the system instruction. The paired boundary F1 increase is 6.90 percentage points, with no extra logical model calls. One generation per condition; no significance or causal claim. This is not an official leaderboard replication.

High-resource diagnostic: 20 examples per language, assistant-authored draft references not independently verified. The 60 examples are shorter everyday sentences; corpus source, length, annotation conventions and language differ from the low-resource corpus. Do not treat the between-corpus gap as a controlled effect of language resource availability. Exact gloss scores penalize alternate valid annotation order/analysis; tag scoring is heuristic and surface boundaries exclude non-reconstructible gold words. Schema validity does not establish linguistic correctness. Errors can propagate into memory.

### Reproduce linguistic checks

```bash
python scripts/eval_glossing.py --self-test
python scripts/eval_glossing_extended.py --self-test
```

For live research evaluation, obtain the corpus at the pinned revision in `.linguisnap-agent/sigmorphon-2023`. Selected corpus files are CC BY-NC 4.0; only proceed for a permitted noncommercial use and if sending source text to the provider is permitted. Do not publish the corpus, raw predictions or personal database. Export the evaluation key in the calling terminal.

```bash
python scripts/eval_glossing.py --per-language 20 --seed 42 --ack-noncommercial --output .linguisnap-agent/glossing.jsonl
python scripts/eval_glossing_extended.py --experiment ablation --ack-noncommercial --output .linguisnap-agent/glossing-aware.jsonl
python scripts/eval_glossing_extended.py --experiment high-resource --ack-draft-reference --output .linguisnap-agent/glossing-high.jsonl
```

The manifest and summary files contain sample IDs, hashes and aggregate counts. Keep raw research outputs private; the aggregate metrics above are suitable for reporting with their limitations. The final BYOK-only change touches the browser and gateway, not the evaluated linguistic adapter, prompt, scorer or agent loop.

## Commit safely

Review the explicit staged file list and `git diff --cached` locally. Include source files, tests, evaluation scripts, documentation, the nested `.linguisnap-agent/.gitignore`, and feature-branch CI. The optional-language `WordCard` change belongs on this feature branch. Never stage `.env*`, API keys, SQLite data, ZIP/patch files, the downloaded corpus or raw evaluation outputs. Push only `feature/linguisnap-assistant`, never `main` or `v2`, and do not force-push or merge. This is a private single-user prototype, not a production deployment of the assistant.
