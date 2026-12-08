"""Rule-based decisions: routes each new job using explicit facts in its posting."""
import re

from jobalerts.decide import RULES, Decision
from jobalerts.filters import CRITERIA, LEVEL_I, clearly_us, is_bay_area, is_early_career, location_tier
from jobalerts.models import Job
from jobalerts.precheck import obvious_years_required, sentences, years_preferred
from jobalerts.text import trim_boilerplate

# A clearance the candidate must ALREADY hold: a clearance word plus "active/hold/must/required…",
# unless the same sentence says they can obtain one, or that none is needed
_CLEARANCE_TERM = re.compile(r"\b(clearance|ts/sci|top secret|polygraph)\b", re.IGNORECASE)
_HOLD_WORD = re.compile(r"\b(active|current\w*|existing|hold\w*|possess\w*|have|has|requir\w*|must)\b|clearance:",
                        re.IGNORECASE)
_OBTAIN_WORD = re.compile(r"\b(obtain\w*|eligib\w*|acquire|sponsor\w*|willing|able to get)\b", re.IGNORECASE)
# "Clearance Requirements:" alone is a heading; the line under it decides
_HEADING_ONLY = re.compile(r"^[\w\s/&-]{0,40}:$")
_PUBLIC_TRUST = re.compile(r"\bpublic trust\b", re.IGNORECASE)  # a background check, not a security clearance
_NEGATION = re.compile(r"\b(no|not|without|never)\b", re.IGNORECASE)
_OBTAIN_CLEARANCE = re.compile(
    r"\b(obtain|eligible|eligibility)\b[^.\n]{0,40}\bclearance\b", re.IGNORECASE)
# "temporary"/"seasonal" only about the job itself (not "temporary visas" or "seasonal collections")
_NOT_FULL_TIME = re.compile(
    r"\b(part[- ]time|freelance\w*|(temporary|seasonal|fixed[- ]term)\s+(?:[\w-]+\s+){0,2}(role|position|job|assignment|"
    r"contract|employment|opportunity))\b", re.IGNORECASE)
_DONT_APPLY = re.compile(r"\bdo not apply\b", re.IGNORECASE)
_FULL_TIME = re.compile(r"\bfull[- ]time\b", re.IGNORECASE)
_BENEFITS = re.compile(r"\b(benefits?|employees|eligible)\b", re.IGNORECASE)  # "Benefits for temporary employees"
# The posting itself says the role is early-career ("0-2 years…; entry-level candidate")
_EARLY_WORDING = re.compile(
    r"\b(entry[- ]level|new grad(uate)?s?|recent (college )?grad(uate)?s?|early[- ]career)\b"
    r"|\b0\s*(-|to)\s*[12]\s*years?\b|\b0\+?\s*years?\b", re.IGNORECASE)
_MENTOR = re.compile(r"\b(mentor\w*|coach\w*|onboard\w*)\b", re.IGNORECASE)  # "you'll mentor new grads"
_GRAD_DEGREE = re.compile(r"\b(master'?s|m\.s\.|ph\.?d|doctorate)", re.IGNORECASE)
_UNDERGRAD = re.compile(r"\b(bachelor'?s|b\.s\.|b\.a\.|undergraduate|equivalent)", re.IGNORECASE)
_SUBSTITUTE = re.compile(r"\b(in lieu|substitut\w*|instead of)\b", re.IGNORECASE)  # "a Master's may substitute"
_REQUIRED_WORD = re.compile(r"\b(required|requires?|must|minimum)\b", re.IGNORECASE)
# The role's own level, not teammates': "a mid-level engineer" counts, "senior-level engineers" doesn't
_LEVEL_WORDING = re.compile(
    r"\b(mid[- ]level|senior[- ]level|mid[- ]senior)\b"
    r"(?!\s+(?:\w+\s+)?(?:engineers|developers|colleagues|teammates|peers|mentors|leaders|staff|admins|"
    r"managers|stakeholders|executives|clients))",
    re.IGNORECASE)
# The posting is open to more than one level ("Associate or Senior level", "Multiple Levels")
_OPEN_LEVELS = re.compile(r"\b(associate|junior|entry[- ]level|new grad\w*|early[- ]career|multiple levels|"
                          r"any level|all levels|either)\b", re.IGNORECASE)
_ALWAYS_MAYBE = [phrase.lower() for phrase in CRITERIA["decision"].get("always_maybe_titles", [])]

# Technology names: display spelling by lowercase name, plus aliases
_TECH = {name.lower(): name for name in CRITERIA["technologies"]}
_ALIASES = {alias.lower(): name for alias, name in CRITERIA.get("tech_aliases", {}).items()}
_MY_SKILLS = {name.lower() for name in CRITERIA["my_skills"]}
_TECH_PATTERN = re.compile(
    r"(?<!\w)(" + "|".join(re.escape(name) for name in
                           sorted(set(_TECH) | set(_ALIASES), key=len, reverse=True)) + r")(?!\w)",
    re.IGNORECASE)


def _snippet(pattern: re.Pattern, text: str) -> str | None:
    """The words around the first match, for the reason line."""
    match = pattern.search(text)
    if not match:
        return None
    return " ".join(text[max(0, match.start() - 60): match.end() + 60].split())


# Job group for the card = which resume to use. Checked in order; the first match wins.
# Tuned on the roles you labeled in your Job Search Tracker.
CUSTOMER, QA, SWE, PROJECT, ANALYST = "🤝 Customer-facing", "🧪 QA/Test", "💻 SWE", "📋 Project", "📊 Analyst"
_GROUPS = [
    (CUSTOMER, r"sales|pre-sales|solutions?\b[ /]*(engineer|consultant|architect|software)|business development|"
               r"forward deploy|deployed engineer|deployment|field engineer|field application|technical support|"
               r"implementation|customer|account manager|integration engineer|professional services"),
    (QA, r"\bqa\b|quality|assurance|\btest|sdet|validation|yield|sustainment|tooling|release engineer"),
    (PROJECT, r"project"),
    (ANALYST, r"analyst|analytics"),
    (SWE, r"software engineer|software developer|full[- ]?stack|python|backend|back-end|frontend|front-end|"
          r"\bswe\b|\bsde\b|web developer"),
    (PROJECT, r"program (coordinator|support|planner|manager)|technical program|pmo|coordinator|"
              r"strategy (&|and) operations|operations (associate|generalist)"),
    (ANALYST, r"scientist|decision|\bbsa\b|consultant|systems administrator|\bit associate|"
              r"industrial engineer|\blims\b|rotational"),
    (QA, r"systems? engineer|product engineer"),
    (ANALYST, r"\bassociate\b"),
]
_GROUP_PATTERNS = [(tag, re.compile(pattern, re.IGNORECASE)) for tag, pattern in _GROUPS]


def group_tag(title: str) -> str:
    for tag, pattern in _GROUP_PATTERNS:
        if pattern.search(title):
            return tag
    return SWE


def tech_split(text: str) -> tuple[list[str], list[str]]:
    """(technologies you know, technologies new to you) mentioned in the posting."""
    found = []
    for match in _TECH_PATTERN.finditer(text):
        word = match.group(1).lower()
        name = _ALIASES.get(word) or _TECH.get(word)
        if name and name not in found:
            found.append(name)
    known = [name for name in found if name.lower() in _MY_SKILLS]
    new = [name for name in found if name.lower() not in _MY_SKILLS]
    return known, new


def active_clearance(text: str) -> str | None:
    """A sentence requiring an active clearance, unless it says the candidate can obtain one."""
    for sentence, soft in sentences(text):
        if (not soft and _CLEARANCE_TERM.search(sentence) and _HOLD_WORD.search(sentence)
                and not _OBTAIN_WORD.search(sentence) and not _NEGATION.search(sentence)
                and not _HEADING_ONLY.match(sentence.strip()) and not _PUBLIC_TRUST.search(sentence)):
            return sentence[:200]
    return None


def not_full_time(text: str) -> str | None:
    """A sentence saying the job is part-time, freelance, or temporary (and not also full-time)."""
    for sentence, _ in sentences(text):
        if (_NOT_FULL_TIME.search(sentence) and not _FULL_TIME.search(sentence)
                and not _BENEFITS.search(sentence) and not _DONT_APPLY.search(sentence)):
            return sentence[:200]
    return None


def early_career_wording(text: str) -> str | None:
    """A sentence where the posting calls the role entry-level / early-career / 0-2 years."""
    for sentence, soft in sentences(text):
        if (not soft and _EARLY_WORDING.search(sentence) and not _NEGATION.search(sentence)
                and not _MENTOR.search(sentence)):
            return sentence[:200]
    return None


_NOT_EARLY = re.compile(r"\bnot\b[^.;\n]{0,30}\b(entry[- ]level|new grad\w*|junior|early[- ]career|recent grad\w*)",
                        re.IGNORECASE)


def not_early_career(text: str) -> str | None:
    """'This is not an entry-level role' / 'not intended for new grads'."""
    return _snippet(_NOT_EARLY, text)


def level_wording(text: str) -> str | None:
    """'This is a mid-level role', unless the posting is also open to a junior level."""
    if _OPEN_LEVELS.search(text):
        return None
    return _snippet(_LEVEL_WORDING, text)


def graduate_degree_required(text: str) -> str | None:
    """A required Master's/PhD with no Bachelor's or 'equivalent' alternative in the same sentence."""
    for sentence, soft in sentences(text):
        if (not soft and _GRAD_DEGREE.search(sentence) and _REQUIRED_WORD.search(sentence)
                and not _UNDERGRAD.search(sentence) and not _NEGATION.search(sentence)
                and not _SUBSTITUTE.search(sentence)):
            return sentence[:200]
    return None


def classify(job: Job) -> Decision:
    text = trim_boilerplate(job.description)
    tags = (["⭐ Bay Area"] if is_bay_area(job.location) else []) + [location_tier(job.location)]

    # Hard stops
    if not clearly_us(job.location):
        return Decision(channel="digest", tags=tags, reason=f'location not recognized as US: "{job.location}"')
    years = obvious_years_required(text, RULES["max_years_required"] + 1)
    if years:
        return Decision(channel="drop", tags=tags, reason=f'{years[0]}+ years required: "{years[1]}"')
    for check, label in ((not_full_time, "not full-time"),
                         (active_clearance, "active clearance required"),
                         (level_wording, "mid/senior-level role"),
                         (not_early_career, "not for early-career candidates"),
                         (graduate_degree_required, "graduate degree required")):
        found = check(text)
        if found:
            return Decision(channel="digest", tags=tags, reason=f'{label}: "{found}"')

    # Information for the card
    if _OBTAIN_CLEARANCE.search(text):
        tags.append("🔒 clearance obtainable")
    preferred = years_preferred(text)
    if preferred:
        tags.append(f"🔍 {preferred[0]}+ years preferred")
    known, new = tech_split(text)
    if known:
        tags.append("🌿 You know: " + ", ".join(known[:6]))
    if new:
        tags.append("🚩 New to you: " + ", ".join(new[:6]))

    # Routing
    tags.insert(0, group_tag(job.title))
    title = job.title.lower()
    if any(phrase in title for phrase in _ALWAYS_MAYBE):
        return Decision(channel="maybe", tags=tags, reason="customer-facing role: check the qualifications")
    if is_early_career(job.title) or LEVEL_I.search(job.title):
        return Decision(channel="apply_now", tags=tags, reason="early-career title")
    # Required years win over wording: "2-5 years required … 0-2 years MSP preferred" is a #maybe
    stated = obvious_years_required(text, 1)  # 3+ was already filtered out above, so this is 1-2 years
    if stated:
        return Decision(channel="maybe", tags=tags, reason=f'{stated[0]}+ years: "{stated[1]}"')
    wording = early_career_wording(text)
    if wording:
        return Decision(channel="apply_now", tags=tags, reason=f'early-career per posting: "{wording}"')
    return Decision(channel="apply_now", tags=tags, reason="no years of experience stated")