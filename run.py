#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
from collections import defaultdict, Counter
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://api.openalex.org"
CACHE_DIR = Path(".cache")
STATE_PATH = Path("state/feedback_state.json")
USER_AGENT = os.getenv("OPENALEX_MAILTO", "phd-shortlist-builder/1.0")

COMMON_STOPWORDS = {
    "the","and","or","for","with","to","a","an","of","in","on","by","from","using",
    "based","study","analysis","learning","research","project","system","model","models"
}

OUTCOME_WEIGHTS = {
    "ADMIT": 1.00,
    "INTERVIEW": 0.70,
    "POSITIVE_REPLY": 0.45,
    "NO_REPLY": 0.00,
    "OUT_OF_OFFICE": -0.05,
    "REJECT": -0.45,
    "BOUNCE": -0.65,
    "WRONG_PERSON": -1.00,
    "NOT_RECRUITING": -0.80,
}

def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")

def norm_text(text: str) -> str:
    text = (text or "").lower()
    text = re.sub(r"[^a-z0-9\s\-]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text

def token_set(text: str) -> set[str]:
    toks = [t for t in norm_text(text).split() if len(t) > 2 and t not in COMMON_STOPWORDS]
    return set(toks)

def stable_hash(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]

def cache_get(kind: str, key: str) -> Optional[dict]:
    path = CACHE_DIR / kind / f"{stable_hash(key)}.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None

def cache_set(kind: str, key: str, data: dict) -> None:
    d = CACHE_DIR / kind
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{stable_hash(key)}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def http_get_json(url: str, params: Optional[dict] = None, timeout: int = 30, kind: str = "http") -> dict:
    params = params or {}
    cache_key = f"{url}|{json.dumps(params, sort_keys=True, ensure_ascii=False)}"
    cached = cache_get(kind, cache_key)
    if cached is not None:
        return cached
    headers = {"User-Agent": USER_AGENT}
    for attempt in range(4):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=timeout)
            if r.status_code == 429:
                time.sleep(1.5 * (attempt + 1))
                continue
            r.raise_for_status()
            data = r.json()
            cache_set(kind, cache_key, data)
            return data
        except Exception:
            if attempt == 3:
                raise
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"Failed request: {url}")

def http_get_text(url: str, timeout: int = 20) -> str:
    headers = {"User-Agent": USER_AGENT}
    r = requests.get(url, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r.text

def openalex_search_works(query: str, per_page: int = 25, page: int = 1) -> dict:
    params = {
        "search": query,
        "per-page": per_page,
        "page": page,
        "select": ",".join([
            "id","display_name","publication_year","cited_by_count","doi","primary_location",
            "authorships","concepts","abstract_inverted_index","open_access"
        ]),
    }
    return http_get_json(f"{BASE_URL}/works", params=params, kind="openalex_works")

def openalex_get_author(author_id: str) -> dict:
    author_id = author_id.replace("https://openalex.org/", "")
    return http_get_json(f"{BASE_URL}/authors/{author_id}", kind="openalex_author")

def openalex_get_institution(inst_id: str) -> dict:
    inst_id = inst_id.replace("https://openalex.org/", "")
    return http_get_json(f"{BASE_URL}/institutions/{inst_id}", kind="openalex_institution")

def openalex_works_by_author(author_id: str, per_page: int = 25, page: int = 1) -> dict:
    author_id = author_id.replace("https://openalex.org/", "")
    params = {
        "filter": f"author.id:{author_id}",
        "per-page": per_page,
        "page": page,
        "select": ",".join([
            "id","display_name","publication_year","cited_by_count","doi","primary_location",
            "authorships","concepts","abstract_inverted_index","open_access"
        ]),
    }
    return http_get_json(f"{BASE_URL}/works", params=params, kind="openalex_author_works")

def extract_abstract(work: dict) -> str:
    idx = work.get("abstract_inverted_index") or {}
    if not idx:
        return ""
    positions = []
    for word, pos_list in idx.items():
        for pos in pos_list:
            positions.append((pos, word))
    return " ".join(w for _, w in sorted(positions))

def evidence_url(work: dict) -> str:
    doi = work.get("doi")
    if doi:
        return doi if doi.startswith("http") else f"https://doi.org/{doi.replace('https://doi.org/','')}"
    loc = work.get("primary_location") or {}
    return loc.get("landing_page_url") or work.get("id") or ""

def get_primary_country_from_work_authorship(work: dict) -> List[Tuple[str, str, str, str, str, str]]:
    out = []
    for auth in work.get("authorships") or []:
        author = auth.get("author") or {}
        author_id = author.get("id")
        name = author.get("display_name") or ""
        for inst in auth.get("institutions") or []:
            cc = (inst.get("country_code") or "").upper()
            if author_id and cc:
                out.append((
                    author_id,
                    name,
                    cc,
                    inst.get("display_name") or "",
                    inst.get("id") or "",
                    inst.get("homepage_url") or "",
                ))
    return out

def normalize_country_codes(targets: List[str]) -> List[str]:
    return [t.strip().upper() for t in targets if t and t.strip()]

def student_text_blob(student: dict) -> str:
    parts = []
    for key in ["skills", "projects", "publications", "research_interests"]:
        val = student.get(key) or []
        if isinstance(val, list):
            parts.extend(map(str, val))
    parts.append(str(student.get("intro_call_summary") or ""))
    parts.append(str(student.get("raw_resume_text") or ""))
    for e in student.get("education_history") or []:
        parts.extend([str(e.get("thesis") or ""), str(e.get("institution") or ""), str(e.get("degree") or "")])
    return " ".join(parts)

def build_queries(student: dict) -> List[Tuple[str, str]]:
    areas = [s.strip() for s in student.get("research_interests") or [] if str(s).strip()]
    blob = student_text_blob(student)
    extra = []
    # crude expansion from student profile text
    tokens = list(token_set(blob))
    interesting = [t for t in tokens if t not in COMMON_STOPWORDS]
    for t in interesting[:20]:
        if t not in areas:
            extra.append(t)
    queries = []
    for a in areas:
        queries.append((a, a))
    # add fused queries to increase recall without too much noise
    for a in areas:
        for t in extra[:3]:
            q = f"{a} {t}"
            queries.append((a, q))
    # de-dup
    seen = set()
    uniq = []
    for area, q in queries:
        key = (area.lower(), q.lower())
        if key not in seen:
            seen.add(key)
            uniq.append((area, q))
    return uniq

def concept_keywords(work: dict) -> set[str]:
    kws = set()
    for c in work.get("concepts") or []:
        name = c.get("display_name") or ""
        kws |= token_set(name)
    kws |= token_set(work.get("display_name") or "")
    kws |= token_set(extract_abstract(work))
    return kws

def text_similarity(a: str, b: str) -> float:
    sa, sb = token_set(a), token_set(b)
    if not sa or not sb:
        return 0.0
    inter = len(sa & sb)
    denom = math.sqrt(len(sa) * len(sb))
    return inter / denom if denom else 0.0

def is_probable_pi(author: dict, target_countries: set[str]) -> bool:
    works_count = int(author.get("works_count") or 0)
    if works_count < 12:
        return False
    inst = author.get("last_known_institution") or {}
    cc = (inst.get("country_code") or "").upper()
    if cc and cc not in target_countries:
        return False
    # if the author has a strong institutional signal and enough output, keep them
    return True

def get_author_country(author: dict) -> str:
    inst = author.get("last_known_institution") or {}
    return (inst.get("country_code") or "").upper()

def get_author_institution(author: dict) -> dict:
    return author.get("last_known_institution") or {}

def score_candidate(area: str, q: str, author: dict, evidence_works: list[dict], feedback_state: dict) -> Tuple[float, dict]:
    works_count = int(author.get("works_count") or 0)
    cited = int(author.get("cited_by_count") or 0)
    country = get_author_country(author)
    inst = get_author_institution(author)
    inst_score = 0.2 if inst else 0.0
    recent_bonus = 0.0
    years = [w.get("publication_year") for w in evidence_works if w.get("publication_year")]
    if years:
        recent_year = max(years)
        recent_bonus = max(0.0, 1.0 - max(0, 2026 - int(recent_year)) / 10.0)

    relevance_scores = []
    query_blob = f"{area} {q}"
    for w in evidence_works:
        title = w.get("display_name") or ""
        abs_text = extract_abstract(w)
        relevance_scores.append(max(text_similarity(query_blob, title), text_similarity(query_blob, abs_text)))
    relevance = max(relevance_scores) if relevance_scores else 0.0

    evidence_quality = min(1.0, math.log1p(cited) / 8.0) if cited else 0.0
    seniority = min(1.0, math.log1p(works_count) / 6.0)
    feedback = float(feedback_state.get("supervisors", {}).get(author.get("id"), {}).get("prior", 0.0))
    institution_prior = float(feedback_state.get("institutions", {}).get(inst.get("id"), {}).get("prior", 0.0)) if inst else 0.0
    area_prior = float(feedback_state.get("areas", {}).get(area.lower(), {}).get("prior", 0.0))

    overall = (
        0.36 * relevance +
        0.26 * seniority +
        0.14 * evidence_quality +
        0.08 * recent_bonus +
        0.06 * inst_score +
        0.06 * feedback +
        0.04 * institution_prior +
        0.04 * area_prior
    )
    detail = {
        "relevance": round(relevance, 4),
        "seniority": round(seniority, 4),
        "evidence": round(evidence_quality, 4),
        "recent": round(recent_bonus, 4),
        "feedback_prior": round(feedback, 4),
        "institution_prior": round(institution_prior, 4),
        "area_prior": round(area_prior, 4),
        "country": country,
    }
    return round(overall, 4), detail

def top_keywords_from_profile(student: dict, n: int = 8) -> List[str]:
    blob = student_text_blob(student)
    toks = [t for t in token_set(blob) if t not in COMMON_STOPWORDS]
    counts = Counter(toks)
    out = [t for t, _ in counts.most_common(n)]
    return out

def build_why_match(student: dict, area: str, author_name: str, evidence: list[dict], profile_terms: list[str]) -> str:
    if evidence:
        top = evidence[0]
        title = top.get("title") or "their recent work"
        match_bits = []
        title_tokens = token_set(title)
        for t in profile_terms[:5]:
            if t in title_tokens:
                match_bits.append(t)
        match_phrase = ", ".join(match_bits[:3]) if match_bits else area
        return (
            f"{author_name}'s paper '{title}' aligns with your focus on {area}; "
            f"it connects well to your background in {match_phrase}. "
            f"This makes the outreach specific rather than generic."
        )
    return f"{author_name} has a publication record that maps to your stated interest in {area}."

def extract_program_links(institution: dict) -> list[dict]:
    homepage = institution.get("homepage_url")
    if not homepage:
        return []
    links = []
    try:
        html = http_get_text(homepage, timeout=15)
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            text = (a.get_text(" ", strip=True) or "").lower()
            href = a["href"].strip()
            joined = f"{text} {href.lower()}"
            if any(k in joined for k in ["phd", "doctoral", "doctorate", "graduate research", "postgraduate research", "research degree"]):
                if href.startswith("/"):
                    base = re.match(r"^(https?://[^/]+)", homepage)
                    href = (base.group(1) if base else homepage.rstrip("/")) + href
                if href.startswith("http"):
                    links.append({"name": text[:80] or f"{institution.get('display_name')} doctoral page", "url": href, "source": "institution_homepage"})
            if len(links) >= 3:
                break
    except Exception:
        pass
    if not links:
        links.append({"name": f"{institution.get('display_name')} homepage", "url": homepage, "source": "institution_homepage"})
    # dedupe
    seen = set()
    deduped = []
    for x in links:
        if x["url"] not in seen:
            seen.add(x["url"])
            deduped.append(x)
    return deduped[:3]

def load_feedback_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"supervisors": {}, "institutions": {}, "areas": {}}

def save_feedback_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

def update_feedback(csv_path: str) -> None:
    import csv as csvmod
    state = load_feedback_state()
    rows = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        for row in csvmod.DictReader(f):
            rows.append(row)

    def bump(bucket: dict, key: str, val: float):
        obj = bucket.setdefault(key, {"prior": 0.0, "n": 0})
        obj["prior"] = max(-1.0, min(1.0, obj["prior"] * 0.85 + val * 0.15))
        obj["n"] += 1

    for r in rows:
        outcome = (r.get("outcome") or "").strip().upper()
        score = OUTCOME_WEIGHTS.get(outcome, 0.0)
        sup = r.get("supervisor_id") or ""
        inst = r.get("institution") or ""
        area = (r.get("area") or "").strip().lower()
        if sup:
            bump(state["supervisors"], sup, score)
        if inst:
            bump(state["institutions"], inst, score * 0.75)
        if area:
            bump(state["areas"], area, score * 0.85)

    save_feedback_state(state)
    print(f"Updated feedback state from {len(rows)} rows -> {STATE_PATH}")

def dedupe_by_author(cands: dict) -> dict:
    out = {}
    for aid, obj in cands.items():
        if aid not in out:
            out[aid] = obj
        else:
            out[aid]["evidence"].extend(obj["evidence"])
            out[aid]["areas"].update(obj["areas"])
    return out

def shortlist(student: dict, max_recs: int = 120) -> dict:
    target_countries = set(normalize_country_codes(student.get("target_countries") or []))
    if not target_countries:
        raise ValueError("target_countries cannot be empty")

    feedback_state = load_feedback_state()
    profile_terms = top_keywords_from_profile(student, n=10)
    queries = build_queries(student)
    area_to_candidates: dict[str, dict] = defaultdict(dict)

    # 1) retrieve candidate works
    for area, q in queries:
        for page in range(1, 3):
            try:
                resp = openalex_search_works(q, per_page=25, page=page)
            except Exception:
                continue
            works = resp.get("results") or []
            if not works:
                break
            for work in works:
                work_countries = get_primary_country_from_work_authorship(work)
                if not work_countries:
                    continue
                for author_id, author_name, cc, inst_name, inst_id, inst_url in work_countries:
                    if cc not in target_countries:
                        continue
                    rec = area_to_candidates[area].setdefault(author_id, {
                        "author_id": author_id,
                        "author_name": author_name,
                        "areas": set(),
                        "evidence": [],
                        "author_country": cc,
                        "inferred_institution": {
                            "country_code": cc,
                            "display_name": inst_name,
                            "id": inst_id,
                            "homepage_url": inst_url,
                        },
                    })
                    rec["areas"].add(area)
                    rec["evidence"].append(work)
                    if not rec.get("author_country"):
                        rec["author_country"] = cc
                    if not rec.get("inferred_institution"):
                        rec["inferred_institution"] = {
                            "country_code": cc,
                            "display_name": inst_name,
                            "id": inst_id,
                            "homepage_url": inst_url,
                        }

    # 2) enrich authors and score
    all_candidates = []
    for area, cmap in area_to_candidates.items():
        for author_id, rec in cmap.items():
            try:
                author = openalex_get_author(author_id)
            except Exception:
                continue
            if not is_probable_pi(author, target_countries):
                continue
            inferred_inst = rec.get("inferred_institution") or {}
            author_inst = author.get("last_known_institution") or inferred_inst
            if author_inst and not author.get("last_known_institution"):
                author["last_known_institution"] = author_inst
            cc = (author_inst.get("country_code") or rec.get("author_country") or "").upper()
            if cc not in target_countries:
                continue

            # keep only a few best evidence items for this author
            evidences = rec["evidence"]
            dedup = {}
            for w in evidences:
                dedup[w.get("id") or w.get("display_name")] = w
            evidences = list(dedup.values())
            evidences.sort(key=lambda w: (int(w.get("cited_by_count") or 0), int(w.get("publication_year") or 0)), reverse=True)
            evidences = evidences[:3]

            score, details = score_candidate(area, q=q, author=author, evidence_works=evidences, feedback_state=feedback_state)
            all_candidates.append({
                "author": author,
                "area": area,
                "evidence_works": evidences,
                "score": score,
                "details": details,
                "inferred_institution": rec.get("inferred_institution") or {},
                "author_country": rec.get("author_country") or "",
            })

    # 3) dedupe by author keeping best area/score
    best_by_author = {}
    for item in all_candidates:
        aid = item["author"]["id"]
        if aid not in best_by_author or item["score"] > best_by_author[aid]["score"]:
            best_by_author[aid] = item

    items = list(best_by_author.values())
    # spread across areas
    area_groups: dict[str, list] = defaultdict(list)
    for item in items:
        area_groups[item["area"]].append(item)

    for area in area_groups:
        area_groups[area].sort(key=lambda x: (x["score"], int(x["author"].get("cited_by_count") or 0)), reverse=True)

    total_areas = max(1, len(area_groups))
    per_area = max(8, min(40, max_recs // total_areas))

    final = []
    seen_authors = set()
    for area, arr in area_groups.items():
        take = arr[:per_area]
        for item in take:
            aid = item["author"]["id"]
            if aid in seen_authors:
                continue
            seen_authors.add(aid)
            author = item["author"]
            inst = author.get("last_known_institution") or item.get("inferred_institution") or {}
            institution_name = inst.get("display_name") or ""
            country = (inst.get("country_code") or item.get("author_country") or "").upper()
            research_focus = []
            for c in (author.get("x_concepts") or [])[:5]:
                if c.get("display_name"):
                    research_focus.append(c["display_name"])
            if not research_focus:
                research_focus = [area]

            evidences = []
            for w in item["evidence_works"]:
                evidences.append({
                    "kind": "paper",
                    "title": w.get("display_name") or "",
                    "url": evidence_url(w),
                    "year": int(w.get("publication_year") or 0) if w.get("publication_year") else None,
                    "match_reason": f"Matches {area} through title/concept overlap and appears in a target-country authorship."
                })
            if not evidences:
                continue

            programs = extract_program_links(inst) if inst else []
            why = build_why_match(student, area, author.get("display_name") or item["author"].get("display_name") or "", evidences, profile_terms)
            tier = "target" if item["score"] >= 0.62 else "reach" if item["score"] >= 0.45 else "safety"
            final.append({
                "rank": 0,
                "supervisor_id": author.get("id") or "",
                "name": author.get("display_name") or "",
                "institution": institution_name,
                "country": country,
                "contact_email": None,
                "research_focus": research_focus,
                "area": area,
                "tier": tier,
                "scores": {
                    "overall": round(item["score"], 4),
                    **item["details"],
                },
                "evidence": evidences,
                "why_match": why,
                "linked_phd_programs": programs,
            })

    final.sort(key=lambda x: x["scores"]["overall"], reverse=True)
    for i, item in enumerate(final, start=1):
        item["rank"] = i

    # final hard filter
    final = [x for x in final if x["country"] in target_countries]
    if len(final) > max_recs:
        final = final[:max_recs]

    summary = {
        "requested_areas": [str(x) for x in student.get("research_interests") or []],
        "recommendation_count": len(final),
        "country_coverage_ok": all((x["country"] in target_countries) for x in final) if final else True,
    }
    return {
        "student_id": student.get("student_id") or student.get("id") or "unknown",
        "generated_at": now_iso(),
        "target_countries": sorted(target_countries),
        "target_intake": student.get("target_intake") or {},
        "summary": summary,
        "shortlist": final,
    }

def main():
    p = argparse.ArgumentParser(description="PhD shortlist builder")
    sub = p.add_subparsers(dest="cmd")

    p.add_argument("--input", help="student profile JSON")
    p.add_argument("--output", help="output JSON path", default="output.json")
    p.add_argument("--max-recs", type=int, default=120)

    fb = sub.add_parser("update-feedback", help="update ranking priors from outcomes csv")
    fb.add_argument("--csv", required=True, help="outcomes csv path")

    args = p.parse_args()
    if args.cmd == "update-feedback":
        update_feedback(args.csv)
        return

    if not args.input:
        p.error("--input is required")
    student = json.loads(Path(args.input).read_text(encoding="utf-8"))
    result = shortlist(student, max_recs=args.max_recs)

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {out} with {len(result['shortlist'])} recommendations")

if __name__ == "__main__":
    main()
