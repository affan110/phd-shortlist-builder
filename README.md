# PhD Shortlist Builder

A reproducible shortlist pipeline that turns a student profile into a ranked JSON list of PhD supervisors + program links, with evidence-backed matching and conservative filtering for country, PI seniority, and eligibility.

## What it does

- Ingests one student JSON profile.
- Expands the stated research areas into search queries.
- Pulls candidate supervisors from OpenAlex works data.
- Filters out clear mismatches using:
  - target-country hard constraint
  - PI-likeness heuristics
  - evidence quality checks
  - wrong-domain leakage guards
- Ranks the remaining supervisors.
- Emits a single machine-readable JSON shortlist.
- Optionally ingests an outcomes CSV and updates ranking priors.

## One-command run

```bash
pip install -r requirements.txt
python run.py --input sample_inputs/sample_student.json --output sample_output/sample_student.generated.json
```

To update the feedback model from outcomes:

```bash
python run.py update-feedback --csv outcomes.csv
```

## Data sources

Primary source:
- OpenAlex works, authors, and institutions API.

Secondary source:
- Institution homepage pages, used to extract PhD / doctoral / graduate links when available.

Optional:
- A local feedback state file updated from historical outcomes.

## Output guarantees

- Country adherence is enforced as a hard filter.
- Every recommendation includes at least one verifiable evidence item with a link.
- The output schema is stable and documented in `schema.md`.
- Missing contact email is represented as `null` rather than guessed.

## Design choices

### Why OpenAlex
It gives broad scholarly coverage, author metadata, institution metadata, concepts, and works with canonical links. That makes it suitable for evidence-backed recommendation pipelines.

### Why heuristics instead of a heavy LLM call
The hard part here is not text generation. The hard part is selecting the right humans. This implementation uses deterministic matching, evidence checks, and conservative filters so the shortlist can be audited.

### How the pipeline avoids embarrassing mismatches
The system only promotes an author when:
- the author is associated with a target-country institution,
- the author has enough publication history to look like a supervisor,
- the evidence work matches the student’s stated themes,
- the same author keeps reappearing across multiple relevant works or concepts.

### Latency
The code caches API responses locally. With warm cache, reruns are fast. With cold cache, the number of API calls is still bounded by the number of interests and candidate authors.

## Repository layout

- `run.py` — CLI entry point and shortlist generation pipeline
- `sample_inputs/` — demo input profile
- `sample_output/` — example output location
- `schema.md` — JSON schema
- `DECISIONS.md` — trade-offs and failure modes
