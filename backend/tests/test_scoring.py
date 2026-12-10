from backend.app.services.keyword_extractor import extract_keywords
from backend.app.services.scoring import score_keywords


def test_cplusplus_from_java_is_high_risk_transferable():
    job = "Required: C++ development, data structures, algorithms, multithreading."
    resume = "Built Java backend services using object-oriented programming, data structures, algorithms, and multithreading."
    keywords = extract_keywords(job, job_context=True)

    result = score_keywords(keywords, resume, rewrite_mode="transferable")

    assert result.match_score > 0
    assert any(
        match.term == "c++" and match.status == "transferable"
        for match in result.matched_keywords
    )
    assert any(item.term == "c++" for item in result.unsupported_keywords)


def test_exact_python_django_match():
    job = "Required Python and Django REST Framework experience with PostgreSQL."
    resume = "Developed Python Django REST Framework APIs with PostgreSQL."
    keywords = extract_keywords(job, job_context=True)

    result = score_keywords(keywords, resume, rewrite_mode="strict")

    assert result.match_score == 100
    assert result.target_met


def test_powerschool_min_qualifications_extracted_without_hr_noise():
    from backend.app.services.keyword_extractor import extract_qualification_requirements

    jd = """
    Minimum Qualifications
    1 year or less of relevant and related work experience.
    Bachelor's degree or equivalent, or equivalent years of relevant work experience.
    Travel occasionally, up to 5-10%, for key moments such as team summits.
    This position is subject to company on call policies.
    Hands-on experience with full-stack web development, including JavaScript/TypeScript, HTML, CSS, and React
    Working knowledge of server-side development and APIs, including RESTful services, authentication, data validation, and Node.js
    Understanding of databases and data access, including SQL, relational data models, and integrating application code with databases
    Solid software-engineering fundamentals, including Git, debugging, automated testing, code reviews
    """

    kws = extract_keywords(jd, job_context=True, use_ai=False)
    terms = {k.term for k in kws}
    for expected in ("javascript", "typescript", "html", "css", "react", "node.js", "authentication", "data validation", "sql", "relational data model", "git", "debugging", "automated testing", "code review"):
        assert expected in terms, f"Missing extracted keyword: {expected}"

    reqs = extract_qualification_requirements(jd, resume_text="Built React and TypeScript apps with PostgreSQL and SQL.")
    joined = "\n".join(reqs).lower()
    assert "debugging" in joined
    assert "html" in joined
    assert "travel occasionally" not in joined
    assert "on call" not in joined
    assert "1 year or less" not in joined


def test_portal_qualification_headers_and_series_c_not_c_language():
    from backend.app.services.keyword_extractor import extract_qualification_requirements

    jd = """
    Our $143M Series C raised at a $1.5B valuation powers developer tooling.
    You should have
    - Proficient understanding of JavaScript or TypeScript fundamentals, including React
    - Assist in maintaining and improving code quality by testing and debugging
    """
    kws = extract_keywords(jd, job_context=True, use_ai=False)
    terms = {k.term for k in kws}
    assert "c" not in terms
    assert "javascript" in terms
    assert "debugging" in terms

    reqs = extract_qualification_requirements(jd, resume_text="Built React apps.")
    assert len(reqs) == 2
    assert any("debugging" in r.lower() for r in reqs)


