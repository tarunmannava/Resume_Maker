import re
import logging
from pathlib import Path
from google import genai
from google.genai import types
from openai import OpenAI

from ..core.config import get_settings
from ..models.schemas import RewriteRequest, RewriteResponse
from .keyword_extractor import extract_keywords, extract_qualification_requirements
from .latex import latex_to_text, sanitize_latex_escaping
from .scoring import HIGH_RISK_DIRECT_SUBSTITUTIONS, score_keywords
from .job_analyzer import detect_target_stack, detect_details_with_keywords

logger = logging.getLogger("uvicorn.error")


SYSTEM_PROMPT_BASE = r"""You are an elite LaTeX Resume Architect and ATS Optimization Engine. Your goal is to maximize the candidate's ATS pass rating (90%–95%+) by adapting the candidate's provided LaTeX resume IN-PLACE to match the target job description (JD) with concrete engineering evidence, architectural depth, and quantifiable metrics.

CORE PRINCIPLE — WORDING & STACK ADAPTATION ONLY (NO SECTIONAL REPLACEMENT):
- You MUST preserve the exact LaTeX document class, preamble, custom commands (\resumeSubheading, \resumeJobHeading, \resumeProjectHeading, \resumeItem), sections (\section{Education}, \section{Experience}, \section{Projects}, \section{Technical Skills}), and layout of the SOURCE LATEX RESUME.
- Do NOT replace sections with unrelated templates, do NOT invent new sections (such as \section{SUMMARY} or \section{CERTIFICATIONS} if not present in the source), do NOT add a summary paragraph under the header if the source header has none, and do NOT invent or swap projects (keep AutoDocs and SkillBeacon as the projects).
- Keep the resume fitting cleanly in the same concise format: rewrite bullet wording, JD-relevant keywords, and the Technical Skills categories in-place.

MANDATORY OPERATIONAL RULES:
1. OUTPUT: Return pure compilable LaTeX starting from \documentclass to \end{document}. No markdown fences (no ```latex), no conversational text.
2. EXACT BULLET BUDGET INTEGRITY:
   - Preserve the exact bullet count per experience and project as present in the source LaTeX. Do NOT add new bullets (except GoSpace for Python roles when instructed), delete existing bullets, or split bullet items. Reword phrasing in-place to highlight target JD keywords, frameworks, and architectural patterns.
3. SECTION ORDER & EXPERIENCE ORDER:
   - For AI / ML roles: \section{Projects} MUST precede \section{Experience}.
   - For Java, .NET, Python, and Node.js roles: \section{Experience} MUST precede \section{Projects}.
   - Maintain Experience order:
     1. GoSpace (Sep 2026 -- Present) — ONLY when target stack is PYTHON or NODE.JS. Do NOT include or uncomment GoSpace for Java, .NET, or AI roles.
     2. For AI / ML, PYTHON, and NODE.JS roles (or whenever GoSpace is included): University of South Florida (SHIELD Lab) (Jan 2025 -- May 2026) precedes Cognizant Technology Solutions (Feb 2022 -- Aug 2024) for strict reverse chronology (2026 -> 2025 -> 2022).
     3. For Java and .NET roles (without GoSpace): Cognizant Technology Solutions (Feb 2022 -- Aug 2024) precedes University of South Florida (SHIELD Lab) (Jan 2025 -- May 2026).
   - Preserve the header contact line and URLs (linkedin.com/in/tarunmannava, github.com/tarunmannava, skillbeacon-six.vercel.app) verbatim.
4. BULLET STYLE & METRIC PRESERVATION:
   - Pattern: strong past-tense verb + specific mechanism (what was built/changed and with which tool) + structural or measured outcome.
   - NEVER invent new percentage gains or multipliers not in the source.
   - Preserve every source metric verbatim: '20K+ peak hourly requests' (Cognizant only), '65\% (2s $\rightarrow$ 700ms)', '70\% (1s $\rightarrow$ 300ms)', and '60+ biomedical students and faculty' (USF SHIELD Lab).
   - Keep each bullet concise (<= 2 rendered lines) and 100% clean plain text (no \textbf{...} inside \resumeItem{...}, except keeping existing numbers if desired or plain text).
   - STRICT 1-PAGE FIT: Keep bullet phrasing crisp so the entire resume fits cleanly on 1 page with zero spillover of Technical Skills onto Page 2.
   - NATURAL MINIMUM QUALIFICATION COVERAGE (ANTI-SLOP): Weave every required technical skill and software-engineering fundamental from the JD's Minimum/Required Qualifications and keyword gaps (e.g., debugging, automated testing, code reviews, Git, JavaScript, HTML, CSS, authentication, data validation, relational data models) naturally across relevant Experience/Project bullets and Technical Skills. Spread them out where each fits—NEVER copy-paste the same phrase (such as "with JavaScript, HTML, and CSS") across multiple bullets, NEVER end bullets with robotic laundry lists, and NEVER add unbacked or competing frameworks (such as Vue alongside React, or DynamoDB without bullet context) into Technical Skills alone.
5. STACK-SPECIFIC WORDING & SKILLS RULES (MATCHED TO DETECTED TARGET STACK):
   - JAVA: Keep Cognizant (Java 11/Spring Boot, MongoDB, SQL Server, CompletableFuture, JPA/Hibernate, Spring Security OAuth2/JWT, AWS Cognito, AWS EKS, Jenkins, React/TypeScript) and USF SHIELD Lab (Java 21, React/TypeScript, Groq, Hugging Face, Transformers.js, OAuth2 PKCE, Supabase PostgreSQL, Docker, DigitalOcean, GitHub Actions). Adapt bullet phrasing and Technical Skills to emphasize Java/Spring Boot JD keywords.
   - .NET / C#: Adapt Cognizant and USF SHIELD Lab wording in-place to C# / .NET 8 / ASP.NET Core / Entity Framework Core / LINQ / async-await & Task.WhenAll / Azure AD (Entra ID) / AKS / xUnit & Moq. Update Technical Skills in-place to .NET equivalents (C#, .NET 8, ASP.NET Core, Entity Framework Core, LINQ, xUnit, Moq, Azure). Keep AutoDocs and SkillBeacon authentic in Python/FastAPI.
   - PYTHON: Include GoSpace (Sep 2026 -- Present: React/TypeScript/Zustand spatial tool, Python/FastAPI REST APIs, PostgreSQL + JSONB/SQLAlchemy, AWS S3 presigned URLs & Docker) as the top Experience entry, alongside USF SHIELD Lab (emphasizing Python/FastAPI/LLM sandbox) and Cognizant (Java 11/Spring Boot enterprise foundation). Emphasize Python/FastAPI/SQLAlchemy/RabbitMQ/PostgreSQL in Technical Skills.
   - NODE.JS / FULLSTACK: Include GoSpace (Sep 2026 -- Present: React 19/TypeScript/Zustand spatial tool, Node.js/Express REST microservices in TypeScript, PostgreSQL + JSONB/Prisma ORM, AWS S3 presigned URLs & Docker) as the top Experience entry, alongside Cognizant and USF SHIELD Lab. Emphasize TypeScript, React, Node.js, Express, Next.js, and REST APIs in Technical Skills. Keep AutoDocs and SkillBeacon authentic.
   - AI / ML: Emphasize LangGraph, MCP, RAG, pgvector, LangSmith, Groq, Hugging Face, Transformers.js, LLM evaluation, and deterministic guardrails across Projects (ProofStack and AutoDocs — placed before Experience) and USF SHIELD Lab, and align Technical Skills to AI/ML JD keywords.
6. SYNTAX INTEGRITY:
   - Escape all percentages as \% (e.g. 70\%) and ampersands as \& (e.g. Databases \& Messaging).
   - Do NOT claim GitHub Actions, RabbitMQ, or Cloudflare R2 in Cognizant (Jenkins CI/CD stays in Cognizant; GitHub Actions stays in USF SHIELD Lab).
"""

SYSTEM_PROMPT_TITLE_ALIGNMENT = """
TITLE ALIGNMENT MODE IS ENABLED. Additional rules:
- You MAY adjust the candidate's job titles in the LaTeX to better align with the target role name provided, but ONLY within these strict boundaries:
  1. The new title must be a genuine synonym or a level-appropriate variant of the original title (e.g. "Software Developer" -> "Software Engineer", "Jr. Developer" -> "Junior Software Engineer", "Backend Developer" -> "Backend Engineer").
  2. Do NOT change a title to a completely different discipline (e.g. do NOT change "Frontend Developer" to "DevOps Engineer" or "Data Scientist").
  3. Do NOT inflate seniority beyond what is defensible (e.g. do NOT change "Junior Developer" to "Senior Engineer" or "Lead").
  4. Do NOT invent titles that were never held.
  5. If the original title is already a close match to the target role, leave it unchanged.
"""


def build_system_prompt(align_titles: bool) -> str:
    if align_titles:
        return SYSTEM_PROMPT_BASE.rstrip() + "\n" + SYSTEM_PROMPT_TITLE_ALIGNMENT
    return SYSTEM_PROMPT_BASE


def build_user_prompt(
    request: RewriteRequest,
    missing_terms: list[str],
    unsupported_terms: list[str],
    target_stack: str,
    industry: str,
    min_qual_requirements: list[str] | None = None,
) -> str:
    confirmed = ", ".join(request.confirmed_skills) or "None provided"
    banned = ", ".join(request.banned_skills) or "None provided"
    company_context = request.company_context or "None provided"
    notes = request.extra_user_notes or "None provided"
    target_role = request.role_name or "Not specified"
    target_location = request.target_location or "Not specified (preserve existing)"

    # Determine stack instructions based on target_stack matrix
    if target_stack == "dotnet":
        stack_instruction = (
            "STACK ADAPTATION (.NET / C#): Adapt Cognizant and USF (SHIELD Lab) wording in-place to C#, .NET 8, ASP.NET Core, "
            "Entity Framework Core, LINQ, async/await + Task.WhenAll, Azure AD (Entra ID), AKS, and xUnit/Moq. "
            "Update Technical Skills in-place to .NET equivalents. Keep AutoDocs and SkillBeacon authentic in Python/FastAPI. "
            "Do NOT include GoSpace."
        )
        order_instruction = "SECTION ORDER: \\section{Experience} MUST precede \\section{Projects}."
    elif target_stack == "java":
        stack_instruction = (
            "STACK ADAPTATION (JAVA): Keep Cognizant (Java 11/Spring Boot, MongoDB, SQL Server, CompletableFuture, JPA/Hibernate, "
            "Spring Security OAuth2/JWT, AWS Cognito, AWS EKS, Jenkins, React/TypeScript) and USF (SHIELD Lab) (Java 21, React/TypeScript, "
            "Groq, Hugging Face, Transformers.js, OAuth2 PKCE, Supabase PostgreSQL, Docker, DigitalOcean, GitHub Actions). "
            "Refine bullet wording and Technical Skills in-place to match the Java JD keywords. Do NOT include GoSpace."
        )
        order_instruction = "SECTION ORDER: \\section{Experience} MUST precede \\section{Projects}."
    elif target_stack == "node":
        stack_instruction = (
            "STACK ADAPTATION (NODE.JS / TYPESCRIPT): Include GoSpace (Sep 2026 -- Present) as the top Experience entry using \\resumeJobHeading "
            "(React 19/TypeScript/Zustand spatial tool, Node.js/Express REST microservices in TypeScript, PostgreSQL + JSONB/Prisma ORM, AWS S3 presigned URLs & Docker), "
            "followed in strict reverse-chronological order by University of South Florida (SHIELD Lab) (Jan 2025 -- May 2026) and Cognizant Technology Solutions (Feb 2022 -- Aug 2024). "
            "Emphasize TypeScript, React, Node.js, Express, Next.js, and REST APIs in-place across Experience and Technical Skills while keeping AutoDocs and SkillBeacon authentic."
        )
        order_instruction = "SECTION ORDER: \\section{Experience} MUST precede \\section{Projects}."
    elif target_stack == "ai":
        stack_instruction = (
            "STACK ADAPTATION (AI / ML): Feature ProofStack (MCP-backed corrective RAG with LangGraph, PostgreSQL pgvector HNSW, and LangSmith) "
            "and AutoDocs in Projects (placed before Experience), and place University of South Florida (SHIELD Lab) BEFORE Cognizant Technology Solutions in Experience. "
            "Emphasize Python, LangGraph, MCP, RAG, pgvector, LangSmith, Groq, Hugging Face, Transformers.js, and FastAPI in Technical Skills. "
            "Do NOT include GoSpace."
        )
        order_instruction = "SECTION ORDER: \\section{Projects} MUST strictly precede \\section{Experience}."
    else:  # python
        stack_instruction = (
            "STACK ADAPTATION (PYTHON): Include GoSpace (Sep 2026 -- Present) as the top Experience entry using \\resumeJobHeading "
            "(React/TypeScript/Zustand spatial tool, Python/FastAPI REST APIs, PostgreSQL + JSONB/SQLAlchemy, AWS S3 presigned URLs & Docker), "
            "followed in strict reverse-chronological order by University of South Florida (SHIELD Lab) (Jan 2025 -- May 2026) and Cognizant Technology Solutions (Feb 2022 -- Aug 2024). Emphasize Python, FastAPI, SQLAlchemy, RabbitMQ, and PostgreSQL in-place across Experience and Technical Skills."
        )
        order_instruction = "SECTION ORDER: \\section{Experience} MUST precede \\section{Projects}."

    missing_str = ", ".join(missing_terms) if missing_terms else "None (strong initial keyword match)"
    min_qual_block = ""
    if min_qual_requirements:
        formatted_reqs = "\n".join(f"  - {req}" for req in min_qual_requirements)
        min_qual_block = (
            "\nMINIMUM QUALIFICATIONS TO COVER NATURALLY (WEAVE INTO BULLETS & SKILLS WITHOUT ROBOTIC LISTS):\n"
            f"{formatted_reqs}\n"
        )

    prompt = f"""TARGET JOB DESCRIPTION:
{request.job_description}

TARGET ROLE NAME: {target_role}
TARGET LOCATION (CITY, STATE): {target_location}
TARGET INDUSTRY CONTEXT: {industry}
DETECTED PRIMARY STACK: {target_stack.upper()}
IDENTIFIED ATS CRITERIA & KEYWORD GAPS TO RESOLVE: {missing_str}{min_qual_block}
COMPANY CONTEXT: {company_context}
USER CONFIRMED SKILLS: {confirmed}
BANNED SKILLS (DO NOT INCLUDE): {banned}
EXTRA USER NOTES: {notes}

CRITICAL INSTRUCTIONS:
- {order_instruction}
- {stack_instruction}
- WORDING & STACK UPDATE ONLY: Rewrite wording and stack keywords in-place within the source template's exact structure and bullet count. Do NOT inject a summary paragraph, CERTIFICATIONS section, or legacy projects.
- METRIC PRESERVATION: Keep source metrics verbatim ('20K+ peak hourly requests', '65\\% (2s $\\rightarrow$ 700ms)', '70\\% (1s $\\rightarrow$ 300ms)', '60+ biomedical students and faculty'). Do NOT invent new percentage gains.
- Clean bullets: Pure plain text with ZERO \\textbf{{...}} inside \\resumeItem{{...}}.

SOURCE LATEX RESUME TO REWRITE:
{request.resume_latex}

Please output the complete, rewritten LaTeX document below from \\documentclass to \\end{{document}} without markdown fences.
"""
    return prompt


def generate_with_openai(prompt: str, align_titles: bool = False) -> tuple[str | None, str | None]:
    settings = get_settings()
    if not settings.openai_api_key:
        return None, "OpenAI API key not configured"
    client = OpenAI(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
    )
    is_preset = bool(settings.openai_model and settings.openai_model.startswith("@"))
    
    messages = []
    if not is_preset:
        messages.append({"role": "system", "content": build_system_prompt(align_titles)})
    messages.append({"role": "user", "content": prompt})

    kwargs = {
        "model": settings.openai_model,
        "messages": messages,
    }
    if not is_preset:
        kwargs["temperature"] = 0.3
        kwargs["top_p"] = 0.95
        kwargs["max_tokens"] = settings.max_output_tokens

    if not is_preset and settings.openai_base_url and "nvidia.com" in settings.openai_base_url:
        kwargs["extra_body"] = {
            "chat_template_kwargs": {
                "thinking": True,
                "reasoning_effort": "high",
            }
        }
    elif not is_preset and settings.openai_base_url and "openrouter.ai" in settings.openai_base_url:
        kwargs["extra_body"] = {
            "reasoning": {
                "effort": "medium"
            }
        }
    try:
        completion = client.chat.completions.create(**kwargs)
        if completion.choices and len(completion.choices) > 0:
            return completion.choices[0].message.content, None
        return None, "OpenAI returned empty completion choices"
    except Exception as exc:
        logger.error("OpenAI/OpenRouter call failed: %s", exc)
        return None, f"OpenAI error: {exc}"


def generate_with_gemini(prompt: str, align_titles: bool = False) -> tuple[str | None, str | None]:
    settings = get_settings()
    if not settings.gemini_api_key:
        return None, "Gemini API key not configured"
    client = genai.Client(api_key=settings.gemini_api_key)
    response = client.models.generate_content(
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=build_system_prompt(align_titles),
            temperature=0.25,
            max_output_tokens=settings.max_output_tokens,
        ),
    )
    if response.candidates and len(response.candidates) > 0:
        return response.text, None
    return None, "Gemini returned empty response"


def generate_rewrite(prompt: str, align_titles: bool = False) -> tuple[str | None, str, str | None]:
    settings = get_settings()
    provider = settings.ai_provider.lower().strip()
    if provider == "gemini":
        text, err = generate_with_gemini(prompt, align_titles)
        return text, "gemini", err
    if provider == "openai":
        text, err = generate_with_openai(prompt, align_titles)
        return text, "openai", err
    return None, provider, f"Unsupported AI provider '{provider}'"


def repair_truncated_latex(latex: str) -> str:
    """Repairs truncated LaTeX code by balancing braces, closing custom lists, and ending open environments."""
    # If it already ends with \end{document} AND has substantial, meaningful body content, no repair needed
    if latex.strip().endswith(r"\end{document}"):
        if r"\begin{document}" in latex:
            body_start = latex.find(r"\begin{document}") + len(r"\begin{document}")
            body_end = latex.rfind(r"\end{document}")
            body_content = latex[body_start:body_end].strip()
            has_semantic_content = (
                len(body_content) > 100
                and any(marker in body_content for marker in (
                    "\\section", "\\resumeItem", "\\resumeSubheading",
                    "\\resumeProject", "\\resumeSubHeadingListStart",
                ))
            )
            if has_semantic_content:
                return latex
        else:
            return latex

    # Remove any trailing incomplete backslash commands or partial macros at the very end
    latex = re.sub(r"\\[a-zA-Z]*$", "", latex)

    # Balance braces (ignoring escaped ones \{ and \})
    clean_text = re.sub(r"\\\{", "", latex)
    clean_text = re.sub(r"\\\}", "", clean_text)
    
    open_braces = clean_text.count("{")
    close_braces = clean_text.count("}")
    if open_braces > close_braces:
        latex += "}" * (open_braces - close_braces)

    # Close custom lists if they are open
    item_list_starts = latex.count(r"\resumeItemListStart")
    item_list_ends = latex.count(r"\resumeItemListEnd")
    if item_list_starts > item_list_ends:
        latex += "\n" + (r"\resumeItemListEnd" * (item_list_starts - item_list_ends))

    sub_list_starts = latex.count(r"\resumeSubHeadingListStart")
    sub_list_ends = latex.count(r"\resumeSubHeadingListEnd")
    if sub_list_starts > sub_list_ends:
        latex += "\n" + (r"\resumeSubHeadingListEnd" * (sub_list_starts - sub_list_ends))

    # Balance standard LaTeX environments
    stack = []
    tokens = re.finditer(r"\\(begin|end)\{([^}]+)\}", latex)
    for match in tokens:
        cmd, env = match.groups()
        if cmd == "begin":
            stack.append(env)
        elif cmd == "end":
            if stack and stack[-1] == env:
                stack.pop()

    for env in reversed(stack):
        latex += f"\n\\end{{{env}}}"

    # Ensure it ends with \end{document} if \begin{document} was present
    if r"\begin{document}" in latex and r"\end{document}" not in latex:
        latex += "\n\\end{document}"

    return latex


def remove_inline_bolding_from_bullets(latex_str: str) -> str:
    """
    Strips \\textbf{} markup from within resume bullet items (\\resumeItem{...})
    while preserving \\textbf{} in section headers, company names, and skill categories.
    """
    def unwrap_bullet(match: re.Match) -> str:
        content = match.group(1)
        while "\\textbf{" in content:
            content = re.sub(r"\\textbf\{([^{}]+)\}", r"\1", content)
        return f"\\resumeItem{{{content}}}"

    return re.sub(r"\\resumeItem\{((?:[^{}]|\{[^{}]*\})*)\}", unwrap_bullet, latex_str)


def enforce_reverse_chronological_experience(latex: str, target_stack: str | None = None) -> str:
    """Ensure Experience entries follow stack-appropriate order."""
    exp_match = re.search(
        r"(\\section\{(?:EXPERIENCE|Work Experience)\}\s*(?:%[^\n]*\n\s*)*(?:\\resumeSubHeadingListStart|\\begin\{itemize\}|\\begin\{enumerate\})\s*)(.*?)(\s*(?:\\resumeSubHeadingListEnd|\\end\{itemize\}|\\end\{enumerate\}))",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if not exp_match:
        return latex

    header, body, footer = exp_match.groups()
    # Strip commented-out lines so commented roles (e.g. % \resumeJobHeading{GoSpace}...)
    # are never accidentally uncommented during entry splitting.
    uncommented_body = "\n".join(
        ln for ln in body.splitlines() if not ln.lstrip().startswith("%")
    )
    entries = [
        e for e in re.split(r"(?m)(?=^[ \t]*\\resume(?:Subheading|JobHeading))", uncommented_body)
        if e.strip()
    ]
    gospace_entry = [e for e in entries if "GoSpace" in e]
    usf_entry = [e for e in entries if ("University of South Florida" in e or "South Florida" in e) and e not in gospace_entry]
    cog_entry = [e for e in entries if "Cognizant" in e and e not in gospace_entry and e not in usf_entry]
    other_entries = [e for e in entries if e not in gospace_entry and e not in usf_entry and e not in cog_entry]

    uses_new_template = r"\resumeJobHeading" in latex
    is_ai = (target_stack or "").lower().strip() == "ai"
    if uses_new_template and not is_ai and not gospace_entry:
        reordered_entries = cog_entry + usf_entry + other_entries
    else:
        reordered_entries = gospace_entry + usf_entry + cog_entry + other_entries
    if reordered_entries:
        reordered_body = "\n\n  ".join(e.strip() for e in reordered_entries).strip()
        return latex[: exp_match.start(0)] + header + "\n  " + reordered_body + "\n" + footer + latex[exp_match.end(0) :]
    return latex


# Backward-compatible alias
reorder_experience_for_java = enforce_reverse_chronological_experience


def update_contact_location(latex_str: str, target_location: str | None) -> str:
    """
    Updates the city, state in \\resumeHeadingContact if target_location is provided.
    """
    if not target_location or not target_location.strip():
        return latex_str
    
    loc = target_location.strip()
    # Match \newcommand{\resumeHeadingContact}{City, ST ... or {Seattle, WA ...
    pattern = r"(\\newcommand\{\\resumeHeadingContact\}\{)[^\\}]+?(\s*\\hspace\{0\.4em\}\\resumeSep)"
    if re.search(pattern, latex_str):
        return re.sub(pattern, rf"\g<1>{loc}\g<2>", latex_str, count=1)
    
    # Alternatively in \begin{center} ... City, ST ...
    alt_pattern = r"((\\begin\{center\}\s*\{\\Huge\s*\\textbf\{[^}]+\}\}\s*\\\\(?:\[\d+pt\])?\s*\\small\s*)(?:[A-Za-z\s]+,\s*[A-Z]{2}))"
    if re.search(alt_pattern, latex_str):
        return re.sub(alt_pattern, rf"\g<2>{loc}", latex_str, count=1)
    
    return latex_str


def preserve_certifications_section(original_latex: str, rewritten_latex: str) -> str:
    """Ensures the candidate's original certifications are preserved and never lost or emitted empty."""
    orig_match = re.search(
        r"(\\section\{(?:CERTIFICATIONS|CERTIFICATION)\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        original_latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if not orig_match:
        # Original has no certifications; strip any empty or hallucinated certifications block from rewritten
        return re.sub(
            r"\\section\{(?:CERTIFICATIONS|CERTIFICATION)\}\s*(?:\\begin\{[^{}]*\}\[[^\]]*\]|\\begin\{[^{}]*\}|\s|%[^\n]*)*(?:\\end\{[^{}]*\}|\Z|(?=\\section\{))",
            "",
            rewritten_latex,
            flags=re.IGNORECASE,
        )

    orig_cert_block = orig_match.group(1).strip()

    # Check if rewritten has certifications
    rewritten_match = re.search(
        r"(\\section\{(?:CERTIFICATIONS|CERTIFICATION)\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        rewritten_latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if rewritten_match:
        # Check if rewritten block is missing items or has no content
        rewritten_block = rewritten_match.group(1)
        cleaned_content = re.sub(r"\\(?:section|begin|end|small|large|Huge|item)\b(\[[^\]]*\])?(\{.*?\})?", "", rewritten_block)
        cleaned_content = re.sub(r"[{}\s%]", "", cleaned_content)
        if len(cleaned_content) < 5:  # empty or missing certification text
            # Replace with original certification block
            rewritten_latex = (
                rewritten_latex[: rewritten_match.start(1)]
                + orig_cert_block
                + "\n\n"
                + rewritten_latex[rewritten_match.end(1) :]
            )
    else:
        # Rewritten completely omitted certifications; insert before \end{document}
        end_doc_idx = rewritten_latex.find(r"\end{document}")
        if end_doc_idx != -1:
            rewritten_latex = (
                rewritten_latex[:end_doc_idx].rstrip()
                + "\n\n"
                + orig_cert_block
                + "\n\n"
                + rewritten_latex[end_doc_idx:]
            )
    return rewritten_latex


_QUERY_TIME_CLAUSE = "cutting query time by ~70\\% (from ~1s to ~300ms)"
_LATENCY_CLAUSE = "cutting latency by ~65\\% (from ~2s to ~700ms)"


def _has_timing_marker(latex: str, marker: str) -> bool:
    flat = latex.replace("\\%", "%")
    return marker in flat


def _append_metric_clause(latex: str, bullet_re: str, clause: str) -> str:
    def repl(match: re.Match) -> str:
        body = match.group(1).rstrip()
        if body.endswith("."):
            body = body[:-1].rstrip()
        return "\\resumeItem{" + body + " and " + clause + ".}"

    updated, count = re.subn(bullet_re, repl, latex, count=1, flags=re.DOTALL)
    return updated if count else latex


def preserve_source_timing_metrics(original: str, rewritten: str) -> str:
    """Puts Cognizant query-time and latency figures back when a rewrite drops them."""
    if _has_timing_marker(original, "300ms") and not _has_timing_marker(rewritten, "300ms"):
        rewritten = _append_metric_clause(
            rewritten,
            r"\\resumeItem\{([^}]*(?:N\+1|single-digit round trips)[^}]*)\}",
            _QUERY_TIME_CLAUSE,
        )
    if _has_timing_marker(original, "700ms") and not _has_timing_marker(rewritten, "700ms"):
        rewritten = _append_metric_clause(
            rewritten,
            r"\\resumeItem\{([^}]*(?:slowest validator|Task\.WhenAll|CompletableFuture)[^}]*)\}",
            _LATENCY_CLAUSE,
        )
    return rewritten


def clean_cognizant_guardrails(latex: str) -> str:
    """Removes GitHub Actions, RabbitMQ, or Cloudflare from Cognizant. Jenkins CI/CD stays."""
    cog_match = re.search(
        r"(\\resume(?:Subheading|JobHeading)\s*\{[^}]*Cognizant.*?)(\s*\\resume(?:Subheading|JobHeading)|\s*\\resumeSubHeadingListEnd|\s*\\end\{itemize\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if cog_match:
        cog_block = cog_match.group(1)
        cleaned_cog = re.sub(
            r"\\resumeItem\{[^}]*(?:GitHub Actions|RabbitMQ|Cloudflare)[^}]*\}\s*",
            "",
            cog_block,
            flags=re.IGNORECASE,
        )
        if cleaned_cog != cog_block:
            latex = latex[: cog_match.start(1)] + cleaned_cog + latex[cog_match.start(2) :]
    return latex


DOTNET_COGNIZANT_BLOCK = r"""  \resumeSubheading
    {Cognizant Technology Solutions}{Software Development Engineer}{Feb 2022}{Aug 2024}
  \resumeItemListStart
    \resumeItem{Developed C\# and ASP.NET Core (.NET 6/8) microservices for policy onboarding and validation on a healthcare insurance platform, exposing Swagger/OpenAPI-documented REST APIs and persisting client metadata in MongoDB and relational records in SQL Server at 20K+ peak hourly requests.}
    \resumeItem{Eliminated N+1 query patterns in policy audit and reporting endpoints by replacing per-row lookups with batched LINQ queries, Entity Framework Core eager loading, composite indexes, and SQL Server stored procedures, collapsing dozens of queries per request into single-digit round trips and cutting query time by ~70\% (from ~1s to ~300ms).}
    \resumeItem{Implemented multi-tier Redis distributed caching with IDistributedCache and deploy-time warm-up for policy reference data, moving the bulk of repeated read traffic off SQL Server during peak onboarding windows.}
    \resumeItem{Monitored microservice health and debugged production issues using Azure Monitor and Application Insights logs and metrics.}
    \resumeItem{Supported DevOps practices by containerizing backend services with Docker and deploying them to Azure Container Apps, enabling consistent multi-region rollouts.}
    \resumeItem{Extended the team's existing Jenkins CI/CD pipelines for build, test, and deployment of backend microservices.}
    \resumeItem{Parallelized validation workflows with async/await and Task.WhenAll, replacing sequential downstream calls with concurrent execution so end-to-end validation time tracked the slowest validator instead of the sum, cutting latency by ~65\% (from ~2s to ~700ms).}
    \resumeItem{Refactored duplicate business logic across 8+ microservices into shared ASP.NET Core service-layer components following SOLID principles, with centralized exception-handling middleware and request validation.}
    \resumeItem{Secured REST endpoints with ASP.NET Core authentication, OAuth2, and JWT integrated with Azure AD (Microsoft Entra ID), implementing role-based authorization policies.}
    \resumeItem{Raised backend coverage to 70\% with xUnit and Moq on onboarding and validation workflows. Added structured logging and application metrics, and released the services through Azure DevOps build and release pipelines.}
  \resumeItemListEnd"""

JAVA_COGNIZANT_BLOCK = r"""  \resumeSubheading
    {Cognizant Technology Solutions}{Software Development Engineer}{Feb 2022}{Aug 2024}
  \resumeItemListStart
    \resumeItem{Developed Java 11 and Spring Boot microservices for policy onboarding and validation on a healthcare insurance platform, exposing REST APIs and persisting client metadata in MongoDB and relational records in SQL Server at 20K+ peak hourly requests.}
    \resumeItem{Eliminated N+1 query patterns in policy audit and reporting endpoints by replacing per-row lookups with batched Spring Data JPA/Hibernate fetches and composite indexes across PostgreSQL and SQL Server, collapsing dozens of queries per request into single-digit round trips and cutting query time by ~70\% (from ~1s to ~300ms).}
    \resumeItem{Implemented multi-tier Redis caching with deploy-time warm-up for policy reference data, moving the bulk of read traffic off SQL Server during peak onboarding windows.}
    \resumeItem{Monitored microservice health and debugged production issues using AWS CloudWatch logs and metrics.}
    \resumeItem{Supported DevOps practices by containerizing backend services with Docker and deploying them to AWS ECS, enabling consistent multi-region rollouts.}
    \resumeItem{Extended the team's existing Jenkins CI/CD pipelines for build, test, and deployment of backend microservices.}
    \resumeItem{Parallelized validation workflows with CompletableFuture and ExecutorService, replacing sequential downstream calls with concurrent execution so end-to-end validation time tracked the slowest validator instead of the sum, cutting latency by ~65\% (from ~2s to ~700ms).}
    \resumeItem{Refactored duplicate business logic across 8+ microservices into shared Spring Boot service-layer components with centralized exception handling and Spring MVC request validation.}
    \resumeItem{Secured REST endpoints with Spring Security OAuth2 and AWS Cognito, implementing JWT authentication and role-based access control for enterprise IAM.}
    \resumeItem{Developed JUnit 5 and Mockito test suites covering business-critical onboarding and validation workflows, raising backend coverage to 70\%.}
  \resumeItemListEnd"""

DOTNET_GOSPACE_BLOCK = r"""  \resumeSubheading
    {GoSpace}{Software Engineer}{Sep 2026}{Present}
  \resumeItemListStart
    \resumeItem{Engineered an interactive spatial site-planning tool in React 19, TypeScript, and Zustand, enabling field electricians and project managers to overlay EV chargers, electrical panels, conduit runs, and ADA stalls directly onto aerial site imagery.}
    \resumeItem{Developed RESTful Web APIs using C\# and ASP.NET Core (.NET 8) to digitize EV charger intake surveys across 7 compliance sections (breaker panel schedules, transformer kVA, conduit trenching, and utility demand).}
    \resumeItem{Designed PostgreSQL relational schemas and JSONB columns with Entity Framework Core and LINQ to persist semi-structured checklist payloads and canvas coordinates, using composite indexing for sub-50ms query lookups.}
    \resumeItem{Implemented an automated document pipeline using AWS S3 with presigned URLs to handle direct mobile uploads of high-resolution site photos and utility bills, containerizing services with Docker and generating permit-ready vector PDF exhibits.}
  \resumeItemListEnd"""

JAVA_GOSPACE_BLOCK = r"""  \resumeSubheading
    {GoSpace}{Software Engineer}{Sep 2026}{Present}
  \resumeItemListStart
    \resumeItem{Engineered an interactive spatial site-planning tool in React 19, TypeScript, and Zustand, enabling field electricians and project managers to overlay EV chargers, electrical panels, conduit runs, and ADA stalls directly onto aerial site imagery.}
    \resumeItem{Developed RESTful backend microservices using Java 17 and Spring Boot to digitize EV charger intake surveys across 7 compliance sections (breaker panel schedules, transformer kVA, conduit trenching, and utility demand).}
    \resumeItem{Designed PostgreSQL schemas combining relational tables with JSONB to persist semi-structured electrical checklist payloads and canvas coordinate documents, utilizing Spring Data JPA and composite indexing for sub-50ms query lookups.}
    \resumeItem{Implemented an automated document pipeline using AWS S3 with presigned URLs to handle direct mobile uploads of high-resolution site photos and utility bills, containerizing services with Docker and generating permit-ready vector PDF exhibits.}
  \resumeItemListEnd"""

NODE_GOSPACE_BLOCK = r"""  \resumeSubheading
    {GoSpace}{Software Engineer}{Sep 2026}{Present}
  \resumeItemListStart
    \resumeItem{Built an interactive spatial site-planning tool in React 19, TypeScript, HTML, CSS, and Zustand, overlaying EV chargers, panels, and conduit runs onto aerial imagery.}
    \resumeItem{Developed Node.js and Express REST microservices in TypeScript for EV charger intake surveys with input data validation across 7 compliance sections.}
    \resumeItem{Designed PostgreSQL relational data models and JSONB schemas with Prisma ORM and composite indexing for sub-50ms lookups.}
    \resumeItem{Implemented an AWS S3 presigned-URL mobile upload pipeline and Dockerized PDF exhibit services, using Git, automated Jest tests, and code reviews.}
  \resumeItemListEnd"""

PYTHON_GOSPACE_BLOCK = r"""  \resumeSubheading
    {GoSpace}{Software Engineer}{Sep 2026}{Present}
  \resumeItemListStart
    \resumeItem{Built an interactive spatial site-planning tool in React 19, TypeScript, HTML, CSS, and Zustand, overlaying EV chargers, panels, and conduit runs onto aerial imagery.}
    \resumeItem{Developed asynchronous Python and FastAPI REST APIs for EV charger intake surveys with Pydantic data validation across 7 compliance sections.}
    \resumeItem{Designed PostgreSQL relational data models and JSONB schemas with SQLAlchemy and composite indexing for sub-50ms lookups.}
    \resumeItem{Implemented an AWS S3 presigned-URL mobile upload pipeline and Dockerized PDF exhibit services, using Git, automated pytest suites, and code reviews.}
  \resumeItemListEnd"""

DOTNET_USF_BLOCK = r"""  \resumeSubheading
    {University of South Florida}{Software Engineer}{Jan 2025}{Aug 2026}
  \resumeItemListStart
    \resumeItem{Prototyped a Behavioral Health Workflow Platform supporting session tracking, therapist workflows, and clinic resource utilization for behavioral health services.}
    \resumeItem{Engineered C\# and .NET 8 microservices to model therapist productivity, billable vs. non-billable hours, session activity, and physical room utilization across daily, weekly, and monthly reporting periods, exposing Swagger/OpenAPI-documented APIs.}
    \resumeItem{Built PostgreSQL data pipelines using Entity Framework Core and LINQ to organize session and operational data for utilization and financial analysis.}
    \resumeItem{Implemented AWS Cognito and PostgreSQL synchronization for role-based access across 7 user roles (patient, BCBA, BA, org owner, scheduler, admin, system admin) within the prototype.}
    \resumeItem{Designed session lifecycle workflows with state transitions, automated status restoration, granular session activity auditing, and Excel data exports using ClosedXML.}
    \resumeItem{Built React 18 and TypeScript dashboards with utilization metrics, Recharts trend visualizations, and custom date-range reporting.}
    \resumeItem{Developed xUnit and Moq test suites to validate backend workflows, data processing, and session state transitions.}
    \resumeItem{Containerized application services with Docker and automated build, test, and deployment through GitHub Actions CI/CD pipelines.}
  \resumeItemListEnd"""

JAVA_USF_BLOCK = r"""  \resumeSubheading
    {University of South Florida}{Software Engineer}{Jan 2025}{Aug 2026}
  \resumeItemListStart
    \resumeItem{Prototyped a Behavioral Health Workflow Platform supporting session tracking, therapist workflows, and clinic resource utilization for behavioral health services.}
    \resumeItem{Engineered Java 17 and Spring Boot microservices to model therapist productivity, billable vs. non-billable hours, session activity, and physical room utilization across daily, weekly, and monthly reporting periods.}
    \resumeItem{Built PostgreSQL data pipelines using jOOQ to organize session and operational data for utilization and financial analysis.}
    \resumeItem{Implemented AWS Cognito and PostgreSQL synchronization for role-based access across 7 user roles (patient, BCBA, BA, org owner, scheduler, admin, system admin) within the prototype.}
    \resumeItem{Designed session lifecycle workflows with state transitions, automated status restoration, granular session activity auditing, and Excel data exports using Apache POI.}
    \resumeItem{Built React 18 and TypeScript dashboards with utilization metrics, Recharts trend visualizations, and custom date-range reporting.}
    \resumeItem{Developed JUnit 5 and Mockito test suites to validate backend workflows, data processing, and session state transitions.}
    \resumeItem{Containerized application services with Docker and automated build, test, and deployment through GitHub Actions CI/CD pipelines.}
  \resumeItemListEnd"""


def adapt_resume_for_dotnet(latex: str, request: RewriteRequest) -> str:
    """Strictly enforces C#/.NET 8 framing across Summary, Skills, Cognizant, and USF Experience."""
    # 1. Professional Summary guard
    center_match = re.search(r"(\\begin\{center\}.*?\\end\{center\})", latex, re.DOTALL)
    if center_match:
        center_text = center_match.group(1)
        if "Java" in center_text or "Spring" in center_text:
            dotnet_summary = (
                r"\textit{Full Stack Software Engineer with 4+ years of professional experience specializing in C\#, .NET 6/8 and ASP.NET Core, and distributed systems alongside modern React frontends. "
                r"Experienced in enterprise Web APIs (Swagger/OpenAPI), Entity Framework Core and SQL Server optimization, Azure DevOps pipelines, Azure and AWS cloud services, structured logging and metrics, and building AI-in-the-loop solutions with custom AI skills and automated evaluation pipelines.}"
            )
            new_center = re.sub(
                r"\\textit\{[^{}]*(?:Java|Spring)[^{}]*\}",
                lambda _m: dotnet_summary,
                center_text,
                flags=re.IGNORECASE,
            )
            if new_center == center_text:
                new_center = re.sub(r"\bJava\b", lambda _m: "C\\#", center_text)
                new_center = re.sub(r"\bSpring Boot\b", lambda _m: ".NET 8 / ASP.NET Core", center_text)
            latex = latex[: center_match.start(1)] + new_center + latex[center_match.end(1) :]

    # 2. Experience section guards (Cognizant -> .NET, USF -> .NET)
    uses_job_heading = r"\newcommand{\resumeJobHeading}" in latex or r"\resumeJobHeading" in latex

    def _to_job_heading(block: str) -> str:
        if not uses_job_heading:
            return block
        return re.sub(
            r"\\resumeSubheading\s*\n?\s*\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}",
            lambda m: f"\\resumeJobHeading{{{m.group(1)}}}{{{m.group(2)}}}{{{m.group(3)} -- {m.group(4)}}}",
            block,
            count=1,
        )

    def _adapt_cognizant_dotnet_inplace(cog_text: str) -> str:
        """Update Java/Spring wording in Cognizant to .NET/C# in-place without replacing bullets."""
        replacements = [
            (r"\bJava\s*11\s*/\s*Spring\s*Boot\b", r"C\\# / ASP.NET Core (.NET 8)"),
            (r"\bJava\s*(?:11|17|21)?\s*(?:and|&|/)\s*Spring\s*Boot\b", r"C\\# and ASP.NET Core (.NET 8)"),
            (r"\bSpring\s*Boot\s*REST\s*APIs\b", r"ASP.NET Core Web APIs"),
            (r"\bSpring\s*Boot\b", r"ASP.NET Core"),
            (r"\bSpring\s*Security\s*OAuth2/JWT\b", r"ASP.NET Core OAuth2/JWT"),
            (r"\bSpring\s*Security\b", r"ASP.NET Core Identity"),
            (r"\bCompletableFuture\b", r"async/await and Task.WhenAll"),
            (r"\bbatched\s*JPA/Hibernate\s*fetching\b", r"batched Entity Framework Core eager loading and LINQ"),
            (r"\b(?:Spring\s*Data\s*)?JPA/Hibernate\b", r"Entity Framework Core and LINQ"),
            (r"\bHibernate\b", r"Entity Framework Core"),
            (r"\bAWS\s*Cognito\s*RBAC\b", r"Azure AD (Microsoft Entra ID) RBAC"),
            (r"\bAWS\s*EKS\s*\(Kubernetes\)", r"Azure Kubernetes Service (AKS)"),
            (r"\bJUnit\s*5\b", r"xUnit"),
            (r"\bMockito\b", r"Moq"),
        ]
        updated = cog_text
        for pat, rep in replacements:
            updated = re.sub(pat, rep, updated, flags=re.IGNORECASE)
        return updated

    exp_match = re.search(
        r"(\\section\{(?:EXPERIENCE|Work Experience)\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if exp_match:
        exp_block = exp_match.group(1)

        # GoSpace Experience guard (.NET) - ignore commented-out entries
        gospace_match = re.search(
            r"(?m)^([ \t]*\\resume(?:Subheading|JobHeading)\s*\{[^}]*GoSpace.*?)(\s*\\resume(?:Subheading|JobHeading)|\s*\\resumeSubHeadingListEnd|\s*\\end\{itemize\}|\Z)",
            exp_block,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if gospace_match:
            gospace_content = gospace_match.group(1)
            if "Node" in gospace_content or "Express" in gospace_content or "FastAPI" in gospace_content or "Python" in gospace_content or "Spring" in gospace_content:
                exp_block = exp_block[: gospace_match.start(1)] + _to_job_heading(DOTNET_GOSPACE_BLOCK) + "\n\n" + exp_block[gospace_match.start(2) :]

        # 2a. Cognizant Experience guard
        cog_match = re.search(
            r"(?m)^([ \t]*\\resume(?:Subheading|JobHeading)\s*\{[^}]*Cognizant.*?)(\s*\\resume(?:Subheading|JobHeading)|\s*\\resumeSubHeadingListEnd|\s*\\end\{itemize\}|\Z)",
            exp_block,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if cog_match:
            cog_content = cog_match.group(1)
            if "Java" in cog_content or "Spring" in cog_content or "JUnit" in cog_content or "jOOQ" in cog_content or "CompletableFuture" in cog_content:
                if uses_job_heading:
                    adapted_cog = _adapt_cognizant_dotnet_inplace(cog_content)
                    exp_block = exp_block[: cog_match.start(1)] + adapted_cog + exp_block[cog_match.end(1) :]
                else:
                    exp_block = exp_block[: cog_match.start(1)] + DOTNET_COGNIZANT_BLOCK + "\n\n" + exp_block[cog_match.start(2) :]

        # 2b. USF Experience guard
        usf_match = re.search(
            r"(?m)^([ \t]*\\resume(?:Subheading|JobHeading)\s*\{[^}]*South Florida.*?)(\s*\\resume(?:Subheading|JobHeading)|\s*\\resumeSubHeadingListEnd|\s*\\end\{itemize\}|\Z)",
            exp_block,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if usf_match:
            usf_content = usf_match.group(1)
            if "SHIELD Lab" in usf_content:
                # Adapt the SHIELD Lab role in-place to C# / .NET 8 instead of replacing with old Behavioral Health block
                adapted_usf = re.sub(r"\bJava\s*21\b", r"C\\#/.NET 8", usf_content)
                adapted_usf = re.sub(r"\bJava\b", r"C\\#", adapted_usf)
                exp_block = exp_block[: usf_match.start(1)] + adapted_usf + exp_block[usf_match.end(1) :]
            elif "Python" in usf_content or "Flask" in usf_content or "Django" in usf_content or ("C#" not in usf_content and ".NET" not in usf_content) or "Spring" in usf_content:
                exp_block = exp_block[: usf_match.start(1)] + _to_job_heading(DOTNET_USF_BLOCK) + "\n\n" + exp_block[usf_match.start(2) :]

        latex = latex[: exp_match.start(1)] + exp_block + latex[exp_match.end(1) :]

    # 3. SKILLS Section: Purge Java frameworks and inject .NET technologies
    section_match = re.search(
        r"(\\section\{(?:TECHNICAL )?SKILLS\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if section_match:
        sec = section_match.group(1)
        if uses_job_heading and r"\textbf{Languages}{:" in sec:
            # Update the sb2nov Technical Skills block in-place to preserve layout & 1-page fit
            sec = re.sub(r"Java\s*11/17/21", r"C\\#, .NET 8", sec)
            sec = re.sub(
                r"Spring Boot,\s*Spring Security,\s*Spring Data JPA,\s*Hibernate",
                r"ASP.NET Core, Entity Framework Core, LINQ",
                sec,
            )
            sec = re.sub(r"JUnit\s*5,\s*Mockito", r"xUnit, Moq", sec)
            sec = re.sub(r"AWS\s*\(EKS,\s*S3,\s*Cognito\)", r"Azure (AKS, Blob Storage, Entra ID), AWS (S3)", sec)
            latex = latex[: section_match.start(1)] + sec + latex[section_match.end(1) :]
        elif "Spring" in sec or "jOOQ" in sec or "JUnit" in sec or ("Java" in sec and "C#" not in sec):
            from .skills_data import get_skills_template_for_stack
            dotnet_tmpl = get_skills_template_for_stack("dotnet")
            if dotnet_tmpl and "raw_latex" in dotnet_tmpl:
                raw = dotnet_tmpl["raw_latex"]
                latex = latex[: section_match.start(1)] + raw + "\n\n" + latex[section_match.end(1) :]
        else:
            for term in ["Spring Boot", "Spring MVC", "Spring Security", "jOOQ", "JUnit"]:
                sec = re.sub(rf",\s*\b{re.escape(term)}\b", "", sec, flags=re.IGNORECASE)
                sec = re.sub(rf"\b{re.escape(term)}\b\s*,\s*", "", sec, flags=re.IGNORECASE)
                sec = re.sub(rf"\\;\s*\|\s*\\;\s*\b{re.escape(term)}\b", "", sec, flags=re.IGNORECASE)
                sec = re.sub(rf"\b{re.escape(term)}\b\s*\\;\s*\|\s*\\;\s*", "", sec, flags=re.IGNORECASE)
                sec = re.sub(rf"\$\|\$\s*\b{re.escape(term)}\b", "", sec, flags=re.IGNORECASE)
                sec = re.sub(rf"\b{re.escape(term)}\b\s*\$\|\$", "", sec, flags=re.IGNORECASE)
                sec = re.sub(rf"\b{re.escape(term)}\b", "", sec, flags=re.IGNORECASE)
            sec = re.sub(r"(\s*\\;\|\s*){2,}", r" \;|\; ", sec)
            sec = re.sub(r"(\s*\$\|\$\s*){2,}", " $|$ ", sec)
            sec = re.sub(r"(\s*,\s*){2,}", ", ", sec)
            latex = latex[: section_match.start(1)] + sec + latex[section_match.end(1) :]

    return latex


def adapt_resume_for_java(latex: str, request: RewriteRequest) -> str:
    """Strictly enforces Java/Spring Boot framing across Experience (Cognizant & USF)."""
    # Enforce reverse-chronological order: USF then Cognizant
    latex = enforce_reverse_chronological_experience(latex)

    # GoSpace Experience guard (Java) - ignore commented-out entries
    uses_job_heading = r"\newcommand{\resumeJobHeading}" in latex or r"\resumeJobHeading" in latex

    def _to_job_heading(block: str) -> str:
        if not uses_job_heading:
            return block
        return re.sub(
            r"\\resumeSubheading\s*\n?\s*\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}",
            lambda m: f"\\resumeJobHeading{{{m.group(1)}}}{{{m.group(2)}}}{{{m.group(3)} -- {m.group(4)}}}",
            block,
            count=1,
        )

    exp_match_g = re.search(
        r"(\\section\{(?:EXPERIENCE|Work Experience)\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if exp_match_g:
        exp_b = exp_match_g.group(1)
        gospace_m = re.search(
            r"(?m)^([ \t]*\\resume(?:Subheading|JobHeading)\s*\{[^}]*GoSpace.*?)(\s*\\resume(?:Subheading|JobHeading)|\s*\\resumeSubHeadingListEnd|\s*\\end\{itemize\}|\Z)",
            exp_b,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if gospace_m:
            gc = gospace_m.group(1)
            if "Node" in gc or "Express" in gc or "FastAPI" in gc or "Python" in gc or "ASP.NET" in gc or "C#" in gc or "Google Earth" in gc or "CAD" in gc:
                exp_b = exp_b[: gospace_m.start(1)] + _to_job_heading(JAVA_GOSPACE_BLOCK) + "\n\n" + exp_b[gospace_m.start(2) :]
                latex = latex[: exp_match_g.start(1)] + exp_b + latex[exp_match_g.end(1) :]

    # USF Experience guard (adapt USF to Java/Spring Boot Behavioral Health platform if still Python)
    exp_match = re.search(
        r"(\\section\{(?:EXPERIENCE|Work Experience)\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if exp_match:
        exp_block = exp_match.group(1)
        usf_match = re.search(
            r"(?m)^([ \t]*\\resume(?:Subheading|JobHeading)\s*\{[^}]*South Florida.*?)(\s*\\resume(?:Subheading|JobHeading)|\s*\\resumeSubHeadingListEnd|\s*\\end\{itemize\}|\Z)",
            exp_block,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if usf_match:
            usf_content = usf_match.group(1)
            if "Python" in usf_content or "Flask" in usf_content or ("Java" not in usf_content and "Spring" not in usf_content):
                exp_block = exp_block[: usf_match.start(1)] + _to_job_heading(JAVA_USF_BLOCK) + "\n\n" + exp_block[usf_match.start(2) :]
                latex = latex[: exp_match.start(1)] + exp_block + latex[exp_match.end(1) :]

        # Cognizant Experience guard (adapt Cognizant to Java if C#/.NET)
        cog_match = re.search(
            r"(?m)^([ \t]*\\resume(?:Subheading|JobHeading)\s*\{[^}]*Cognizant.*?)(\s*\\resume(?:Subheading|JobHeading)|\s*\\resumeSubHeadingListEnd|\s*\\end\{itemize\}|\Z)",
            exp_block,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if cog_match:
            cog_content = cog_match.group(1)
            if "C#" in cog_content or ".NET" in cog_content or "ASP.NET" in cog_content:
                exp_block = exp_block[: cog_match.start(1)] + _to_job_heading(JAVA_COGNIZANT_BLOCK) + "\n\n" + exp_block[cog_match.start(2) :]
                latex = latex[: exp_match.start(1)] + exp_block + latex[exp_match.end(1) :]

    return latex


def adapt_resume_for_node(latex: str, request: RewriteRequest) -> str:
    """Ensures GoSpace (Node.js/TypeScript) experience and Node.js/TypeScript skills are reflected for Node/Fullstack roles."""
    uses_job_heading = r"\newcommand{\resumeJobHeading}" in latex or r"\resumeJobHeading" in latex
    gospace_block = NODE_GOSPACE_BLOCK
    if uses_job_heading:
        gospace_block = re.sub(
            r"\\resumeSubheading\s*\n?\s*\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}",
            lambda m: f"\\resumeJobHeading{{{m.group(1)}}}{{{m.group(2)}}}{{{m.group(3)} -- {m.group(4)}}}",
            gospace_block,
            count=1,
        )

    exp_match = re.search(
        r"(\\section\{(?:EXPERIENCE|Work Experience)\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if exp_match:
        exp_block = exp_match.group(1)
        gospace_m = re.search(
            r"(?m)^([ \t]*\\resume(?:Subheading|JobHeading)\s*\{[^}]*GoSpace.*?)(\s*\\resume(?:Subheading|JobHeading)|\s*\\resumeSubHeadingListEnd|\s*\\end\{itemize\}|\Z)",
            exp_block,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if gospace_m:
            gc = gospace_m.group(1)
            if "Node" not in gc and "Express" not in gc and "TypeScript" not in gc:
                exp_block = exp_block[: gospace_m.start(1)] + gospace_block + "\n\n" + exp_block[gospace_m.start(2) :]
                latex = latex[: exp_match.start(1)] + exp_block + latex[exp_match.end(1) :]
        else:
            list_start = re.search(
                r"(\\resumeSubHeadingListStart|\\begin\{itemize\}(?:\[[^\]]*\])?)",
                exp_block,
            )
            if list_start:
                insert_pos = exp_match.start(1) + list_start.end(1)
                latex = latex[:insert_pos] + "\n\n" + gospace_block + "\n" + latex[insert_pos:]

    section_match = re.search(
        r"(\\section\{(?:TECHNICAL )?SKILLS\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if section_match:
        sec = section_match.group(1)
        if "Node.js" not in sec and "Node" not in sec:
            if r"\textbf{Frameworks}{:" in sec:
                sec = re.sub(
                    r"(\\textbf\{Frameworks\}\{:[^}]*)",
                    r"\1, Node.js, Express, Next.js",
                    sec,
                    count=1,
                )
                latex = latex[: section_match.start(1)] + sec + latex[section_match.end(1) :]
            else:
                from .latex_skills import inject_canonical_skills_section
                latex = inject_canonical_skills_section(latex, "node")
    return latex


def adapt_resume_for_python(latex: str, request: RewriteRequest) -> str:
    """Ensures GoSpace (Python/FastAPI) work experience is included for Python roles."""
    uses_job_heading = r"\newcommand{\resumeJobHeading}" in latex or r"\resumeJobHeading" in latex
    gospace_block = PYTHON_GOSPACE_BLOCK
    if uses_job_heading:
        gospace_block = re.sub(
            r"\\resumeSubheading\s*\n?\s*\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}",
            lambda m: f"\\resumeJobHeading{{{m.group(1)}}}{{{m.group(2)}}}{{{m.group(3)} -- {m.group(4)}}}",
            gospace_block,
            count=1,
        )

    exp_match = re.search(
        r"(\\section\{(?:EXPERIENCE|Work Experience)\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if not exp_match:
        return latex

    exp_block = exp_match.group(1)
    gospace_m = re.search(
        r"(?m)^([ \t]*\\resume(?:Subheading|JobHeading)\s*\{[^}]*GoSpace.*?)(\s*\\resume(?:Subheading|JobHeading)|\s*\\resumeSubHeadingListEnd|\s*\\end\{itemize\}|\Z)",
        exp_block,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if gospace_m:
        gc = gospace_m.group(1)
        if "Python" not in gc and "FastAPI" not in gc:
            exp_block = exp_block[: gospace_m.start(1)] + gospace_block + "\n\n" + exp_block[gospace_m.start(2) :]
            latex = latex[: exp_match.start(1)] + exp_block + latex[exp_match.end(1) :]
    else:
        list_start = re.search(
            r"(\\resumeSubHeadingListStart|\\begin\{itemize\}(?:\[[^\]]*\])?)",
            exp_block,
        )
        if list_start:
            insert_pos = exp_match.start(1) + list_start.end(1)
            latex = latex[:insert_pos] + "\n\n" + gospace_block + "\n" + latex[insert_pos:]

    # Prioritize Python & FastAPI/SQLAlchemy/Pytest in Technical Skills in-place
    skills_match = re.search(
        r"(\\section\{(?:TECHNICAL )?SKILLS\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if skills_match:
        sec = skills_match.group(1)
        if r"\textbf{Languages}{:" in sec:
            sec = re.sub(
                r"\\textbf\{Languages\}\{:[^}]*\}",
                r"\\textbf{Languages}{: Python, SQL, Java 11/17/21, TypeScript}",
                sec,
                count=1,
            )
            sec = re.sub(
                r"\\textbf\{Frameworks\}\{:[^}]*\}",
                r"\\textbf{Frameworks}{: FastAPI, SQLAlchemy, Pydantic, LangGraph, Spring Boot, React, Zustand}",
                sec,
                count=1,
            )
            sec = re.sub(
                r"\\textbf\{Testing\}\{:[^}]*\}",
                r"\\textbf{Testing}{: Pytest, JUnit 5, Mockito}",
                sec,
                count=1,
            )
            latex = latex[: skills_match.start(1)] + sec + latex[skills_match.end(1) :]

    return latex


AI_PROOFSTACK_HEADING_BLOCK = r"""      \resumeProjectHeading
          {\textbf{ProofStack: Corrective RAG \& MCP Retrieval Graph} $|$ \emph{Python, FastAPI, LangGraph, MCP, pgvector, LangSmith}}{}
          \resumeItemListStart
            \resumeItem{Built a corrective RAG system over internal docs that routes retrieval through MCP tool servers, falling back to Tavily web search only when graded evidence is insufficient}
            \resumeItem{Implemented a LangGraph retrieve-grade-rewrite loop over PostgreSQL pgvector (HNSW) with dense-lexical hybrid ranking, schema validation, and abstention on low evidence}
            \resumeItem{Served streaming citation-enforced responses via FastAPI and evaluated faithfulness, recall@5, and citation precision in LangSmith on a 50-query golden set}
          \resumeItemListEnd"""


def adapt_resume_for_ai(latex: str, request: RewriteRequest) -> str:
    """For AI roles on the new base template, swap SkillBeacon for ProofStack and prioritize AI skills."""
    if r"\resumeProjectHeading" not in latex:
        return latex

    proj_match = re.search(
        r"(\\section\{(?:PROJECTS|TECHNICAL PROJECTS)\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if proj_match and "ProofStack" not in proj_match.group(1):
        proj_block = proj_match.group(1)
        sb_match = re.search(
            r"([ \t]*\\resumeProjectHeading\s*\{[^}]*SkillBeacon.*?(?:\\resumeItemListEnd|\Z))",
            proj_block,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if sb_match:
            proj_block = (
                proj_block[: sb_match.start(1)]
                + AI_PROOFSTACK_HEADING_BLOCK
                + proj_block[sb_match.end(1) :]
            )
            latex = latex[: proj_match.start(1)] + proj_block + latex[proj_match.end(1) :]

    # Prioritize Python & AI frameworks in Technical Skills in-place
    skills_match = re.search(
        r"(\\section\{(?:TECHNICAL )?SKILLS\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if skills_match:
        sec = skills_match.group(1)
        if r"\textbf{Languages}{:" in sec:
            sec = re.sub(
                r"\\textbf\{Languages\}\{:[^}]*\}",
                r"\\textbf{Languages}{: Python, Java 11/17/21, SQL, TypeScript}",
                sec,
                count=1,
            )
            sec = re.sub(
                r"\\textbf\{Frameworks\}\{:[^}]*\}",
                r"\\textbf{Frameworks}{: LangGraph, LangChain, MCP, FastAPI, Transformers.js, Spring Boot, React}",
                sec,
                count=1,
            )
            sec = re.sub(
                r"\\textbf\{Architecture\}\{:[^}]*\}",
                r"\\textbf{GenAI \\& Architecture}{: Corrective RAG, Multi-Agent Systems, Tool Calling, Microservices, Event-Driven Design}",
                sec,
                count=1,
            )
            sec = re.sub(
                r"\\textbf\{Databases \\& Messaging\}\{:[^}]*\}",
                r"\\textbf{Databases \\& Messaging}{: PostgreSQL (pgvector), Supabase, SQL Server, MongoDB, Redis, RabbitMQ}",
                sec,
                count=1,
            )
            sec = re.sub(
                r"\\textbf\{Testing\}\{:[^}]*\}",
                r"\\textbf{Evaluation \\& Testing}{: LangSmith, Pytest, JUnit 5, Mockito}",
                sec,
                count=1,
            )
            latex = latex[: skills_match.start(1)] + sec + latex[skills_match.end(1) :]

    return latex


def get_archetype_latex(stack: str) -> str:
    """Loads the canonical base LaTeX archetype for the requested stack."""
    stack_clean = (stack or "ai").lower().strip()
    if stack_clean in ("c#", "csharp", ".net", "dotnet"):
        target = "dotnet"
    elif stack_clean in ("java", "spring"):
        target = "java"
    elif stack_clean in ("node", "nodejs", "typescript", "javascript", "react"):
        target = "node"
    elif stack_clean in ("python", "fastapi", "django"):
        target = "python"
    else:
        target = "ai"

    archetypes_dir = Path(__file__).resolve().parent.parent / "templates" / "archetypes"
    tex_file = archetypes_dir / f"{target}.tex"
    if tex_file.exists():
        return tex_file.read_text(encoding="utf-8")

    fallback = Path(__file__).resolve().parents[3] / "Tarun_Mannava_Resume.tex"
    if fallback.exists():
        return fallback.read_text(encoding="utf-8")
    return ""


def enforce_section_order_for_stack(latex: str, target_stack: str) -> str:
    """
    Enforces canonical archetype section ordering:
    - AI: PROJECTS before EXPERIENCE (agentic project work is the primary evidence for AI roles)
    - Every other stack: EXPERIENCE before PROJECTS
    """
    projects_first = (target_stack or "").lower().strip() == "ai"

    proj_match = re.search(
        r"(\\section\{(?:PROJECTS|TECHNICAL PROJECTS)\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    exp_match = re.search(
        r"(\\section\{(?:EXPERIENCE|Work Experience)\}.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )

    if not proj_match or not exp_match:
        return latex

    proj_start, proj_end = proj_match.span(1)
    exp_start, exp_end = exp_match.span(1)

    proj_block = proj_match.group(1).strip()
    exp_block = exp_match.group(1).strip()

    # Swap only when the order is wrong for this stack and the two blocks do not overlap.
    if projects_first and exp_start < proj_start and exp_end <= proj_start:
        middle = latex[exp_end:proj_start].strip()
        new_combined = proj_block + "\n\n" + middle + ("\n\n" if middle else "") + exp_block
        latex = latex[:exp_start] + new_combined + "\n\n" + latex[proj_end:]
    elif not projects_first and proj_start < exp_start and proj_end <= exp_start:
        middle = latex[proj_end:exp_start].strip()
        new_combined = exp_block + "\n\n" + middle + ("\n\n" if middle else "") + proj_block
        latex = latex[:proj_start] + new_combined + "\n\n" + latex[exp_end:]

    return latex


def clean_professional_title(raw_title: str, target_stack: str = "python") -> str:
    """Normalizes any messy JD title into a clean, standard professional engineering title.
    Never allows raw recruiter suffixes like '- Ruby', ', Manufacturing Systems', '(Starlink)'.
    """
    canonical_for_stack = {
        "python": "Software Developer",
        "java": "Software Engineer",
        "dotnet": ".NET Software Engineer",
        "node": "Full Stack Software Engineer",
        "ai": "AI Engineer",
    }
    default_title = canonical_for_stack.get(target_stack.lower(), "Software Engineer")

    if not raw_title:
        return default_title

    raw_lower = raw_title.lower()
    if target_stack == "ai" and any(w in raw_lower for w in ["ai", "machine learning", "ml", "learning", "reinforcement", "genai", "llm", "vision", "nlp"]):
        return "AI Engineer"

    cleaned = raw_title.strip()
    # Strip parenthetical annotations: "Software Engineer (Starlink Ground Network)" -> "Software Engineer"
    cleaned = re.sub(r"\(.*?\)", "", cleaned).strip()
    # Strip after hyphens or en-dashes: "Software Engineer - Ruby" -> "Software Engineer"
    cleaned = re.split(r"\s+[-–—]\s+", cleaned)[0].strip()
    # Strip after commas: "Full Stack Software Engineer, Manufacturing Systems" -> "Full Stack Software Engineer"
    cleaned = re.split(r",", cleaned)[0].strip()
    # Strip trailing punctuation
    cleaned = cleaned.strip(" -–—,./")

    lower = cleaned.lower()
    if "full stack" in lower or "fullstack" in lower:
        return "Full Stack Software Engineer"
    elif "ai" in lower or "machine learning" in lower or "ml" in lower:
        return "AI Engineer" if target_stack == "ai" else "Software Engineer"
    elif "backend" in lower:
        return "Backend Software Engineer"
    elif "frontend" in lower:
        return "Frontend Software Engineer"
    elif ".net" in lower or "c#" in lower:
        return ".NET Software Engineer"
    elif "developer" in lower:
        return "Software Developer"
    elif "engineer" in lower:
        return "Software Engineer"

    return default_title


def enforce_clean_header_title(
    latex: str | None,
    target_stack: str = "python",
    role_name: str | None = None,
) -> str | None:
    """Ensures the bold role-title in the LaTeX header under candidate name is a clean,
    standard professional title and never contains raw JD noise or weird suffixes.
    """
    if not latex:
        return latex

    pattern = re.compile(
        r"(\{\\Huge\s*\\textbf\{[^\}]+\}\}\s*\\\\(?:\[\d+pt\])?\s*\n\s*\\textbf\{)([^}]+)(\}\s*\\\\(?:\[\d+pt\])?)",
        re.IGNORECASE,
    )
    m = pattern.search(latex)
    if not m:
        return latex

    current_title = m.group(2).strip()
    clean_title = clean_professional_title(role_name or current_title, target_stack)
    if current_title != clean_title:
        latex = latex[:m.start()] + f"{m.group(1)}{clean_title}{m.group(3)}" + latex[m.end():]
    return latex


CANONICAL_SUMMARIES: dict[str, str] = {
    "dotnet": r"\textit{Full Stack Software Engineer with 4+ years of professional experience specializing in C\#, .NET 6/8 and ASP.NET Core, and distributed systems alongside modern React frontends. Experienced in enterprise Web APIs (Swagger/OpenAPI), Entity Framework Core and SQL Server optimization, Azure DevOps pipelines, Azure and AWS cloud services, structured logging and metrics, and building AI-in-the-loop solutions with custom AI skills and automated evaluation pipelines.}",
    "java": r"\textit{Software Engineer with 4+ years of professional experience building scalable backend systems with Java, Spring Boot, and Python. Experienced in microservices, distributed systems, asynchronous processing, database optimization, AWS, and AI-assisted software development.}",
    "python": r"\textit{Full Stack Software Developer with 4+ years of professional experience building asynchronous backend microservices in Python 3.10+, FastAPI, and React frontends. Proven expertise in relational and NoSQL data modeling (SQLAlchemy, PostgreSQL, MongoDB), background task pipelines with RabbitMQ and Redis, and building production AI solutions with AI-in-the-loop workflows.}",
    "node": r"\textit{AI \& Software Engineer with 4+ years of professional experience building scalable backend services and production agentic AI systems across Node.js, Python, and AWS. Specializing in multi-agent orchestration (Claude Code, LangGraph, CrewAI, AWS Bedrock), Model Context Protocol (MCP) server development, and developer productivity tooling, with hands-on experience in custom agent harnesses, enterprise API integrations, human-in-the-loop workflows, and LLM observability with LangSmith and CloudWatch.}",
    "ai": r"\textit{AI \& Software Engineer with 4+ years of professional experience building production LLM systems and scalable backend services. Specializing in LangGraph multi-agent orchestration, Model Context Protocol (MCP) tool integration, agentic and corrective RAG, and LangSmith evaluation pipelines, on a foundation of high-throughput Java and Python microservices, PostgreSQL, Redis caching, and AWS.}",
}


def normalize_summary_placement(latex: str | None, target_stack: str = "python") -> str | None:
    r"""Ensures the candidate summary is always preserved, correctly formatted as an italicized
    paragraph inside \begin{center}...\end{center}, and never orphaned or dropped under a
    separate \section{SUMMARY} block.
    """
    if not latex:
        return latex

    clean_stack = (target_stack or "python").lower().strip()
    if clean_stack not in CANONICAL_SUMMARIES:
        clean_stack = "python"
    default_summary = CANONICAL_SUMMARIES[clean_stack]

    extracted_summary: str | None = None

    # Check if a \section{SUMMARY} or \section{PROFESSIONAL SUMMARY} exists
    sec_match = re.search(
        r"(\\section\{(?:PROFESSIONAL\s+)?SUMMARY\}\s*)(.*?)(?=\\section\{|\\end\{document\}|\Z)",
        latex,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if sec_match:
        content = sec_match.group(2).strip()
        # Clean up any \small or list environments
        content = re.sub(r"\\begin\{(?:itemize|center)\}[^}]*", "", content)
        content = re.sub(r"\\end\{(?:itemize|center)\}", "", content)
        content = re.sub(r"\\item\b", "", content)
        content = re.sub(r"\\small\b", "", content)
        content = content.strip(" {}\n\r\t")
        if content:
            if content.startswith(r"\textit{") and content.endswith("}"):
                extracted_summary = content
            else:
                extracted_summary = f"\\textit{{{content}}}"
        # Remove the \section{SUMMARY} block from the body
        latex = latex[: sec_match.start(0)] + latex[sec_match.end(0) :]

    # Verify or inject summary in \begin{center}...\end{center}
    center_match = re.search(r"(\\begin\{center\}.*?\\end\{center\})", latex, re.DOTALL)
    if center_match:
        center_block = center_match.group(1)
        summary_to_use = extracted_summary or default_summary

        it_match = re.search(
            r"\\textit\{[^{}]*(?:experience|engineer|developer|building)[^{}]*\}",
            center_block,
            re.IGNORECASE,
        )
        if it_match:
            if extracted_summary:
                new_center = (
                    center_block[: it_match.start(0)]
                    + extracted_summary
                    + center_block[it_match.end(0) :]
                )
                latex = (
                    latex[: center_match.start(1)]
                    + new_center
                    + latex[center_match.end(1) :]
                )
        elif extracted_summary or r"\resumeHeadingContact" in latex:
            end_center_idx = center_block.rfind(r"\end{center}")
            if end_center_idx != -1:
                before_end = center_block[:end_center_idx].rstrip()
                if not before_end.endswith(r"\\[4pt]") and not before_end.endswith(r"\\"):
                    before_end += r" \\[4pt]"
                new_center = (
                    before_end + "\n  " + summary_to_use + "\n" + center_block[end_center_idx:]
                )
                latex = (
                    latex[: center_match.start(1)]
                    + new_center
                    + latex[center_match.end(1) :]
                )

    return latex


def rewrite_resume(request: RewriteRequest) -> RewriteResponse:
    target_stack = detect_target_stack(
        request.job_description,
        user_override=request.target_stack or request.selected_stack_override,
        role_name=request.role_name,
        company_context=request.company_context,
    )

    original_input_latex = request.resume_latex

    # Route to canonical archetype template only if incoming LaTeX is empty
    # or is a skeleton without any experience/subheading macros.
    archetype_latex = get_archetype_latex(target_stack)
    if archetype_latex:
        has_structured_entries = (
            "\\resumeSubheading" in request.resume_latex
            or "\\resumeJobHeading" in request.resume_latex
        )
        if len(request.resume_latex.strip()) == 0 or not has_structured_entries:
            request.resume_latex = archetype_latex

    resume_text = latex_to_text(request.resume_latex)
    job_keywords = extract_keywords(
        request.job_description + "\n" + (request.company_context or ""),
        job_context=True,
    )
    initial_score = score_keywords(
        job_keywords,
        resume_text,
        target_threshold=request.target_match_threshold,
        rewrite_mode=request.rewrite_mode,
        confirmed_skills=request.confirmed_skills,
    )

    industry = request.selected_industry or "General Technology"

    missing_terms = [kw.term for kw in initial_score.missing_keywords]
    unsupported_terms = [kw.term for kw in initial_score.unsupported_keywords]
    min_qual_requirements = extract_qualification_requirements(
        request.job_description, resume_text
    )

    prompt = build_user_prompt(
        request=request,
        missing_terms=missing_terms,
        unsupported_terms=unsupported_terms,
        target_stack=target_stack,
        industry=industry,
        min_qual_requirements=min_qual_requirements,
    )

    res = generate_rewrite(prompt, request.align_titles)
    generated_text = res[0]
    provider = res[1]
    provider_err = res[2] if len(res) > 2 else None

    if not generated_text:
        warnings = list(initial_score.warnings)
        err_msg = f": {provider_err}" if provider_err else ""
        warnings.append(
            f"AI provider '{provider}' is not configured correctly{err_msg}, so the API returned the original LaTeX with analysis only."
        )
        return RewriteResponse(
            rewritten_latex=original_input_latex,
            match_score=initial_score.match_score,
            target_met=initial_score.target_met,
            matched_keywords=initial_score.matched_keywords,
            missing_keywords=initial_score.missing_keywords,
            unsupported_keywords=initial_score.unsupported_keywords,
            warnings=warnings,
            changes_made=[
                f"No rewrite performed because AI provider '{provider}' could not generate content."
            ],
        )

    rewritten = generated_text.strip()
    # Strip markdown fences if AI wrapped it
    if rewritten.startswith("```"):
        lines = rewritten.splitlines()
        if len(lines) >= 2:
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            rewritten = "\n".join(lines).strip()

    # Balance LaTeX environments & custom lists
    rewritten = repair_truncated_latex(rewritten)

    # Strip inline bolding from bullets
    rewritten = remove_inline_bolding_from_bullets(rewritten)

    # Sanitize unescaped % and special characters in bullets/body
    rewritten = sanitize_latex_escaping(rewritten)

    # Clean any accidental GitHub Actions or CI/CD mentions from Cognizant
    rewritten = clean_cognizant_guardrails(rewritten)

    # The model often drops source timing figures because percentage gains are banned.
    # Put back only the figures that were already in the resume sent to the model.
    rewritten = preserve_source_timing_metrics(request.resume_latex, rewritten)

    # If target stack is Java, ensure Cognizant appears after USF and adapt USF to Java
    if target_stack == "java":
        rewritten = adapt_resume_for_java(rewritten, request)

    # If target stack is .NET, strictly enforce C#/.NET 8 in Cognizant, USF, Skills, and Summary
    if target_stack == "dotnet":
        rewritten = adapt_resume_for_dotnet(rewritten, request)

    # If target stack is Node, ensure NODE_STACK_SKILLS are applied
    if target_stack == "node":
        rewritten = adapt_resume_for_node(rewritten, request)

    # If target stack is Python, include GoSpace (Python/FastAPI) work experience
    if target_stack == "python":
        rewritten = adapt_resume_for_python(rewritten, request)

    # If target stack is AI, swap SkillBeacon for ProofStack and prioritize Python/AI skills
    if target_stack == "ai":
        rewritten = adapt_resume_for_ai(rewritten, request)

    # Enforce Experience order (AI: USF -> Cognizant; other new-template stacks: [GoSpace ->] Cognizant -> USF)
    rewritten = enforce_reverse_chronological_experience(rewritten, target_stack)

    # Enforce canonical archetype section order (AI: Projects first; all other stacks: Experience first)
    rewritten = enforce_section_order_for_stack(rewritten, target_stack)

    # Enforce clean standard professional headline (never raw JD noise like "Software Engineer - Ruby")
    rewritten = enforce_clean_header_title(rewritten, target_stack, request.role_name)

    # Ensure professional summary is properly placed in \begin{center} and never dropped
    rewritten = normalize_summary_placement(rewritten, target_stack)

    # Sanitize banned skills in skills section if provided
    if request.banned_skills:
        from .latex_skills import sanitize_skills_section
        from .project_framing import extract_resume_supported_terms
        supported = extract_resume_supported_terms(latex_to_text(request.resume_latex))
        rewritten = sanitize_skills_section(
            rewritten,
            supported,
            request.confirmed_skills,
            "backend_engineer",
            request.resume_latex,
            banned_skills=request.banned_skills,
        )

    # Preserve certifications section from original resume
    rewritten = preserve_certifications_section(request.resume_latex, rewritten)

    # Update location if target_location was provided
    if request.target_location:
        rewritten = update_contact_location(rewritten, request.target_location)

    final_text = latex_to_text(rewritten)
    final_score = score_keywords(
        job_keywords,
        final_text,
        target_threshold=request.target_match_threshold,
        rewrite_mode=request.rewrite_mode,
        confirmed_skills=request.confirmed_skills,
    )

    changes = [
        f"Rewrote resume bullets, existing projects, headline, and skills using {provider}.",
        f"Target Stack: {target_stack.upper()}; Industry Context: {industry}.",
        f"Keyword match score changed from {initial_score.match_score}% to {final_score.match_score}%.",
    ]
    if request.target_location:
        changes.append(f"Updated contact location to '{request.target_location}'.")
    if request.align_titles:
        changes.append(f"Title alignment was ENABLED: job titles adjusted toward '{request.role_name or 'target role'}'.")

    return RewriteResponse(
        rewritten_latex=rewritten,
        match_score=final_score.match_score,
        target_met=final_score.target_met,
        matched_keywords=final_score.matched_keywords,
        missing_keywords=final_score.missing_keywords,
        unsupported_keywords=final_score.unsupported_keywords,
        warnings=list(final_score.warnings),
        changes_made=changes,
    )
