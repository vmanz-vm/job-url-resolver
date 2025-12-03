import os
from typing import Optional

import requests
from fastapi import FastAPI
from pydantic import BaseModel

# --- Config ---
SERPER_API_KEY = os.getenv("SERPER_API_KEY")

app = FastAPI(title="Job URL Resolver")


class ResolveRequest(BaseModel):
    company: str
    job_title: str
    location: Optional[str] = None
    email_url: Optional[str] = None  # the WTTJ / SendGrid URL we already have


class ResolveResponse(BaseModel):
    resolved_url: Optional[str] = None
    source: str  # "serper" or "fallback"
    notes: Optional[str] = None


BAD_HOSTS = [
    "linkedin.com",
    "indeed.com",
    "glassdoor.com",
    "ziprecruiter.com",
    "monster.com",
    "welcometothejungle.com",
    "otta.com",
]


def is_bad_host(url: str) -> bool:
    u = url.lower()
    return any(bad in u for bad in BAD_HOSTS)


def build_query(company: str, job_title: str, location: Optional[str]) -> str:
    parts = []
    if job_title:
        parts.append(f'"{job_title}"')
    if company:
        parts.append(f'"{company}"')
    if location:
        parts.append(location)
    parts.append("careers OR jobs")
    return " ".join(parts)


def search_job_url(company: str, job_title: str, location: Optional[str]) -> Optional[str]:
    """
    Use Serper.dev to search the web for a likely careers/ATS URL for this job.
    Returns the best URL or None.
    """
    if not SERPER_API_KEY:
        return None

    query = build_query(company, job_title, location)
    url = "https://google.serper.dev/search"

    headers = {
        "X-API-KEY": SERPER_API_KEY,
        "Content-Type": "application/json",
    }
    payload = {"q": query}

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=10)
        if resp.status_code != 200:
            print("Serper error:", resp.status_code, resp.text)
            return None
        data = resp.json()
    except Exception as e:
        print("Serper exception:", e)
        return None

    organic = data.get("organic", [])
    if not organic:
        return None

    # Normalize company to token for URL checks
    company_token = "".join(ch.lower() for ch in company if ch.isalnum())

    best = None
    best_score = -1

    for item in organic:
        link = item.get("link") or ""
        if not link or is_bad_host(link):
            continue

        link_lower = link.lower()

        has_careers_word = any(
            word in link_lower
            for word in ["careers", "/jobs", "/job/", "/careers/"]
        )
        has_company_word = company_token and company_token in link_lower

        score = 0
        if has_careers_word:
            score += 2
        if has_company_word:
            score += 2
        if any(
            ats in link_lower
            for ats in ["ashbyhq.com", "greenhouse.io", "lever.co", "workday.com"]
        ):
            score += 1

        if score > best_score:
            best_score = score
            best = link

    return best


@app.get("/")
def healthcheck():
    return {"ok": True}


@app.post("/resolve_job_url", response_model=ResolveResponse)
def resolve_job_url(req: ResolveRequest):
    """
    Try to turn (company, job_title, location, email_url) into a true employer/ATS job URL.
    """
    if not req.company or not req.job_title:
        # Not enough info to search
        return ResolveResponse(
            resolved_url=req.email_url,
            source="fallback",
            notes="Missing company or job_title; returning email_url."
        )

    best = search_job_url(req.company, req.job_title, req.location)

    if best:
        return ResolveResponse(
            resolved_url=best,
            source="serper",
            notes="Resolved using Serper.dev search."
        )

    # Fallback to whatever was in the email
    return ResolveResponse(
        resolved_url=req.email_url,
        source="fallback",
        notes="No good match found; returning email_url."
    )
