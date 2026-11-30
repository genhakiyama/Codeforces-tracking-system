# Algorithm Suggestion Criteria — Codeforces Tracker

This document is the rule set that the code and the LLM (writer/judge) must follow when choosing algorithms, blogs and practice problems, and when translating and summarizing. The numbers come from `config.json`; if the config changes, update them here.

Conventions: **[REQUIRED]** is a hard filter (a candidate that fails it is dropped). **[PREFERRED]** is a bonus used when ranking.

---

## 1. Choosing an algorithm

### 1.1 Hard filters
- **[REQUIRED]** The algorithm must exist in `data/algorithms_catalog.json`. The LLM must not invent algorithms outside the list.
- **[REQUIRED]** It must not duplicate anything in `state/suggested_algorithms.json`, matched against `name` and all `aliases` (case-insensitive). This check is done by **code**, not by the LLM.
- **[REQUIRED]** An already-suggested item may be suggested again only after `cooldown_days` (90) **and** only if the related tags still show a high wrong-answer rate.
- **[REQUIRED]** Items with `status` of `learned` or `skipped` must not be suggested again.
- **[REQUIRED]** The algorithm's `level_min`–`level_max` range must overlap the problem rating range in use (`problem_rating_bounds`: 2000–3500).
- **[REQUIRED]** At least `min_problems_per_suggestion` (1) unsolved problem must be found. Otherwise drop this algorithm and pick another.

### 1.2 Priority order (from `focus_priority`)
1. **Tags with a high wrong-answer rate.** At least 3 attempts and a wrong-answer rate of 40% or more. Verdicts `COMPILATION_ERROR`, `SKIPPED`, `TESTING` and `CHALLENGED` are excluded from the rate.
2. **Tags never tried.** No submissions on that tag at all.
3. **Stale tags.** No submissions on that tag in the last 30 days.

### 1.3 Bonuses
- **[PREFERRED]** The algorithm covers several weak tags at once.
- **[PREFERRED]** The algorithm is a prerequisite for others the user also hasn't learned (for example, Lazy Propagation before Segment Tree Beats).
- **[PREFERRED]** A good tutorial blog is available (see section 2).

### 1.4 Quantity
- At most `max_new_per_run` (2) algorithms per run. If fewer valid candidates exist, return fewer. Do **not** fill the gap with an item that fails a hard filter.

### 1.5 Reason for the suggestion
- Must be based on the concrete data provided (which tag, wrong-answer rate, number of attempts, last practice date). No generic reasons and no invented numbers.

---

## 2. Choosing a Codeforces blog

### 2.1 Hard filters
- **[REQUIRED]** The URL matches `codeforces.com/blog/entry/{id}`.
- **[REQUIRED]** The blog is actually about the chosen algorithm, not just a passing mention. The LLM judge must confirm this.
- **[REQUIRED]** The blog has not been used for another algorithm (`skip_used_blogs`).
- **[REQUIRED]** The text content can be retrieved (via the API or by fetching the page). If not, try the next candidate.

### 2.2 Ranking
- **[PREFERRED]** Has the `tutorial` tag.
- **[PREFERRED]** High blog score (`min_blog_rating` is currently 20, a placeholder to be tuned against real data).
- **[PREFERRED]** Explains the idea, complexity, examples and code, rather than only listing tricks.
- **[PREFERRED]** Includes a list of practice problems.
- **[PREFERRED]** Not outdated compared with current practice (check the comments if needed).

### 2.3 Fallback
- If no blog passes, use `trusted_doc_domains` (cp-algorithms.com, usaco.guide, wiki.vnoi.info, codeforces.com, geeksforgeeks.org) and state in the report that no suitable blog was found.
- Use at most `max_blogs_per_suggestion` (1) blog per algorithm.

---

## 3. Choosing practice problems

### 3.1 Hard filters
- **[REQUIRED]** The problem has a `rating`. Drop unrated problems.
- **[REQUIRED]** It does not have the `*special` tag.
- **[REQUIRED]** The user has not solved it (`exclude_solved`).
- **[REQUIRED]** Its rating lies within the difficulty window: `[user rating + min_offset, user rating + max_offset]` of the active tier, then clamped to `problem_rating_bounds` (2000–3500). If the window falls outside the bounds, use the bounds directly (`on_window_outside_bounds: use_bounds`).
- **[REQUIRED]** It has at least one tag related to the suggested algorithm.

### 3.2 Expanding when there are too few problems
- If fewer than `problems_per_suggestion` (3) are found, widen the window by `fallback_step` (100) each time, up to `max_expansions` (2) times, never beyond the rating bounds.
- If there are still fewer than `min_problems_per_suggestion` (1) after expanding, drop the algorithm.

### 3.3 Ranking
- **[PREFERRED]** More solvers (a well-tested, clearly stated problem).
- **[PREFERRED]** Ratings that rise gradually across the set (easy to hard), so there is a learning path.
- **[PREFERRED]** Problems the user attempted but did not solve may be kept if `exclude_attempted_unsolved` is `false`.

---

## 4. Translation criteria (output language: Vietnamese)

- **[REQUIRED]** Keep unchanged: code blocks, LaTeX formulas, URLs, algorithm names, variable names, problem names.
- **[REQUIRED]** Do not add, remove or alter the author's meaning. Do not mistranslate numbers, complexities or boundary conditions.
- **[REQUIRED]** State the author's name and the original blog link at the top of the translation.
- **[REQUIRED]** Translate chunk by chunk, but keep the style consistent and the terminology uniform across chunks.
- **[PREFERRED]** Keep technical terms in English with a Vietnamese explanation at first use (for example: *lazy propagation (cập nhật lười)*).
- **[PREFERRED]** Natural phrasing rather than word-for-word translation.
- The translation is for personal study. Do not publish it publicly without the author's consent.

---

## 5. Summary criteria (output language: Vietnamese)

- At most **300 words**.
- **[REQUIRED]** Contains all sections: main idea, when to use it, complexity, implementation (brief), common mistakes. (The Vietnamese section titles are defined in `config.json`.)
- **[REQUIRED]** Uses only information from the blog (or the fallback document). If the blog does not cover a section, write "The blog does not mention this" instead of inventing content.
- **[REQUIRED]** Complexity is stated exactly as in the blog, with its unit (for example, O(log n) per query).
- **[PREFERRED]** Includes a small example or a recognition cue ("when you see this pattern, think of...").
- **[PREFERRED]** Concise enough to read in a few minutes.

---

## 6. LLM judge rubric

The judge scores each suggestion from 0 to 5 on each criterion, then computes a weighted total.

| Criterion | Weight | Description |
|---|---|---|
| Fit with the user's weaknesses | 30% | Reasoning is based on real data and the correct weak tags |
| Difficulty fit | 20% | Problems are inside the window and form an easy-to-hard path |
| Blog quality | 20% | On topic, clear explanation, includes examples |
| Translation and summary accuracy | 20% | No deviation from the original |
| Presentation | 10% | Clear, complete sections, working links |

**Decision rules**
- Violating any **[REQUIRED]** rule means rejection, regardless of score.
- A total of 3.5/5 or higher is accepted. Below that, the writer must redo it.
- At most `max_retries_on_invalid` retries. If it still fails, drop that suggestion and log the reason.

**The judge must verify with code, not only by reading**
1. The algorithm name exists in the catalog.
2. It does not duplicate the state (by name and aliases).
3. Every problem exists in the problemset, has a rating, and has not been solved by the user.
4. The blog URL has the correct format and the blog has not been used before.

---

## 7. Recording after each run

Once a suggestion is accepted, update `state/suggested_algorithms.json`:

```json
{
  "canonical_name": "Segment Tree Beats",
  "aliases": ["segment tree beats", "ji driver segment tree"],
  "first_suggested": "2026-12-01",
  "times_suggested": 1,
  "status": "suggested",
  "blog_ids": [123456],
  "problem_ids": ["1234A", "1235C", "1236D"]
}
```

- `status` takes one of: `suggested`, `learned`, `skipped`.
- Log every rejected candidate with its reason, so the criteria can be tuned later.