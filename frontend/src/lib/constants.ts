export const sampleResume = `%-------------------------
% Resume in Latex
% Based off of: https://github.com/sb2nov/resume
% License : MIT
%------------------------

\\documentclass[letterpaper,11pt]{article}

\\usepackage{latexsym}
\\usepackage[empty]{fullpage}
\\usepackage{titlesec}
\\usepackage{marvosym}
\\usepackage[usenames,dvipsnames]{color}
\\usepackage{verbatim}
\\usepackage{enumitem}
\\usepackage[hidelinks]{hyperref}
\\usepackage{fancyhdr}
\\usepackage[english]{babel}
\\usepackage{tabularx}
\\input{glyphtounicode}

\\pagestyle{fancy}
\\fancyhf{}
\\fancyfoot{}
\\renewcommand{\\headrulewidth}{0pt}
\\renewcommand{\\footrulewidth}{0pt}

% Adjust margins
\\addtolength{\\oddsidemargin}{-0.5in}
\\addtolength{\\evensidemargin}{-0.5in}
\\addtolength{\\textwidth}{1in}
\\addtolength{\\topmargin}{-.7in}
\\addtolength{\\textheight}{1.4in}

\\urlstyle{same}
\\raggedbottom
\\raggedright
\\setlength{\\tabcolsep}{0in}

% Sections formatting
\\titleformat{\\section}{
  \\vspace{-6pt}\\scshape\\raggedright\\large
}{}{0em}{}[\\color{black}\\titlerule \\vspace{-5pt}]

\\pdfgentounicode=1

%-------------------------
% Custom commands
\\newcommand{\\resumeItem}[1]{
  \\item\\small{
    {#1 \\vspace{-2pt}}
  }
}

\\newcommand{\\resumeSubheading}[4]{
  \\vspace{-2pt}\\item
    \\begin{tabular*}{0.97\\textwidth}[t]{l@{\\extracolsep{\\fill}}r}
      \\textbf{#1} & #2 \\\\
      \\textit{\\small#3} & \\textit{\\small #4} \\\\
    \\end{tabular*}\\vspace{-7pt}
}

% One-line job heading: company | title ............ dates
\\newcommand{\\resumeJobHeading}[3]{
  \\vspace{-2pt}\\item
    \\begin{tabular*}{0.97\\textwidth}[t]{l@{\\extracolsep{\\fill}}r}
      \\textbf{#1} $|$ \\textit{\\small #2} & #3 \\\\
    \\end{tabular*}\\vspace{-7pt}
}

\\newcommand{\\resumeProjectHeading}[2]{
    \\vspace{-2pt}\\item
    \\begin{tabular*}{0.97\\textwidth}{l@{\\extracolsep{\\fill}}r}
      \\small#1 & #2 \\\\
    \\end{tabular*}\\vspace{-7pt}
}

\\renewcommand\\labelitemii{$\\vcenter{\\hbox{\\tiny$\\bullet$}}$}

\\newcommand{\\resumeSubHeadingListStart}{\\begin{itemize}[leftmargin=0.15in, label={}]}
\\newcommand{\\resumeSubHeadingListEnd}{\\end{itemize}}
\\newcommand{\\resumeItemListStart}{\\begin{itemize}}
\\newcommand{\\resumeItemListEnd}{\\end{itemize}\\vspace{-5pt}}

%-------------------------------------------
\\begin{document}

%----------HEADING----------
\\begin{center}
    \\textbf{\\Huge \\scshape Tarun Mannava} \\\\ \\vspace{1pt}
    \\small +1 (656) 203-7074 $|$ \\href{mailto:mannava.tarun34@gmail.com}{\\underline{mannava.tarun34@gmail.com}} $|$
    \\href{https://linkedin.com/in/tarunmannava}{\\underline{linkedin.com/in/tarunmannava}} $|$
    \\href{https://github.com/tarunmannava}{\\underline{github.com/tarunmannava}}
\\end{center}

%-----------EDUCATION-----------
\\section{Education}
  \\resumeSubHeadingListStart
    \\resumeSubheading
      {University of South Florida}{Tampa, FL}
      {Master of Science in Computer Science; GPA: 3.7/4.0}{Aug 2024 -- May 2026}
    \\resumeSubheading
      {V R Siddhartha Engineering College}{Vijayawada, India}
      {Bachelor of Technology in Computer Science}{Aug 2018 -- May 2022}
  \\resumeSubHeadingListEnd

%-----------EXPERIENCE-----------
\\section{Experience}
  \\resumeSubHeadingListStart

    % \\resumeJobHeading{GoSpace}{Software Engineer}{Sep 2026 -- Present}
    % \\resumeItemListStart
    % \\resumeItem{Digitized EV charger intake surveys across 7 compliance sections with Java 17/Spring Boot REST APIs, backed by PostgreSQL + JSONB schemas with composite indexing for sub-50ms lookups}
    % \\resumeItem{Built a React/TypeScript site-planning tool that gives electricians and project managers one shared view of each install, overlaying EV chargers, panels, conduit runs, and ADA stalls on aerial imagery}
    % \\resumeItem{Reduced return site visits by building an AWS S3 presigned-URL pipeline that captures site photos and utility bills directly from mobile in the field}
    % \\resumeItem{Turned permit exhibit preparation from manual drafting into one-click PDF generation with Docker-containerized document services}
    % \\resumeItemListEnd

    \\resumeJobHeading{Cognizant Technology Solutions}{Software Development Engineer}{Feb 2022 -- Aug 2024}
      \\resumeItemListStart
        \\resumeItem{Built Java 11/Spring Boot microservices and REST APIs for insurance policy onboarding and validation, backed by MongoDB and SQL Server and serving \\textbf{20K+} peak hourly requests}
        \\resumeItem{Cut end-to-end validation latency by \\textbf{65\\%} (2s $\\rightarrow$ 700ms) by parallelizing independent downstream calls with CompletableFuture}
        \\resumeItem{Reduced audit and reporting query time by \\textbf{70\\%} (1s $\\rightarrow$ 300ms) by eliminating N+1 queries with batched JPA/Hibernate fetching and SQL Server index tuning}
        
        \\resumeItem{Secured REST APIs with Spring Security OAuth2/JWT and AWS Cognito RBAC; deployed Dockerized microservices to AWS EKS (Kubernetes) through Jenkins CI/CD pipelines}
        \\resumeItem{Built React and TypeScript components for an internal insurance operations dashboard, integrating Spring Boot REST APIs to support policy onboarding, validation, and insurance information retrieval.}
      \\resumeItemListEnd

    \\resumeJobHeading{University of South Florida (SHIELD Lab)}{Graduate Research Assistant}{Jan 2025 -- May 2026}
      \\resumeItemListStart
        \\resumeItem{Built and maintained a production AI \\& health literacy platform with 13 interactive React/TypeScript modules used daily by \\textbf{60+} biomedical students and faculty}
        \\resumeItem{Engineered a Java 21 backend and dual-model LLM sandbox (Groq, Hugging Face) with sub-2s latency, plus in-browser prompt scoring via Transformers.js}
        \\resumeItem{Implemented OAuth2 (PKCE) login and Supabase PostgreSQL access control, quiz scoring, and chat logging}
        \\resumeItem{Containerized the Java 21 backend with Docker and automated deployments to DigitalOcean via GitHub Actions CI/CD}
      \\resumeItemListEnd

  \\resumeSubHeadingListEnd

%-----------PROJECTS-----------
\\section{Projects}
    \\resumeSubHeadingListStart

      \\resumeProjectHeading
          {\\textbf{AutoDocs: Event-Driven Documentation System} $|$ \\emph{Python, FastAPI, MCP, LangGraph, RabbitMQ, Supabase}}{}
          \\resumeItemListStart
            \\resumeItem{Built an event-driven system that receives GitHub PR webhooks through FastAPI, validates HMAC-SHA256 signatures, and enforces idempotent delivery persistence in Supabase}
            \\resumeItem{Decoupled webhook ingestion from repository analysis and long-running documentation jobs with RabbitMQ workers, including retry and failure handling}
            \\resumeItem{Designed MCP code-intelligence servers extracting class and function call graphs via AST analysis, feeding LangGraph multi-agent workflows that generate documentation under deterministic verification guardrails}
          \\resumeItemListEnd

      \\resumeProjectHeading
          {\\textbf{SkillBeacon: Career Intelligence Platform} $|$ \\emph{Python, FastAPI, React, PostgreSQL, Cloudflare R2} $|$ \\href{https://skillbeacon-six.vercel.app/}{\\underline{Live}}}{}
          \\resumeItemListStart
            \\resumeItem{Built a full-stack career platform with a Python/FastAPI backend and React frontend, supporting student, mentor, and employer roles with PostgreSQL and SQLAlchemy ORM persistence}
            \\resumeItem{Implemented a Skill Passport with proficiency tiers, evidence submissions, and multi-party confidence scoring driven by mentor and employer verification signals}
            \\resumeItem{Integrated Cloudflare R2 through its S3-compatible API for resumes, logos, and evidence files, with presigned downloads, storage quotas, and Neon Auth JWT role-based access control}
          \\resumeItemListEnd

    \\resumeSubHeadingListEnd

%-----------TECHNICAL SKILLS-----------
\\section{Technical Skills}
 \\begin{itemize}[leftmargin=0.15in, label={}]
    \\small{\\item{
     \\textbf{Languages}{: Java 11/17/21, SQL, Python, TypeScript} \\\\
     \\textbf{Frameworks}{: Spring Boot, Spring Security, Spring Data JPA, Hibernate, FastAPI, LangGraph, React, Zustand} \\\\
     \\textbf{Architecture}{: Microservices, REST APIs, Event-Driven Design, Distributed Caching} \\\\
     \\textbf{Databases \\& Messaging}{: PostgreSQL, SQL Server, MongoDB, Redis, RabbitMQ} \\\\
     \\textbf{Cloud \\& DevOps}{: AWS (EKS, S3, Cognito), Docker, Kubernetes, Jenkins, GitHub Actions} \\\\
     \\textbf{Testing}{: JUnit 5, Mockito}
    }}
 \\end{itemize}

\\end{document}`;
