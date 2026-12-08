"""Second opinion from Haiku on jobs the rules would alert me about. Finds blockers, lists requirements."""
import os
import re
from datetime import datetime
from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo

import boto3
from botocore.config import Config
from pydantic import BaseModel

from jobalerts import config
from jobalerts.decide import RULES, Decision
from jobalerts.filters import _is_us
from jobalerts.models import Job
from jobalerts.precheck import is_preferred, min_years
from jobalerts.text import trim_boilerplate

PACIFIC = ZoneInfo("America/Los_Angeles")
BUDGET_MICROS = int(float(os.environ.get("LLM_DAILY_BUDGET", "0.16")) * 1_000_000)
MAYBE_SHARE = 0.6  # #maybe checks stop at 60% of the day's budget; the rest is saved for #apply-now
UNCHECKED_TAG = "⚙️ not LLM-checked (daily budget used)"
GRADUATION = str(RULES["graduation"])  # "2025-06"
MAX_YEARS = RULES["max_years_required"]  # 2
_MONTH = re.compile(r"^\d{4}-\d{2}$")
# A field list that includes any of these still fits a CS degree, whatever the model says
_CS_FRIENDLY = re.compile(r"computer|software|related|technical|equivalent|stem|quantitative|"
                          r"engineering discipline|degree in engineering|any engineering", re.IGNORECASE)
_DEADLINE_ONLY = re.compile(r"\b(no later than|by|before|prior to)\b", re.IGNORECASE)
_WINDOW = re.compile(r"\b(between|from|after|class of|\d{4}\s*[-–]\s*\d{4})\b", re.IGNORECASE)
# A level finding must name a level or a time span; "Experience shipping products" isn't a level
_LEVEL_EVIDENCE = re.compile(r"mid|senior|s[eê]nior|\bsr\b|staff|principal|lead|experienced|several years|"
                             r"\d+\s*\+?\s*(years?|months)", re.IGNORECASE)

SYSTEM = f"""You review a job posting for one candidate and report facts.
For every fact, copy a quote from the posting word for word (under 25 words). Use "" if the posting doesn't say.
Candidate: BS in Computer Science, graduated {GRADUATION}; no graduate degree; in the US; no security clearance.
- years_quote: the sentence giving the minimum years of professional experience REQUIRED (not preferred).
- seniority: level of THIS role, not teammates. "entry" for new grad/junior/early career; "mid" or "senior"
  only when the posting names the level ("mid-level", "Senior") or a time span; general wording like
  "experience shipping products" is not a level. Otherwise "unclear".
- grad_start / grad_end: only if applicants must graduate within a window. Format YYYY-MM. A deadline like
  "graduated by / no later than December 2026" is only a grad_end; leave grad_start empty. A program START date
  ("2027 Start", "starts Spring 2027") is not a graduation window; leave both empty unless graduation is limited.
- degree_required: minimum degree REQUIRED. "bachelors_or_none" if a Bachelor's or equivalent experience is accepted.
- clearance: "active_required" only if the candidate must already hold one; "obtainable" if they can get one after hire.
- outside_us: true if the job must be done from outside the United States, including when its Location is a
  non-US city or country. Copy the location exactly as written into location_quote.
- field_excludes_cs: true only if the posting REQUIRES a degree in specific fields and none of them is
  Computer Science, Computer/Software Engineering, or a "related"/"technical" field
  (e.g. "BS in Mechanical or Electrical Engineering required"). Quote the field wording in field_quote.
- not_software: true only if the job clearly fits NONE of the candidate's job groups: software engineering;
  QA/test (including hardware test and validation); customer-facing technical roles (implementation,
  solutions, technical support, technical account management); business/IT/systems/operations analyst;
  project or program coordination. E.g. environmental, mechanical, sales-quota, or accounting work.
  Quote the posting's words that show the job's main duty.
- resume_group: which of the candidate's resumes fits the job's main duties: "swe" (building software),
  "qa_test" (testing, QA, validation, test/tooling engineering), "customer_facing" (solutions, sales engineering,
  forward deployed, implementation, technical support), "analyst" (business/data/IT/operations analysis),
  "project" (project or program coordination and management).
- requirements: up to 6 required qualifications, each under 8 words, most important first."""


class Report(BaseModel):
    years_quote: str = ""
    seniority: Literal["entry", "mid", "senior", "unclear"] = "unclear"
    seniority_quote: str = ""
    grad_start: str | None = None
    grad_end: str | None = None
    grad_quote: str = ""
    degree_required: Literal["bachelors_or_none", "masters", "phd"] = "bachelors_or_none"
    degree_quote: str = ""
    clearance: Literal["none", "obtainable", "active_required"] = "none"
    clearance_quote: str = ""
    outside_us: bool = False
    location_quote: str = ""
    resume_group: Literal["swe", "qa_test", "customer_facing", "analyst", "project"] | None = None
    not_software: bool = False
    duty_quote: str = ""
    field_excludes_cs: bool = False
    field_quote: str = ""
    requirements: list[str] = []


_GROUP_TAGS = {"swe": "💻 SWE", "qa_test": "🧪 QA/Test", "customer_facing": "🤝 Customer-facing",
               "analyst": "📊 Analyst", "project": "📋 Project"}

TOOLS = {"tools": [{"toolSpec": {"name": "report", "description": "Report facts about the job posting.",
                                 "inputSchema": {"json": Report.model_json_schema()}}}],
         "toolChoice": {"tool": {"name": "report"}}}  # forces the model to answer through the tool


@lru_cache
def _client():
    return boto3.client("bedrock-runtime", region_name=config.aws_region(),
                        config=Config(retries={"max_attempts": 2, "mode": "adaptive"},
                                      connect_timeout=5, read_timeout=20))


def _norm(text: str) -> str:
    """Lowercase letters/numbers only, so punctuation and bullet differences don't matter."""
    return " ".join(re.sub(r"[^a-z0-9+#]+", " ", text.lower()).split())


def _ask(job: Job, store, day: str, client) -> Report:
    posting = f"Title: {job.title}\nLocation: {job.location}\n\n{trim_boilerplate(job.description)[:8000]}"
    response = client.converse(
        modelId=config.bedrock_model_id(), system=[{"text": SYSTEM}],
        messages=[{"role": "user", "content": [{"text": posting}]}],
        toolConfig=TOOLS, inferenceConfig={"maxTokens": 600, "temperature": 0})
    usage = response["usage"]
    micros = usage["inputTokens"] * 1 + usage["outputTokens"] * 5  # Haiku 4.5: $1 / $5 per million tokens
    store.add_llm_spend(day, micros)
    print(f"llm ${micros / 1e6:.4f} ({usage['inputTokens']} in / {usage['outputTokens']} out)")
    tool_use = next(block["toolUse"] for block in response["output"]["message"]["content"] if "toolUse" in block)
    return Report.model_validate(tool_use["input"])


def _in_window(start: str | None, end: str | None) -> bool:
    if start and _MONTH.match(start) and GRADUATION < start:
        return False
    if end and _MONTH.match(end) and GRADUATION > end:
        return False
    return True


def find_blocker(report: Report, job: Job) -> tuple[str, str] | None:
    """(channel, reason) for the first verified blocker, or None."""
    source = _norm(f"{job.title} {job.location} {trim_boilerplate(job.description)}")

    def verified(quote: str) -> bool:
        return len(_norm(quote)) >= 4 and _norm(quote) in source

    if verified(report.years_quote) and not is_preferred(report.years_quote):
        years = min_years(report.years_quote)
        if years is not None and years > MAX_YEARS:
            return "drop", f'{years}+ years required: "{report.years_quote[:200]}"'
    location = _norm(job.location)
    # The model often adds the country ("Milan" → "Milan, Italy"); accept a quote containing the job's location
    location_ok = verified(report.location_quote) or (
        bool(location) and "remote" not in location and location in _norm(report.location_quote))
    # "no later than Dec 2026" / "by Feb 2027" only sets a latest date; ignore any start the model added
    grad_start = report.grad_start
    if _DEADLINE_ONLY.search(report.grad_quote) and not _WINDOW.search(report.grad_quote):
        grad_start = None
    # A level backed only by years counts only past your limit ("2-7 years" is within it)
    level_years = min_years(report.seniority_quote)
    level_ok = _LEVEL_EVIDENCE.search(report.seniority_quote) and (level_years is None or level_years > MAX_YEARS)
    checks = [
        (report.seniority in ("mid", "senior") and level_ok,
         report.seniority_quote, f"{report.seniority}-level role"),
        (not _in_window(grad_start, report.grad_end), report.grad_quote,
         f"graduation window excludes {GRADUATION}"),
        (report.degree_required != "bachelors_or_none", report.degree_quote, "graduate degree required"),
        (report.clearance == "active_required", report.clearance_quote, "active clearance required"),
        # Never block a job with any US location ("New York; Montréal" or "Needham, MA or London")
        (report.outside_us and location_ok and not _is_us(job.location) and not _is_us(report.location_quote),
         report.location_quote if verified(report.location_quote) else job.location, "outside the US"),
        (report.not_software, report.duty_quote, "outside your job groups"),
        (report.field_excludes_cs and not _CS_FRIENDLY.search(report.field_quote), report.field_quote,
         "degree field excludes CS"),
    ]
    for failed, quote, label in checks:
        if failed and verified(quote):
            return "digest", f'{label}: "{quote[:200]}"'
    return None


def second_opinion(job: Job, decision: Decision, store, client=None) -> Decision:
    """Checks a job the rules would alert on. Falls back to the rules' decision on any problem."""
    day = datetime.now(PACIFIC).date().isoformat()
    limit = BUDGET_MICROS if decision.channel == "apply_now" else int(BUDGET_MICROS * MAYBE_SHARE)
    if store.llm_spent(day) >= limit:
        decision.tags.append(UNCHECKED_TAG)
        return decision
    try:
        report = _ask(job, store, day, client or _client())
    except Exception as error:  # throttling, timeout, bad output → keep the rules' decision
        print(f"llm check failed for {job.key}: {error!r}")
        return decision

    blocker = find_blocker(report, job)
    if blocker:
        channel, reason = blocker
        return Decision(channel=channel, tags=decision.tags, reason=f"LLM: {reason}")
    if report.clearance == "obtainable" and "🔒 clearance obtainable" not in decision.tags:
        decision.tags.append("🔒 clearance obtainable")
    # The card's group comes from the title; flag it when the duties point to a different resume
    llm_group = _GROUP_TAGS.get(report.resume_group or "")
    if llm_group and decision.tags and decision.tags[0] in _GROUP_TAGS.values() and llm_group != decision.tags[0]:
        decision.tags.append(f"🔀 duties read as {llm_group}")
    if report.requirements:
        decision.tags.append("📋 Requires: " + " · ".join(item.strip() for item in report.requirements[:6]))
    return decision