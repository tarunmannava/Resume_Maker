import re
import json
from google import genai
from google.genai import types
from openai import OpenAI

from ..core.config import get_settings
from .industry_detector import (
    CANONICAL_INDUSTRIES,
    detect_industry_from_text,
    normalize_industry,
)

# Backward-compatible export for tests/imports that referenced INDUSTRY_KEYWORDS
INDUSTRY_KEYWORDS = {name: [] for name in CANONICAL_INDUSTRIES if name != "General Technology"}

ROLE_KEYWORDS = {
    "AI Engineer": [
        r"\bgenerative ai\b", r"\bllm\b", r"\bllms\b", r"\brag\b", r"\blangchain\b",
        r"\bllamaindex\b", r"\bprompt engineering\b", r"\bvector database\b", r"\bopenai\b",
        r"\bgeminiai\b", r"\bclaude\b", r"\bcohere\b", r"\bvector search\b", r"\bai engineer\b"
    ],
    "AI Support": [
        r"\bmlops\b", r"\bml infrastructure\b", r"\bai infrastructure\b", r"\bgpu scheduling\b",
        r"\bvllm\b", r"\btgi\b", r"\bmodel serving\b", r"\bmodel deployment\b", r"\bplatform engineer\b",
        r"\binfrastructure engineer\b", r"\bdevops engineer\b"
    ],
    "ML Engineer": [
        r"\bmachine learning\b", r"\bml engineer\b", r"\bdeep learning\b", r"\bpytorch\b",
        r"\btensorflow\b", r"\bscikit-learn\b", r"\bxgboost\b", r"\blightgbm\b", r"\bpandas\b",
        r"\bnumpy\b", r"\bmodel training\b", r"\bclassification\b", r"\brecommendation\b",
        r"\brecommender\b", r"\bsemantic retrieval\b"
    ],
    "Software Engineer": [
        r"\bbackend\b", r"\bfrontend\b", r"\bfull stack\b", r"\bsoftware engineer\b",
        r"\bsoftware developer\b", r"\bweb application\b", r"\bapi\b", r"\bmicroservices\b",
        r"\bdatabase\b", r"\bjava\b", r"\bpython\b", r"\bgo\b", r"\bjavascript\b", r"\btypescript\b"
    ]
}

def detect_industry_with_keywords(
    job_description: str,
    company_context: str | None = None,
) -> tuple[str | None, float]:
    result = detect_industry_from_text(job_description, company_context)
    return result.industry, result.confidence


def normalize_target_stack(stack: str | None) -> str | None:
    if not stack:
        return None
    s = stack.strip().lower()
    if s in ("dotnet", "java", "node", "python", "ai"):
        return s
    if s in ("c#", "csharp", ".net", "c#/.net", "c#.net", "c# .net", "asp.net", "dot net", ".net core"):
        return "dotnet"
    if s in ("typescript", "javascript", "react", "fullstack", "full stack", "frontend"):
        return "node"
    if s in ("genai", "generative ai", "llm", "llms", "rag", "ml", "machine learning"):
        return "ai"
    if s in ("spring", "spring boot", "jvm"):
        return "java"
    if s in ("fastapi", "django", "flask"):
        return "python"
    return None


def detect_details_with_keywords(text: str) -> tuple[str | None, str]:
    # 1. Detect Industry (weighted signals — do not use bare "health", "auth", etc.)
    detected_industry, _ = detect_industry_with_keywords(text, None)

    # 2. Detect Role Category
    text_lower = text.lower()
    role_scores = {}
    for role, patterns in ROLE_KEYWORDS.items():
        score = 0
        for pattern in patterns:
            score += len(re.findall(pattern, text_lower))
        role_scores[role] = score
        
    detected_role = "Software Engineer"  # Default
    if role_scores and max(role_scores.values()) > 0:
        detected_role = max(role_scores, key=role_scores.get)
        
    return detected_industry, detected_role


def clean_json_text(text: str) -> str:
    # Strip markdown fences if present
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 2:
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()
    return text


def detect_details_with_ai(
    job_description: str, company_context: str | None = None
) -> tuple[str | None, str, str | None]:
    settings = get_settings()
    provider = settings.ai_provider.lower().strip()
    
    industry_enum = ", ".join(
        f'"{name}"' for name in CANONICAL_INDUSTRIES if name != "General Technology"
    )
    system_instruction = (
        "You are a recruiting intelligence assistant. Analyze the job description and optional company context.\n"
        "1. Identify the role category. It MUST be exactly one of: 'Software Engineer', 'AI Engineer', 'AI Support', 'ML Engineer'.\n"
        "2. Identify the primary technical stack. It MUST be exactly one of: 'python', 'java', 'dotnet', 'node', 'ai', or null if not clear.\n"
        "   - 'dotnet': C#, .NET, dot net, ASP.NET Core, Entity Framework, SQL Server, etc.\n"
        "   - 'java': Java, Spring Boot, Spring MVC, Hibernate, JVM microservices, etc.\n"
        "   - 'node': Node.js, TypeScript, JavaScript, React, Next.js, Express, etc.\n"
        "   - 'python': Python, FastAPI, Django, Flask, AsyncIO, SQLAlchemy, etc.\n"
        "   - 'ai': Generative AI, LLMs, RAG, LangChain, LangGraph, Machine Learning, Deep Learning, etc.\n"
        "   - IMPORTANT: Prioritize REQUIRED / core skills over Nice-To-Haves / Preferred / Plus. If C# / .NET is required and Java is only a plus / nice-to-have, return 'dotnet'.\n"
        f"3. Identify the company's PRIMARY business industry. It MUST be exactly one of: {industry_enum}, or null.\n"
        "   - Infer from what the company sells or regulates (e.g. hospital → Healthcare, bank → Fintech), NOT from generic tech words.\n"
        "   - Do NOT classify as Healthcare for 'health checks' or uptime. Do NOT classify as Cybersecurity for app login/JWT/Spring Security alone.\n"
        "   - Do NOT classify as Edtech for machine learning / deep learning. Return null if unclear.\n"
        "Return valid JSON only, no markdown. Example:\n"
        '{"role_category": "Software Engineer", "industry": "Healthcare", "target_stack": "python", "confidence": 0.9}'
    )
    
    prompt = f"Job Description:\n{job_description}\n\nCompany Context:\n{company_context or 'None'}"
    
    try:
        if provider == "gemini" and settings.gemini_api_key:
            client = genai.Client(
                api_key=settings.gemini_api_key,
                http_options=types.HttpOptions(timeout=5000),
            )
            response = client.models.generate_content(
                model=settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.1,
                    max_output_tokens=150,
                ),
            )
            raw_text = clean_json_text(response.text or "")
            data = json.loads(raw_text)
            industry = normalize_industry(data.get("industry"))
            stack = normalize_target_stack(data.get("target_stack"))
            return industry, data.get("role_category", "Software Engineer"), stack

        elif provider == "openai" and settings.openai_api_key:
            client = OpenAI(
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url,
                timeout=5.0,
            )
            is_preset = bool(settings.openai_model and settings.openai_model.startswith("@"))
            messages = []
            if not is_preset:
                messages.append({"role": "system", "content": system_instruction})
            messages.append({"role": "user", "content": prompt})

            completion = client.chat.completions.create(
                model=settings.openai_model,
                messages=messages,
                temperature=0.1,
                max_tokens=150,
            )
            raw_text = clean_json_text(completion.choices[0].message.content or "")
            data = json.loads(raw_text)
            industry = normalize_industry(data.get("industry"))
            stack = normalize_target_stack(data.get("target_stack"))
            return industry, data.get("role_category", "Software Engineer"), stack

    except Exception:
        pass  # Fallback below

    ind, role = detect_details_with_keywords(job_description + "\n" + (company_context or ""))
    stack = detect_target_stack_with_keywords(job_description + "\n" + (company_context or ""))
    return ind, role, stack


def resolve_industry(
    job_description: str,
    company_context: str | None = None,
    user_selected: str | None = None,
) -> tuple[str, float, str]:
    """
    Hybrid industry resolution. Returns (industry, confidence 0-1, source).
    source is one of: user, keywords, ai, default
    """
    if user_selected and user_selected.strip().lower() not in ("don't know", ""):
        return user_selected.strip(), 1.0, "user"

    kw_result = detect_industry_from_text(job_description, company_context)
    ai_details = detect_details_with_ai(job_description, company_context)
    ai_industry = ai_details[0]
    ai_norm = normalize_industry(ai_industry)

    # High-confidence keyword match wins (fast, fewer false positives than before)
    if kw_result.industry and kw_result.confidence >= 0.55:
        return kw_result.industry, kw_result.confidence, "keywords"

    # AI when keywords are weak but AI returned a canonical industry
    if ai_norm and (not kw_result.industry or kw_result.confidence < 0.45):
        return ai_norm, 0.65, "ai"

    # Moderate keyword match
    if kw_result.industry and kw_result.confidence >= 0.35:
        return kw_result.industry, kw_result.confidence, "keywords"

    if ai_norm:
        return ai_norm, 0.5, "ai"

    return "General Technology", 0.0, "default"


def _score_stack_patterns(
    job_description: str,
    role_name: str | None = None,
) -> dict[str, float]:
    """Score each archetype across weighted JD sections (Required > body > Nice-to-Have)."""
    dotnet_patterns = [
        r"(?:^|[^a-z0-9])\.net\b",
        r"(?:^|[^a-z0-9])c#(?=$|[^a-z0-9])",
        r"\basp\.net\b",
        r"\bentity\s+framework\b",
        r"\blinq\b",
        r"\bsql\s+server\b",
        r"\bdotnet\b",
        r"\bdot\s+net\b",
        r"\bcsharp\b",
        r"\brazor\b",
        r"\bnunit\b",
        r"\bxunit\b",
        r"\bblazor\b",
    ]
    ai_patterns = [r"\bllm\b", r"\bllms\b", r"\brag\b", r"\blangchain\b", r"\bvector search\b", r"\bvector database\b", r"\bembeddings\b", r"\blanggraph\b", r"\bllamaindex\b"]
    java_patterns = [r"\bjava\b(?!script)", r"\bspring\s+boot\b", r"\bspring\s+framework\b", r"\bj2ee\b", r"\bjdbc\b", r"\bhibernate\b", r"\bmaven\b", r"\bgradle\b"]
    node_patterns = [r"\bnode\.?js\b", r"\breact\.?js\b", r"\breact\b", r"\btypescript\b", r"\bexpress\.?js\b", r"\bfastify\b", r"\bnext\.?js\b", r"\bnpm\b"]
    python_patterns = [r"\bpython\b", r"\bfastapi\b", r"\bdjango\b", r"\bflask\b", r"\bpandas\b", r"\bnumpy\b", r"\bpytorch\b", r"\btensorflow\b", r"\bscikit-learn\b"]

    pattern_map = {
        "dotnet": dotnet_patterns,
        "ai": ai_patterns,
        "java": java_patterns,
        "node": node_patterns,
        "python": python_patterns,
    }
    scores: dict[str, float] = {k: 0.0 for k in pattern_map}

    req_header_re = re.compile(
        r"^\s*(?:required|minimum|basic)\s+(?:education|qualifications?|skills|requirements?)|^\s*requirements?\b|^\s*what\s+you(?:'ll|\s+will)?\s+need",
        re.IGNORECASE,
    )
    nice_header_re = re.compile(
        r"^\s*(?:preferred\s+qualifications?|nice[\s-]+to[\s-]+haves?|bonus(?:\s+points)?|desired\s+skills)\b",
        re.IGNORECASE,
    )
    nice_inline_re = re.compile(r"\b(?:is a plus|nice to have|preferred|bonus)\b", re.IGNORECASE)
    req_inline_re = re.compile(r"\b(?:required|must have|strong experience|robust programming)\b", re.IGNORECASE)

    lines = ((role_name or "") + "\n" + (job_description or "")).splitlines()
    section_weight = 1.0
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if nice_header_re.search(line):
            section_weight = 0.25
            continue
        if req_header_re.search(line):
            section_weight = 1.75
            continue

        line_weight = section_weight
        if nice_inline_re.search(line):
            line_weight = min(line_weight, 0.25)
        elif req_inline_re.search(line):
            line_weight = max(line_weight, 1.75)

        lowered = line.lower()
        for stack, patterns in pattern_map.items():
            hits = sum(len(re.findall(p, lowered)) for p in patterns)
            if hits:
                scores[stack] += hits * line_weight

    return scores


def detect_target_stack_with_keywords(
    job_description: str,
    role_name: str | None = None,
) -> str:
    """
    Detects target technical stack (dotnet, java, node, python, ai) via regex patterns.
    """
    if role_name:
        rn_lower = role_name.lower()
        if any(p in rn_lower for p in (".net", "c#", "csharp", "dotnet", "dot net", "asp.net")):
            return "dotnet"
        if any(p in rn_lower for p in ("java", "spring")):
            return "java"
        if any(p in rn_lower for p in ("node", "react", "frontend", "full stack", "fullstack", "typescript")):
            return "node"
        if any(p in rn_lower for p in ("ai engineer", "genai", "llm", "ai platform", "machine learning", "ml engineer")):
            return "ai"
        if "python" in rn_lower:
            return "python"

    scores = _score_stack_patterns(job_description, role_name=role_name)
    max_stack = max(scores, key=scores.get)
    if scores[max_stack] > 0:
        return max_stack

    return "python"


def detect_target_stack(
    job_description: str,
    user_override: str | None = None,
    role_name: str | None = None,
    company_context: str | None = None,
    use_ai: bool = True,
) -> str:
    """
    Detects target technical stack (dotnet, java, node, python, ai) from job description,
    role_name, or respects manual user_override. Uses AI model classification first if enabled,
    falling back to keyword/pattern detection.
    """
    if user_override:
        ov = normalize_target_stack(user_override)
        if ov:
            return ov

    if role_name:
        rn_lower = role_name.lower()
        if any(p in rn_lower for p in (".net", "c#", "csharp", "dotnet", "dot net", "asp.net")):
            return "dotnet"
        if any(p in rn_lower for p in ("java", "spring")):
            return "java"
        if any(p in rn_lower for p in ("node", "react", "frontend", "full stack", "fullstack", "typescript")):
            return "node"
        if any(p in rn_lower for p in ("ai engineer", "genai", "llm", "ai platform", "machine learning", "ml engineer")):
            return "ai"
        if "python" in rn_lower:
            return "python"

    if use_ai:
        try:
            ai_context = f"Target Role: {role_name}\n{company_context}" if role_name else company_context
            _, _, ai_stack = detect_details_with_ai(job_description, ai_context)
            norm_ai_stack = normalize_target_stack(ai_stack)
            if norm_ai_stack:
                return norm_ai_stack
        except Exception:
            pass

    return detect_target_stack_with_keywords(job_description, role_name=role_name)


