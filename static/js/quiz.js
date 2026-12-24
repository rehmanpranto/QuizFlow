"use strict";
const root = document.getElementById("quiz");
let paper, attempt, answers, current, endsAt, ticker, saveTimer, dirty = false, submitting = false, finished = false;

async function load() {
  if (location.pathname === "/result") { await loadFromLink(); return; }
  try {
    const data = await api("/quiz");
    if (data.state === "done") { showResult(data.result); sendWaitingEmails(); }
    else if (data.state === "running") begin(data);
    else if (data.state === "photo") showCamera(data, load);
    else showReady(data);
  } catch (error) {
    if (error.status === 401) { location.replace("/join"); return; }
    showProblem(error.message);
  }
}

/** The link in a result email. The token stays in the part of the address that is never sent to a server. */
async function loadFromLink() {
  try {
    showResult((await api("/result", { method: "POST", data: { token: location.hash.slice(1) } })).result);
  } catch (error) {
    root.replaceChildren(el("div", { className: "wrap narrow band stack" }, el("h1", {}, "The result did not open"), el("p", {}, error.message),
      el("div", { className: "row" }, el("button", { className: "btn", onclick: load }, "Try again"), el("a", { href: "/" }, "Go to QuizFlow"))));
  }
}

function showProblem(message) {
  root.replaceChildren(el("div", { className: "wrap narrow band stack" },
    el("h1", {}, "The quiz did not load"), el("p", {}, message),
    el("div", { className: "row" }, el("button", { className: "btn", onclick: load }, "Try again"), el("a", { href: "/join" }, "Enter a different code"))));
}

function showReady({ quiz, student, needsPhoto }) {
  const error = el("p", { className: "error", role: "alert" });
  root.replaceChildren(el("div", { className: "wrap narrow band" }, el("div", { className: "sheet timing stack" },
    el("h1", {}, quiz.title),
    quiz.description && el("p", {}, quiz.description),
    el("p", {}, el("strong", {}, `${plural(quiz.questionCount, "question")}, ${plural(quiz.minutes, "minute")}.`), ` You need ${quiz.passMark}% to pass.`),
    quiz.penalty > 0 && el("p", {}, el("strong", {}, `Each wrong answer loses ${quiz.penalty} ${quiz.penalty === 1 ? "mark" : "marks"}.`), " A blank answer loses nothing."),
    el("p", { className: "muted" }, `You are taking this as ${student}. Once you start, the clock keeps running even if you close the page. You can submit once. Your teacher can see if you leave the quiz page.`),
    error,
    needsPhoto ? el("p", {}, "Your teacher asks for a selfie first. The clock has not started yet.") : null,
    needsPhoto ? el("button", { className: "btn full", onclick: () => showCamera({ quiz }, load) }, "Take my selfie") :
    el("button", { className: "btn full", onclick: (e) => busy(e.target, async () => begin(await api("/quiz/start", { method: "POST" })), error) }, "Start the quiz"))));
}

/** Takes one photo, shows it, and sends it only when the student agrees. */
function showCamera({ quiz }, done) {
  let stream, image;
  const stop = () => stream?.getTracks().forEach((track) => track.stop());
  const video = el("video", { muted: true, autoplay: true, playsInline: true, "aria-label": "Your camera" });
  const still = el("img", { alt: "The selfie you took", hidden: true });
  const flash = el("i", { className: "flash" });
  const hint = el("p", { role: "status" }, "Allow the camera when your browser asks.");
  const error = el("p", { className: "error", role: "alert" });
  const take = el("button", { className: "btn", disabled: true, onclick: () => {
    const canvas = el("canvas", { width: 480, height: 360 });
    const scale = Math.max(480 / video.videoWidth, 360 / video.videoHeight);
    const w = video.videoWidth * scale, h = video.videoHeight * scale;
    const pen = canvas.getContext("2d");
    pen.drawImage(video, (480 - w) / 2, (360 - h) / 2, w, h);
    const pixels = pen.getImageData(0, 0, 480, 360).data;
    let light = 0;
    for (let i = 0; i < pixels.length; i += 400) light += pixels[i] + pixels[i + 1] + pixels[i + 2];
    if (light / (pixels.length / 400) / 3 < 28) { error.textContent = "It is too dark to see you. Uncover the camera or find some light."; return; }
    error.textContent = "";
    image = canvas.toDataURL("image/jpeg", 0.8);
    still.src = image;
    flash.classList.remove("on"); void flash.offsetWidth; flash.classList.add("on");
    review(true);
  } }, "Take selfie");
  const send = async (button, value) => busy(button, async () => {
    await api("/quiz/selfie", { method: "POST", data: { image: value } });
    stop();
    await done();
  }, error);
  const use = el("button", { className: "btn", hidden: true, onclick: () => send(use, image) }, "Use this selfie");
  const again = el("button", { className: "btn plain", hidden: true, onclick: () => review(false) }, "Take another");
  const without = el("button", { className: "link", hidden: true, onclick: async () => {
    if (await confirmDialog("Go on without a selfie?", "Your teacher will see that no photo was taken.", "Go on")) send(without, null);
  } }, "I can't use a camera");
  const review = (on) => {
    still.hidden = use.hidden = again.hidden = !on;
    video.hidden = take.hidden = on;
    hint.textContent = on ? "Can your teacher recognise you?" : "Look at the camera, with your whole face inside the oval.";
    (on ? use : take).focus({ preventScroll: true });
  };
  root.replaceChildren(el("div", { className: "wrap narrow band" }, el("div", { className: "sheet stack" },
    el("h1", {}, "Take a selfie"), el("p", { className: "muted" }, quiz.title),
    el("div", { className: "camera" }, video, still, el("i", { className: "oval" }), flash), hint, error,
    el("div", { className: "row" }, take, use, again), without,
    el("p", { className: "muted small" }, "Only your teacher and the QuizFlow admin can see this photo. It is used to check who took the quiz, and deleted after 30 days."))));
  (async () => {
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error();
      stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } } });
      if (!video.isConnected) { stop(); return; }
      video.srcObject = stream;
      await video.play();
      take.disabled = false;
      review(false);
    } catch (problem) {
      stop();
      hint.textContent = "";
      error.textContent = problem.name === "NotAllowedError" ? "The camera is blocked. Allow it in your browser's site settings, then reload this page."
        : "We could not open a camera. Close other apps that use it, then reload this page.";
    }
    without.hidden = false;
  })();
}

function begin(data) {
  paper = data.questions;
  attempt = data.attempt;
  answers = { ...data.answers };
  endsAt = performance.now() + data.secondsLeft * 1000;
  const clock = el("span", { className: "clock", id: "clock", role: "timer" });
  root.replaceChildren(
    el("header", { className: "quiz-bar" }, el("div", { className: "wrap" }, el("strong", {}, data.quiz.title), clock)),
    el("div", { className: "wrap quiz-grid" },
      el("section", { className: "sheet", id: "question", tabIndex: -1 }),
      el("aside", { className: "sheet timing stack" },
        el("h2", { className: "small" }, "Answer sheet"),
        el("div", { className: "map", id: "map" }),
        el("p", { className: "small muted", id: "progress" }),
        el("p", { className: "small muted", id: "saved", role: "status" }),
        el("button", { className: "btn full", id: "submit", onclick: askSubmit }, "Submit quiz"))));
  const first = paper.findIndex((q) => !isAnswered(q));
  showQuestion(first < 0 ? 0 : first, false);
  reportAway(5);  // more than a reload takes
  tick();
  ticker = setInterval(tick, 500);
}

/** Tells the teacher how long this page was hidden. Kept in the tab for this attempt, so it survives a reload
    and never counts against the next student on the same computer. */
function reportAway(least = 1) {
  const since = Number(sessionStorage.getItem(`away-${attempt}`));
  sessionStorage.removeItem(`away-${attempt}`);
  const seconds = Math.round((Date.now() - since) / 1000);
  if (since && seconds >= least) return api("/quiz/away", { method: "POST", data: { seconds: Math.min(seconds, 86400) } }).catch(() => {});
}
document.addEventListener("visibilitychange", () => {
  if (!paper || finished || submitting) return;
  if (document.hidden) sessionStorage.setItem(`away-${attempt}`, Date.now()); else reportAway();
});

const isAnswered = (q) => typeof answers[q.id] === "number" || (typeof answers[q.id] === "string" && answers[q.id].trim() !== "");

function tick() {
  const left = Math.max(0, Math.ceil((endsAt - performance.now()) / 1000));
  const clock = document.getElementById("clock");
  clock.textContent = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
  clock.classList.toggle("low", left <= 60);
  if (left === 0) submit(true);
}

function showQuestion(index, focus = true) {
  current = index;
  const q = paper[index];
  const box = document.getElementById("question");
  let input;
  if (q.type === "written") {
    const count = el("small", { className: "hint" });
    const update = () => {
      const words = answers[q.id]?.trim() ? answers[q.id].trim().split(/\s+/).length : 0;
      count.textContent = q.maxWords ? `${words} of about ${q.maxWords} words` : plural(words, "word");
    };
    input = el("div", {}, el("textarea", { rows: 9, maxLength: 10000, value: answers[q.id] || "", "aria-labelledby": "qtext",
      oninput: (e) => { answers[q.id] = e.target.value; update(); changed(); } }), count);
    update();
  } else {
    input = el("div", { className: "options", role: "radiogroup", "aria-labelledby": "qtext" }, (q.order || q.options.map((_, i) => i)).map((i, place) =>
      el("label", { className: "option" },
        el("input", { type: "radio", name: "answer", checked: answers[q.id] === i, onchange: () => { answers[q.id] = i; changed(); } }),
        el("span", { className: "bubble" }, LETTERS[place]), el("span", {}, q.options[i]))));
  }
  const last = index === paper.length - 1;
  box.replaceChildren(el("div", { className: "stack" },
    el("p", { className: "muted" }, `Question ${index + 1} of ${paper.length}`),
    el("h1", { className: "question-text", id: "qtext" }, q.text),
    input,
    el("div", { className: "row between" },
      el("button", { className: "btn plain", disabled: index === 0, onclick: () => showQuestion(index - 1) }, "Previous"),
      last ? el("button", { className: "btn", onclick: askSubmit }, "Submit quiz")
        : el("button", { className: "btn", onclick: () => showQuestion(index + 1) }, "Next"))));
  if (focus) box.focus({ preventScroll: true });
  if (focus && box.getBoundingClientRect().top < 0) window.scrollTo(0, 0);
  drawMap();
}

function drawMap() {
  document.getElementById("map").replaceChildren(...paper.map((q, i) => el("button", {
    className: "bubble" + (isAnswered(q) ? " done" : ""), "aria-current": i === current ? "true" : null,
    "aria-label": `Question ${i + 1}, ${isAnswered(q) ? "answered" : "not answered"}`, onclick: () => showQuestion(i) }, String(i + 1))));
  document.getElementById("progress").textContent = `${paper.filter(isAnswered).length} of ${paper.length} answered`;
}

function changed() {
  dirty = true;
  drawMap();
  clearTimeout(saveTimer);
  saveTimer = setTimeout(save, 700);
}

async function save() {
  if (!dirty || submitting || finished) return;
  dirty = false;
  const status = document.getElementById("saved");
  try {
    const { secondsLeft } = await api("/quiz/answers", { method: "PUT", data: { answers } });
    endsAt = performance.now() + secondsLeft * 1000;
    if (status) status.textContent = "Answers saved";
  } catch (error) {
    dirty = true;
    if (error.status === 409 || error.status === 401) { if (!submitting) load(); return; }
    if (status) status.textContent = "Not saved. Still trying, so keep this page open.";
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 4000);
  }
}

async function askSubmit() {
  const blank = paper.filter((q) => !isAnswered(q)).length;
  const sure = await confirmDialog("Submit your quiz?",
    blank ? `${plural(blank, "question")} still blank. You cannot change anything after you submit.` : "Every question is answered. You cannot change anything after you submit.", "Submit quiz");
  if (sure) submit(false);
}

async function submit(timeUp) {
  if (submitting || finished) return;
  submitting = true;
  clearInterval(ticker);
  clearTimeout(saveTimer);
  await Promise.race([reportAway(), new Promise((r) => setTimeout(r, 2000))]);  // never holds up the answers
  document.querySelector("dialog")?.dispatchEvent(new Event("close"));
  document.querySelectorAll("#quiz button, #quiz input, #quiz textarea").forEach((node) => { node.disabled = true; });
  for (let tries = 0; ; tries++) {
    try {
      const { result } = await api("/quiz/submit", { method: "POST", data: { answers } });
      showResult(result);
      sendWaitingEmails();
      if (timeUp) toast("Time is up. Your answers were submitted.");
      return;
    } catch (error) {
      if (error.status === 401 || error.status === 409 || error.status === 403) { submitting = false; load(); return; }
      document.getElementById("saved").textContent = "Could not submit yet. Trying again, so keep this page open.";
      await new Promise((r) => setTimeout(r, Math.min(3000 + tries * 1000, 10000)));
    }
  }
}

function showResult(r) {
  finished = true;
  clearInterval(ticker);
  const verdict = r.pending ? `${plural(r.pending, "written answer")} still to be marked, so this may go up.`
    : r.percentage >= r.passMark ? `Passed. The pass mark is ${r.passMark}%.` : `Not passed. The pass mark is ${r.passMark}%.`;
  const kind = (d) => (d.correct === null ? "wait" : d.correct ? "right" : "wrong");
  const label = { wait: "Waiting to be marked", right: "Correct", wrong: "Incorrect" };
  root.replaceChildren(el("div", { className: "wrap band result" }, el("article", { className: "sheet timing stack-lg" },
    el("header", { className: "stack" },
      el("h1", {}, r.quizTitle),
      el("p", { className: "muted" }, `${r.student}, ${formatDate(r.submittedAt, true)}. Reference ${r.reference}`),
      el("div", { className: "score" }, el("b", { className: "num" }, `${r.score}/${r.total}`), el("span", {}, el("strong", {}, `${r.percentage}%`), el("br"), verdict)),
      el("div", { className: "tally", "aria-hidden": "true" }, r.details.map((d) => el("i", { className: kind(d) }))),
      el("div", { className: "row no-print" }, el("button", { className: "btn", onclick: () => window.print() }, "Print or save as PDF"), el("a", { href: "/join" }, "Join another quiz"))),
    el("ol", { className: "marked" }, r.details.map((d, i) => el("li", { className: "stack" },
      el("p", {}, el("strong", {}, `${i + 1}. ${d.question}`)),
      el("p", {}, el("span", { className: "tag " + kind(d) }, d.answered ? label[kind(d)] : "Not answered"), d.answered ? `: ${d.yours}` : ""),
      d.answer && d.correct !== true && el("p", { className: "muted" }, `${d.type === "written" ? "Sample answer" : "Correct answer"}: ${d.answer}`)))))));
  window.scrollTo(0, 0);
}

window.addEventListener("beforeunload", (event) => {
  if (!dirty || finished) return;
  api("/quiz/answers", { method: "PUT", data: { answers }, keepalive: true }).catch(() => {});
  event.preventDefault();
});
load();
