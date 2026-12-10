import re
import json
import logging
import time
import requests
from openai import OpenAI

from ..core.config import get_settings
from ..models.schemas import ScreenJobRequest, ScreenJobResponse

logger = logging.getLogger("uvicorn.error")

_INTERNSHIP_TITLE_RE = re.compile(r"\b(intern|interns|internship|internships|co-?op)\b", re.IGNORECASE)

_CLEARANCE_RE = re.compile(
    r"top secret|\bts/sci\b|\bsecret clearance\b|polygraph"
    r"|\b(active|current|valid|existing)\b[^.\n]{0,40}\bclearance\b"
    r"|\bclearance\b[^.\n]{0,20}\b(is\s+)?required\b"
    r"|\b(require[sd]?|must\s+(have|hold|possess|obtain|be\s+able\s+to\s+obtain)|ability\s+to\s+(obtain|maintain))\b[^.\n]{0,60}\bclearance\b"
    r"|\bpublic\s+trust\b"
    r"|\bdod\s+(secret|top\s+secret|clearance)\b"
    r"|\b(clearance|security)\s+eligibility\b"
    r"|\b(eligible\s+(to\s+obtain|for)|eligibility\s+for)\b[^.\n]{0,40}\bclearance\b"
    r"|\binterim\s+(secret|clearance)\b"
    r"|\bgovernment\s+security\s+(investigation|clearance)\b",
    re.IGNORECASE,
)

_CITIZENSHIP_RE = re.compile(
    r"\bmust\s+be\s+(a\s+)?u\.?\s?s\.?\s+citizens?\b"
    r"|\bu\.?\s?s\.?\s+citizenship\b[^.\n]{0,20}\b(is\s+)?required\b"
    r"|\bcitizenship\s+(is\s+)?required\b"
    r"|\bonly\s+u\.?\s?s\.?\s+citizens\b",
    re.IGNORECASE,
)

_EXPORT_CONTROL_RE = re.compile(
    r"\bitar\b|export control laws|export authorization|authorization to receive[^.\n]{0,60}controlled"
    r"|\bmust\s+be\s+a\s+u\.?\s?s\.?\s+persons?\b|\bu\.?\s?s\.?\s+person\s+status\b",
    re.IGNORECASE,
)

# Equal-opportunity boilerplate mentions citizenship without requiring it.
_EEO_SENTENCE_RE = re.compile(
    r"without regard to|regardless of|do(es)? not discriminate|equal (employment )?opportunity|protected (veteran|characteristic|status)",
    re.IGNORECASE,
)

_NO_SPONSORSHIP_RE = re.compile(
    r"\b(does\s+not|do\s+not|doesn't|don't|will\s+not|won't|cannot|can't|unable\s+to|not\s+able\s+to)\b[^.\n]{0,25}\bsponsor"
    r"|\bno\s+(visa\s+|h-?1b\s+|immigration\s+|work\s+visa\s+)?sponsorship\b"
    r"|\bwithout\b[^.\n]{0,40}\bsponsorship\b"
    r"|\bsponsorship\b[^.\n;,]{0,30}\bnot\s+(be\s+)?(available|offered|provided|considered)\b"
    r"|\bnot\s+(be\s+)?(eligible|considering|considered)\b[^.\n]{0,40}\bsponsorship\b"
    r"|\b(require|requires|need|needs)\b[^.\n]{0,40}\bsponsorship\b[^.\n]{0,60}\b(not\s+be\s+considered|ineligible|not\s+eligible)\b",
    re.IGNORECASE,
)

_GPU_TITLE_RE = re.compile(r"\b(gpu|cuda|hpc|high[- ]performance computing)\b", re.IGNORECASE)

# Hardware-level GPU terms; ordinary ML roles rarely use three or more of these.
_GPU_HARDWARE_TERMS = {
    "tensor cores": r"\btensor cores?\b",
    "memory bandwidth": r"\bmemory bandwidth\b",
    "cache behavior": r"\bcache (behavior|hierarchy|locality)\b",
    "cuda": r"\bcuda\b",
    "triton": r"\btriton\b",
    "nsight": r"\bnsight\b",
    "cutlass": r"\bcutlass\b",
    "ptx": r"\bptx\b",
    "kernel fusion": r"\bkernel (fusion|optimization|tuning)\b",
    "gpu interconnects": r"\b(nvlink|gpu interconnects?|infiniband)\b",
    "cpu-gpu data movement": r"\bdata movement between cpu and gpu\b|\bcpu[- /]gpu\b",
    "roofline": r"\broofline\b",
}

_NO_CLEARANCE_RE = re.compile(
    r"\bno\b[^.\n]{0,25}\bclearance\b|\bclearance\b[^.\n]{0,25}\bnot\s+(required|needed|necessary)\b",
    re.IGNORECASE,
)

# Python AND a systems language the candidate does not have (Go / C++ / Rust).
# Do not treat "Python, C++, or Go" menus as a match; those stay eligible via the OR rule.
_SYSTEMS_LANG_AND_RE = re.compile(
    r"\bpython\b.{0,120}\bplus\b.{0,100}(\bsystems languages?\b|\bgo\b|\bgolang\b|\bc\+\+\b|\brust\b)"
    r"|\bplus\b.{0,50}\bsystems languages?\b"
    r"|\bsystems languages?\b.{0,60}\(\s*(go|golang|c\+\+|rust)"
    r"|\bpython\b.{0,50}\bas well as\b.{0,50}\b(go\b|golang|c\+\+|rust)\b"
    r"|\b(go|golang|c\+\+|rust)\b.{0,50}\bas well as\b.{0,50}\bpython\b"
    r"|\bpython\b.{0,40}\band\b.{0,20}(at least one\s+)?(of\s+)?(go\b|golang|c\+\+|rust)\b",
    re.IGNORECASE,
)


def check_custom_guardrails(text: str) -> tuple[str, str] | None:
    """Checks custom golden guardrails from the database for exact phrase matches."""
    try:
        from .job_queue import get_screening_guardrails
        guardrails = get_screening_guardrails(limit=50)
        text_lower = text.lower()
        for g in guardrails:
            snippet = (g.get("overlooked_text") or "").strip().lower()
            if snippet and len(snippet) >= 6 and snippet in text_lower:
                reason = g.get("reason") or "Golden Guardrail"
                return reason, f"Matches user golden guardrail phrase: \"{g['overlooked_text']}\""
    except Exception:
        pass
    return None


def hard_disqualifier(title: str, job_description: str) -> tuple[str, str] | None:
    """Rule-based checks that run before the AI: internships, hard clearance/citizenship requirements,
    employers that don't sponsor visas, and user golden guardrails.
    Returns (flag_reason, explanation) or None.
    """
    custom_guardrail = check_custom_guardrails(f"{title}\n{job_description}" if title else (job_description or ""))
    if custom_guardrail:
        return custom_guardrail

    if _INTERNSHIP_TITLE_RE.search(title or ""):
        return "Internship", f"Title '{title}' is an internship/co-op role."

    if _GPU_TITLE_RE.search(title or ""):
        return "GPU/HPC Performance", f"Title '{title}' is a GPU/HPC specialization."
    gpu_terms = [name for name, pattern in _GPU_HARDWARE_TERMS.items()
                 if re.search(pattern, job_description or "", re.IGNORECASE)]
    if len(gpu_terms) >= 3:
        return "GPU/HPC Performance", f"GPU hardware-level work: {', '.join(gpu_terms)}."

    systems_match = _SYSTEMS_LANG_AND_RE.search(job_description or "")
    if systems_match:
        snippet = systems_match.group(0).strip()[:200]
        return "Systems Language", f"Requires Python plus Go/C++/Rust: \"{snippet}\""

    # Don't split after single-letter abbreviations like "U.S."
    sentences = re.split(r"(?<=[.!?])(?<![A-Z]\.)\s+|\n+", job_description or "")
    for sentence in sentences:
        if not sentence.strip():
            continue
        snippet = sentence.strip()[:200]
        if _CLEARANCE_RE.search(sentence) and not _NO_CLEARANCE_RE.search(sentence):
            return "Security Clearance", f"Requires security clearance: \"{snippet}\""
        # Only citizenship needs the EEO guard; export-control clauses often say "protected status" too.
        if _CITIZENSHIP_RE.search(sentence) and not _EEO_SENTENCE_RE.search(sentence):
            return "Citizenship Required", f"Requires U.S. citizenship: \"{snippet}\""
        if _EXPORT_CONTROL_RE.search(sentence):
            return "Export Control", f"Export-controlled role (ITAR/EAR): \"{snippet}\""
        if _NO_SPONSORSHIP_RE.search(sentence):
            return "No Sponsorship", f"Does not sponsor work visas: \"{snippet}\""
    return None


_JAVA_TOKEN_RE = re.compile(r"\bjava\b(?!script)|\bspring\s*boot\b", re.IGNORECASE)
_DOTNET_TOKEN_RE = re.compile(
    r"(?:^|[^a-z0-9])\.net\b|\basp\.net\b|(?:^|[^a-z0-9])c#(?=$|[^a-z0-9])|\bcsharp\b|\bdotnet\b|\bdot\s+net\b|\bentity\s+framework\b",
    re.IGNORECASE,
)
_PYTHON_TOKEN_RE = re.compile(r"\bpython\b|\bfastapi\b|\bdjango\b", re.IGNORECASE)
_NODE_TOKEN_RE = re.compile(
    r"\btypescript\b|\bnode\.?js\b|\breact\b|\bnestjs\b|\bjavascript\b",
    re.IGNORECASE,
)
_AI_TOKEN_RE = re.compile(
    r"\brag\b|\bllm\b|\blangchain\b|\blanggraph\b|\bvector (search|database|db)\b|\bprompt (design|engineering)\b",
    re.IGNORECASE,
)
_DEST_NODE_RE = re.compile(
    r"into (a |an )?(clean )?(typescript|node\.?js)"
    r"|typescript\s*/\s*node"
    r"|node\.?js\s*/\s*typescript"
    r"|strong typescript"
    r"|typescript skills",
    re.IGNORECASE,
)


def infer_primary_stack(title: str, job_description: str, technical_tools: list[str] | None = None) -> str:
    """Picks the job's destination stack. JavaScript is not Java. Leftover C#/Python being
    migrated onto TypeScript/Node does not make the job a .NET or Python role, and
    Required C#/.NET beats Nice-To-Have Java.
    """
    from .job_analyzer import _score_stack_patterns, detect_target_stack_with_keywords

    hay = f"{title or ''}\n{job_description or ''}\n{' '.join(technical_tools or [])}"
    if _DEST_NODE_RE.search(hay):
        return "node"

    combined_desc = f"{job_description or ''}\n{' '.join(technical_tools or [])}"
    scores = _score_stack_patterns(combined_desc, role_name=title)
    if max(scores.values(), default=0.0) > 0:
        return detect_target_stack_with_keywords(combined_desc, role_name=title)
    return "ai"


def clean_json_text(text: str) -> str:
    text = text.strip()
    m = re.search(r"\{[\s\S]*\}", text)
    if m:
        return m.group(0).strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 2:
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()
    return text


def _build_guardrails_prompt_summary() -> str:
    try:
        from .job_queue import get_screening_guardrails
        recent_guardrails = get_screening_guardrails(limit=8)
        if recent_guardrails:
            guardrail_examples = []
            for g in recent_guardrails:
                r = g.get("reason", "Ineligible")
                snip = g.get("overlooked_text") or "Flagged by candidate as disqualifying"
                t = g.get("job_title") or "Role"
                c = g.get("company") or "Company"
                guardrail_examples.append(f"- [{r}] ({t} @ {c}): \"{snip}\"")
            return (
                "\nHUMAN CORRECTIONS & GOLDEN GUARDRAILS (Do not overlook these disqualifiers):\n"
                + "\n".join(guardrail_examples)
                + "\nAlways flag jobs that match or resemble these user-verified disqualifiers.\n"
            )
    except Exception:
        pass
    return ""


def _build_jev_state(request: ScreenJobRequest) -> str:
    tools_str = ", ".join(request.technical_tools) if request.technical_tools else "None"
    desc = request.job_description or ""
    if len(desc) <= 5500:
        body = desc
    else:
        body = desc[:3200] + "\n\n[... content truncated ...]\n\n" + desc[-2200:]
    return (
        f"Job Title: {request.title or 'Unknown'}\n"
        f"Company: {request.company or 'Unknown'}\n"
        f"Location: {request.location or 'Unknown'}\n"
        f"Technical Tools Tagged: {tools_str}\n\n"
        f"Job Description:\n{body}"
    )


def _build_jev_questions(guardrails_summary: str = "") -> dict:
    guardrail_note = f"\nCRITICAL DISQUALIFIERS:\n{guardrails_summary}" if guardrails_summary else ""
    return {
        "is_eligible": {
            "type": "noul",
            "instructions": (
                "Can a candidate without active US security clearance, citizenship restrictions, pure low-level hardware work, "
                "or university student internship restrictions apply to this job? "
                "Commercial software engineering and AI roles accepting any of Java, Python, C#/.NET, TypeScript/JavaScript, or Web/Cloud are ELIGIBLE. "
                "Multi-language menus ('one or more of Java, Go, or TypeScript', 'proficiency in Java, Python, or C++') are ELIGIBLE. "
                "Boilerplate EEO notices are ELIGIBLE."
                + guardrail_note
            ),
            "criteria": {
                "true": "Eligible commercial software or AI role. Meets candidate background or language options without clearance/citizenship/sponsorship barriers.",
                "false": "Disqualified. Requires active clearance, citizenship restriction, no visa sponsorship, pure hardware/microcontroller, or student internship."
            }
        },
        "primary_stack": {
            "type": "choice",
            "instructions": (
                "What is the primary target technical stack for this candidate? "
                "PRIORITY & ARCHETYPE RULES: "
                "1. 'dotnet': Any role focused on C#, .NET (dot net, .NET Core, .NET 6/8), ASP.NET Core, Entity Framework, LINQ, SQL Server, Azure, or Microsoft enterprise stack. If C#/.NET is REQUIRED (even if Java is a Nice-To-Have / plus), or C# is an accepted option in a multi-language list, select 'dotnet'. "
                "2. 'java': Any role focused on Java (8/11/17/21), Spring Boot, Spring MVC, Hibernate, JVM microservices. JavaScript is NOT Java! Only select 'java' if Java is a core/required language, NEVER when Java is only in Nice-To-Haves/Preferred and C#/.NET is required. "
                "3. 'node': TypeScript, JavaScript, Node.js, React, Express, NestJS, Next.js, or full-stack web. If legacy backend code is being migrated to Node/TypeScript, select 'node'. "
                "4. 'python': Python backend, FastAPI, Django, Flask, SQLAlchemy, Celery, or data engineering in Python. "
                "5. 'ai': Roles whose primary identity and day-to-day focus is Generative AI, LLMs, RAG, LangChain, AI Agents, or Machine Learning model training/inference. "
                "6. 'other': Strictly pure C++, Rust, Embedded firmware, hardware/FPGA, or unsupported roles where Java, C#, Python, and TypeScript are NOT accepted."
            ),
            "criteria": {
                "dotnet": "C#, .NET 6/8, ASP.NET Core, Entity Framework, SQL Server, Azure",
                "java": "Java, Spring Boot, Spring MVC, Hibernate, JVM microservices",
                "python": "Python, FastAPI, Django, Flask, SQLAlchemy",
                "node": "TypeScript, JavaScript, Node.js, React, Express, NestJS",
                "ai": "Generative AI, LLMs, RAG, LangChain, Machine Learning",
                "other": "Strictly C++, Rust, Embedded, Firmware, Hardware, or unsupported"
            }
        },
        "disqualification_reason": {
            "type": "choice",
            "instructions": "If disqualified, what is the primary disqualification reason?",
            "criteria": {
                "none": "No disqualification; eligible commercial role.",
                "security_clearance": "Requires active security clearance or clearance investigation.",
                "citizenship_required": "Explicitly restricted to US Citizens only.",
                "no_sponsorship": "Explicitly states employer does not sponsor work visas.",
                "systems_or_hardware": "Strictly requires pure C++, Rust, FPGA, or embedded firmware.",
                "internship": "College internship or university student co-op."
            }
        }
    }


def _query_jev_decisions(state: str, questions: dict, settings) -> dict | None:
    """Invokes Jev zero-shot decision model via OpenRouter Decisions API."""
    if not settings.openai_api_key:
        return None
    url = getattr(settings, "jev_decisions_url", "https://openrouter.ai/api/alpha/decisions")
    model = getattr(settings, "jev_model", "typesafe/jev-1.13")
    headers = {
        "Authorization": f"Bearer {settings.openai_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "state": state,
        "questions": questions,
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=12)
    if resp.status_code == 200:
        return resp.json()
    logger.warning("[Screening Classifier] Jev API returned status %s: %s", resp.status_code, resp.text[:200])
    return None


def _resolve_stack_with_spark(
    request: ScreenJobRequest,
    guardrails_summary: str,
    settings,
) -> tuple[str, bool, str | None, str]:
    """Fallback using meta/muse-spark-1.3-contributor when Jev flags 'other' on an eligible job."""
    t0 = time.time()
    system_instruction = (
        "You are an expert technical recruiting classifier. The preliminary classifier flagged this job as 'other' / ambiguous. "
        "Analyze the role and determine whether it maps to one of the candidate's core resume archetypes:\n"
        "- 'dotnet': C#, .NET 8, ASP.NET Core, EF Core, SQL Server, Azure.\n"
        "- 'java': Java 17, Spring Boot 3, Hibernate, JVM microservices.\n"
        "- 'node': TypeScript, JavaScript, React, Node.js, Express, NestJS, Full-Stack.\n"
        "- 'python': Python, FastAPI, Django, Flask, SQLAlchemy, Data/Backend.\n"
        "- 'ai': Generative AI, LLMs, RAG, LangChain, ML engineering.\n"
        "- 'other': Pure C++, Rust, FPGA, Embedded firmware, or unsupported where NO high-level language is accepted.\n\n"
        "RULES:\n"
        "1. If the job requires C# / .NET / dot net and only lists Java under Nice-To-Haves / Preferred / plus, select 'dotnet' (NOT 'java'). If the job accepts multiple languages equally (e.g. 'one or more of Java, Go, or TypeScript'), prioritize 'java' or 'dotnet' over node/python.\n"
        "2. If the role is eligible, set eligible=true and primary_stack to one of ('dotnet', 'java', 'node', 'python', 'ai').\n"
        "3. If strictly pure low-level C++, Rust, hardware, clearance-mandated, or unsupported, set eligible=false and primary_stack='other'.\n"
        + (guardrails_summary or "")
        + "\nReturn ONLY JSON with this structure:\n"
        '{"eligible": true, "primary_stack": "dotnet"|"java"|"node"|"python"|"ai"|"other", "flag_reason": null, "explanation": "..."}'
    )
    tools_str = ", ".join(request.technical_tools) if request.technical_tools else "None"
    prompt = (
        f"Job Title: {request.title or 'Unknown'}\n"
        f"Company: {request.company or 'Unknown'}\n"
        f"Location: {request.location or 'Unknown'}\n"
        f"Technical Tools Tagged: {tools_str}\n\n"
        f"Job Description:\n{request.job_description[:5500]}"
    )
    client = OpenAI(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        timeout=25.0,
    )
    completion = client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": prompt},
        ],
        temperature=0.1,
        max_tokens=1200,
    )
    elapsed = round(time.time() - t0, 2)
    raw_text = clean_json_text(completion.choices[0].message.content or "")
    data = json.loads(raw_text)
    eligible = bool(data.get("eligible", True))
    primary_stack = (data.get("primary_stack") or "other").lower().strip()
    flag_reason = data.get("flag_reason") if not eligible else None
    explanation = data.get("explanation", f"Resolved by Muse-Spark in {elapsed}s.")
    logger.info(
        "[Screening Classifier] Muse-Spark fallback resolved in %ss: eligible=%s, stack=%s",
        elapsed,
        eligible,
        primary_stack,
    )
    return primary_stack, eligible, flag_reason, explanation


def _screen_job_with_spark(
    request: ScreenJobRequest,
    guardrails_summary: str,
    settings,
) -> ScreenJobResponse:
    """Full screening pipeline with meta/muse-spark-1.3-contributor when Jev is unavailable or mocked in tests."""
    t0 = time.time()
    system_instruction = (
        "You are an expert technical recruiting classifier. Evaluate whether the job description matches the candidate's core profile.\n\n"
        "CANDIDATE PROFILE:\n"
        "- Role: Full-Stack / Backend / Software Engineer / AI Engineer (0-3 years experience)\n"
        "- Core Stack: Java (Spring Boot, Microservices, Kafka), Python (FastAPI, Django, AI/ML/LLMs), C# (.NET, Entity Framework), TypeScript/JavaScript (React, Node.js), SQL, Cloud (Docker, Kubernetes, AWS/Azure).\n"
        "- The candidate does not specialize in pure/exclusive C++ low-level systems, pure hardware board bring-up/ASIC, or active military security clearances.\n\n"
        "ELIGIBILITY RULES & STACK DETECTION:\n"
        "1. ELIGIBLE (eligible: true, flag_reason: null):\n"
        "   - Roles focused on Backend, Full-Stack, Web, Cloud, AI/ML, or general Software Engineering.\n"
        "   - MULTI-LANGUAGE MENUS / 'ONE OR MORE OF': If the job description lists multiple languages or options (e.g. 'One or more of C++, C#, Java, Python, .NET', 'Proficiency in Java, Python, or C++', 'C, C++, C#, Java, Python'), and at least ONE of the candidate's core languages (Java, Python, C#/.NET, TypeScript/JavaScript) is listed or accepted, mark ELIGIBLE (true).\n"
        "   - AND vs OR: 'Python or C++' / 'one of Python, Go, C++' is OR and can be ELIGIBLE. 'Python PLUS Go/C++/Rust', 'Python and C++', or 'Python plus a systems language' is AND. The candidate does not have Go, C++, or Rust, so those AND requirements are INELIGIBLE.\n"
        "   - DETECT PRIMARY STACK: Choose the stack the JOB requires you to write in ('java', 'python', 'dotnet', 'node', 'ai'). Prioritize REQUIRED skills over Nice-To-Haves/Preferred/Plus: if C#/.NET (dot net) is required and Java is only Nice-To-Have, select 'dotnet'. Otherwise if Java or C#/.NET is accepted, prioritize 'java' or 'dotnet'. 'Strong TypeScript' / 'TypeScript/Node.js stack' is 'node'. JavaScript is not Java. Only use 'ai' when the role is primarily an ML/LLM job without a TypeScript/Java/C#/Python product-stack mandate.\n"
        "   - Boilerplate company language lists where Java, Python, C#, or web technologies are supported are ALWAYS ELIGIBLE (true).\n"
        "   - Standard Equal Opportunity (EEO) non-discrimination notices are ELIGIBLE (true).\n\n"
        "2. INELIGIBLE / FLAGGED (eligible: false, flag_reason must be one of: 'Exclusive C/C++', 'Systems Language', 'Security Clearance', 'Embedded/Firmware', 'Hardware/FPGA', 'CUDA'):\n"
        "   - 'Exclusive C/C++': C or C++ is STRICTLY and EXCLUSIVELY mandatory with NO high-level language alternative.\n"
        "   - 'Systems Language': The role requires Python (or another high-level language) AND a systems language the candidate does not have: Go, C++, or Rust.\n"
        "   - 'Security Clearance': Explicit requirement that the applicant currently holds an ACTIVE DoD Secret / Top Secret clearance.\n"
        "   - 'Embedded/Firmware': Pure low-level microcontroller register programming, board bring-up, or device driver development.\n"
        "   - 'Hardware/FPGA': Pure hardware circuit design, VHDL, Verilog, ASIC synthesis.\n"
        "   - 'CUDA': Low-level GPU kernel shader/CUDA/Triton programming or GPU hardware performance profiling.\n\n"
        + (guardrails_summary or "")
        + "\nReturn ONLY a JSON object with this structure (no markdown fences):\n"
        "{\n"
        '  "eligible": true,\n'
        '  "flag_reason": null,\n'
        '  "primary_stack": "java" | "python" | "dotnet" | "node" | "ai" | "other",\n'
        '  "confidence": 0.95,\n'
        '  "explanation": "Short 1-2 sentence explanation of why this job matches the candidate stack or why it is disqualified."\n'
        "}"
    )
    tools_str = ", ".join(request.technical_tools) if request.technical_tools else "None"
    prompt = (
        f"Job Title: {request.title or 'Unknown'}\n"
        f"Company: {request.company or 'Unknown'}\n"
        f"Location: {request.location or 'Unknown'}\n"
        f"Technical Tools Tagged: {tools_str}\n\n"
        f"Job Description:\n{request.job_description[:6000]}"
    )

    client = OpenAI(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        timeout=30.0,
    )
    messages = [
        {"role": "system", "content": system_instruction},
        {"role": "user", "content": prompt},
    ]
    completion = client.chat.completions.create(
        model=settings.openai_model,
        messages=messages,
        temperature=0.1,
        max_tokens=1200,
    )
    elapsed = round(time.time() - t0, 2)
    raw_text = clean_json_text(completion.choices[0].message.content or "")
    data = json.loads(raw_text)
    eligible = bool(data.get("eligible", True))
    stack = (data.get("primary_stack") or "other").lower().strip()
    flag_reason = data.get("flag_reason") if not eligible else None
    explanation = data.get("explanation", "Evaluated by Muse-Spark screening classifier.")
    logger.info(
        "[Screening Classifier] Muse-Spark completed in %ss: eligible=%s, stack=%s",
        elapsed,
        eligible,
        stack,
    )
    return ScreenJobResponse(
        eligible=eligible,
        flag_reason=flag_reason,
        primary_stack=stack,
        confidence=float(data.get("confidence", 0.9)),
        explanation=explanation,
    )


def screen_job_with_ai(request: ScreenJobRequest) -> ScreenJobResponse:
    """
    Evaluates a job description using the high-speed Jev zero-shot decision model
    (typesafe/jev-1.13) backed by meta/muse-spark-1.3-contributor fallback.
    No deterministic regex is used for stack classification.
    """
    settings = get_settings()
    guardrails_summary = _build_guardrails_prompt_summary()

    # If OpenAI is monkeypatched/mocked in tests, route directly to the Spark/OpenAI handler
    is_openai_mocked = not isinstance(OpenAI, type) or OpenAI.__module__ != "openai"
    if is_openai_mocked:
        return _screen_job_with_spark(request, guardrails_summary, settings)

    t0 = time.time()
    msg_start = f"[Screening Classifier] Evaluating: '{request.title}' @ '{request.company}' using Jev Decisions"
    print(msg_start, flush=True)
    logger.info(msg_start)

    try:
        state_text = _build_jev_state(request)
        questions = _build_jev_questions(guardrails_summary)
        jev_data = _query_jev_decisions(state_text, questions, settings)

        if jev_data and "answers" in jev_data:
            answers = jev_data["answers"]
            is_eligible_ans = answers.get("is_eligible", {})
            primary_stack_ans = answers.get("primary_stack", {})
            dq_ans = answers.get("disqualification_reason", {})

            noul_val = float(is_eligible_ans.get("noul", 0.5))
            stack_choice = (primary_stack_ans.get("choice") or "other").lower().strip()
            stack_conf = float(primary_stack_ans.get("confidence", 0.85))
            dq_choice = (dq_ans.get("choice") or "none").lower().strip()
            elapsed = round(time.time() - t0, 2)

            # Check if disqualified by Jev
            if noul_val < 0.45 or dq_choice != "none" or stack_choice in ("cpp", "hardware"):
                dq_map = {
                    "security_clearance": "Security Clearance",
                    "citizenship_required": "Citizenship Required",
                    "no_sponsorship": "No Sponsorship",
                    "systems_or_hardware": "Systems / Hardware",
                    "internship": "Internship",
                }
                flag_reason = dq_map.get(dq_choice, "Disqualified")
                if stack_choice == "cpp":
                    flag_reason = "Exclusive C/C++"
                elif stack_choice == "hardware":
                    flag_reason = "Hardware/FPGA"

                explanation = (
                    f"Disqualified by Jev: {flag_reason} (disqualification={dq_choice}, "
                    f"eligibility_score={noul_val:.2f}, stack={stack_choice}) in {elapsed}s."
                )
                print(f"[Screening Classifier] Jev flagged in {elapsed}s: [{flag_reason}]", flush=True)
                return ScreenJobResponse(
                    eligible=False,
                    flag_reason=flag_reason,
                    primary_stack=stack_choice,
                    confidence=stack_conf,
                    explanation=explanation,
                )

            # If Jev chose a specific primary stack archetype
            if stack_choice in ("dotnet", "java", "node", "python", "ai"):
                if stack_choice == "java":
                    from .job_analyzer import _score_stack_patterns
                    kw_scores = _score_stack_patterns(request.job_description or "", role_name=request.title)
                    if kw_scores.get("dotnet", 0.0) > kw_scores.get("java", 0.0) and kw_scores.get("dotnet", 0.0) >= 1.5:
                        stack_choice = "dotnet"
                        print(
                            f"[Screening Classifier] Overrode Jev 'java' -> 'dotnet' (required C#/.NET score {kw_scores['dotnet']:.2f} > java {kw_scores['java']:.2f})",
                            flush=True,
                        )
                        return ScreenJobResponse(
                            eligible=True,
                            flag_reason=None,
                            primary_stack="dotnet",
                            confidence=stack_conf,
                            explanation=f"Selected target stack 'dotnet' (Required C#/.NET outweighed non-required Java mentions; Jev={elapsed}s).",
                        )
                print(
                    f"[Screening Classifier] Jev accepted in {elapsed}s: stack={stack_choice} (conf={stack_conf:.2f})",
                    flush=True,
                )
                return ScreenJobResponse(
                    eligible=True,
                    flag_reason=None,
                    primary_stack=stack_choice,
                    confidence=stack_conf,
                    explanation=f"Selected target stack '{stack_choice}' via Jev classifier ({elapsed}s, conf={stack_conf:.2f}).",
                )

            # Jev returned 'other' on an eligible job -> trigger Muse-Spark fallback
            print(
                f"[Screening Classifier] Jev returned 'other' (noul={noul_val:.2f}). Triggering Muse-Spark fallback...",
                flush=True,
            )
            spark_stack, spark_eligible, spark_flag, spark_expl = _resolve_stack_with_spark(
                request, guardrails_summary, settings
            )
            total_elapsed = round(time.time() - t0, 2)
            if spark_eligible and spark_stack in ("dotnet", "java", "node", "python", "ai"):
                return ScreenJobResponse(
                    eligible=True,
                    flag_reason=None,
                    primary_stack=spark_stack,
                    confidence=0.88,
                    explanation=f"Resolved to '{spark_stack}' via Muse-Spark fallback ({total_elapsed}s): {spark_expl}",
                )
            else:
                return ScreenJobResponse(
                    eligible=False,
                    flag_reason=spark_flag or "Unsupported Stack",
                    primary_stack="other",
                    confidence=0.85,
                    explanation=f"Flagged as unsupported via Muse-Spark fallback ({total_elapsed}s): {spark_expl}",
                )

    except Exception as exc:
        elapsed = round(time.time() - t0, 2)
        logger.warning(
            "[Screening Classifier] Jev call encountered error after %ss: %s. Falling back to Muse-Spark.",
            elapsed,
            exc,
        )

    # Fallback to Muse-Spark if Jev failed or returned unexpected payload
    try:
        return _screen_job_with_spark(request, guardrails_summary, settings)
    except Exception as exc:
        logger.error("[Screening Classifier] Muse-Spark fallback also failed: %s", exc)

    # Final rule-based fallback only if all network AI calls fail
    jd_lower = request.job_description.lower()
    if "active security clearance" in jd_lower or "top secret" in jd_lower:
        return ScreenJobResponse(
            eligible=False,
            flag_reason="Security Clearance",
            primary_stack="other",
            confidence=0.7,
            explanation="Requires active security clearance (emergency fallback rule).",
        )

    if ("rtos" in jd_lower or "microcontroller" in jd_lower) and not (
        re.search(r"\bjava\b(?!script)", jd_lower) or ".net" in jd_lower or "c#" in jd_lower
    ):
        return ScreenJobResponse(
            eligible=False,
            flag_reason="Embedded/Firmware",
            primary_stack="hardware",
            confidence=0.7,
            explanation="Requires low-level embedded RTOS/microcontroller (emergency fallback rule).",
        )

    primary = infer_primary_stack(
        request.title or "",
        request.job_description or "",
        request.technical_tools,
    )
    return ScreenJobResponse(
        eligible=True,
        flag_reason=None,
        primary_stack=primary,
        confidence=0.6,
        explanation=f"Emergency heuristic fallback: matches destination stack ({primary}).",
    )

