"use strict";
/**
 * Turns pages of a PDF into pictures, here in the browser. A scan can be far larger than the server accepts,
 * and the hidden text in older Bangla PDFs is often unreadable, so Claude gets what a person would see.
 */
const PDF_ROOM = 3.6 * 1024 * 1024;  // for all pages together; Vercel refuses more than 4.5 MB

async function openPdf(file) {
  const files = document.getElementById("studio").dataset;
  const reader = await import(files.pdfReader).catch(() => { throw new Error("The PDF reader did not load. Check your connection and try again."); });
  reader.GlobalWorkerOptions.workerSrc = files.pdfWorker;
  try {
    return await reader.getDocument({ data: await file.arrayBuffer(), isEvalSupported: false }).promise;
  } catch (error) {
    throw new Error(error.name === "PasswordException" ? "This PDF has a password. Save a copy without one, then choose that."
      : "This file could not be opened. Is it a PDF?");
  }
}

/** Returns JPEG pictures of pages `from` to `to`, small enough to send in one go. */
async function pdfPictures(pdf, from, to, progress) {
  const room = PDF_ROOM / (to - from + 1), pictures = [];
  for (let n = from; n <= to; n++) {
    progress(n);
    const page = await pdf.getPage(n), plain = page.getViewport({ scale: 1 });
    // About 170 dots an inch for A4: small Bangla print stays clear, and Claude would shrink anything larger.
    let scale = Math.min(2000 / Math.max(plain.width, plain.height), 1450 / Math.min(plain.width, plain.height)), blob;
    for (let tries = 0; tries < 6; tries++, scale *= 0.85) {
      const view = page.getViewport({ scale });
      const canvas = el("canvas", { width: Math.ceil(view.width), height: Math.ceil(view.height) });
      await page.render({ canvasContext: canvas.getContext("2d"), viewport: view, background: "#fff" }).promise;
      for (const quality of [0.85, 0.7, 0.55]) {
        blob = await new Promise((done) => canvas.toBlob(done, "image/jpeg", quality));
        if (blob && blob.size <= room) break;
      }
      canvas.width = canvas.height = 0;  // phones run out of memory without this
      if (blob && blob.size <= room) break;
    }
    if (!blob || blob.size > room) throw new Error(`Page ${n} is too large. Choose fewer pages.`);
    page.cleanup();
    pictures.push(blob);
  }
  return pictures;
}

/** Asks which PDF, which pages and what to do with them. Resolves with { questions, leftOut, pdf }, or nothing. */
function pdfDialog(allowed) {
  let pdf = null, call = null, closed = false;
  const result = dialog("Questions from a PDF", (close) => {
    const error = el("p", { className: "error", role: "alert" });
    const status = el("p", { className: "small", role: "status" });
    const first = el("input", { type: "number", min: 1, value: 1, inputMode: "numeric" }), last = el("input", { type: "number", min: 1, value: 1, inputMode: "numeric" });
    const count = el("input", { type: "number", min: 1, max: 30, value: 10, inputMode: "numeric" });
    const small = (text, input, hint) => el("label", { className: "field" }, el("span", {}, text), input, hint && el("small", { className: "hint" }, hint));
    const howMany = small("How many questions", count, "1 to 30, multiple choice.");
    howMany.hidden = true;
    const kind = (value, title, text, checked) => el("label", {}, el("input", { type: "radio", name: "kind", value, checked, onchange: () => { howMany.hidden = value !== "lesson"; } }),
      el("span", {}, el("strong", {}, title), el("small", { className: "hint" }, text)));
    const lengthHint = el("small", { className: "hint" });
    const rest = el("div", { className: "stack", hidden: true },
      el("div", { className: "cols" }, small("From page", first), small("To page", last)), lengthHint,
      el("div", { className: "pick two", role: "radiogroup", "aria-label": "What is in the PDF" },
        kind("paper", "A question paper", "Copies the questions, options and answers.", true), kind("lesson", "A lesson or chapter", "Writes new questions about it.")),
      howMany);
    const start = el("button", { className: "btn", disabled: true }, "Make questions");
    const file = el("input", { type: "file", accept: "application/pdf,.pdf", onchange: async () => {
      error.textContent = ""; start.disabled = true; rest.hidden = true;
      if (!file.files[0]) return;
      lengthHint.textContent = "";
      status.textContent = "Opening the PDF…";
      try {
        pdf?.destroy();
        pdf = await openPdf(file.files[0]);
        first.max = last.max = pdf.numPages;
        first.value = 1; last.value = Math.min(pdf.numPages, allowed.pages);
        lengthHint.textContent = `This PDF has ${plural(pdf.numPages, "page")}. Choose up to ${allowed.pages} at a time.`;
        status.textContent = "";
        rest.hidden = false; start.disabled = false;
      } catch (problem) { status.textContent = ""; error.textContent = problem.message; }
    } });
    const form = el("form", { className: "stack", noValidate: true, onsubmit: async (event) => {
      event.preventDefault();
      const from = Number(first.value), to = Number(last.value), wanted = Number(count.value), type = form.elements.kind.value;
      error.textContent = "";
      if (!(Number.isInteger(from) && Number.isInteger(to) && from >= 1 && to >= from && to <= pdf.numPages)) { error.textContent = `Choose pages between 1 and ${pdf.numPages}.`; return; }
      if (to - from >= allowed.pages) { error.textContent = `Choose up to ${allowed.pages} pages at a time.`; return; }
      if (type === "lesson" && !(Number.isInteger(wanted) && wanted >= 1 && wanted <= 30)) { error.textContent = "Ask for 1 to 30 questions."; return; }
      const parts = [...form.querySelectorAll("input")].concat(start);
      parts.forEach((part) => { part.disabled = true; });
      form.setAttribute("aria-busy", "true");
      let clock;
      try {
        const pictures = await pdfPictures(pdf, from, to, (n) => { status.textContent = `Preparing page ${n}…`; });
        if (closed) return;
        const data = new FormData();
        data.set("kind", type); data.set("count", String(wanted));
        pictures.forEach((picture, i) => data.append("pages", picture, `page-${from + i}.jpg`));
        const began = Date.now(), tell = () => { const s = Math.round((Date.now() - began) / 1000); status.textContent = `Reading ${plural(pictures.length, "page")}… ${s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`}. This can take a few minutes, so keep this page open.`; };
        tell(); clock = setInterval(tell, 1000);
        call = new AbortController();
        const answer = await api("/studio/pdf", { method: "POST", form: data, signal: call.signal });
        if (!answer.questions.length) throw new Error(`No questions came out of these pages. ${answer.leftOut.join(" ")}`);
        close(answer);
      } catch (problem) {
        error.textContent = problem.message; status.textContent = "";
        parts.forEach((part) => { part.disabled = false; });
      } finally { clearInterval(clock); form.removeAttribute("aria-busy"); }
    } }, small("PDF file", file, `Claude, an AI, reads the pages, and you check every question before you save. You have ${plural(allowed.left, "PDF")} left for now.`), rest, error, status,
      el("div", { className: "row" }, start, el("button", { type: "button", className: "btn plain", onclick: () => close() }, "Cancel")));
    return [form];
  }, "wide");
  return result.finally(() => { closed = true; call?.abort(); pdf?.destroy(); });
}
