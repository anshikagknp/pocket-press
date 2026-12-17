import {publishingKit, validateListing} from "./kit.js";
import "./reader.js";
const $ = id => document.getElementById(id);
fetch("/api/features", {cache:"no-store"}).then(r=>r.json()).then(features=>{
  $("gemini-notice").hidden = features.provider !== "Gemini";
  $("provider").textContent = features.provider || "AI";
  $("ai-option").hidden = !features.provider;
}).catch(()=>{}); // The ordinary workflow works without a model.
const MAX_BYTES = 4_000_000;
let file;
let figureCount = 0;
let hasColors = false;
let started = 0;
let ticker;
let busy = false;
let urls = [];
let times = {};
const mode = () => document.querySelector('input[name="mode"]:checked').value;

function message(id, value = "") {
  $(id).textContent = value;
  $(id).hidden = !value;
}

function duration(ms) {
  const seconds = Math.floor(ms / 1000);
  return [Math.floor(seconds / 60), seconds % 60].map(n => String(n).padStart(2, "0")).join(":");
}

function updateTimer() {
  $("timer").textContent = duration(Date.now() - started) + " elapsed";
}

function clearHandoff() {
  $("handoff").hidden = true;
  urls.forEach(url => URL.revokeObjectURL(url));
  urls = [];
}

function chooseFile(candidate) {
  if (!candidate || !/\.pdf$/i.test(candidate.name) || candidate.size > MAX_BYTES) {
    message("error", "Choose a PDF under 4 MB.");
    return;
  }
  if (file && file !== candidate) $("use-ai").checked = false;
  file = candidate;
  $("file-name").textContent = candidate.name;
  $("read").disabled = false;
  $("editor").hidden = true;
  clearHandoff();
  message("error");
  message("status");
  started = Date.now();
  clearInterval(ticker);
  $("timer").hidden = false;
  updateTimer();
  ticker = setInterval(updateTimer, 1000);
}

async function call(url, data) {
  const response = await fetch(url, data);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    if (typeof body.detail === "string") throw new Error(body.detail);
    const issue = body.detail?.[0];
    if (issue?.loc) {
      const [, field, index, property] = issue.loc;
      const label = Number.isInteger(index) ? `Chapter ${index + 1} ${property || ""}` : field;
      throw new Error(`Please check ${label}. ${issue.msg}`);
    }
    if (response.status === 413) throw new Error("The file is too large. Try a smaller PDF or split it into parts.");
    const action = url !== "/api/extract" ? "create the Kindle files" : "load the PDF";
    throw new Error(`Couldn’t ${action} (HTTP ${response.status}). Please try again.`);
  }
  return response;
}

async function run(operation) {
  if (busy) return;
  busy = true;
  const buttons = [...document.querySelectorAll("button, input, textarea, select")].filter(control => !control.disabled);
  buttons.forEach(control => { control.disabled = true; });
  message("error");
  try {
    await operation();
  } catch (error) {
    message("status");
    message("error", error.message);
    $("error").scrollIntoView({ block: "nearest" });
  } finally {
    buttons.forEach(control => { control.disabled = false; });
    $("read").disabled = !file;
    busy = false;
  }
}

function field(label, input) {
  const node = document.createElement("label");
  node.append(label, input);
  return node;
}

function sectionsOf(entry) {
  const sections = [{ title: "", paragraphs: [] }];
  entry.paragraphs.forEach((text, index) => {
    if (entry.headings?.[index] === 2) {
      sections.push({ title: text, paragraphs: [] });
    } else {
      sections.at(-1).paragraphs.push(entry.headings?.[index] === 3 ? "### " + text : text);
    }
  });
  return sections;
}

function appendSection(panel, section) {
  let container = panel;
  if (section.title) {
    container = document.createElement("details");
    container.className = "subunit";
    const summary = document.createElement("summary");
    summary.textContent = section.title;
    const input = document.createElement("input");
    input.dataset.sectionTitle = "";
    input.value = section.title;
    input.addEventListener("input", () => { summary.textContent = input.value || "Untitled section"; });
    container.append(summary, field("Section title", input));
    panel.append(container);
  }
  const body = document.createElement("textarea");
  body.rows = 6;
  body.value = section.paragraphs.join("\n\n");
  body.dataset.chapterText = "";
  container.append(field(section.title ? "Section text" : "Chapter text", body));
}

function addChapter(entry = { paragraphs: [] }, open = false) {
  const panel = document.createElement("details");
  panel.className = "chapter";
  panel.open = open;
  const summary = document.createElement("summary");
  const heading = document.createElement("input");
  heading.value = entry.title || "";
  heading.maxLength = 200;
  heading.dataset.chapterTitle = "";
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "text-button";
  remove.textContent = "Remove chapter";
  remove.addEventListener("click", () => {
    if (busy) return;
    panel.remove();
    clearHandoff();
  });
  summary.textContent = heading.value || "Untitled chapter";
  heading.addEventListener("input", () => { summary.textContent = heading.value || "Untitled chapter"; });
  panel.append(summary, field("Chapter title", heading));
  const sections = sectionsOf(entry);
  if (Object.values(entry.headings || {}).includes(3)) {
    const hint = document.createElement("p");
    hint.className = "quiet";
    hint.textContent = "Lines starting with ### become subheadings in the ebook.";
    panel.append(hint);
  }
  for (const section of sections) {
    if (section.title || section.paragraphs.length || sections.length === 1) appendSection(panel, section);
  }
  panel.append(remove);
  $("chapters").append(panel);
}

function titleOf() {
  return $("title").value.trim();
}

function chapters() {
  return [...$("chapters").children].map(panel => {
    const paragraphs = [];
    const headings = {};
    for (const input of panel.querySelectorAll("[data-section-title], [data-chapter-text]")) {
      if (input.hasAttribute("data-section-title")) {
        if (!input.value.trim()) throw new Error("Enter a title for each section.");
        headings[paragraphs.length] = 2;
        paragraphs.push(input.value.trim());
        continue;
      }
      for (const text of input.value.trim().split(/\n\s*\n/).filter(Boolean)) {
        const subheading = text.match(/^### (.+)$/);
        if (subheading) headings[paragraphs.length] = 3;
        paragraphs.push(subheading ? subheading[1] : text);
      }
    }
    return { title: panel.querySelector("[data-chapter-title]").value.trim(), paragraphs, headings };
  });
}

function decode(raw) {
  const binary = atob(raw);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

function localURL(blob) {
  const url = URL.createObjectURL(blob);
  urls.push(url);
  return url;
}

function summary() {
  const parts = [
    times.extract === undefined ? "" : `PDF extraction ${times.extract}s`,
    times.export === undefined ? "" : `EPUB and cover ${times.export}s`,
    times.submission === undefined ? "" : `KDP handoff ${duration(times.submission - times.exportedAt)}`,
    times.submission === undefined ? "" : `Total ${duration(times.submission - started)}`
  ];
  $("timings").textContent = parts.filter(Boolean).join(" · ");
}

$("pdf").addEventListener("change", event => chooseFile(event.target.files[0]));
for (const event of ["dragenter", "dragover"]) {
  $("drop").addEventListener(event, e => {
    e.preventDefault();
    if (!busy) $("drop").classList.add("over");
  });
}
for (const event of ["dragleave", "drop"]) {
  $("drop").addEventListener(event, e => {
    e.preventDefault();
    $("drop").classList.remove("over");
    if (event === "drop" && !busy) chooseFile(e.dataTransfer.files[0]);
  });
}
document.querySelector(".modes").addEventListener("change", () => {
  $("file-guide").textContent = (mode() === "fixed" ? "PDF including scans" : "Selectable text") + " · up to 4 MB · 150 pages";
  $("editor").hidden = true;
  clearHandoff();
  message("status");
  message("error");
});
$("sample").addEventListener("click", () => run(async () => {
  const selected = mode();
  const response = await call(`/api/sample/${selected}`);
  chooseFile(new File([await response.blob()], `night-library-${selected}.pdf`, { type: "application/pdf" }));
}));

$("source-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!file) return;
  run(async () => {
    if (!ticker) {
      ticker = setInterval(updateTimer, 1000);
    }
    clearHandoff();
    $("editor").hidden = true;
    const useAI = $("use-ai").checked && !$("ai-option").hidden;
    message("status", useAI ? "Reading your PDF and drafting a listing with AI…" : "Reading your PDF…");
    const body = new FormData();
    body.append("file", file);
    body.append("layout", mode());
    body.append("use_ai", String(useAI));
    const extracted = await (await call("/api/extract", { method: "POST", body })).json();
    times = { extract: extracted.seconds };
    const fixed = mode() === "fixed";
    $("title").value = extracted.title;
    $("author").value = "";
    $("price").value = "";
    $("description").value = extracted.listing.description;
    $("keywords").value = extracted.listing.keywords.join("\n");
    $("categories").value = extracted.listing.categories.join("\n");
    const hints = {
      Gemini: "Drafted with Gemini. Review the description, keywords and category ideas before publishing.",
      Grok: "Drafted with Grok. Check the plot, facts, keywords and category ideas before publishing.",
      Groq: "Drafted with Groq. Check the plot, facts, keywords and category ideas before publishing.",
      auth: "AI authentication failed. Using rule-based suggestions.",
      access: "The AI account has no access to this request or has insufficient credits. Using rule-based suggestions.",
      credits: "The provider requires API credits or billing access. Using rule-based suggestions.",
      model: "This API key cannot access the selected model. Using rule-based suggestions.",
      permission: "The API key needs permission to generate text. Using rule-based suggestions.",
      capacity: "The AI model is busy. Using rule-based suggestions.",
      limit: "The AI request limit was reached. You can edit these rule-based suggestions or try again later.",
      unavailable: "AI couldn’t draft a listing. Review the rule-based suggestions below.",
      local: "Suggestions come from the PDF text. Remove spoilers and check each search phrase before publishing."
    };
    $("draft-hint").textContent = extracted.listing.sparse
      ? "There’s too little selectable text to suggest a listing. Add your description and search terms below."
      : hints[extracted.listing.source] || hints.local;
    $("source-summary").textContent = `${extracted.pages} PDF ${extracted.pages === 1 ? "page" : "pages"}`;
    hasColors = !!extracted.has_colors;
    figureCount = extracted.figure_count || 0;
    $("chapters").replaceChildren();
    $("chapters").hidden = $("add").hidden = fixed;
    $("fixed-preview").hidden = !fixed;
    if (fixed) {
      $("first-page").src = "data:image/jpeg;base64," + extracted.preview;
      message("warnings", "Pages stay as designed. Text size is fixed and page content can only be edited in your original PDF. Scans remain images.");
    } else {
      const units = extracted.chapters.filter(chapter => chapter.kind === "unit");
      if (units.length) $("source-summary").textContent += ` · ${units.length} units`;
      message("warnings", extracted.warnings.join(" "));
      extracted.chapters.forEach((chapter, index) => addChapter(chapter, index === 0 && !units.length));
    }
    $("editor").hidden = false;
    message("status");
    $("editor").scrollIntoView({ block: "start" });
  });
});

$("add").addEventListener("click", () => {clearHandoff(); addChapter({}, true);});
$("book-form").addEventListener("input", () => {
  if (!$("handoff").hidden) clearHandoff();
});

$("book-form").addEventListener("submit", event => {
  event.preventDefault();
  run(async () => {
    validateListing();
    const book = { title: titleOf(), author: $("author").value.trim(), chapters: chapters() };
    if (mode() !== "fixed" && (!book.chapters.length || book.chapters.some(chapter => !chapter.title || !chapter.paragraphs.length))) {
      throw new Error("Add a title and text to each chapter before exporting.");
    }
    if (!ticker) {
      ticker = setInterval(updateTimer, 1000);
    }
    message("status", "Building your EPUB and cover…");
    let response;
    if (mode() === "fixed") {
      const body = new FormData();
      body.append("file", file);
      body.append("title", book.title);
      body.append("author", book.author);
      response = await call("/api/fixed", { method: "POST", body });
    } else if (figureCount || hasColors) {
      const body = new FormData();
      body.append("file", file);
      body.append("manuscript", JSON.stringify(book));
      response = await call("/api/illustrated", { method: "POST", body });
    } else {
      response = await call("/api/export", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(book)
      });
    }
    const output = await response.json();
    clearHandoff();
    const name = titleOf().replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "").toLowerCase() || "pocket-press";
    const epub = decode(output.epub), cover = decode(output.cover);
    const kit = publishingKit(epub, cover, mode()==="fixed");
    $("download-kit").href = localURL(kit);
    $("download-kit").download = name+"-publishing-kit.zip";
    $("kit-size").textContent = "4 files · "+(kit.size/1000000).toFixed(2)+" MB";
    $("download-epub").href = localURL(new Blob([epub], {type:"application/epub+zip"}));
    $("download-epub").download = name + (mode() === "fixed" ? "-fixed.epub" : ".epub");
    $("download-cover").href = localURL(new Blob([cover], {type:"image/jpeg"}));
    $("download-cover").download = name + "-cover.jpg";
    $("cover-preview").src = $("download-cover").href;
    times.export = output.seconds;
    times.exportedAt = Date.now();
    delete times.submission;
    $("confirm").disabled = false;
    $("handoff").hidden = false;
    message("status");
    summary();
    $("handoff").scrollIntoView({ block: "start" });
  });
});

$("confirm").addEventListener("click", () => {
  if (!window.confirm("Have you submitted this book on KDP and seen In Review? This will stop the timer.")) return;
  clearInterval(ticker);
  ticker = undefined;
  times.submission = Date.now();
  updateTimer();
  summary();
  $("confirm").disabled = true;
  $("timer").textContent += " · self-reported";
});
