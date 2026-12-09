from jobalerts.precheck import years_preferred, obvious_years_required


def test_plain_requirement_is_caught():
    found = obvious_years_required("Requirements\n- 5+ years of professional software experience")
    assert found[0] == 5


def test_ambiguous_wording_is_left_to_the_llm():
    assert obvious_years_required("- 2-5 years of experience") is None               # starts at 2
    assert obvious_years_required("- 5+ years of experience preferred") is None       # preferred
    assert obvious_years_required("- 3 years of coursework in CS") is None            # not experience
    assert obvious_years_required(
        "- BS and 3 years of experience, or MS and 1 year of experience") is None     # 1-year option


def test_preferred_section_is_skipped():
    text = "Minimum Qualifications\n- BS in CS\nPreferred Qualifications\n- 5+ years of experience"
    assert obvious_years_required(text) is None


def test_minimum_wording_counts_inside_soft_section():
    text = "Ideal Candidate\n- Minimum 5 years of experience"
    assert obvious_years_required(text)[0] == 5


def test_number_words_and_parentheses():
    assert obvious_years_required("- five (5) years of experience")[0] == 5
    assert obvious_years_required("- three-plus years of experience")[0] == 3


def test_years_without_the_word_experience():
    assert obvious_years_required("Requirements\n- 6+ years in software development")[0] == 6
    assert obvious_years_required("- 6+ years building distributed systems")[0] == 6
    assert obvious_years_required("- 4+ years of backend development")[0] == 4
    assert obvious_years_required("Acme was founded 10 years ago.") is None
    assert obvious_years_required("Open to students within 2 years of graduation.") is None



def test_soft_word_about_a_detail_keeps_the_years_required():
    assert obvious_years_required(
        "- A minimum of 4 years of administrative experience, ideally supporting executives.")[0] == 4
    assert obvious_years_required("- 4+ years of experience, preferably in fintech")[0] == 4
    assert obvious_years_required("- Ideally 4+ years of experience") is None
    assert years_preferred("- Ideally 4+ years of experience")[0] == 4



def test_including_a_smaller_number_still_requires_the_first():
    text = ("What we're looking for:\n"
            "Minimum of 4 years of administrative experience, including minimum of 2 years supporting VP "
            "and Director level executives within the tech industry.")
    assert obvious_years_required(text)[0] == 4
    assert obvious_years_required("- 3+ years of experience with Python and 2+ years with AWS")[0] == 3



def test_or_between_fields_is_not_an_alternative():
    text = ("- 5+ years of experience in QA automation or SDET roles, including at least 2–3 years "
            "designing test automation frameworks")
    assert obvious_years_required(text)[0] == 5
    assert obvious_years_required("- 2-3+ years of experience as an ML engineer") is None
    assert obvious_years_required("- Bachelor's and 3 years of experience, or Master's and 1 year of experience") is None



def test_yrs_and_yoe():
    assert obvious_years_required("- 5+ yrs of experience in software engineering")[0] == 5
    assert obvious_years_required("- 5+ YOE")[0] == 5



def test_up_to_is_a_ceiling():
    assert obvious_years_required("- Up to 3 years of experience in software or solutions roles") is None
    assert obvious_years_required("- 3+ years of experience (up to 5 years)")[0] == 3



def test_years_as_a_role():
    assert obvious_years_required("You are an operator. 3 to 5+ years as an all-source or open-source analyst.")[0] == 3
    assert obvious_years_required("- 3+ years supporting enterprise customers")[0] == 3



def test_requirements_from_your_december_alerts():
    # Decagon: requirements under an unrecognized heading, before "Even better if you have"
    assert obvious_years_required("What you'll need\n2+ years of experience in data science, analytics engineering.\n"
                                  "Even better if you have\nExperience with AI tools.", 2)[0] == 2
    # HexArmor: "Bachelors Degree preferred" is an item, not a Preferred heading
    assert obvious_years_required("EDUCATION AND EXPERIENCE\nBachelors Degree preferred\n"
                                  "2+ years of experience in professional setting", 2)[0] == 2
    # Unlimited Technology: brackets around the number
    assert obvious_years_required("[8+] years of experience in electronic security integration")[0] == 8
    # Ophelia: years without the word "experience"
    assert obvious_years_required("Statistical & ML depth: 3-5+ years of applied data science")[0] == 3
    # Lone Wolf and Beghou: "2 to 3 years" / "2 to 4 years'"
    assert obvious_years_required("2 to 3 years of experience in instructional design", 2)[0] == 2
    assert obvious_years_required("Bachelor's or Master's degree with 2 to 4 years' professional experience, "
                                  "or PhD.", 2)[0] == 2
    # Company intro is still ignored
    assert obvious_years_required("With over 20 years of experience serving customers, Acme leads.\n"
                                  "Requirements\n- Python") is None