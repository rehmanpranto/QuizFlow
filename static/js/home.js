"use strict";
const SAMPLE = [
  { text: "What is the reward for land as a factor of production?", options: ["Wages", "Rent", "Interest", "Profit"], correct: 1 },
  { text: "Price rises and nothing else changes. What happens to quantity demanded?", options: ["It rises", "It falls", "It stays the same", "It becomes zero"], correct: 1 },
  { text: "Which of these is capital?", options: ["A river", "A shop worker", "A sewing machine", "Farmland"], correct: 2 },
];
const box = document.getElementById("sample");
let marks = [];

const tally = () => el("span", { className: "tally", "aria-hidden": "true" },
  SAMPLE.map((_, i) => el("i", { className: marks[i] ? "right" : marks[i] === false ? "wrong" : "" })));

function draw(focus) {
  const index = marks.length;
  if (index === SAMPLE.length) return drawScore();
  const { text, options, correct } = SAMPLE[index];
  const status = el("p", { role: "status", className: "muted small" }, "Shade a bubble to answer.");
  const head = el("div", { className: "row between sample-head" }, el("span", { className: "muted small" }, `Try it: question ${index + 1} of ${SAMPLE.length}`), tally());
  const rows = options.map((option, i) => el("label", { className: "option" },
    el("input", { type: "radio", name: "sample", onchange: () => {
      marks.push(i === correct);
      rows.forEach((row, j) => {
        row.querySelector("input").disabled = true;
        if (j === correct) { row.classList.add("is-right"); row.append(el("em", {}, "Correct")); }
        else if (j === i) { row.classList.add("is-wrong"); row.append(el("em", {}, "Your answer")); }
      });
      head.lastChild.replaceWith(tally());
      status.textContent = i === correct ? "Correct." : `The answer is ${LETTERS[correct]}.`;
      next.style.visibility = "visible";
    } }), el("span", { className: "bubble" }, LETTERS[i]), el("span", {}, option)));
  const next = el("button", { className: "btn small", onclick: () => draw(true) }, marks.length === SAMPLE.length - 1 ? "See the score" : "Next question");
  next.style.visibility = "hidden";
  box.replaceChildren(el("div", { className: "stack" }, head,
    el("p", { className: "question-text" }, text),
    el("div", { className: "options", role: "radiogroup", "aria-label": text }, rows),
    el("div", { className: "row between" }, status, next)));
  if (focus) box.querySelector("input").focus({ preventScroll: true });
}

function drawScore() {
  const score = marks.filter(Boolean).length;
  const again = el("button", { className: "btn plain", onclick: () => { marks = []; draw(true); } }, "Try again");
  box.replaceChildren(el("div", { className: "stack sample-score" },
    el("p", { className: "muted small" }, "Sample quiz"),
    el("div", { className: "score" }, el("b", { className: "num" }, `${score}/${SAMPLE.length}`)), tally(),
    el("p", { role: "status" }, "Students see a sheet like this as soon as they submit, with every answer marked."), again));
  again.focus({ preventScroll: true });
}
draw(false);

// --- The film. CSS draws every scene; this only decides which one is on.
{
  const film = document.getElementById("film");
  const scenes = [...film.querySelectorAll(".scene")], cues = [...film.querySelectorAll(".cues li")];
  const pause = document.getElementById("film-pause");
  const play = document.getElementById("film-play");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  let paused = false;

  film.querySelectorAll(".tiles, .desks, .omr, .s-write .sheet").forEach((group) =>
    [...group.children].forEach((node, i) => node.style.setProperty("--i", i)));

  const show = (index) => {
    [scenes, cues].forEach((list) => list.forEach((node) => node.classList.remove("on")));
    void film.offsetWidth; // so that choosing the current scene plays it again
    scenes[index].classList.add("on");
    cues[index].classList.add("on");
    cues.forEach((cue, i) => cue.firstChild.setAttribute("aria-pressed", String(i === index)));
  };
  const setPaused = (value) => {
    paused = value;
    film.classList.toggle("paused", paused);
    if (!paused) { film.classList.add("playing"); play.hidden = true; }
    pause.textContent = paused ? "Play" : "Pause";
  };
  cues.forEach((cue, i) => {
    cue.firstChild.addEventListener("click", () => { if (film.classList.contains("playing")) setPaused(false); show(i); });
    cue.querySelector(".bar").addEventListener("animationend", () => show((i + 1) % scenes.length));
  });
  pause.addEventListener("click", () => setPaused(!paused));
  // Someone who asked their device for less motion gets still pictures and a Play button.
  play.hidden = !still.matches;
  play.addEventListener("click", () => { setPaused(false); show(0); pause.focus({ preventScroll: true }); });
  setPaused(still.matches);
  pause.hidden = false;
  show(0);
  // It waits until it is on screen, and stops when it is not.
  film.classList.add("away");
  new IntersectionObserver(([entry]) => film.classList.toggle("away", !entry.isIntersecting), { threshold: 0.35 })
    .observe(film.querySelector(".stage"));
}
