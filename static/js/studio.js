"use strict";
const root = document.getElementById("studio");
let me, unsaved = false;

async function boot() {
  try {
    ({ me } = await api("/staff/me"));
  } catch (error) {
    if (error.status === 401) showLogin();
    else root.replaceChildren(el("div", { className: "wrap narrow band stack" }, el("h1", {}, "The studio did not load"), el("p", {}, error.message), el("button", { className: "btn", onclick: boot }, "Try again")));
    return;
  }
  document.getElementById("account").replaceChildren(
    el("span", { className: "muted hide-sm" }, me.name),
    el("button", { className: "link", onclick: async () => { if (await okToLeave()) { unsaved = false; await api("/staff/logout", { method: "POST" }).catch(() => {}); location.href = "/admin"; } } }, "Sign out"));
  if (me.mustChangePassword) showPassword(true);
  else route();
  sendWaitingEmails();
}

function showLogin() {
  document.getElementById("account").replaceChildren(el("a", { href: "/pricing" }, "Get an account"));
  const error = el("p", { className: "error", role: "alert" });
  const button = el("button", { className: "btn full" }, "Sign in");
  const form = el("form", { className: "sheet timing stack", onsubmit: (event) => {
    event.preventDefault();
    busy(button, async () => {
      await api("/staff/login", { method: "POST", data: { username: form.username.value, password: form.password.value } });
      boot();
    }, error);
  } },
    el("h1", {}, "Teacher sign-in"),
    field("Email or username", { name: "username", autocomplete: "username", required: true }),
    field("Password", { name: "password", type: "password", autocomplete: "current-password", required: true }),
    error, button);
  root.replaceChildren(el("div", { className: "wrap narrow band" }, form));
  form.username.focus();
}

function field(label, props, hint) {
  const { tag = "input", ...rest } = props;
  return el("label", { className: "field" }, el("span", {}, label), el(tag, rest), hint && el("small", {}, hint));
}

// --- Navigation

const VIEWS = { quizzes: showQuizzes, edit: showEditor, results: showResults, result: showResult, report: showReport, payments: showPayments, promos: showPromos, phone: showPhone, teachers: showTeachers, emails: showEmails, account: () => showPassword(false) };

function frame(active, ...content) {
  const links = [["quizzes", "Quizzes"], ["results", "Results"],
    ...(me.role === "admin" ? [["payments", "Payments"], ["promos", "Promo codes"], ["teachers", "Teachers"], ["emails", "Emails"]] : [["account", "Account"]])];
  root.replaceChildren(el("div", { className: "wrap studio" },
    el("nav", { className: "side", "aria-label": "Studio" }, links.map(([id, text]) => el("a", { href: "#" + id, "aria-current": id === active ? "page" : null }, text, id === "payments" && me.pendingPayments > 0 && el("strong", { "aria-label": `${me.pendingPayments} to check` }, String(me.pendingPayments))))),
    el("div", { className: "stack-lg", id: "view" }, ...content)));
}

async function route() {
  if (!me) return;
  const [name, id] = location.hash.slice(1).split("/");
  const view = VIEWS[name] ? name : "quizzes";
  try {
    await VIEWS[view](id);
  } catch (error) {
    if (error.status === 401) { me = null; showLogin(); return; }
    frame(view, el("h1", {}, "This page did not load"), el("p", {}, error.message), el("button", { className: "btn", onclick: route }, "Try again"));
  }
}

const okToLeave = async () => !unsaved || await confirmDialog("Leave without saving?", "Your changes to this quiz will be lost.", "Leave", true);
let lastHash = location.hash;
window.addEventListener("hashchange", async () => {
  if (location.hash === lastHash) return;
  const target = location.hash;
  if (unsaved) {
    history.replaceState(null, "", lastHash || "#quizzes");
    if (!await okToLeave()) return;
    unsaved = false;
    history.replaceState(null, "", target);
  }
  lastHash = target;
  route();
});
window.addEventListener("beforeunload", (event) => { if (unsaved) event.preventDefault(); });
function go(hash) { if (location.hash === hash) route(); else location.hash = hash; }

function table(headings, rows) {
  return el("div", { className: "panel scroll" }, el("table", {},
    el("thead", {}, el("tr", {}, headings.map((h) => el("th", { scope: "col" }, h || el("span", { className: "sr" }, "Actions"))))),
    el("tbody", {}, rows.map((cells) => el("tr", {}, cells.map((c, i) => el("td", { className: i === 0 ? "wide" : "", "data-label": i && headings[i] ? headings[i] : null }, c)))))));
}
const emptyPanel = (title, text, action) => el("div", { className: "panel empty stack" }, el("h2", {}, title), el("p", { className: "muted" }, text), action);

// --- Quizzes

async function showQuizzes() {
  const [{ quizzes }, fresh] = await Promise.all([api("/studio/quizzes"), api("/staff/me")]);
  me = fresh.me;
  const plan = me.plan;
  const blocked = plan && (plan.expired || plan.used >= plan.limit);
  const newButton = () => (blocked ? el("a", { className: "btn", href: "/pricing" }, plan.students ? "Choose a plan" : plan.expired ? "Renew your plan" : "Get more quizzes") : el("a", { className: "btn", href: "#edit/new" }, "New quiz"));
  frame("quizzes",
    el("div", { className: "row between" }, el("h1", {}, "Quizzes"), newButton()),
    me.firstPassword && el("p", { className: "notice" }, "You are using your temporary password. You can ", el("a", { href: "#account" }, "choose your own"), " whenever you like."),
    plan && el("p", { className: plan.expired ? "notice" : "muted" }, plan.expired
      ? plan.students ? `Your free trial ended on ${formatDate(plan.expiresAt)}. Choose a plan to create or open quizzes. Your quiz and its results are still here.` : `Your ${plan.name} plan ended on ${formatDate(plan.expiresAt)}. Renew it to create or open quizzes.`
      : plan.students ? `Free trial: ${plan.used} of ${plan.limit} quiz created, for up to ${plan.students} students. It runs until ${formatDate(plan.expiresAt)}.`
      : `${plan.name} plan: ${plan.used} of ${plan.limit} quizzes created. It runs until ${formatDate(plan.expiresAt)}.`),
    quizzes.length ? table(["Quiz", "Code", "Status", "Results", ""], quizzes.map((q) => [
      el("div", {}, el("strong", {}, q.title), el("div", { className: "muted small" }, `${plural(q.questionCount, "question")}, ${plural(q.minutes, "minute")}`)),
      q.code ? el("button", { className: "link codetext", title: "Copy a link to join this quiz", onclick: () => copyLink(q.code) }, q.code) : el("span", { className: "muted" }, "None yet"),
      el("span", { className: "state" + (q.open ? " on" : "") }, q.open ? "Open" : "Closed"),
      el("a", { href: `#results/${q.id}` }, q.pending ? `${q.submissionCount}, ${q.pending} to mark` : String(q.submissionCount)),
      el("div", { className: "row" },
        el("button", { className: "btn small" + (q.open ? " plain" : ""), onclick: (e) => busy(e.target, async () => {
          const result = await api(`/studio/quizzes/${q.id}/open`, { method: "POST", data: { open: !q.open } });
          toast(q.open ? "Quiz closed. Nobody new can start it." : `Quiz open. The code is ${result.code}.`);
          await showQuizzes();
        }) }, q.open ? "Close" : "Open"),
        el("button", { className: "btn small plain", disabled: q.open, title: q.open ? "Close the quiz to edit it" : "", onclick: () => go(`#edit/${q.id}`) }, "Edit"),
        el("button", { className: "btn small plain", "aria-label": `Copy ${q.title}`, onclick: () => go(`#edit/copy-${q.id}`) }, "Copy"),
        el("button", { className: "btn small danger", "aria-label": `Delete ${q.title}`, onclick: (e) => removeQuiz(e.target, q) }, "Delete"))]))
      : emptyPanel("No quizzes yet", "Write a few questions, then open the quiz to get a code for your class.", newButton()));
}

async function copyLink(code) {
  try {
    await navigator.clipboard.writeText(`${location.origin}/join?code=${code}`);
    toast("Join link copied");
  } catch {
    toast(`Join link: ${location.origin}/join?code=${code}`);
  }
}

async function removeQuiz(button, q) {
  const results = q.submissionCount ? (me.role === "admin" ? ` Its ${plural(q.submissionCount, "result")} will stay in the results list.` : ` You will also lose access to its ${plural(q.submissionCount, "result")}, so download them first.`) : "";
  if (!await confirmDialog(`Delete “${q.title}”?`, `The questions cannot be recovered.${results}`, "Delete quiz", true)) return;
  await busy(button, async () => { await api(`/studio/quizzes/${q.id}`, { method: "DELETE" }); toast("Quiz deleted"); await showQuizzes(); });
}

// --- Editor

const blankChoice = () => ({ type: "multiple_choice", text: "", options: ["", "", "", ""], correct: null });
const blankWritten = () => ({ type: "written", text: "", sampleAnswer: "", maxWords: 300 });

async function showEditor(id) {
  const copyOf = /^copy-(\d+)$/.exec(id || "")?.[1];
  const isNew = !id || id === "new" || copyOf;
  const quiz = isNew && !copyOf ? { title: "", description: "", minutes: 20, passMark: 50, showAnswers: true, askPhoto: false, shuffle: false, penalty: 0, code: "", questions: [blankChoice()] }
    : (await api(`/studio/quizzes/${copyOf || id}`)).quiz;
  if (copyOf) {
    quiz.title = `${quiz.title} (copy)`.slice(0, 200);
    quiz.code = "";
    quiz.questions.forEach((q) => { delete q.id; });
    unsaved = true;
  }
  quiz.questions.forEach((q) => { if (q.type !== "written") while (q.options.length < 4) q.options.push(""); });

  const touch = () => { unsaved = true; };
  const bind = (object, key, number) => (e) => { object[key] = number ? (e.target.value === "" ? null : Number(e.target.value)) : e.target.value; touch(); };
  const list = el("div", { className: "stack" });
  const error = el("p", { className: "error", role: "alert" });

  const isBlank = (q) => !q.text.trim() && !(q.options || []).some((o) => o.trim()) && !(q.sampleAnswer || "").trim();
  const paste = () => dialog("Paste questions", (close) => {
    const box = el("textarea", { rows: 12, "aria-label": "Your questions", placeholder: "1. What is the capital of Bangladesh?\nA) Khulna\nB) Dhaka\nC) Sylhet\nD) Rajshahi\nAnswer: B\n\n২. পানির সংকেত কোনটি?\nক) CO₂  খ) H₂O  গ) O₂  ঘ) NaCl\nউত্তর: খ" });
    const found = el("div", { role: "status", className: "small" }, "Copy them from Word or anywhere else. Put the answer under each question, or a * after the right option.");
    const go = el("button", { className: "btn", disabled: true, onclick: () => close(parseQuestions(box.value).questions) }, "Add questions");
    box.addEventListener("input", () => {
      const { questions, problems } = parseQuestions(box.value);
      go.disabled = !questions.length;
      go.textContent = questions.length ? `Add ${plural(questions.length, "question")}` : "Add questions";
      found.replaceChildren(el("strong", {}, questions.length ? `${plural(questions.length, "question")} found. ` : "No questions found yet. "),
        problems.length ? `To check: ${problems.slice(0, 4).join(" ")}${problems.length > 4 ? ` And ${problems.length - 4} more.` : ""}` : "");
    });
    return [box, found, el("div", { className: "row" }, go, el("button", { className: "btn plain", onclick: () => close() }, "Cancel"))];
  }).then((questions) => {
    if (!questions?.length) return;
    quiz.questions = quiz.questions.filter((q) => !isBlank(q));
    const first = quiz.questions.length;
    quiz.questions.push(...questions);
    touch(); draw(first);
    toast(`${plural(questions.length, "question")} added. Check them, then save.`);
  });

  const draw = (focusIndex) => {
    list.replaceChildren(...quiz.questions.map((q, i) => questionCard(q, i)));
    if (focusIndex !== undefined) list.children[focusIndex]?.querySelector("textarea").focus();
  };
  const move = (i, by) => { quiz.questions.splice(i + by, 0, quiz.questions.splice(i, 1)[0]); touch(); draw(i + by); };
  const add = (q) => { quiz.questions.push(q); touch(); draw(quiz.questions.length - 1); };

  function questionCard(q, i) {
    const name = `Question ${i + 1}`;
    return el("section", { className: "panel pad stack", "aria-label": name },
      el("div", { className: "row between" }, el("h3", {}, name, q.type === "written" ? " (written)" : ""),
        el("div", { className: "row" },
          el("button", { type: "button", className: "btn small plain", disabled: i === 0, "aria-label": `Move question ${i + 1} up`, onclick: () => move(i, -1) }, "↑"),
          el("button", { type: "button", className: "btn small plain", disabled: i === quiz.questions.length - 1, "aria-label": `Move question ${i + 1} down`, onclick: () => move(i, 1) }, "↓"),
          el("button", { type: "button", className: "btn small danger", "aria-label": `Remove question ${i + 1}`, onclick: () => { quiz.questions.splice(i, 1); touch(); draw(); } }, "Remove"))),
      field("Question", { tag: "textarea", rows: 2, maxLength: 5000, value: q.text, oninput: bind(q, "text") }),
      q.type === "written"
        ? [field("Sample answer", { tag: "textarea", rows: 3, maxLength: 5000, value: q.sampleAnswer, oninput: bind(q, "sampleAnswer") }, "Shown to you when you mark, and to students if they can see answers."),
          field("Suggested word limit", { type: "number", min: 10, max: 2000, value: q.maxWords ?? 300, oninput: bind(q, "maxWords", true) })]
        : el("fieldset", { className: "stack" }, el("legend", { className: "label" }, "Options: shade the correct one"),
          q.options.map((option, o) => el("div", { className: "edit-option" },
            el("label", {}, el("input", { type: "radio", name: `correct-${i}`, checked: q.correct === o, "aria-label": `${LETTERS[o]} is correct`, onchange: () => { q.correct = o; touch(); } }), el("span", { className: "bubble", "aria-hidden": "true" }, LETTERS[o])),
            el("input", { value: option, maxLength: 500, "aria-label": `Option ${LETTERS[o]}`, placeholder: o > 1 ? "Optional" : "", oninput: (e) => { q.options[o] = e.target.value; touch(); } })))));
  }

  const penalty = el("select", { onchange: (e) => { quiz.penalty = Number(e.target.value); touch(); } },
    [[0, "Nothing"], [0.25, "0.25 marks"], [0.5, "0.5 marks"], [1, "1 mark"]].map(([value, text]) => el("option", { value: String(value), selected: value === quiz.penalty }, text)));
  const save = el("button", { className: "btn" }, "Save quiz");
  const form = el("form", { className: "stack-lg", noValidate: true, onsubmit: (event) => {
    event.preventDefault();
    busy(save, async () => {
      quiz.questions.forEach((q) => { if (q.type === "written" && !q.maxWords) q.maxWords = 300; });
      await api(isNew ? "/studio/quizzes" : `/studio/quizzes/${id}`, { method: isNew ? "POST" : "PUT", data: quiz });
      unsaved = false;
      toast("Quiz saved. Open it when your class is ready.");
      go("#quizzes");
    }, error);
  } },
    el("div", { className: "panel pad stack" },
      field("Title", { value: quiz.title, maxLength: 200, oninput: bind(quiz, "title") }),
      field("Instructions for students", { tag: "textarea", rows: 2, maxLength: 2000, value: quiz.description, oninput: bind(quiz, "description") }, "Optional. Shown before the clock starts."),
      el("div", { className: "cols" },
        field("Time limit (minutes)", { type: "number", min: 1, max: 300, value: quiz.minutes, oninput: bind(quiz, "minutes", true) }),
        field("Pass mark (%)", { type: "number", min: 0, max: 100, value: quiz.passMark, oninput: bind(quiz, "passMark", true) }),
        field("Access code", { value: quiz.code, maxLength: 20, autocomplete: "off", oninput: bind(quiz, "code") }, "Leave empty and we make one."),
        el("label", { className: "field" }, el("span", {}, "Each wrong answer loses"), penalty, el("small", { className: "hint" }, "Only for multiple choice. A blank answer loses nothing."))),
      el("label", { className: "check" }, el("input", { type: "checkbox", checked: quiz.showAnswers, onchange: (e) => { quiz.showAnswers = e.target.checked; touch(); } }), el("span", {}, "Show students the correct answers after they submit")),
      el("label", { className: "check" }, el("input", { type: "checkbox", checked: quiz.shuffle, onchange: (e) => { quiz.shuffle = e.target.checked; touch(); } }), el("span", {}, "Shuffle questions and options for each student", el("small", { className: "hint" }, "Avoid options such as “Both A and B”, because the letters change."))),
      el("label", { className: "check" }, el("input", { type: "checkbox", checked: quiz.askPhoto, onchange: (e) => { quiz.askPhoto = e.target.checked; touch(); } }), el("span", {}, "Ask students for a selfie before they start", el("small", { className: "hint" }, "You see it next to their result, to check who took the quiz. Photos are deleted after 30 days.")))),
    el("h2", {}, "Questions"), list,
    el("div", { className: "row" }, el("button", { type: "button", className: "btn plain", onclick: paste }, "Paste questions"), el("button", { type: "button", className: "btn plain", onclick: () => add(blankChoice()) }, "Add multiple choice"), el("button", { type: "button", className: "btn plain", onclick: () => add(blankWritten()) }, "Add written question")),
    el("div", { className: "savebar stack" }, error, el("div", { className: "row" }, save, el("a", { href: "#quizzes" }, "Cancel"))));
  draw();
  frame("quizzes", el("h1", {}, copyOf ? "Copy of a quiz" : isNew ? "New quiz" : "Edit quiz"), form);
}

// --- Results

function photoNote(photos) {
  if (!photos.length) return null;
  if (photos.length > 1) return `${photos.length} photos: opened in more than one browser`;
  return photos[0].id ? null : "No photo: went on without a camera";
}

function photo(resultId, p, name, small) {
  return el("img", { className: "selfie" + (small ? " tiny" : ""), src: `/api/studio/results/${resultId}/photos/${p.id}`, alt: `Selfie of ${name}`, loading: "lazy", width: small ? 56 : 240, height: small ? 42 : 180 });
}

const spent = (s) => (s === null || s === undefined ? "" : s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`);
const awayNote = (away) => away && `Left the quiz page ${away.times === 1 ? "once" : `${away.times} times`}, ${spent(away.seconds)} in all`;

/** The whole class: a merit list to print, and how each question went. */
async function showReport(id) {
  const r = await api(`/studio/quizzes/${id}/report`);
  const share = (n, of) => (of ? Math.round((n / of) * 100) : 0);
  const back = el("a", { className: "no-print", href: `#results/${id}` }, "Results of this quiz");
  if (!r.count) { frame("results", back, el("h1", {}, r.quiz.title), emptyPanel("No results yet", "The report appears after the first student submits.")); return; }
  frame("results",
    el("div", { className: "stack" }, back, el("div", { className: "row between" }, el("h1", {}, r.quiz.title), el("button", { className: "btn plain no-print", onclick: () => window.print() }, "Print")),
      el("p", {}, `${plural(r.count, "student")}. Average ${r.average}%. ${r.passed} passed, with a pass mark of ${r.quiz.passMark}%.`),
      r.pending > 0 && el("p", { className: "notice" }, `${plural(r.pending, "written answer")} still to be marked, so places may change.`)),
    el("h2", {}, "Merit list"),
    table(["Student", "Marks", "Time"], r.students.map((s) => [
      el("div", { className: "placed" }, el("strong", { className: "num", "aria-label": `Place ${s.place}` }, String(s.place)), el("div", {}, el("a", { href: `#result/${s.id}` }, s.student), el("div", { className: "muted small" }, s.email))),
      el("span", { className: "num" }, `${s.score}/${s.total} (${s.percentage}%)`), spent(s.seconds)])),
    el("p", { className: "muted small" }, "Students with equal marks are placed by time."),
    el("h2", {}, "How each question went"),
    el("ol", { className: "panel pad went" }, r.questions.map((q, i) => {
      const seen = q.right + q.wrong + q.blank;
      return el("li", {}, el("p", {}, el("strong", {}, `${i + 1}. ${q.text}`)),
        el("div", { className: "meter", role: "img", "aria-label": `${share(q.right, seen)}% correct` }, el("i", { style: `width: ${share(q.right, seen)}%` })),
        el("p", { className: "muted small" }, seen ? `${share(q.right, seen)}% correct. ` : "", `${q.right} right, ${q.wrong} wrong, ${q.blank} blank`, q.pending ? `, ${q.pending} to mark` : ""));
    })));
}

async function showResults(quizId) {
  const { results } = await api("/studio/results");
  const quizzes = new Map(results.filter((r) => r.quizId).map((r) => [String(r.quizId), r.quiz]));
  const shown = quizId ? results.filter((r) => String(r.quizId) === quizId) : results;
  frame("results",
    el("div", { className: "row between" }, el("h1", {}, "Results"), el("div", { className: "row" }, quizzes.has(quizId) && el("a", { className: "btn", href: `#report/${quizId}` }, "Merit list and questions"), results.length > 0 && el("a", { className: "btn plain", href: "/api/studio/results.csv" }, "Download all as CSV"))),
    quizzes.size > 0 && field("Quiz", { tag: "select", onchange: (e) => go(e.target.value ? `#results/${e.target.value}` : "#results") }),
    shown.length ? table(["Student", "Quiz", "Score", "Submitted", ""], shown.map((r) => [
      el("div", { className: "who" }, r.photos.some((p) => p.id) && photo(r.id, r.photos.find((p) => p.id), r.student, true),
        el("div", {}, el("strong", {}, r.student), el("div", { className: "muted small" }, r.email), photoNote(r.photos) && el("div", { className: "small error" }, photoNote(r.photos)), r.away && el("div", { className: "small error" }, awayNote(r.away)))), r.quiz,
      el("span", { className: "num" }, `${r.score}/${r.total} (${r.percentage}%)`), formatDate(r.submittedAt, true),
      el("a", { className: "btn small" + (r.pending ? "" : " plain"), href: `#result/${r.id}` }, r.pending ? `Mark ${r.pending}` : "View")]))
      : emptyPanel("No results yet", "Results appear here as soon as a student submits."));
  const select = document.querySelector("#view select");
  if (select) {
    select.append(el("option", { value: "" }, "All quizzes"), ...[...quizzes].map(([id, title]) => el("option", { value: id }, title)));
    select.value = quizzes.has(quizId) ? quizId : "";
  }
  if (results.length === 500) document.getElementById("view").append(el("p", { className: "muted" }, "Showing the latest 500. The CSV has every result."));
}

async function showResult(id) {
  const { result: r } = await api(`/studio/results/${id}`);
  const score = el("p", { role: "status" });
  const setScore = () => { score.textContent = `${r.score} out of ${r.total} (${r.percentage}%)` + (r.pending ? `, ${r.pending} to mark` : ""); };
  setScore();
  frame("results", el("div", { className: "stack" }, el("a", { href: "#results" }, "All results"), el("h1", {}, r.student), el("p", { className: "muted" }, r.email), score, r.away && el("p", { className: "error" }, awayNote(r.away))),
    r.photos.length > 0 && el("section", { className: "panel pad stack" }, el("h2", {}, "Who took this quiz"),
      photoNote(r.photos) && el("p", { className: "error" }, photoNote(r.photos)),
      el("div", { className: "row" }, r.photos.map((p) => el("figure", {}, p.id ? photo(r.id, p, r.student) : el("div", { className: "selfie empty-photo" }, "No photo"), el("figcaption", { className: "muted small" }, formatDate(p.at, true)))))),
    el("ol", { className: "marked panel pad" }, r.details.map((d, i) => {
      const tag = el("span", {});
      const buttons = el("div", { className: "row" });
      const draw = () => {
        const kind = d.is_correct === null ? "wait" : d.is_correct ? "right" : "wrong";
        tag.className = "tag " + kind;
        tag.textContent = d.answered === false ? "Not answered" : { wait: "Needs marking", right: d.type === "written" ? "Mark given" : "Correct", wrong: d.type === "written" ? "No mark" : "Incorrect" }[kind];
        if (d.type !== "written" || d.answered === false) return;
        buttons.replaceChildren(...[[true, "Give the mark"], [false, "No mark"]].map(([value, text]) => el("button", { className: "btn small" + (d.is_correct === value ? "" : " plain"), "aria-pressed": String(d.is_correct === value), onclick: (e) => busy(e.target, async () => {
          Object.assign(r, await api(`/studio/results/${id}/mark`, { method: "POST", data: { index: i, correct: value } }));
          d.is_correct = value; setScore(); draw();
        }) }, text)));
      };
      draw();
      return el("li", { className: "stack" }, el("p", {}, el("strong", {}, `${i + 1}. ${d.question_text}`)), tag,
        d.answered !== false && el("p", {}, d.user_selected_answer_text),
        (d.type === "written" || !d.is_correct) && el("p", { className: "muted" }, `${d.type === "written" ? "Sample answer" : "Correct answer"}: ${d.correct_answer_text}`), buttons);
    })));
}

// --- Admin: payments and teachers

function credentials(title, email, password, note) {
  return dialog(title, (close) => [
    el("p", {}, note),
    el("p", {}, "Email: ", el("strong", {}, email), el("br"), "Password: ", el("strong", { className: "codetext" }, password)),
    el("p", { className: "muted" }, note.startsWith("Pass these") ? "They choose their own password when they next sign in." : "They can change it under Account whenever they like."),
    el("button", { className: "btn", onclick: () => close() }, "Done")]);
}

async function showPayments() {
  const { payments } = await api("/studio/payments");
  me.pendingPayments = payments.filter((p) => p.status === "pending").length;
  const label = { approved: "Received", rejected: "Not received" };
  frame("payments", el("div", { className: "stack" },
    el("div", { className: "row between" }, el("h1", {}, "Payments"), el("a", { className: "btn plain", href: "#phone" }, "Automatic checking")),
    el("p", { className: "muted" }, "Check that the money is in your bKash, Nagad or Upay account, then press Received. The teacher sees their login details straight away.")),
    payments.length ? table(["Teacher", "Paid", "TrxID", "Status"], payments.map((p) => [
      el("div", {}, el("strong", {}, p.email), el("div", { className: "muted small" }, `${p.plan} plan, sent ${formatDate(p.createdAt, true)}`)),
      el("div", {}, el("strong", { className: "num" }, `${p.amount} BDT`), el("div", { className: "muted small" }, p.method, p.sender ? ` from ${p.sender}` : ""), p.promo && el("div", { className: "small" }, `Code ${p.promo}`), p.promoNote && el("div", { className: "error small" }, p.promoNote), p.sms && el("div", { className: "small" }, p.sms)),
      el("span", { className: "codetext" }, p.trxId),
      p.status === "pending" ? el("div", { className: "row" },
        el("button", { className: "btn small", onclick: (e) => receivePayment(e.target, p) }, "Received"),
        el("button", { className: "btn small danger", onclick: (e) => refusePayment(e.target, p) }, "Not received"))
        : el("span", { className: "state" + (p.status === "approved" ? " on" : ""), title: p.reason }, p.status === "approved" && !p.amount ? "Free" : p.status === "approved" && p.reason ? "Received (by SMS)" : label[p.status])]))
      : emptyPanel("No payments yet", "When a teacher pays and sends the TrxID, you check it here."));
}

const localToday = () => new Date(Date.now() + 6 * 3600e3).toISOString().slice(0, 10); // the date in Bangladesh

async function showPromos() {
  const { promos } = await api("/studio/promos");
  const share = async (p) => {
    try { await navigator.clipboard.writeText(`${location.origin}/pay?promo=${p.code}`); toast("Link copied. The code is filled in for whoever opens it."); } catch { toast("Could not copy. Send the code itself."); }
  };
  const error = el("p", { className: "error", role: "alert" });
  const form = el("form", { className: "panel pad stack", noValidate: true, onsubmit: (e) => {
    e.preventDefault();
    const f = e.target.elements, number = (input) => input.value.trim() === "" ? null : Number(input.value);
    busy(form.querySelector("button"), async () => {
      const { promo } = await api("/studio/promos", { method: "POST", data: {
        code: f.code.value, percent: number(f.percent), maxUses: number(f.uses), plan: f.plan.value, lastDay: f.last.value } });
      await showPromos();
      toast(`${promo.code} is ready to give out.`);
    }, error);
  } }, el("h2", {}, "New promo code"),
  el("div", { className: "fields" },
    field("Code", { name: "code", maxLength: 20, autocomplete: "off", placeholder: "EID2027" }, "Leave empty and we make one up."),
    field("Discount (%)", { name: "percent", type: "number", min: 1, max: 100, value: "100" }, "100 means free, with no payment."),
    field("How many people", { name: "uses", type: "number", min: 1, value: "1" }, "Empty means no limit. Each person can use it once."),
    el("label", { className: "field" }, el("span", {}, "Plan"), el("select", { name: "plan" }, el("option", { value: "" }, "Any plan"), ["Basic", "Standard", "Premium"].map((name) => el("option", { value: name }, name)))),
    field("Last day (optional)", { name: "last", type: "date", min: localToday() })),
  error, el("button", { className: "btn" }, "Create code"));
  frame("promos", el("div", { className: "stack" }, el("h1", {}, "Promo codes"),
    el("p", { className: "muted" }, "Teachers enter a code on the payment page. A 100% code starts their plan at once. With any other code, you check the smaller payment under Payments.")), form,
  promos.length ? table(["Code", "Used", "Status", ""], promos.map((p) => [
    el("div", {}, el("strong", { className: "codetext" }, p.code), el("div", { className: "muted small" }, `${p.percent === 100 ? "Free" : p.percent + "% off"}, ${p.plan ? p.plan + " plan" : "any plan"}`)),
    p.maxUses === null ? String(p.used) : `${p.used} of ${p.maxUses}`,
    el("div", {}, el("span", { className: "state" + (p.problem ? "" : " on") }, !p.active ? "Off" : p.problem ? (p.maxUses !== null && p.used >= p.maxUses ? "Used up" : "Ended") : "On"), p.lastDay && el("div", { className: "muted small" }, `Until ${formatDate(p.lastDay)}`)),
    el("div", { className: "row" }, !p.problem && el("button", { className: "btn small plain", onclick: () => share(p) }, "Copy link"),
      el("button", { className: "btn small " + (p.active ? "danger" : "plain"), onclick: (e) => busy(e.target, async () => { await api(`/studio/promos/${p.id}/active`, { method: "POST", data: { active: !p.active } }); await showPromos(); }) }, p.active ? "Turn off" : "Turn on"))]))
    : emptyPanel("No promo codes yet", "Create one above, then send the code or its link to a teacher."));
}

async function showPhone() {
  const { url, key, seenAt, seenPayment } = await api("/studio/phone");
  const change = (method, message) => async (e) => {
    if (key && !await confirmDialog(method === "DELETE" ? "Turn off automatic checking?" : "Make a new key?", method === "DELETE" ? "You will check every payment by hand again." : "The phone stops working until you paste the new message into the app.", method === "DELETE" ? "Turn off" : "Make a new key", true)) return;
    await busy(e.target, async () => { await api("/studio/phone", { method }); toast(message); await showPhone(); });
  };
  const setting = (label, value) => el("div", {}, el("span", { className: "label" }, label),
    el("div", { className: "row between" }, el("code", { className: "secret" }, value), el("button", { className: "btn plain small", "aria-label": `Copy ${label}`, onclick: async () => {
      try { await navigator.clipboard.writeText(value); toast("Copied"); } catch { toast("Could not copy. Select it and copy it yourself."); }
    } }, "Copy")));
  const intro = el("div", { className: "stack" }, el("a", { href: "#payments" }, "All payments"), el("h1", {}, "Automatic checking"),
    el("p", { className: "muted" }, "The Android phone that gets your bKash, Nagad and Upay SMS can pass them on to QuizFlow. When the TrxID, amount, wallet and sender number all match, the teacher gets their login details without you doing anything. Anything else waits for you on the Payments page."));
  if (!key) { frame("payments", intro, el("button", { className: "btn", onclick: change("POST", "Now set up the phone") }, "Set up my phone")); return; }
  frame("payments", intro,
    el("p", { className: "notice", role: "status" }, seenAt ? `Last SMS from your phone: ${formatDate(seenAt, true)}. ${seenPayment ? "It was read as a payment." : "It was not a payment message."}` : "Nothing has arrived from your phone yet."),
    el("div", { className: "panel pad" }, el("ol", { className: "how" },
      el("li", {}, "On the phone, install ", el("a", { href: "https://f-droid.org/packages/tech.bogomolov.incomingsmsgateway/", target: "_blank", rel: "noopener" }, "Incoming SMS to URL Forwarder"), ". It is free and open source, and is not on Google Play."),
      el("li", {}, "Let it read SMS, and turn off battery saving for it so that Android does not stop it."),
      el("li", {}, "Add one rule for each wallet, with these settings. Type the sender exactly as your SMS app shows it: bKash, NAGAD or upay."),
      el("li", {}, "Come back here after the next payment to see that its SMS was read."))),
    el("div", { className: "panel pad stack" }, setting("URL", url), setting("Text filter", "(?i)received"),
      setting("JSON message", `{"key":"${key}","from":"%from%","text":"%text%"}`),
      el("p", { className: "muted small" }, "Keep the message private: anyone who has the key can fake a payment. The text filter keeps codes and other messages on your phone.")),
    el("div", { className: "row" }, el("button", { className: "btn plain", onclick: change("POST", "New key made") }, "Make a new key"), el("button", { className: "btn danger", onclick: change("DELETE", "Automatic checking is off") }, "Turn off")));
}

async function receivePayment(button, p) {
  if (!await confirmDialog("Is the money in your account?", `${p.amount} BDT by ${p.method}${p.sender ? ` from ${p.sender}` : ""}, TrxID ${p.trxId}. This gives ${p.email} access to the ${p.plan} plan.`, "Yes, received")) return;
  const result = await busy(button, () => api(`/studio/payments/${p.id}/approve`, { method: "POST" }));
  if (result?.password) await credentials("Account created", result.email, result.password, result.emailed ? "The teacher can now see these on their payment page, and we emailed them." : "The teacher can now see these on their payment page. The email was not sent, so pass them on if they ask.");
  else if (result) toast(`Plan renewed for ${result.email}`);
  await showPayments();
}

async function refusePayment(button, p) {
  const reason = el("input", { maxLength: 500, placeholder: "We could not find this transaction in our account." });
  const sure = await dialog("Mark as not received?", (close) => [
    el("p", {}, `${p.email} will be asked to check TrxID ${p.trxId} and send the details again.`),
    el("label", { className: "field" }, el("span", {}, "Message to the teacher (optional)"), reason),
    el("div", { className: "row" }, el("button", { className: "btn danger", onclick: () => close(true) }, "Not received"), el("button", { className: "btn plain", onclick: () => close(false) }, "Cancel"))]);
  if (!sure) return;
  await busy(button, () => api(`/studio/payments/${p.id}/reject`, { method: "POST", data: { reason: reason.value } }));
  await showPayments();
}

async function showTeachers() {
  const { teachers } = await api("/studio/teachers");
  frame("teachers", el("h1", {}, "Teachers"),
    teachers.length ? table(["Teacher", "Quizzes", "Access", ""], teachers.map((t) => [
      el("div", {}, el("strong", {}, t.email), el("div", { className: "muted small" }, `${t.plan} until ${formatDate(t.expiresAt)}`)), `${t.used} of ${t.limit}`, el("span", { className: "state" + (t.active ? " on" : "") }, t.active ? "Allowed" : "Blocked"),
      el("div", { className: "row" },
        el("button", { className: "btn small plain", onclick: async (e) => {
          if (!await confirmDialog("Reset this password?", `${t.email} will be signed out and will need the new password.`, "Reset password")) return;
          const result = await busy(e.target, () => api(`/studio/teachers/${t.id}/reset-password`, { method: "POST" }));
          if (result) credentials("Password reset", result.email, result.password, "Pass these details on to the teacher.");
        } }, "Reset password"),
        el("button", { className: "btn small " + (t.active ? "danger" : "plain"), onclick: (e) => busy(e.target, async () => { await api(`/studio/teachers/${t.id}/active`, { method: "POST", data: { active: !t.active } }); await showTeachers(); }) }, t.active ? "Block" : "Allow"))]))
      : emptyPanel("No teachers yet", "Approving a payment creates the teacher's account."));
}

async function showEmails() {
  const { emails } = await api("/studio/emails");
  const type = { results: "Student result", reports: "Teacher report", accounts: "Payment confirmation", trials: "Free trial password" };
  const status = { pending: "Waiting", accepted: "Accepted by Resend", sent: "Sent", delivered: "Delivered", bounced: "Bounced", failed: "Failed" };
  frame("emails", el("div", { className: "stack" }, el("h1", {}, "Emails"),
    el("p", { className: "muted" }, "Only “Delivered” means that the email reached the inbox provider. Waiting emails are tried again automatically.")),
    emails.length ? table(["Recipient", "Email", "Status", ""], emails.map((m) => [
      el("div", {}, el("strong", {}, m.recipient), el("div", { className: "muted small" }, formatDate(m.createdAt, true))), type[m.type] || m.type,
      el("div", {}, el("span", { className: "state" + (m.status === "delivered" ? " on" : "") }, status[m.status] || m.status), m.error && el("div", { className: "muted small" }, m.error)),
      m.status === "failed" && el("button", { className: "btn small plain", onclick: async (e) => {
        if (!await confirmDialog("Send this email again?", `${m.recipient} may get it twice if the first one did arrive.`, "Send again")) return;
        await busy(e.target, async () => { await api(`/studio/emails/${m.id}/retry`, { method: "POST" }); await showEmails(); });
      } }, "Send again")]))
      : emptyPanel("No emails yet", "Quiz results, teacher reports, payment confirmations and free trials are listed here."));
}

function showName() {
  const error = el("p", { className: "error", role: "alert" });
  const button = el("button", { className: "btn" }, "Save name");
  const form = el("form", { className: "panel pad stack", onsubmit: (event) => {
    event.preventDefault();
    busy(button, async () => { ({ me } = await api("/staff/name", { method: "POST", data: { name: form.fullname.value } })); toast("Name saved"); }, error);
  } }, field("Your name", { name: "fullname", value: me.displayName, maxLength: 100, autocomplete: "name" }, "Used to greet you in emails."), error, button);
  return form;
}

function showPassword(forced) {
  const error = el("p", { className: "error", role: "alert" });
  const button = el("button", { className: "btn" }, "Change password");
  const form = el("form", { className: "panel pad stack", onsubmit: (event) => {
    event.preventDefault();
    busy(button, async () => {
      await api("/staff/password", { method: "POST", data: { current: form.current.value, new: form.next.value } });
      toast("Password changed");
      me.firstPassword = false;
      if (forced) boot(); else form.reset();
    }, error);
  } },
    field(forced ? "Temporary password" : "Current password", { name: "current", type: "password", autocomplete: "current-password", required: true }),
    field("New password", { name: "next", type: "password", autocomplete: "new-password", minLength: 10, required: true }, "At least 10 characters."),
    error, button);
  if (forced) root.replaceChildren(el("div", { className: "wrap narrow band stack-lg" }, el("h1", {}, "Choose your own password"), form));
  else frame("account", el("h1", {}, "Account"), showName(), form);
}

boot();
