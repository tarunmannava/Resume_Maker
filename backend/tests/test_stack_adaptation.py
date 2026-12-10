import pytest
from backend.app.services.job_analyzer import detect_target_stack
from backend.app.services.project_framing import build_stack_experience_framing_instructions


def test_detect_target_stack_dotnet():
    jd = "Experience with tools and technologies such as Microsoft .NET, C#, SQL, REST APIs, Power Platform, Power Apps, SharePoint Online."
    assert detect_target_stack(jd) == "dotnet"


def test_detect_target_stack_java():
    jd = "We are hiring a Senior Java Developer with Spring Boot 3.3, Microservices, and PostgreSQL."
    assert detect_target_stack(jd) == "java"


def test_detect_target_stack_node():
    jd = "Looking for a Full Stack Engineer with Node.js, React, TypeScript, and Express."
    assert detect_target_stack(jd) == "node"


def test_detect_target_stack_python():
    jd = "Hiring a Backend Python Engineer with Python 3.11, FastAPI, AsyncIO, and PostgreSQL."
    assert detect_target_stack(jd) == "python"


def test_detect_target_stack_ai():
    jd = "Hiring an AI Engineer with Python, LLMs, LangChain, RAG pipelines, and vector search."
    assert detect_target_stack(jd) == "ai"


def test_detect_target_stack_manual_override():
    jd = "We are hiring a Senior Java Developer with Spring Boot."
    # Manual override forces node or dotnet
    assert detect_target_stack(jd, user_override="node") == "node"
    assert detect_target_stack(jd, user_override="dotnet") == "dotnet"
    assert detect_target_stack(jd, user_override="C#") == "dotnet"


def test_cognizant_java_guardrail_present():
    instructions = build_stack_experience_framing_instructions("node")
    assert "COGNIZANT EXPERIENCE GUARDRAIL" in instructions
    assert "Cognizant MUST remain Java-focused" in instructions
    assert "NEVER replace Java with Node.js or Python" in instructions

    dotnet_instructions = build_stack_experience_framing_instructions("dotnet")
    assert "COGNIZANT EXPERIENCE (.NET / C# TARGET STACK)" in dotnet_instructions
    assert "C# / .NET, ASP.NET Core" in dotnet_instructions


def test_usf_stack_adaptation_instructions():
    dotnet_instructions = build_stack_experience_framing_instructions("dotnet")
    assert "MUST STAY Python" in dotnet_instructions
    assert "Do NOT rewrite USF or projects into .NET/C#" in dotnet_instructions

    java_instructions = build_stack_experience_framing_instructions("java")
    assert "MUST STAY Python" in java_instructions
    assert "Do NOT rewrite USF or projects into Java" in java_instructions

    node_instructions = build_stack_experience_framing_instructions("node")
    assert "Node.js, TypeScript, React" in node_instructions

    python_instructions = build_stack_experience_framing_instructions("python")
    assert "Python, FastAPI" in python_instructions

    ai_instructions = build_stack_experience_framing_instructions("ai")
    assert "Python, LLMs, RAG" in ai_instructions


def test_detect_target_stack_with_role_name():
    jd = "Build dashboards and data visualizations with Power BI, SQL Server, and REST APIs."
    # Role name explicitly specifying .NET forces dotnet stack
    assert detect_target_stack(jd, role_name=".NET Developer") == "dotnet"
    assert detect_target_stack(jd, role_name="Senior C# Software Engineer") == "dotnet"
    assert detect_target_stack(jd, role_name="Java Backend Engineer") == "java"
    assert detect_target_stack(jd, role_name="Full Stack TypeScript Developer") == "node"


def test_preserve_source_timing_metrics_restores_dropped_clauses():
    from backend.app.services.rewrite import preserve_source_timing_metrics

    original = r"""
\resumeItem{Eliminated N+1 query patterns, collapsing dozens of queries per request into single-digit round trips and cutting query time by ~70\% (from ~1s to ~300ms).}
\resumeItem{Parallelized validation so end-to-end validation time tracked the slowest validator instead of the sum, cutting latency by ~65\% (from ~2s to ~700ms).}
"""
    rewritten = r"""
\resumeItem{Eliminated N+1 query patterns, collapsing dozens of queries per request into single-digit round trips.}
\resumeItem{Parallelized validation with Task.WhenAll so end-to-end validation time tracked the slowest validator instead of the sum.}
"""
    restored = preserve_source_timing_metrics(original, rewritten)
    assert "300ms" in restored
    assert "700ms" in restored
    assert "~70\\%" in restored or "~70%" in restored.replace("\\%", "%")
    assert "~65\\%" in restored or "~65%" in restored.replace("\\%", "%")


def test_jenkins_cicd_bullet_survives_cognizant_cleanup():
    from backend.app.services.rewrite import clean_cognizant_guardrails

    latex = r"""
\resumeSubheading{Cognizant Technology Solutions}{Software Development Engineer}{Feb 2022}{Aug 2024}
\resumeItem{Extended the team's existing Jenkins CI/CD pipelines for build, test, and deployment of backend microservices.}
\resumeItem{Shipped Cognizant services with GitHub Actions and Cloudflare R2.}
\resumeSubheading{University of South Florida}{Software Engineer}{Jan 2025}{May 2026}
\resumeItem{Containerized application services with Docker and automated build, test, and deployment through GitHub Actions CI/CD pipelines.}
"""
    cleaned = clean_cognizant_guardrails(latex)
    assert "Jenkins CI/CD pipelines" in cleaned
    assert "Shipped Cognizant services" not in cleaned
    assert "GitHub Actions CI/CD pipelines" in cleaned


def test_adapt_resume_for_dotnet_purges_java():
    from backend.app.models.schemas import RewriteRequest
    from backend.app.services.rewrite import adapt_resume_for_dotnet

    java_resume = r"""
\documentclass{article}
\begin{document}
\begin{center}
{\Huge \textbf{Tarun Mannava}} \\
\textit{Software Engineer with 3+ years of experience building Java and Spring Boot applications.}
\end{center}
\section{SKILLS}
\begin{itemize}\item Java, Spring Boot, Spring MVC, Spring Security, jOOQ, JUnit, PostgreSQL\end{itemize}
\section{EXPERIENCE}
\begin{itemize}
\resumeSubheading{Cognizant Technology Solutions}{Software Development Engineer}{Feb 2022}{Aug 2024}
\resumeItemListStart
\resumeItem{Developed Java 11/Spring Boot microservices for policy onboarding and validation.}
\resumeItemListEnd
\end{itemize}
\end{document}
"""
    req = RewriteRequest(
        job_description="C# .NET Developer role",
        resume_latex=java_resume,
        role_name=".NET Developer",
    )
    dotnet_resume = adapt_resume_for_dotnet(java_resume, req)

    assert "C\\#" in dotnet_resume or "C#" in dotnet_resume
    assert ".NET 8" in dotnet_resume or "ASP.NET Core" in dotnet_resume
    assert "Spring Boot" not in dotnet_resume
    assert "Spring MVC" not in dotnet_resume
    assert "JUnit" not in dotnet_resume
    assert "jOOQ" not in dotnet_resume


def test_usf_adapts_to_dotnet_and_java():
    from backend.app.models.schemas import RewriteRequest
    from backend.app.services.rewrite import adapt_resume_for_dotnet, adapt_resume_for_java

    base_resume = r"""
\documentclass{article}
\begin{document}
\section{EXPERIENCE}
\begin{itemize}
\resumeSubheading{Cognizant Technology Solutions}{Software Development Engineer}{Feb 2022}{Aug 2024}
\resumeItemListStart
\resumeItem{Developed Java 11/Spring Boot microservices.}
\resumeItemListEnd
\resumeSubheading{University of South Florida}{Graduate Researcher, Software Engineer}{Jan 2025}{May 2026}
\resumeItemListStart
\resumeItem{Engineered a Python/Flask backend and real-time dual-model sandbox.}
\resumeItemListEnd
\end{itemize}
\end{document}
"""
    # .NET rewrite should adapt USF to ASP.NET Core / C#
    dotnet_req = RewriteRequest(
        job_description="C# .NET Developer role",
        resume_latex=base_resume,
        role_name=".NET Developer",
    )
    dotnet_res = adapt_resume_for_dotnet(base_resume, dotnet_req)
    assert "ASP.NET Core" in dotnet_res or "C#" in dotnet_res or "C\\#" in dotnet_res

    # Java rewrite should adapt USF to Java / Spring Boot
    java_req = RewriteRequest(
        job_description="Senior Java Spring Boot Engineer",
        resume_latex=base_resume,
        role_name="Java Developer",
    )
    java_res = adapt_resume_for_java(base_resume, java_req)
    assert "Spring Boot" in java_res or "Java 17" in java_res


def test_required_csharp_dotnet_beats_nice_to_have_java():
    jd_disney = """
    Required Education, Experience/Skills/Training:
    - 3+ years of work experience in a software engineering role.
    - Robust programming skills and strong experience in C#.NET
    - Strong understanding of SQL and stored procedures.

    Nice-To-Haves:
    - Experience with the following technologies is a plus: Java, Spring, Kafka, PostgreSQL.
    """
    assert detect_target_stack(jd_disney, use_ai=False) == "dotnet"

    jd_dot_net_space = "Looking for a software engineer to build C# dot net applications with SQL Server."
    assert detect_target_stack(jd_dot_net_space, use_ai=False) == "dotnet"



