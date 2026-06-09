# DECISIONS

This implementation is intentionally conservative. The grading rubric says contamination is worse than coverage, so the system prefers to miss a borderline candidate rather than surface the wrong person.

## 1) Same-name collisions
**Problem:** common names can refer to many different researchers.

**Choice:** do not trust name text alone. An author is only promoted when the author record and evidence works stay consistent with the target country and research area.

**Guardrail in code:** a candidate must survive a country filter and an evidence-consistency filter before it can reach the shortlist.

**Effect:** avoids surfacing a random person with a matching name but unrelated work.

## 2) Career-stage errors
**Problem:** PhD students and postdocs show up in publication databases and can look productive, but they are not supervisors.

**Choice:** use a PI-likeness heuristic based on publication history and institutional affiliation rather than raw author presence.

**Guardrail in code:** reject authors with too little publication history, weak institutional signals, or stale/ambiguous records.

**Trade-off:** some newer faculty may be missed, but the shortlist stays safer.

## 3) Wrong-domain leakage
**Problem:** keyword overlap alone can be misleading.

**Choice:** require multi-signal agreement. The system checks:
- search term overlap,
- evidence title similarity,
- author-level publication history,
- institutional country match.

**Example of what this blocks:** a paper title that contains the student’s keyword but sits in a completely different discipline.

**Trade-off:** coverage drops a bit, but mentor-eye quality improves.

## 4) Eligibility filters in ads
**Problem:** many PhD ads exclude some applicants, and surfacing ineligible ads is harmful.

**Choice:** the base implementation treats program links as secondary and only extracts public pages when available. It does not guess eligibility from thin snippets.

**Extension point:** add a dedicated vacancy parser that looks for phrases like `UK only`, `EU residents`, `home fees`, `visa sponsorship`, `citizenship required`, and stores them in a structured `eligibility` object.

## 5) Feedback loop
**Problem:** the system should improve when downstream outcomes arrive.

**Choice:** `update-feedback` converts outcomes into priors per supervisor, institution, and area.

**Signal mapping:**
- `ADMIT`, `INTERVIEW`, `POSITIVE_REPLY` increase priors
- `WRONG_PERSON`, `NOT_RECRUITING`, `BOUNCE` decrease priors

**How it helps:** future rankings can nudge known-good supervisors upward and demote repeated failures.

## 6) Coverage vs contamination
**Problem:** the rubric prefers 60 good entries over 150 noisy ones.

**Choice:** the shortlist builder stops at a conservative threshold and then allocates across areas. It is better to give 55 defensible names than 120 shaky ones.

**Net effect:** safer top-30 audit and fewer clear wrong-person entries.

## 7) Latency
**Problem:** the target is under 15 minutes per shortlist.

**Choice:** cache every API response locally, batch candidate gathering by area, and reuse work evidence already seen during retrieval.

**Trade-off:** first run is slower than a pure local database, but repeatable and much faster on reruns.

## 8) Personalization
**Problem:** `why_match` cannot be generic praise.

**Choice:** generate `why_match` from actual paper titles and shared keywords from the student profile.

**Rule:** every blurb must name a specific paper or project theme from the PI side.

