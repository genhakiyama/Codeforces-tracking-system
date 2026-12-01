# AutoLoopAndJudging — Codeforces Progress & Algorithm Suggestions

An automated, self-contained Python pipeline that tracks a Codeforces profile (`Raiden_Shougun` by default), analyzes recent performance and weak tags, recommends new algorithms with unsolved practice problems and Vietnamese blog translations/summaries, judges every recommendation against a strict rubric, and persists results to Markdown reports, JSON state, and optional PostgreSQL.

Designed to run at **$0 API cost** using a **Groq Qwen (`qwen/qwen3.8-27b`) + OpenRouter free-tier failover chain** (with optional **DeepSeek Platform** fallback and **Tavily** Chinese blog research), and automated via **GitHub Actions**.

---

## Pipeline Overview

```text
Codeforces API (cached in .cache/)
        │
        ▼
[src/analysis.py]     ──► Lookback metrics, adaptive band, difficulty window,
        │                 stagnation adjustment, focus_priority weak-tag ranking
        ▼
[src/candidates.py]   ──► Filter catalog by dedupe (aliases), cooldown_days,
        │                 status (learned/skipped), level overlap; prioritize
        │                 Chinese OI / IOI paper algorithms & weak-tag rank
        ▼
[src/blogs.py]        ──► Tavily Chinese CP blog research (OI-Wiki, Luogu, Zhihu,
        │                 CNBlogs, CSDN) → Codeforces blogs → trusted docs
        ▼
[src/llm.py]          ──► 8 deterministic code pre-checks (config/rubric.json)
        │                 ──► Writer (data & paper-cited reason, full VI translation, ≤300w summary)
        │                 ──► Rubric Judge (5 weighted criteria, Python-computed score)
        │                 ──► Revise loop (up to 2 retries) → accept / drop
        ▼
[src/report.py]       ──► Save full VI blog translations & daily Markdown report
        │                 (with Paper/References section)
        │                 ──► Atomically update state/suggested_algorithms.json
        ▼
[src/db.py] (optional)──► Persist run, accepted suggestions & drops to PostgreSQL
```

---

## Project Structure

```text
.
├── config/
│   ├── topic.json                  # Business config: handle, tracking, tiers, focus rules, cache, output
│   ├── rubric.json                 # Immutable machine-readable judge rubric (8 pre-checks + 5 criteria)
│   └── rubric.md                   # Human-readable judge rubric
├── data/
│   └── algorithms_catalog.json     # Algorithm catalog (names, aliases, tags, level bounds, blog_ids)
├── state/
│   └── suggested_algorithms.json   # Deduplication history (canonical_name, aliases, blog_ids, status)
├── src/
│   ├── __init__.py                 # Package initializer
│   ├── cf_api.py                   # Codeforces API client + .cache/ persistence
│   ├── analysis.py                 # Submission/rating analytics, focus tags & problem selector
│   ├── candidates.py               # Candidate filtering (dedupe/cooldown/status) & ranking
│   ├── blogs.py                    # Blog discovery, HTML→Markdown converter, trusted-doc fallback
│   ├── llm.py                      # Multi-model Groq/OpenRouter client, writer & rubric judge loop
│   ├── report.py                   # Markdown report renderer, translation writer & atomic state updater
│   └── db.py                       # Optional PostgreSQL persistence layer (psycopg2)
├── scripts/
│   └── research_loop.py            # Primary self-contained entrypoint with code-controlled LLM_CONFIG
├── main.py                         # Alternative root CLI entrypoint
├── tests/
│   ├── test_analysis.py            # Unit tests for metrics, windows, stagnation & problem selection
│   ├── test_candidates.py          # Unit tests for dedupe, cooldown, status & focus ranking
│   └── test_judge.py               # Unit tests for 8 pre-checks, scoring, revision loop & LLM failover
├── .github/workflows/
│   └── codeforces-tracker.yml      # CI test gate + scheduled/on-push tracker + auto-commit
├── pytest.ini                      # Configures pythonpath = . and testpaths = tests
├── requirements.txt                # Python runtime & test dependencies
└── .env.example                    # Environment variable template (Groq, OpenRouter, Postgres)
```

---

## Detailed Module Reference

### 1. `src/cf_api.py` — Codeforces API Client & Local Cache
Handles all HTTP communication with Codeforces while respecting rate limits (`request_delay_seconds`), timeouts, and exponential-backoff retries.
- **`CF.from_config(topic_cfg)`**: Instantiates the client directly from `runtime` and `runtime.cache` settings in `config/topic.json`.
- **`CF.call(method, **params)`**: Rate-limited JSON API caller with retry backoff.
- **`CF.user_info(handle)`**: Fetches current user profile and rating (`user.info`).
- **`CF.user_rating(handle)`**: Fetches full rating history (`user.rating`) for rating delta and stagnation detection.
- **`CF.all_submissions(handle, page=500, max_pages=10)`**: Paginates `user.status` (1-indexed `from`) to retrieve submission history.
- **`CF.problemset(use_cache=True)`**: Fetches `problemset.problems` and caches it in `.cache/problemset.json` for `problemset_ttl_hours` (default `24h`).
- **`CF.blog_entry(blog_id, use_cache=True, fetch_body=True)`**: Fetches metadata via `blogEntry.view` plus the HTML body (`div.ttypography`) from the blog page, caching results in `.cache/blogs/{blog_id}.json`.
- **`CF.fetch_html(url)`**: Retrying HTML fetcher used for blog pages and fallback documentation.

### 2. `src/analysis.py` — Performance Analytics & Problem Selection
All deterministic calculations over submissions, rating history, and the problemset. Every time-dependent function accepts an optional `now_ts` parameter for deterministic offline testing.
- **`solved_set(subs)` / `attempted_set(subs)`**: Extracts `(contestId, index)` sets for accepted (`OK`) and attempted problems.
- **`tag_stats(subs, ignore_verdicts)`**: Aggregates per-tag `attempts`, `wrong`, and `last_ts`, excluding verdicts in `ignore_verdicts_for_wa_rate` (`COMPILATION_ERROR`, `SKIPPED`, `TESTING`, `CHALLENGED`).
- **`lookback_metrics(subs, rating_history, lookback_hours, ignore_verdicts)`**: Computes recent `new_submissions`, `accepted_count`, `wrong_answer_rate`, `avg_problem_rating`, `rating_change`, and `tag_distribution`.
- **`resolve_band(rating, bands)`**: Maps current rating to adaptive bands (`newbie`, `pupil`, `specialist`, `expert`, `candidate`).
- **`compute_window(rating, tier, bounds)`**: Computes `[rating + min_offset, rating + max_offset]` clamped to `problem_rating_bounds` (`[2000, 3500]`), falling back to full bounds if completely outside.
- **`is_stagnant(...)` / `apply_stagnation(...)`**: Detects 30+ days with no positive rating gain and no accepted submissions, and lowers the window by `100` (`lower_window_by_100`).
- **`rank_focus_tags(stats, catalog_tags, focus_priority)`**: Ranks tags in strict priority order:
  1. `high_wa_rate` (`attempts >= 3`, `wa_rate >= 0.4`)
  2. `never_tried`
  3. `stale_tag` (`inactive_days >= 30`)
- **`select_problems(...)`**: Filters out solved, unrated, and `*special`-tagged problems; expands the rating window by `fallback_step` up to `max_expansions` when problems are scarce; returns up to `problems_per_suggestion` problems sorted in rising difficulty order with formatted URLs.

### 3. `src/candidates.py` — Candidate Filtering & Ranking
Selects eligible algorithms from `data/algorithms_catalog.json` (including Chinese OI / IOI National Training Team paper algorithms with `zh_name`, `origin: "chinese_paper"`, and `paper_ref` citations) before any LLM call.
- **`norm(s)`**: Normalizes algorithm names and aliases (lowercase, collapsed whitespace).
- **`suggested_keys(state, cooldown_days=90)`**: Computes the blocked set of canonical names and aliases:
  - Permanently blocks items with `status` in `{"learned", "skipped"}`.
  - Temporarily blocks items suggested within the last `cooldown_days` (default `90` days).
- **`candidates(catalog, state, lo, hi, cooldown_days=90, focus_tags=None, prioritize_paper_algorithms=False)`**: Removes blocked algorithms, checks level overlap (`level_min <= hi` and `level_max >= lo`), and ranks remaining candidates by paper/Chinese-origin priority (when `candidate_filter.prioritize_paper_algorithms` is enabled in `config/topic.json`), highest-priority weak-tag match, multi-tag overlap count, and proximity to `lo`.

### 4. `src/blogs.py` — Tavily Chinese Blog Research & HTML-to-Markdown Conversion
Retrieves clean learning material for each candidate algorithm.
- **`used_blog_ids(state)` & `used_blog_urls(state)`**: Extracts previously used Codeforces blog IDs and non-Codeforces blog URLs from state to prevent duplicates.
- **`html_to_markdown(html, base_url)`**: Uses `beautifulsoup4` to convert HTML into clean Markdown while preserving fenced code blocks (`<pre>`), inline code, headings, lists, normalized URLs, and Codeforces MathJax (`$$$...$$$` → `$...$`).
- **`search_chinese_blog_with_tavily(algo, cf_client, state, topic_cfg)`**: Queries Tavily Search API (`TAVILY_API_KEY`) using the algorithm's Chinese name (`zh_name`) + English name across prioritized Chinese CP domains (`oi-wiki.org` → `luogu.com.cn` → `zhuanlan.zhihu.com` → `cnblogs.com` → `blog.csdn.net`), ranking by domain priority and relevance score.
- **`discover_blog_for_algorithm(algo, cf_client, state, topic_cfg)`**:
  1. **Tavily Chinese CP blog research** (when `prioritize_chinese` and `tavily.enabled` are true and `TAVILY_API_KEY` is set).
  2. **Codeforces blogs** from `algo["blog_ids"]`, skipping used IDs (`skip_used_blogs`), enforcing `min_blog_rating` (`>= 20`), and preferring `tutorial`-tagged posts.
  3. **Trusted documentation fallback** (`oi-wiki.org`, `cp-algorithms.com`, `usaco.guide`, `wiki.vnoi.info`, etc.) when no suitable blog is found (`is_fallback_doc: True`).

### 5. `src/llm.py` — Multi-Model LLM Client, Writer & Rubric Judge
Implements the OpenAI-compatible client, Vietnamese content generation, and deterministic + LLM rubric verification.
- **`LLMClient` & `ProviderConfig`**:
  - Supports an automatic failover chain: **Groq free tier** (`qwen/qwen3.8-27b`) → **OpenRouter free tier** (`nvidia/nemotron-3-ultra-550b-a55b:free` → `nvidia/nemotron-3.5-lightning:free` → `baidu/ernie-5.5-flash-preview:free` → `google/gemma-4-31b-it:free` → `openrouter/free`) → **DeepSeek Platform** (optional, `deepseek-flash` → `deepseek-chat`).
  - Disables hidden OpenAI SDK retries (`max_retries=0`) so `429` rate limits immediately swap to the next model with per-provider cooldown tracking (`Retry-After` / `"try again in Xs"`), and `400`/`401`/`402`/`403`/`404`/`413` errors fail over immediately without wasting retries.
  - **`chat(...)`** and **`chat_json(..., schema=...)`**: Strips `<think>...</think>` reasoning blocks and Markdown fences, retries without `response_format` if a free endpoint rejects JSON mode, validates output with `jsonschema`, and retries once on malformed JSON.
- **Writer functions**:
  - **`chunk_text(text, max_chars=6000)`**: Splits long blogs cleanly without breaking fenced code blocks.
  - **`generate_reason(...)`**: Writes a data-backed Vietnamese explanation (`vì sao hợp với bạn`) citing exact metrics, the triggered focus rule, and `paper_ref` (paper title, author, year) when present.
  - **`translate_blog(...)`**: Translates Chinese or English blog chunks to Vietnamese while keeping code blocks, LaTeX, URLs, and standard CP algorithm names untouched, with author & original link attribution at the top.
  - **`summarize_blog(...)`**: Produces a ≤ 300-word Vietnamese summary with all 5 required sections (`Ý tưởng chính`, `Khi nào dùng`, `Độ phức tạp`, `Cách cài đặt (tóm tắt)`, `Lỗi thường gặp`).
- **Judge & Revision Loop**:
  - **`run_pre_checks(...)`**: Executes all **8 deterministic code pre-checks** from `config/rubric.json` (`in_catalog`, `no_duplicate`, `status_ok`, `level_overlap`, `problems_valid`, `problem_count`, `blog_url_valid` supporting Chinese blogs, Codeforces blogs, and trusted docs, plus `blog_content_retrieved`) before any LLM call.
  - **`compute_weighted_total(scores, rubric)` & `decide(...)`**: Computes `weighted_total` strictly in Python (`weighted_total_computed_by: "code"`), enforcing `accept_threshold >= 3.5` and `min_score_per_criterion >= 2`.
  - **`judge_suggestion(...)`**: Scores the 5 rubric criteria against `judge_output_schema` and overrides `weighted_total`/`decision` in Python.
  - **`write_and_judge_suggestion(...)`**: Runs pre-checks → Writer → Judge → Revise loop up to `max_retries_on_invalid: 2`, dropping and logging suggestions that still fail.

### 6. `src/report.py` — Report Rendering & Atomic State Persistence
Handles all filesystem outputs safely.
- **`save_blog_translation(...)`**: Writes full Vietnamese translations to `reports/codeforces/blogs/{blog_id}_vi.md`.
- **`render_daily_report(...)`**: Generates `reports/codeforces/{date}_{handle}.md` with progress summary, weak tags, accepted suggestions (Chinese name, **Nguồn gốc & Tài liệu tham khảo (Paper / References)**, reason, practice problems, Chinese/Codeforces blog metadata, Vietnamese summary, link to full translation), and dropped audit log.
- **`update_state_atomic(...)`**: Updates `state/suggested_algorithms.json` (including `blog_ids` and `blog_urls`) via a temp file + `os.replace()` so interrupted runs never corrupt state.

### 7. `src/db.py` — Optional PostgreSQL Persistence
Activated automatically whenever `DATABASE_URI` is set in `.env` or GitHub Secrets.
- **`TrackerDB.init_schema()`**: Auto-creates `tracker_runs`, `suggested_algorithms`, and `dropped_suggestions` tables with indexes (`CREATE TABLE IF NOT EXISTS`).
- **`TrackerDB.load_state(handle)` & `merge_states(file_state, db_state)`**: Merges Postgres history with JSON state (DB status updates like `learned`/`skipped` take precedence).
- **`TrackerDB.save_run(...)`**: Persists each run, accepted suggestions (JSONB problems/scores), and dropped audit records in a single atomic transaction.
- **`TrackerDB.update_algorithm_status(handle, canonical_name, status)`**: Helper to mark algorithms as `suggested`, `learned`, or `skipped`.

### 8. Entrypoints (`scripts/research_loop.py` & `main.py`)
- **[scripts/research_loop.py](scripts/research_loop.py)**: Primary self-contained entrypoint used in CI. Exposes the **`LLM_CONFIG`** block at the top of the file so you can edit models, timeouts, and retries directly in code without modifying `config/topic.json`. Resolves all paths relative to `PROJECT_ROOT` (zero-footprint).
- **[main.py](main.py)**: Equivalent root-level CLI entrypoint.
- **Supported CLI flags**:
  - `--config` / `--rubric`: Custom config paths
  - `--handle`: Override Codeforces handle
  - `--max-new N`: Override `max_new_per_run`
  - `--dry-run`: Run analysis, candidate/problem selection, blog discovery, and all 8 code pre-checks without LLM calls or state/DB writes
  - `--skip-state-write`: Run full pipeline without mutating `state/` or PostgreSQL
  - `--skip-db`: Skip PostgreSQL even if `DATABASE_URI` is set

### 9. `tests/` & `pytest.ini` — Offline Unit Test Suite
Fast (~0.10s), 100% offline `pytest` suite (17 tests) that gates GitHub Actions before any live run:
- **`tests/test_analysis.py`**: Verifies `solved_set`, `tag_stats`, `compute_window`, `resolve_band`, `lookback_metrics`, stagnation, `rank_focus_tags`, and `select_problems`.
- **`tests/test_candidates.py`**: Verifies alias deduplication, `cooldown_days`, `learned`/`skipped` filtering, level overlap, weak-tag ranking, and Chinese/paper algorithm prioritization.
- **`tests/test_judge.py`**: Verifies all 8 code pre-checks (including Chinese blog URLs), Python-computed weighted scoring, `< 2` criterion veto, mocked Writer → Judge → Revise loop, Qwen-first provider ordering, immediate `404`/`429` failover with cooldowns, and Tavily Chinese blog ranking.
- **`pytest.ini`**: Sets `pythonpath = .` and `testpaths = tests` so `pytest -v` resolves `src.*` imports reliably everywhere.

---

## Setup & Usage

### 1. Install Dependencies
```bash
.venv/bin/pip install -r requirements.txt
```

### 2. Configure `.env`
Copy `.env.example` to `.env` and add your API keys:
- **Groq (Primary — Qwen only):** https://console.groq.com/keys
- **OpenRouter (Fallback 1 — free tier):** https://openrouter.ai/keys
- **Tavily (Optional — Chinese CP blog research):** https://app.tavily.com/
- **DeepSeek Platform (Optional fallback 2):** https://platform.deepseek.com/

```env
# Primary: Groq Free Tier (Qwen only)
LLM_API_KEY=gsk_your_groq_key
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODELS=qwen/qwen3.8-27b

# Fallback 1: OpenRouter Free Tier (OPENROUTER_API_KEY or legacy LLM_FALLBACK_API_KEY)
OPENROUTER_API_KEY=sk-or-v1-your_openrouter_key
OPENROUTER_MODELS=nvidia/nemotron-3-ultra-550b-a55b:free,nvidia/nemotron-3.5-lightning:free,baidu/ernie-5.5-flash-preview:free,google/gemma-4-31b-it:free,openrouter/free

# Optional Fallback 2: DeepSeek Platform (V4.1 Flash)
# DEEPSEEK_API_KEY=sk-your_deepseek_key
# DEEPSEEK_BASE_URL=https://api.deepseek.com
# DEEPSEEK_MODELS=deepseek-flash,deepseek-chat

# Optional: Tavily Search API for Chinese CP blogs (OI-Wiki, Luogu, Zhihu, CNBlogs, CSDN)
# TAVILY_API_KEY=tvly-your_tavily_key

# Optional PostgreSQL persistence
# DATABASE_URI=postgresql://user:password@localhost:5432/autoloop
```

### 3. Run Tests & Pipeline
```bash
# Run offline unit tests
.venv/bin/pytest -v

# Safe dry-run (no LLM calls, no state/DB writes)
.venv/bin/python scripts/research_loop.py --dry-run --max-new 1

# Full run
.venv/bin/python scripts/research_loop.py
```

---

## GitHub Actions Automation

The workflow in [`.github/workflows/codeforces-tracker.yml`](.github/workflows/codeforces-tracker.yml) automatically:
1. Runs `pytest -v` on every `push` and `pull_request`.
2. Runs `python scripts/research_loop.py` on pushes to `main` (ignoring `reports/**`, `state/**`, `**.md`), manual `workflow_dispatch` (with a `dry_run` toggle), and daily at **08:00 Asia/Ho_Chi_Minh** (`0 1 * * *` UTC).
3. Caches `.cache/`, uploads `reports/` and `logs/` as workflow artifacts, and commits updated `state/suggested_algorithms.json` and `reports/` back to `main` with `[skip ci]`.

### Repository Setup Checklist
- **Settings → Secrets and variables → Actions → Secrets**:
  - `LLM_API_KEY` *(Groq key for Qwen)*
  - `OPENROUTER_API_KEY` *(or `LLM_FALLBACK_API_KEY` — OpenRouter key)*
  - `TAVILY_API_KEY` *(optional, for Chinese CP blog research)*
  - `DEEPSEEK_API_KEY` *(optional, for DeepSeek Platform fallback)*
  - `DATABASE_URI` *(optional, for cloud Postgres like Neon/Supabase)*
- **Settings → Actions → General → Workflow permissions**:
  - Enable **Read and write permissions**.
