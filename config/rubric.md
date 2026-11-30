# Judge Rubric — Codeforces Tracker

This rubric is used by the LLM judge to score each suggestion produced by the writer. It expands section 6 of `criteria.md`. The hard filters in `criteria.md` are checked first, by code. The rubric below only applies to suggestions that pass them.

A suggestion is one algorithm together with its reason, practice problems, blog, Vietnamese translation and Vietnamese summary.

---

## 1. How scoring works

1. **Hard filters first (code, not LLM).** If any fails, the suggestion is rejected and not scored.
2. **Score each criterion from 0 to 5** using the anchors in section 3.
3. **Weighted total** = sum of (score × weight). The result is on a 0–5 scale.
4. **Decision**
   - Total ≥ **3.5** and no criterion below **2** → **accept**.
   - Otherwise → **revise** (send feedback to the writer), up to `max_retries_on_invalid` (2) times.
   - Still failing after the retries → **drop** the suggestion and log the reason.

### Weights

| # | Criterion | Weight |
|---|---|---|
| A | Fit with the user's weaknesses | 30% |
| B | Difficulty fit | 20% |
| C | Blog quality | 20% |
| D | Translation and summary accuracy | 20% |
| E | Presentation | 10% |

### Score scale (applies to every criterion)

| Score | Meaning |
|---|---|
| 5 | Excellent. Fully meets the criterion, no issues |
| 4 | Good. Minor issues that do not affect usefulness |
| 3 | Acceptable. Noticeable gaps, still usable |
| 2 | Weak. Significant problems, needs revision |
| 1 | Poor. Mostly fails the criterion |
| 0 | Fails completely or contains fabricated content |

---

## 2. Pre-checks done by code

The judge receives these results as input and must not override them.

| Check | Pass condition |
|---|---|
| Catalog | Algorithm name exists in `data/algorithms_catalog.json` |
| Duplicate | No match with `state/suggested_algorithms.json` by name or aliases (cooldown rules respected) |
| Status | Not marked `learned` or `skipped` |
| Level overlap | Algorithm `level_min`–`level_max` overlaps the rating bounds (2000–3500) |
| Problems exist | Every problem is in the problemset, has a rating, has no `*special` tag, and is unsolved by the user |
| Problem count | At least `min_problems_per_suggestion` (1) problem |
| Blog URL | Matches `codeforces.com/blog/entry/{id}` and the blog was not used before |
| Blog content | Text was retrieved successfully |

Any failure → reject without scoring.

---

## 3. Criteria and anchors

### A. Fit with the user's weaknesses (30%)

What to look at: the stated reason, the tag statistics supplied (attempts, wrong-answer rate, last practice date) and the focus rule that triggered the choice.

| Score | Anchor |
|---|---|
| 5 | Reason cites exact figures from the data (tag, attempts, wrong-answer rate or days since last practice), names the matching focus rule, and the algorithm directly addresses that tag |
| 4 | Figures are correct and relevant, but the link between the tag and the algorithm is only partly explained |
| 3 | Reason is correct but vague (for example mentions the tag without figures) |
| 2 | Reason is generic or only loosely related to the user's weak tags |
| 1 | Reason does not match the data |
| 0 | Reason contains numbers that are not in the provided data |

Bonus signals (use to separate a 4 from a 5): covers more than one weak tag; is a prerequisite for other unlearned algorithms.

### B. Difficulty fit (20%)

What to look at: problem ratings against the window and the rating bounds, and the order of the problems.

| Score | Anchor |
|---|---|
| 5 | All problems inside the window, ratings rise gradually, and each problem clearly exercises the algorithm |
| 4 | All inside the window, minor issue with ordering or one problem only loosely tied to the algorithm |
| 3 | Window was expanded to find problems, or fewer than the target count, but still valid |
| 2 | Problems are valid but several do not exercise the algorithm, or the ratings jump unevenly |
| 1 | Most problems are weakly related to the algorithm |
| 0 | A problem lies outside the bounds or is already solved (should have been caught by code) |

### C. Blog quality (20%)

What to look at: the blog's relevance, depth and usefulness for learning.

| Score | Anchor |
|---|---|
| 5 | Dedicated tutorial on the algorithm: explains the idea, complexity, examples and code, and ideally lists practice problems |
| 4 | Clear and on topic, missing one of: examples, code or problems |
| 3 | On topic but shallow, or covers the algorithm as one part of a broader post |
| 2 | Only partly relevant, or heavily outdated |
| 1 | Barely mentions the algorithm |
| 0 | Unrelated to the algorithm |

If the fallback documentation was used instead of a blog, score this criterion by the same anchors, and cap the score at 4 unless the document is a dedicated, high-quality tutorial.

### D. Translation and summary accuracy (20%)

What to look at: compare the Vietnamese output with the original blog text.

| Score | Anchor |
|---|---|
| 5 | Meaning fully preserved, code, LaTeX and URLs untouched, terminology consistent, complexities and conditions exact, summary has all required sections and stays within 300 words |
| 4 | One or two small wording issues, no change of meaning |
| 3 | Some awkward phrasing or one section thin, still faithful |
| 2 | One factual deviation (for example a wrong complexity) or a missing summary section |
| 1 | Several deviations, or summary exceeds the length limit by a lot |
| 0 | Fabricated content, altered code or formulas, or missing attribution |

Checklist for the judge:
- [ ] Author name and original link are at the top of the translation
- [ ] Code blocks, LaTeX, URLs, algorithm names and variable names are unchanged
- [ ] Complexities, constants and boundary conditions match the source
- [ ] Summary contains: main idea, when to use, complexity, implementation (brief), common mistakes
- [ ] Sections the blog does not cover say "The blog does not mention this" instead of inventing content
- [ ] Summary is at most 300 words

Missing attribution or any fabricated content is an automatic 0 for this criterion.

### E. Presentation (10%)

| Score | Anchor |
|---|---|
| 5 | All required output items present, clean structure, links work, easy to scan |
| 4 | Complete, minor formatting issues |
| 3 | One optional item missing or layout cluttered |
| 2 | A required item missing (for example no blog link) |
| 1 | Hard to follow |
| 0 | Output unusable |

---

## 4. Judge output format

The judge must return only JSON:

```json
{
  "algorithm": "Segment Tree Beats",
  "scores": {
    "fit_with_weaknesses": 4,
    "difficulty_fit": 5,
    "blog_quality": 4,
    "translation_summary_accuracy": 5,
    "presentation": 4
  },
  "weighted_total": 4.4,
  "decision": "accept",
  "issues": [
    { "criterion": "fit_with_weaknesses", "note": "Reason does not state the wrong-answer rate." }
  ],
  "revision_instructions": []
}
```

Rules:
- `decision` is one of `accept`, `revise`, `drop`.
- `issues` lists every problem found, with the criterion it belongs to. Each note must point to concrete evidence (a quote or a value), not an opinion.
- `revision_instructions` is required when `decision` is `revise`. Each instruction must be specific and actionable.
- `weighted_total` is recomputed by code from `scores`. If it differs from the judge's value, the code's value is used.

---

## 5. Worked example

Scores: A = 4, B = 5, C = 4, D = 5, E = 4.

```
total = 4×0.30 + 5×0.20 + 4×0.20 + 5×0.20 + 4×0.10
      = 1.20 + 1.00 + 0.80 + 1.00 + 0.40
      = 4.40
```

4.40 ≥ 3.5 and no criterion below 2 → **accept**.

Counter-example: A = 5, B = 5, C = 4, D = 1, E = 4.

```
total = 1.50 + 1.00 + 0.80 + 0.20 + 0.40 = 3.90
```

The total is above 3.5, but D is below 2 → **revise** (the translation changed a complexity). The writer must fix the translation and resubmit.

---

## 6. Judge guidelines

- Judge only what is in front of you. Do not assume a blog or problem is good because it is well known.
- Quote or point to evidence for every score below 4.
- Do not reward length. A short, accurate summary scores higher than a long one with errors.
- Do not average away a serious problem: the "no criterion below 2" rule exists for this reason.
- Be consistent across runs. When unsure between two scores, pick the lower one and explain why.
- Never fix content yourself. Report issues and let the writer revise.

---

## 7. Tuning

Review the log of rejected and revised suggestions every few weeks. If many suggestions are rejected for the same reason, adjust the writer prompt first, then the thresholds. The threshold (3.5), the weights and the minimum score per criterion (2) are starting values and can be changed in one place here.