/**
 * Content Script for HiringCafe Tab (Updated for Next.js App Router UI)
 * Supports both Multi-Job Search/Listing views (including /classic) and Single Job views (/job/...).
 * Extracts jobs from DOM cards and JSON-LD schema, checks known IDs with local Resume Maker backend,
 * paces description fetches with human-like jitter, and saves jobs directly to localhost:8000.
 */

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function getRandomDelay(minSec = 1.5, maxSec = 3.0) {
  const ms = (minSec + Math.random() * (maxSec - minSec)) * 1000;
  return Math.round(ms);
}

function updateProgress(text, details = null) {
  chrome.runtime.sendMessage({
    type: "UPDATE_CAPTURE_STATE",
    state: {
      running: true,
      statusText: text,
      progress: details,
    },
  });
}

function htmlToCleanText(html) {
  if (!html) return "";
  const temp = document.createElement("div");
  // Replace HTML breaks, paragraphs, list items with newlines before text extraction
  const formattedHtml = html
    .replace(/<br\s*[\/]?>/gi, "\n")
    .replace(/<\/p>/gi, "\n\n")
    .replace(/<li[^>]*>/gi, "• ")
    .replace(/<\/li>/gi, "\n")
    .replace(/<\/h[1-6]>/gi, "\n\n")
    .replace(/<\/div>/gi, "\n");
  temp.innerHTML = formattedHtml;
  return (temp.textContent || temp.innerText || "")
    .replace(/\r\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function extractJobPostingFromDoc(doc, fallbackUrl = "") {
  const scripts = Array.from(doc.querySelectorAll('script[type="application/ld+json"]'));
  let posting = null;

  for (const s of scripts) {
    try {
      const data = JSON.parse(s.textContent);
      if (data["@type"] === "JobPosting") {
        posting = data;
        break;
      }
      if (Array.isArray(data)) {
        const found = data.find((item) => item["@type"] === "JobPosting");
        if (found) {
          posting = found;
          break;
        }
      }
    } catch (_) {}
  }

  let title = posting?.title || "";
  let company = posting?.hiringOrganization?.name || "";
  let location = "";
  if (posting?.jobLocation?.address) {
    const addr = posting.jobLocation.address;
    if (typeof addr === "string") {
      location = addr;
    } else {
      const parts = [addr.addressLocality, addr.addressRegion, addr.addressCountry].filter(Boolean);
      location = parts.join(", ");
    }
  }

  let description = htmlToCleanText(posting?.description || "");

  // DOM Fallback if JSON-LD missing or incomplete
  if (!title) {
    const h1 = doc.querySelector("h1");
    if (h1) title = h1.innerText?.trim() || "";
  }
  if (!company) {
    const orgElem = doc.querySelector('[data-testid="company-name"], .company-name, [class*="company"]');
    if (orgElem) company = orgElem.innerText?.trim() || "";
  }
  if (!description) {
    const descElem = doc.querySelector('[data-testid="job-description"], .job-description, article, main');
    if (descElem) description = descElem.innerText?.trim() || "";
  }

  // Look for employer apply link (Greenhouse, Lever, Workday, employer ATS)
  let applyUrl = fallbackUrl;
  const applyLinks = Array.from(doc.querySelectorAll("a[href]")).filter((a) => {
    const href = a.href || "";
    const text = (a.innerText || "").toLowerCase();
    return (
      (text.includes("apply") || a.getAttribute("aria-label")?.toLowerCase().includes("apply")) &&
      !href.includes("hiringcafe.com/api") &&
      !href.startsWith("javascript:")
    );
  });
  if (applyLinks.length > 0) {
    const externalLink = applyLinks.find((a) => !a.href.includes("hiringcafe.com") && !a.href.includes("hiring.cafe"));
    applyUrl = externalLink ? externalLink.href : applyLinks[0].href;
  }

  return {
    title: title || "Software Engineer",
    company: company || "Company",
    location: location || "United States",
    description_text: description,
    apply_url: applyUrl || fallbackUrl,
  };
}

async function fetchJobDetail(jobUrl) {
  for (let attempt = 1; attempt <= 2; attempt++) {
    try {
      const res = await fetch(jobUrl, {
        headers: {
          Accept: "text/html,application/xhtml+xml,application/xml",
        },
      });
      if (res.status === 429) {
        console.warn(`[Capture Queue] Rate limited on ${jobUrl}. Backing off 10 seconds...`);
        updateProgress(`Rate-limited by HiringCafe. Pausing 10s...`);
        await sleep(10000);
        continue;
      }
      if (!res.ok) {
        console.warn(`[Capture Queue] HTTP ${res.status} when fetching ${jobUrl}`);
        return null;
      }
      const html = await res.text();
      const parser = new DOMParser();
      const doc = parser.parseFromString(html, "text/html");
      return extractJobPostingFromDoc(doc, jobUrl);
    } catch (err) {
      console.warn(`[Capture Queue] Error fetching detail for ${jobUrl}:`, err);
      if (attempt === 1) await sleep(2000);
    }
  }
  return null;
}

function extractJobsFromListingPage() {
  const allJobLinks = Array.from(document.querySelectorAll('a[href*="/job/"]'));
  const jobsMap = new Map();

  for (const a of allJobLinks) {
    const href = a.getAttribute("href") || a.href || "";
    const match = href.match(/\/job\/([^\/?#]+)/);
    if (!match) continue;

    const slug = match[1];
    const id = slug.includes("-") ? slug.split("-").pop() : slug;
    if (jobsMap.has(id)) continue;

    const fullUrl = href.startsWith("http") ? href : `https://hiringcafe.com/job/${slug}`;

    // Find the enclosing card container
    const card =
      a.closest('div[class*="border"], div[class*="card"], div[class*="rounded"], article') ||
      a.parentElement;

    let cardTitle = "";
    let cardCompany = "";
    let cardLocation = "";

    if (card) {
      const headings = card.querySelectorAll(
        "h1, h2, h3, h4, [class*='title'], [class*='font-semibold'], [class*='font-bold']"
      );
      if (headings.length > 0) {
        cardTitle = headings[0].innerText?.trim() || "";
        if (headings.length > 1) {
          cardCompany = headings[1].innerText?.trim() || "";
        }
      }
    }

    if (!cardTitle) {
      cardTitle = a.innerText?.trim() || "Job Listing";
    }

    jobsMap.set(id, {
      id,
      title: cardTitle,
      company: cardCompany || "Company",
      location: cardLocation || "United States",
      apply_url: fullUrl,
      requirements_summary: "",
      technical_tools: [],
      yoe: null,
      seniority: "",
      description_text: "",
    });
  }

  return Array.from(jobsMap.values());
}

async function executeHiringCafeCapture() {
  try {
    // CASE 1: Currently on an individual job detail page
    if (window.location.pathname.startsWith("/job/")) {
      updateProgress("Extracting current job page...");
      const match = window.location.pathname.match(/\/job\/([^\/?#]+)/);
      const slug = match ? match[1] : "job";
      const id = slug.includes("-") ? slug.split("-").pop() : slug;

      const singleJob = extractJobPostingFromDoc(document, window.location.href);
      singleJob.id = id;

      updateProgress(`Checking if ${singleJob.title} is already queued...`);
      const knownRes = await new Promise((resolve) => {
        chrome.runtime.sendMessage(
          {
            type: "API_REQUEST",
            endpoint: "/api/queue/known",
            method: "POST",
            body: { ids: [singleJob.id] },
          },
          resolve
        );
      });

      if (!knownRes || !knownRes.success) {
        throw new Error(knownRes?.error || "Could not reach Resume Maker queue API.");
      }

      const isKnown = (knownRes.data?.known_ids || []).includes(singleJob.id);
      if (isKnown) {
        const msg = `Job is already in queue: "${singleJob.title}" @ ${singleJob.company}`;
        chrome.runtime.sendMessage({
          type: "UPDATE_CAPTURE_STATE",
          state: {
            running: false,
            statusText: msg,
            progress: null,
            error: null,
            lastResult: { added: 0, duplicates: 1, total_submitted: 1 },
          },
        });
        return { success: true, summary: { added: 0, duplicates: 1 } };
      }

      updateProgress(`Saving "${singleJob.title}" to Resume Maker queue...`);
      const captureRes = await new Promise((resolve) => {
        chrome.runtime.sendMessage(
          {
            type: "API_REQUEST",
            endpoint: "/api/queue/capture",
            method: "POST",
            body: { jobs: [singleJob] },
          },
          resolve
        );
      });

      if (!captureRes || !captureRes.success) {
        throw new Error(captureRes?.error || "Failed to save job to queue API.");
      }

      const finalMsg = `Captured 1 job: "${singleJob.title}" @ ${singleJob.company}`;
      chrome.runtime.sendMessage({
        type: "UPDATE_CAPTURE_STATE",
        state: {
          running: false,
          statusText: finalMsg,
          progress: null,
          error: null,
          lastResult: { added: 1, duplicates: 0, total_submitted: 1 },
        },
      });
      return { success: true, summary: { added: 1, duplicates: 0 } };
    }

    // CASE 2: Search Results or Listing Page (/classic, /, etc.)
    updateProgress("Scanning HiringCafe page for job listings...");
    const mappedJobs = extractJobsFromListingPage();

    if (!mappedJobs.length) {
      throw new Error("No job cards found on this page. Make sure you are on a search results page or job listing.");
    }

    console.log(`[Capture Queue] Found ${mappedJobs.length} job cards on page.`);

    const allIds = mappedJobs.map((j) => j.id);

    updateProgress(`Checking backend for duplicate jobs (${allIds.length} found)...`);
    const knownRes = await new Promise((resolve) => {
      chrome.runtime.sendMessage(
        {
          type: "API_REQUEST",
          endpoint: "/api/queue/known",
          method: "POST",
          body: { ids: allIds },
        },
        resolve
      );
    });

    if (!knownRes || !knownRes.success) {
      throw new Error(knownRes?.error || "Could not reach Resume Maker queue API.");
    }

    const knownSet = new Set(knownRes.data?.known_ids || []);
    const newJobs = mappedJobs.filter((j) => !knownSet.has(j.id));

    console.log(
      `[Capture Queue] ${mappedJobs.length} on page, ${knownSet.size} already in queue, ${newJobs.length} net new.`
    );

    if (newJobs.length === 0) {
      const allKnownMsg = `All ${mappedJobs.length} jobs on this page are already in your queue!`;
      chrome.runtime.sendMessage({
        type: "UPDATE_CAPTURE_STATE",
        state: {
          running: false,
          statusText: allKnownMsg,
          progress: null,
          error: null,
          lastResult: { added: 0, duplicates: knownSet.size, total_submitted: mappedJobs.length },
        },
      });
      return { success: true, summary: { added: 0, duplicates: knownSet.size } };
    }

    let added = 0;
    let duplicates = knownSet.size;

    for (let i = 0; i < newJobs.length; i++) {
      const job = newJobs[i];
      const stepText = `${mappedJobs.length} on page, ${newJobs.length} new: fetching details ${i + 1}/${newJobs.length} for ${job.title}`;
      console.log(`[Capture Queue] ${stepText}`);
      updateProgress(stepText, { current: i + 1, total: newJobs.length });

      // Fetch full description and authoritative metadata
      const details = await fetchJobDetail(job.apply_url);
      if (details) {
        if (details.title) job.title = details.title;
        if (details.company) job.company = details.company;
        if (details.location) job.location = details.location;
        if (details.apply_url) job.apply_url = details.apply_url;
        job.description_text = details.description_text || "";
      }

      const captureRes = await new Promise((resolve) => {
        chrome.runtime.sendMessage(
          {
            type: "API_REQUEST",
            endpoint: "/api/queue/capture",
            method: "POST",
            body: { jobs: [job] },
          },
          resolve
        );
      });

      if (!captureRes || !captureRes.success) {
        throw new Error(
          `Saved ${added} jobs, then failed: ${captureRes?.error || "could not reach Resume Maker queue API."}`
        );
      }

      added += captureRes.data.added;
      duplicates += captureRes.data.duplicates;

      if (i < newJobs.length - 1) {
        const delay = getRandomDelay(1.5, 3.0);
        await sleep(delay);
      }
    }

    const summary = { added, duplicates, total_submitted: mappedJobs.length };
    const finalMsg = `Done! Added ${summary.added} new jobs to queue (${summary.duplicates} already in queue).`;
    console.log(`[Capture Queue] ${finalMsg}`);

    chrome.runtime.sendMessage({
      type: "UPDATE_CAPTURE_STATE",
      state: {
        running: false,
        statusText: finalMsg,
        progress: null,
        error: null,
        lastResult: summary,
      },
    });

    return { success: true, summary };
  } catch (err) {
    console.error("[Capture Queue Error]", err);
    chrome.runtime.sendMessage({
      type: "UPDATE_CAPTURE_STATE",
      state: {
        running: false,
        statusText: "Capture failed",
        error: err.message,
      },
    });
    return { success: false, error: err.message };
  }
}

// Register single listener per page
if (!window.__hcCaptureListenerRegistered) {
  window.__hcCaptureListenerRegistered = true;
  let captureInFlight = false;
  chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message.type === "START_CAPTURE") {
      if (captureInFlight) {
        sendResponse({ success: false, error: "Capture already running" });
        return false;
      }
      captureInFlight = true;
      executeHiringCafeCapture()
        .then(sendResponse)
        .finally(() => {
          captureInFlight = false;
        });
      return true;
    }
  });
}
