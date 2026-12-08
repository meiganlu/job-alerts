import os
os.environ.setdefault("BEDROCK_MODEL_ID", "test-model")  # tests never call Bedrock

from jobalerts import llmcheck
from jobalerts.decide import Decision
from jobalerts.models import Job

POSTING = ("Requirements\n- 3+ years building backend services\n- Python and SQL\n"
           "Open to candidates graduating between December 2025 and August 2026.\n"
           "- BS in Mechanical or Electrical Engineering required\n"
           "- BS in Computer Science or related field\n"
           "- Bachelor's degree in an engineering discipline")


class FakeStore:
    def __init__(self, spent=0):
        self.spent = spent

    def llm_spent(self, day):
        return self.spent

    def add_llm_spend(self, day, micros):
        self.spent += micros


class FakeClient:
    def __init__(self, report, error=None):
        self.report, self.error, self.calls = report, error, 0

    def converse(self, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return {"usage": {"inputTokens": 1500, "outputTokens": 150},
                "output": {"message": {"content": [{"toolUse": {"name": "report", "input": self.report}}]}}}


def job():
    return Job(source="greenhouse", company="Acme", job_id="1", title="Software Engineer",
               location="Remote US", url="https://example.com/1", description=POSTING)


def check(report, store=None, error=None):
    client = FakeClient(report, error)
    decision = llmcheck.second_opinion(job(), Decision(channel="maybe", tags=[], reason="rules"),
                                       store or FakeStore(), client)
    return decision, client


def test_years_the_rules_missed_are_dropped():
    # The rules skip this sentence (no word "experience"); the LLM catches it
    assert check({"years_quote": "3+ years building backend services"})[0].channel == "drop"


def test_made_up_quote_is_ignored():
    assert check({"seniority": "senior", "seniority_quote": "senior engineer role"})[0].channel == "maybe"


def test_graduation_window_excluding_you_goes_to_digest():
    decision, _ = check({"grad_start": "2025-12", "grad_end": "2026-08",
                         "grad_quote": "graduating between December 2025 and August 2026"})
    assert decision.channel == "digest"


def test_requirements_on_card():
    decision, _ = check({"requirements": ["Python", "SQL"]})
    assert decision.channel == "maybe"
    assert "📋 Requires: Python · SQL" in decision.tags


def test_spend_is_recorded():
    store = FakeStore()
    check({}, store)
    assert store.spent == 1500 + 5 * 150


def test_over_budget_skips_the_llm():
    decision, client = check({}, FakeStore(spent=10**9))
    assert client.calls == 0
    assert decision.channel == "maybe"


def test_llm_error_keeps_rules_decision():
    assert check({}, error=RuntimeError("throttled"))[0].channel == "maybe"


def test_non_cs_field_goes_to_digest():
    decision, _ = check({"field_excludes_cs": True,
                         "field_quote": "BS in Mechanical or Electrical Engineering required"})
    assert decision.channel == "digest"


def test_cs_or_related_field_is_never_blocked():
    decision, _ = check({"field_excludes_cs": True, "field_quote": "BS in Computer Science or related field"})
    assert decision.channel == "maybe"



def test_non_us_location_with_added_country_goes_to_digest():
    milan = Job(source="ashby", company="lexroom", job_id="2", title="Junior Software Engineer",
                location="Milan", url="https://example.com/2", description="Python. Fluency in Italian.")
    decision = llmcheck.second_opinion(milan, Decision(channel="apply_now", tags=[], reason="rules"),
                                       FakeStore(), FakeClient({"outside_us": True, "location_quote": "Milan, Italy"}))
    assert decision.channel == "digest"


def test_remote_location_needs_a_real_quote():
    decision, _ = check({"outside_us": True, "location_quote": "Remote (EMEA only)"})
    assert decision.channel == "maybe"



def test_maybe_stops_at_its_share_but_apply_now_still_checked():
    store = FakeStore(spent=int(llmcheck.BUDGET_MICROS * 0.7))  # past #maybe's 60% share
    decision, client = check({}, store)
    assert client.calls == 0 and llmcheck.UNCHECKED_TAG in decision.tags
    client = FakeClient({})
    decision = llmcheck.second_opinion(job(), Decision(channel="apply_now", tags=[], reason="rules"), store, client)
    assert client.calls == 1



def test_non_software_job_goes_to_digest():
    environmental = Job(source="greenhouse", company="true-environmental", job_id="3",
                        title="Environmental Engineer, Scientist, or Geologist I", location="New York",
                        url="https://example.com/3",
                        description="Conduct Phase I and II Environmental Site Assessments and soil boring logging.")
    report = {"not_software": True, "duty_quote": "Conduct Phase I and II Environmental Site Assessments"}
    decision = llmcheck.second_opinion(environmental, Decision(channel="apply_now", tags=[], reason="rules"),
                                       FakeStore(), FakeClient(report))
    assert decision.channel == "digest"



def test_us_locations_are_never_blocked_as_outside_us():
    for location, quote in (("New York", "New York"),
                            ("New York, NY; Montréal, Quebec, Canada", "Montréal, Quebec, Canada"),
                            ("Needham, Massachusetts (US) or Battersea, London (UK)", "Battersea, London (UK)")):
        us_job = Job(source="ashby", company="clera", job_id="9", title="Software Engineer",
                     location=location, url="https://example.com/9", description="Build things.")
        decision = llmcheck.second_opinion(us_job, Decision(channel="maybe", tags=[], reason="rules"), FakeStore(),
                                           FakeClient({"outside_us": True, "location_quote": quote}))
        assert decision.channel == "maybe", location


def test_level_needs_a_level_word_or_time_span():
    vague = Job(source="ashby", company="x", job_id="8", title="Product Engineer", location="Remote US",
                url="https://example.com/8", description="Experience shipping software products end to end.")
    decision = llmcheck.second_opinion(vague, Decision(channel="maybe", tags=[], reason="rules"), FakeStore(),
                                       FakeClient({"seniority": "mid",
                                                   "seniority_quote": "Experience shipping software products end to end"}))
    assert decision.channel == "maybe"


def test_generic_engineering_degree_fits_cs():
    decision, _ = check({"field_excludes_cs": True, "field_quote": "Bachelor's degree in an engineering discipline"})
    assert decision.channel == "maybe"



def test_graduation_deadline_is_not_a_window():
    posting = Job(source="greenhouse", company="Koddi", job_id="7", title="Associate Software Engineer",
                  location="Fort Worth, TX", url="https://example.com/7",
                  description="Graduation/Bootcamp completion date no later than December 2026.")
    report = {"grad_start": "2026-01", "grad_end": "2026-12",
              "grad_quote": "Graduation/Bootcamp completion date no later than December 2026"}
    decision = llmcheck.second_opinion(posting, Decision(channel="apply_now", tags=[], reason="rules"),
                                       FakeStore(), FakeClient(report))
    assert decision.channel == "apply_now"


def test_level_from_years_within_your_limit_is_not_a_blocker():
    posting = Job(source="ashby", company="neon-health", job_id="6", title="Software Engineer",
                  location="Remote US", url="https://example.com/6",
                  description="We're looking for engineers with 1-7 years of experience.")
    report = {"seniority": "mid", "seniority_quote": "We're looking for engineers with 1-7 years of experience"}
    decision = llmcheck.second_opinion(posting, Decision(channel="maybe", tags=[], reason="rules"),
                                       FakeStore(), FakeClient(report))
    assert decision.channel == "maybe"



def test_llm_flags_a_different_resume_group():
    decision = llmcheck.second_opinion(job(), Decision(channel="maybe", tags=["💻 SWE"], reason="rules"),
                                       FakeStore(), FakeClient({"resume_group": "qa_test"}))
    assert "🔀 duties read as 🧪 QA/Test" in decision.tags
    decision = llmcheck.second_opinion(job(), Decision(channel="maybe", tags=["💻 SWE"], reason="rules"),
                                       FakeStore(), FakeClient({"resume_group": "swe"}))
    assert not any(tag.startswith("🔀") for tag in decision.tags)