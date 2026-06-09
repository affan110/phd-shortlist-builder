# Output JSON schema

Top-level object:

```json
{
  "student_id": "string",
  "generated_at": "ISO-8601 timestamp",
  "target_countries": ["string"],
  "target_intake": {
    "semester": "string",
    "year": 2026
  },
  "summary": {
    "requested_areas": ["string"],
    "recommendation_count": 0,
    "country_coverage_ok": true
  },
  "shortlist": [
    {
      "rank": 1,
      "supervisor_id": "openalex:...",
      "name": "string",
      "institution": "string",
      "country": "GB",
      "contact_email": null,
      "research_focus": ["string"],
      "area": "string",
      "tier": "target",
      "scores": {
        "overall": 0.0,
        "relevance": 0.0,
        "seniority": 0.0,
        "evidence": 0.0,
        "feedback_prior": 0.0
      },
      "evidence": [
        {
          "kind": "paper",
          "title": "string",
          "url": "https://...",
          "year": 2024,
          "match_reason": "string"
        }
      ],
      "why_match": "string",
      "linked_phd_programs": [
        {
          "name": "string",
          "url": "https://...",
          "source": "institution_homepage"
        }
      ]
    }
  ]
}
```

## Field notes

- `contact_email` is nullable and is only filled when discovered from public sources.
- `tier` is one of `reach`, `target`, `safety`.
- `evidence` should include papers or grants; this implementation uses papers by default.
- `linked_phd_programs` may contain institution doctoral/program pages or, if not discoverable, the institution homepage as a fallback.
