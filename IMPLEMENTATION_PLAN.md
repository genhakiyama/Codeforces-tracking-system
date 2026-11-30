# Implementation Plan — AutoLoopAndJudging (GitHub Actions Ready)

This plan outlines the next implementation steps to complete the **Codeforces Progress & Algorithm Suggestions** pipeline and run it automatically on GitHub Actions whenever you push a commit (plus optional daily scheduling).

---

## 1. Current Project Snapshot

| Component | Status | Notes |
| --- | --- | --- |
| `config/topic.json` | Done | Full tracker, adaptive window, blog translation/summary, cache, and output config |
| `config/rubric.json` & `config/rubric.md` | Done | 8 code pre-checks + 5 weighted LLM judge criteria (`accept` / `revise` / `drop`) |
| `data/algorithms_catalog.json` | Done | Algorithm catalog with aliases, tags, level bounds, and `blog_ids` |
| `state/suggested_algorithms.json` | Initialized | Tracks `handle`, `updated_at`, `last_band`, and `suggested` history |
| `src/cf_api.py` | Partial | Has `user_info`, `all_submissions`, `problemset`; missing `user_rating`, `blog_entry`, and `.cache/` support |
| `src/analysis.py` | Partial | Has `solved_set`, `tag_stats`, `compute_window`; missing focus rules, stagnation check, and problem picker |
| `src/candidates.py` | Partial | Basic dedupe + level overlap; missing `cooldown_days` and `status` (`learned`/`skipped`) checks |
| `src/llm.py` | Empty | Needs LLM client, writer (reason/translation/summary), and rubric judge loop |
| `main.py` | Empty | Needs CLI entrypoint and end-to-end orchestration |
| `requirement.txt` | Incomplete | Only lists `python-dotenv` and `beautifulsoup4` (missing `requests`, LLM SDK, `pytest`) |
| `.github/workflows/` | Missing | No GitHub Actions workflow yet |

---

## 2. Phase 1 — Dependencies & Configuration Hygiene

1. **Standardize Python dependencies**
   - Rename `requirement.txt` to `requirements.txt` (or keep both in sync) and include all runtime & test packages:
     - `requests`
     - `python-dotenv`
     - `beautifulsoup4`
     - `jsonschema` (already installed in `.venv` — useful to validate LLM judge JSON against `config/rubric.json`)
     - Chosen LLM SDK (e.g., `google-genai` or `openai`)
     - `pytest` (for CI unit tests)
2. **Add `.env.example`**
   - Document required environment variables (e.g., `LLM_API_KEY`, `LLM_MODEL`, optional `CF_HANDLE`) without committing secrets.
3. **Add `src/__init__.py`**
   - Ensure clean package imports (`from src.cf_api import CF`, etc.) across local runs, `pytest`, and GitHub Actions.

---

## 3. Phase 2 — Complete Core Pipeline Modules (`src/`)

### 3.1 `src/cf_api.py`
- Read `request_delay_seconds`, `timeout_seconds`, and `max_retries` from `config/topic.json`.
- Add `user_rating(handle)` (`user.rating`) to compute `rating_change` and detect stagnation (`no_progress_days: 30`).
- Add `blog_entry(blog_id)` (`blogEntry.view`) and HTML fetch/cleaning with `beautifulsoup4`.
- Implement local caching using `runtime.cache`:
  - Cache `problemset` in `.cache/problemset.json` with `problemset_ttl_hours: 24`.
  - Cache fetched blogs in `.cache/blogs/{blog_id}.json`.

### 3.2 `src/analysis.py`
- Compute lookback metrics (`lookback_hours: 48`): `new_submissions`, `accepted_count`, `wrong_answer_rate`, `avg_problem_rating`, `rating_change`.
- Implement adaptive band resolution (`bands` in `config/topic.json`) and stagnation adjustment (`lower_window_by_100` if no progress for 30 days).
- Implement `focus_priority` tag ranking:
  1. `high_wa_rate` (`min_attempts >= 3`, `wa_threshold >= 0.4`)
  2. `never_tried`
  3. `stale_tag` (`inactive_days >= 30`)
- Implement problem selection per algorithm:
  - Filter out solved problems (`exclude_solved`), unrated problems (`require_rating`), and `*special` tags (`exclude_tags`).
  - Expand difficulty window by `fallback_step` up to `max_expansions` if fewer than `problems_per_suggestion` problems match.

### 3.3 `src/candidates.py`
- Respect `cooldown_days: 90` when checking `state/suggested_algorithms.json`.
- Skip algorithms whose status is `learned` or `skipped` (`status_ok` pre-check).
- Rank remaining candidates by overlap with the top-priority weak tags from `src/analysis.py`.

### 3.4 `src/blogs.py` *(new module)*
- Discover candidate Codeforces blogs from `catalog.blog_ids` first, with fallback to trusted documentation domains (`cp-algorithms.com`, `usaco.guide`, `wiki.vnoi.info`, `codeforces.com`, `geeksforgeeks.org`).
- Filter out previously used blog IDs (`skip_used_blogs: true`) and check `min_blog_rating: 20`.
- Extract clean Markdown/text from HTML while preserving code blocks, LaTeX, and URLs.

### 3.5 `src/llm.py`
- Implement a thin LLM wrapper reading API credentials from environment variables (works with `.env` locally and GitHub Secrets in CI).
- Implement **Writer** functions:
  - Generate the data-backed Vietnamese explanation (`vì sao hợp với bạn`) citing exact tag metrics and triggered focus rule.
  - Translate blog content to Vietnamese in chunks (`chunk_chars: 6000`), preserving `code_blocks`, `latex`, `urls`, and `algorithm_names`, with author & original link header.
  - Generate Vietnamese summary (`<= 300` words) with all 5 required sections (`Ý tưởng chính`, `Khi nào dùng`, `Độ phức tạp`, `Cách cài đặt (tóm tắt)`, `Lỗi thường gặp`).
- Implement **Judge & Revision Loop** (`src/judge.py` or inside `src/llm.py`):
  - Run all **8 deterministic code pre-checks** from `config/rubric.json` before calling the LLM judge.
  - Score the 5 rubric criteria with the LLM, validate JSON output against `judge_output_schema`, and compute `weighted_total` in Python (`weighted_total_computed_by: "code"`).
  - Enforce decision rules: `accept` if `weighted_total >= 3.5` and all scores `>= 2`; otherwise `revise` up to `max_retries_on_invalid: 2`, then `drop` and log the reason.

### 3.6 `src/report.py` *(new module)*
- Save full Vietnamese blog translations to `reports/codeforces/blogs/{blog_id}_vi.md`.
- Render the daily Markdown report to `reports/codeforces/{date}_{handle}.md` with all items in `output_per_suggestion`.
- Atomically update `state/suggested_algorithms.json` (`updated_at`, `last_band`, appended `suggested` entries with `canonical_name`, `aliases`, `blog_ids`, `date`, `status`).

---

## 4. Phase 3 — CLI Entrypoint (`main.py`)

Implement `main.py` using `argparse` to tie every module together:

```bash
python main.py \
  --config config/topic.json \
  --rubric config/rubric.json \
  --max-new 2
```

Recommended CLI flags for CI/CD safety:
- `--dry-run`: Runs analysis, candidate selection, and code pre-checks without calling LLM APIs or mutating `state/`.
- `--max-new N`: Overrides `suggestion.max_new_per_run` (handy for smoke-testing with `1` suggestion on commit).
- `--skip-state-write`: Prevents modifying `state/suggested_algorithms.json` during PR checks.
- Structured logging to both stdout (visible in GitHub Actions logs) and `logs/codeforces_tracker.log`.

---

## 5. Phase 4 — Automated Tests (`tests/`)

Add a fast, offline `pytest` suite that runs on **every commit** before the live pipeline:

- `tests/test_analysis.py`: Tests `solved_set`, `tag_stats`, `compute_window` (including out-of-bounds fallback), stagnation adjustment, and `focus_priority`.
- `tests/test_candidates.py`: Tests alias deduplication, `cooldown_days`, and `learned`/`skipped` filtering.
- `tests/test_judge.py`: Tests all 8 code pre-checks, weighted total calculation, minimum-score veto (`< 2`), and `accept`/`revise`/`drop` transitions using mocked LLM responses.

---

## 6. Phase 5 — GitHub Actions Workflow

Create `.github/workflows/codeforces-tracker.yml` so the project runs automatically when you commit to GitHub.

### Key Design Decisions for GitHub Actions
1. **Prevent Infinite Commit Loops:** If the workflow commits generated `reports/` and `state/suggested_algorithms.json` back to the repo, ignore those paths in `on.push.paths-ignore` **and** include `[skip ci]` in the bot commit message.
2. **Separate Fast Tests from Live Runs:** Run `pytest` on every `push` and `pull_request`. Run the live tracker (`python main.py`) on pushes to `main`, manual triggers (`workflow_dispatch`), and optionally on the daily schedule (`0 1 * * *` UTC = `08:00` `Asia/Ho_Chi_Minh`).
3. **Secrets Management:** Store API keys in **GitHub Repository Settings → Secrets and variables → Actions** (never commit `.env`).
4. **Caching & Artifacts:**
   - Cache `.cache/` with `actions/cache@v4` so `problemset.json` and fetched blogs are reused across runs.
   - Upload `reports/` and `logs/` via `actions/upload-artifact@v4` so every commit run has downloadable reports.

### Starter Workflow (`.github/workflows/codeforces-tracker.yml`)

```yaml
name: Codeforces Tracker CI & Run

on:
  push:
    branches: [main]
    paths-ignore:
      - "reports/**"
      - "state/**"
      - "**.md"
  pull_request:
    branches: [main]
  workflow_dispatch:
    inputs:
      dry_run:
        description: "Run without LLM calls or state updates"
        required: false
        default: "false"
        type: boolean
  schedule:
    # 08:00 Asia/Ho_Chi_Minh (UTC+7)
    - cron: "0 1 * * *"

permissions:
  contents: write

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: "pip"
          cache-dependency-path: "requirements.txt"

      - name: Install dependencies
        run: |
          python -m pip install --upgrade pip
          pip install -r requirements.txt

      - name: Run unit tests
        run: pytest -v

  run-tracker:
    needs: test
    if: github.event_name != 'pull_request'
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: "pip"
          cache-dependency-path: "requirements.txt"

      - name: Install dependencies
        run: |
          python -m pip install --upgrade pip
          pip install -r requirements.txt

      - name: Restore API cache
        uses: actions/cache@v4
        with:
          path: .cache
          key: cf-cache-${{ github.run_id }}
          restore-keys: |
            cf-cache-

      - name: Run tracker pipeline
        env:
          LLM_API_KEY: ${{ secrets.LLM_API_KEY }}
          LLM_MODEL: ${{ vars.LLM_MODEL }}
        run: |
          if [ "${{ inputs.dry_run }}" = "true" ]; then
            python main.py --dry-run
          else
            python main.py
          fi

      - name: Upload reports and logs
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: tracker-output-${{ github.run_number }}
          path: |
            reports/
            logs/

      - name: Commit updated state and reports
        if: inputs.dry_run != true
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "github-actions[bot]@users.noreply.github.com"
          git add state/suggested_algorithms.json reports/
          if ! git diff --cached --quiet; then
            git commit -m "chore(tracker): update reports and state [skip ci]"
            git push
          fi
```

### GitHub Repository Setup Checklist
- [ ] Add `LLM_API_KEY` (e.g., Gemini or OpenAI key) under **Settings → Secrets and variables → Actions → Secrets**.
- [ ] (Optional) Add `LLM_MODEL` under **Actions → Variables** if you want to switch models without editing code.
- [ ] Ensure **Settings → Actions → General → Workflow permissions** allows **Read and write permissions** (needed to commit `state/` and `reports/`).

---

## 7. Suggested Execution Order

1. **Step 1:** Update `requirements.txt`, add `.env.example` and `src/__init__.py`.
2. **Step 2:** Finish `src/cf_api.py`, `src/analysis.py`, and `src/candidates.py` + write unit tests in `tests/`.
3. **Step 3:** Implement `src/blogs.py`, `src/llm.py` (writer + rubric judge loop), and `src/report.py`.
4. **Step 4:** Wire everything together in `main.py` and verify locally with `python main.py --dry-run` and a full run.
5. **Step 5:** Add `.github/workflows/codeforces-tracker.yml`, configure GitHub Secrets, push a commit, and verify the workflow run in the GitHub **Actions** tab.
