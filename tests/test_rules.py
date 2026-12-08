from jobalerts.models import Job
from jobalerts.rules import classify, tech_split


def job(title="Software Engineer", description=""):
    return Job(source="greenhouse", company="Acme", job_id="1", title=title,
               location="Remote US", url="https://example.com/1", description=description)


def test_early_career_title_goes_to_apply_now():
    assert classify(job("Software Engineer, New Grad")).channel == "apply_now"
    assert classify(job("Software Engineer I, Backend")).channel == "apply_now"


def test_plain_title_within_range_goes_to_maybe():
    assert classify(job(description="Requirements\n- 1+ year of experience")).channel == "maybe"
    assert classify(job(description="Requirements\n- 1-3 years of experience")).channel == "maybe"
    assert classify(job(description="Requirements\n- 2+ years of experience")).channel == "drop"
    assert classify(job(description="- Minimum 2-3 years' experience in a security operations team")).channel == "drop"
    assert classify(job()).channel == "apply_now"  # no years stated


def test_three_years_is_filtered_out():
    assert classify(job(description="- 3+ years of experience")).channel == "drop"
    assert classify(job(description="- three (3) years of professional experience")).channel == "drop"


def test_hard_stops_go_to_digest():
    assert classify(job(description="Must hold an active TS/SCI clearance.")).channel == "digest"
    assert classify(job(description="We are hiring a mid-level engineer.")).channel == "digest"
    assert classify(job(description="Master's degree in CS required.")).channel == "digest"


def test_bachelors_or_masters_is_fine():
    text = "Bachelor's or Master's degree in CS required."
    assert classify(job(description=text)).channel == "apply_now"


def test_forward_deployed_is_maybe_even_if_new_grad():
    assert classify(job("Forward Deployed Engineer, New Grad")).channel == "maybe"


def test_tech_split():
    known, new = tech_split("Experience with Python, React, k8s and Terraform.")
    assert known == ["Python", "React"]
    assert new == ["Kubernetes", "Terraform"]


def test_tags_on_card():
    decision = classify(job("Software Engineer, New Grad",
                            "Python and Kubernetes. Ability to obtain a security clearance."))
    assert "🔒 clearance obtainable" in decision.tags
    assert "🌿 You know: Python" in decision.tags
    assert "🚩 New to you: Kubernetes" in decision.tags

def test_teammates_level_and_obtainable_clearance_are_not_blockers():
    assert classify(job(description="You will work with senior-level engineers.")).channel == "apply_now"
    decision = classify(job(description="Ability to obtain and maintain an active Secret clearance."))
    assert decision.channel == "apply_now"
    assert "🔒 clearance obtainable" in decision.tags


def test_company_years_are_not_requirements():
    intro = "With over 20 years of experience serving customers, Acme leads.\nRequirements\n- Python"
    assert classify(job(description=intro)).channel == "apply_now"
    assert classify(job(description="Our team has 15 years of experience in payments.")).channel == "apply_now"


def test_clearance_already_held_goes_to_digest():
    for text in ("Must hold a TS/SCI clearance.", "Secret clearance required.",
                 "Requires an existing Top Secret clearance.", "TS/SCI with Full Scope Polygraph required.",
                 "Clearance: Top Secret/SCI", "Candidates must currently hold a security clearance."):
        assert classify(job(description=text)).channel == "digest", text


def test_clearance_you_can_get_or_dont_need_is_fine():
    for text in ("Must be able to obtain a Secret clearance.", "US citizenship required due to clearance eligibility.",
                 "Security clearance is a plus.", "No clearance required.",
                 "This role does not require a security clearance."):
        assert classify(job(description=text)).channel == "apply_now", text



def test_part_time_and_freelance_go_to_digest():
    for text in ("Engagement Type: Freelance", "This is a part-time role (20 hours/week).",
                 "Temporary 6-month position."):
        assert classify(job(description=text)).channel == "digest", text
    assert classify(job(description="Full-time or part-time schedules available.")).channel == "apply_now"



def test_early_career_wording_in_posting_goes_to_apply_now():
    decision = classify(job("Development Engineer",
                            "Requirements:\n0-2 years or equivalent experience; entry-level candidate"))
    assert decision.channel == "apply_now"
    assert "0-2 years" in decision.reason
    assert classify(job(description="You will mentor new grads on the team.")).channel == "apply_now"
    assert classify(job(description="This is not an entry-level role.")).channel == "digest"
    assert classify(job(description="This role is not intended for new grads.")).channel == "digest"


def test_benefits_for_temporary_staff_is_not_a_part_time_job():
    text = "Benefits Offered Temporary/Contractors:\nEligible for benefit programs through partner agencies."
    assert classify(job(description=text)).channel == "apply_now"



def test_en_dash_ranges_read_as_ranges():
    # Real postings from the digest that were wrongly dropped as "3+ years"
    assert classify(job(description="- About 1–3 years building web applications or internal tools with Python.")
                    ).channel == "maybe"
    assert classify(job(description="1–3 years of experience in data analytics or a related field.")).channel == "maybe"
    assert classify(job(description="At least 3-10+ years working with Go, Python, or Java.")).channel == "drop"


def test_level_and_degree_false_matches_from_the_digest():
    for text in ("We're hiring this role at either the Associate or Senior level.",
                 "Support tasks assigned to Senior level admins.",
                 "Forward Deployed Engineer (Multiple Levels). Mid-level: own customer deployments.",
                 "A Research Scientist title or PhD is not required.",
                 "Advanced education may be considered in lieu of required experience (a Master's degree may substitute)."):
        assert classify(job(description=text)).channel == "apply_now", text
    assert classify(job(description="This is a mid-level role.")).channel == "digest"


def test_part_time_false_matches_from_the_digest():
    for text in ("Individuals with temporary visas are not eligible.",
                 "*Do not apply to fixed term and temporary roles",
                 "Develop product concepts for seasonal collections."):
        assert classify(job(description=text)).channel == "apply_now", text
    assert classify(job(description="This is a part-time consulting opportunity.")).channel == "digest"
    assert classify(job(description="This is a temporary position.")).channel == "digest"



def test_clearance_heading_and_public_trust_are_not_active_clearances():
    for text in ("Clearance Requirements:\nMust be able to obtain a Secret clearance.",
                 "This role requires a Public Trust clearance."):
        assert classify(job(description=text)).channel == "apply_now", text
    assert classify(job(description="Clearance Requirements:\nActive Secret clearance required.")).channel == "digest"



def test_group_tag_on_every_card():
    from jobalerts.rules import group_tag
    assert group_tag("Implementation Engineer") == "🤝 Customer-facing"
    assert group_tag("Hardware Test Engineer") == "🧪 QA/Test"
    assert group_tag("Business Systems Analyst") == "📊 Analyst"
    assert group_tag("Associate Project Manager") == "📋 Project"
    assert group_tag("Backend Engineer") == "💻 SWE"
    assert classify(job()).tags[0] == "💻 SWE"


def test_years_route_maybe_and_en_dash_ranges_in_range_alert():
    assert classify(job(description="- 1–3 years of experience")).channel == "maybe"
    assert classify(job(description="- 0-1 years of experience")).channel == "apply_now"



def test_cases_from_your_alerts():
    service_desk = ("Qualifications and Experience:\n2-5 years of experience with Microsoft environments required.\n"
                    "0-2 years of MSP specific experience preferred.")
    assert classify(job("Analyst, Enterprise Service Desk", service_desk)).channel == "drop"
    lucid = ("You Bring:\n3–5 years of experience in service and/or parts training, operations, or customer "
             "service (automotive or EV experience preferred).")
    assert classify(job(description=lucid)).channel == "drop"


def test_location_must_be_clearly_us():
    def at(location):
        return classify(Job(source="greenhouse", company="Acme", job_id="1", title="Software Engineer",
                            location=location, url="https://example.com/1")).channel
    assert at("King Abdullah Economic City") == "digest"
    assert at("Remote - EMEA") == "digest"
    for location in ("Troy, MI", "Remote", "Remote in US", "New York", "London; New York, NY", ""):
        assert at(location) == "apply_now", location