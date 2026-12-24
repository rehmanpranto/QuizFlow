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

/** A phone keeps its zoom through refreshes and page changes, which cuts off the right side. Each page starts at normal size, and people can still zoom in on it. */
let zoomTimer;
function zoomOut(tries = 12) {
  const meta = document.querySelector("meta[name=viewport]"), normal = "width=device-width, initial-scale=1";
  clearTimeout(zoomTimer);
  if (!window.visualViewport || visualViewport.scale < 1.01 || !tries) { meta.content = normal; return; }
  // Some browsers ignore a limit on its own, but not together with a new width, so the page is one pixel wider for a moment.
  meta.content = tries % 2 ? normal : `width=${document.documentElement.clientWidth + 1}, initial-scale=1, minimum-scale=1, maximum-scale=1`;
  zoomTimer = setTimeout(() => zoomOut(tries - 1), 150);
}
// The browser puts the old zoom back at its own moment after a refresh, so look again once the page has settled.
window.addEventListener("pageshow", () => { zoomOut(); setTimeout(() => zoomOut(), 400); setTimeout(() => zoomOut(), 1200); });

function showLogin() {
  document.getElementById("account").replaceChildren(el("a", { href: "/pricing" }, "Get an account"));
  const error = el("p", { className: "error", role: "alert" });
  const button = el("button", { className: "btn full" }, "Sign in");
  const form = el("form", { className: "sheet timing stack", onsubmit: (event) => {
    event.preventDefault();
    busy(button, async () => {
      await api("/staff/login", { method: "POST", data: { username: form.username.value, password: form.password.value } });
      document.activeElement?.blur();
      zoomOut();
      boot();
    }, error);
  } },
    el("h1", {}, "Teacher sign-in"),
    field("Email or username", { name: "username", autocomplete: "username", autocapitalize: "none", spellcheck: false, required: true }),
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

const VIEWS = { home: showHome, quizzes: showQuizzes, edit: showEditor, results: showResults, result: showResult, report: showReport, payments: showPayments, promos: showPromos, phone: showPhone, teachers: showTeachers, emails: showEmails, account: () => showPassword(false) };

/** A teacher's side menu slides away after a while, and comes back when the mouse is at the left edge.
    The stylesheet does this only on wide screens with a mouse. */
const TUCK_AFTER = 5000;
let tucked = false, tuckTimer;
function tuckAway(studio, side, wasOpen) {
  studio.classList.add("tucks");
  studio.classList.toggle("tucked", tucked);
  side.classList.toggle("peek", tucked && wasOpen);  // a new page must not close the menu under the mouse
  clearTimeout(tuckTimer);
  const tuck = () => {
    if (side.matches(":hover, :focus-within")) { tuckTimer = setTimeout(tuck, 1000); return; }
    tucked = true;
    studio.classList.add("tucked");
  };
  if (!tucked) tuckTimer = setTimeout(tuck, TUCK_AFTER);
}
document.addEventListener("pointermove", (e) => {
  const side = document.querySelector(".side.peek");
  if (side && !side.contains(e.target)) side.classList.remove("peek");
});

function frame(active, ...content) {
  const groups = me.role === "admin"
    ? [[null, [["home", "Overview"]]], ["Teaching", [["quizzes", "Quizzes"], ["results", "Results"]]],
      ["Business", [["payments", "Payments"], ["promos", "Promo codes"], ["teachers", "Teachers"], ["emails", "Emails"]]]]
    : [[null, [["quizzes", "Quizzes"], ["results", "Results"], ["account", "Account"]]]];
  const badge = () => me.pendingPayments > 0 && el("strong", { className: "badge", "aria-label": `${me.pendingPayments} to check` }, String(me.pendingPayments));
  const link = ([id, text]) => el("a", { href: "#" + id, "aria-current": id === active ? "page" : null }, text, id === "payments" && badge());
  const current = groups.flatMap(([, links]) => links).find(([id]) => id === active);
  const list = el("div", { className: "side-links" }, groups.map(([name, links]) => el("div", {}, name && el("p", { className: "side-name" }, name), links.map(link))));
  // On a phone the links fold away behind the name of the current page.
  const toggle = el("button", { className: "side-toggle", type: "button", "aria-expanded": "false", onclick: () => {
    toggle.setAttribute("aria-expanded", String(list.classList.toggle("open")));
  } }, el("span", {}, current ? current[1] : "Menu"), active !== "payments" && badge());
  const wasOpen = Boolean(root.querySelector(".side")?.matches(":hover"));
  const side = el("nav", { className: "side", "aria-label": "Studio" }, toggle, list);
  const studio = el("div", { className: "studio" }, side, el("div", { className: "view", id: "view" }, ...content));
  if (me.role === "teacher") tuckAway(studio, side, wasOpen);
  root.replaceChildren(studio);
}

/** The top of every page: its name, one line about it, and what you can do there. */
function heading(title, { text, back, actions = [] } = {}) {
  return el("header", { className: "page-head" },
    el("div", {}, back && el("a", { className: "back no-print", href: back[0] }, "← " + back[1]), el("h1", {}, title), text && el("p", { className: "muted" }, text)),
    el("div", { className: "row no-print" }, actions));
}

async function route() {
  if (!me) return;
  const [name, id] = location.hash.slice(1).split("/");
  const view = VIEWS[name] && (me.role === "admin" || name !== "home") ? name : me.role === "admin" ? "home" : "quizzes";
  kept = {};
  closeMenu();
  zoomOut();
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
    el("tbody", {}, rows.map((cells) => el("tr", {}, cells.map((c, i) => el("td", { className: (i === 0 ? "wide " : "") + (headings[i] ? "c-" + headings[i].toLowerCase().replace(/ .*/, "") : "acts"), "data-label": i && headings[i] ? headings[i] : null }, c)))))));
}
const emptyPanel = (title, text, action) => el("div", { className: "panel empty stack" }, el("h2", {}, title), el("p", { className: "muted" }, text), action);
/** A long email address breaks before the @, not in the middle of a word. */
const soft = (text) => (typeof text === "string" && /^\S+@\S+$/.test(text) ? el("span", {}, text.split("@")[0], el("wbr"), "@" + text.split("@")[1]) : text);
const two = (first, second) => el("div", {}, el("strong", {}, soft(first)), second && el("div", { className: "muted small" }, soft(second)));
const state = (on, text, title) => el("span", { className: "state" + (on ? " on" : ""), title }, text);
const when = (iso) => (iso ? new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  ...(new Date(iso).getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }) }) : "");

/** A table with a search box, tabs and a page at a time. It keeps its place when an action redraws the page. */
let kept = {};
function listing({ items, headings, row, words, tabs, label, extra }) {
  const SIZE = 25;
  const look = kept.look || (kept.look = { text: "", tab: 0, shown: SIZE });
  const body = el("div", { className: "stack" });
  const draw = () => {
    const text = look.text.trim().toLowerCase();
    const found = items.filter((x) => (!tabs || tabs[look.tab][1](x)) && (!text || words(x).toLowerCase().includes(text)));
    body.replaceChildren(found.length ? table(headings, found.slice(0, look.shown).map(row)) : el("p", { className: "panel empty muted" }, text ? `Nothing matches “${look.text.trim()}”.` : "Nothing here."),
      el("div", { className: "row between no-print" }, el("p", { className: "muted small", role: "status" }, found.length > look.shown ? `Showing ${look.shown} of ${found.length}` : text ? `${found.length} found` : ""),
        found.length > look.shown && el("button", { className: "btn small plain", onclick: () => { look.shown += SIZE; draw(); } }, "Show more")));
    bar.querySelectorAll(".tabs button").forEach((b, i) => b.setAttribute("aria-pressed", String(i === look.tab)));
  };
  const bar = el("div", { className: "toolbar no-print" },
    tabs && el("div", { className: "tabs", role: "group", "aria-label": "Show" }, tabs.map(([name, test], i) => el("button", { type: "button", onclick: () => { look.tab = i; look.shown = SIZE; draw(); } }, name, items.some(test) && el("span", { className: "num" }, String(items.filter(test).length))))),
    extra, items.length > 6 && el("input", { type: "search", placeholder: label, "aria-label": label, value: look.text, oninput: (e) => { look.text = e.target.value; look.shown = SIZE; draw(); } }));
  draw();
  return el("div", { className: "stack" }, bar.childElementCount > 0 && bar, body);
}

/** The less common actions of a row, behind one small button. */
let closeMenu = () => {};
function menu(label, items) {
  const button = el("button", { className: "btn small plain dots", type: "button", "aria-haspopup": "menu", "aria-expanded": "false", "aria-label": label, onclick: () => {
    const mine = button.getAttribute("aria-expanded") === "true";
    closeMenu();
    if (mine) return;
    const box = el("div", { className: "menu", role: "menu", "aria-label": label }, items.filter(Boolean).map((item) =>
      el("button", { type: "button", role: "menuitem", className: item.danger ? "danger" : "", "aria-disabled": item.why ? "true" : null, onclick: () => { if (item.why) return; closeMenu(); item.run(button); } }, item.text, item.why && el("small", {}, item.why))));
    document.body.append(box);
    const at = button.getBoundingClientRect();
    box.style.left = Math.max(8, at.right - box.offsetWidth) + "px";
    box.style.top = (at.bottom + box.offsetHeight + 12 > innerHeight ? Math.max(8, at.top - box.offsetHeight - 4) : at.bottom + 4) + "px";
    button.setAttribute("aria-expanded", "true");
    const outside = (e) => { if (!box.contains(e.target) && !button.contains(e.target)) closeMenu(); };
    const keys = (e) => {
      const all = [...box.children], i = all.indexOf(document.activeElement);
      if (e.key === "Escape" || e.key === "Tab") { closeMenu(); button.focus(); if (e.key === "Escape") e.preventDefault(); }
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); all[(i + (e.key === "ArrowDown" ? 1 : all.length - 1)) % all.length].focus(); }
    };
    const away = () => closeMenu();
    closeMenu = () => {
      closeMenu = () => {};
      box.remove();
      button.setAttribute("aria-expanded", "false");
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", keys);
      removeEventListener("scroll", away, true);
      removeEventListener("resize", away);
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", keys);
    addEventListener("scroll", away, true);
    addEventListener("resize", away);
    box.firstChild.focus({ preventScroll: true });
  } }, "⋯");
  return button;
}

// --- Overview, for the admin

async function showHome() {
  const { overview: o } = await api("/studio/overview");
  me.pendingPayments = o.payments;
  const jobs = [
    [o.payments, plural(o.payments, "payment"), "to check", "The teacher is waiting for their login details.", "#payments", "Check payments"],
    [o.marks, plural(o.marks, "result"), "with written answers to mark", "The score changes once you have marked them.", "#results", "Mark answers"],
    [o.emails, plural(o.emails, "email"), "did not arrive this week", "The Emails page says why.", "#emails", "See emails"],
  ].filter(([n]) => n > 0);
  const figure = (value, name, note) => el("div", {}, el("dt", {}, name), el("dd", {}, el("b", { className: "num" }, value), note && el("span", { className: "muted small" }, note)));
  frame("home", heading("Overview", { actions: el("a", { className: "btn", href: "#edit/new" }, "New quiz") }),
    el("section", { className: "stack" }, el("h2", {}, "Waiting for you"),
      jobs.length ? el("ul", { className: "panel jobs" }, jobs.map(([, count, what, why, href, action]) => el("li", {}, el("div", {}, el("p", {}, el("strong", {}, count), " " + what), el("p", { className: "muted small" }, why)), el("a", { className: "btn small", href }, action))))
        : el("p", { className: "panel pad" }, "Nothing. Payments, written answers and emails are all up to date.")),
    el("dl", { className: "panel figures" },
      figure(`${o.income.toLocaleString("en-GB")} BDT`, "Received in 30 days", `from ${plural(o.sales, "payment")}`),
      figure(String(o.teachers), "Teachers with a plan", o.trials ? `and ${o.trials} on a free trial` : ""),
      figure(String(o.submissions), "Quizzes taken in 7 days")),
    el("div", { className: "halves" },
      el("section", { className: "stack" }, el("div", { className: "row between" }, el("h2", {}, "Open now"), el("a", { href: "#quizzes" }, "All quizzes")),
        o.open.length ? el("ul", { className: "panel lines" }, o.open.map((q) => el("li", {}, two(q.title, plural(q.submissionCount, "student") + " finished"), el("button", { className: "link codetext", title: "Copy a link to join this quiz", onclick: () => copyLink(q.code) }, q.code))))
          : el("p", { className: "panel pad muted" }, "No quiz is open. Open one to get a code for your class.")),
      el("section", { className: "stack" }, el("div", { className: "row between" }, el("h2", {}, "Latest results"), el("a", { href: "#results" }, "All results")),
        o.latest.length ? el("ul", { className: "panel lines" }, o.latest.map((r) => el("li", {}, el("div", {}, el("a", { href: `#result/${r.id}` }, r.student), el("div", { className: "muted small" }, r.quiz)), el("strong", { className: "num" }, `${r.percentage}%`))))
          : el("p", { className: "panel pad muted" }, "Results appear here as soon as a student submits."))));
}

// --- Quizzes

/** What is left of the plan. The bars start full and empty as the teacher uses it up. */
function planLeft(plan) {
  const bar = (name, total, used, note) => {
    const left = total ? Math.max(0, total - used) : null;
    return el("div", {}, el("dt", {}, name), el("dd", {}, el("b", { className: "num" }, total ? `${left} of ${total}` : "No limit"),
      el("div", { className: "meter", "aria-hidden": "true" }, el("i", { style: `width: ${total ? left / total * 100 : 100}%` })),
      el("span", { className: "muted small" }, note)));
  };
  const full = plan.students && plan.joined >= plan.students;
  return el("section", { className: "stack" },
    el("p", { className: "muted" }, `${plan.students ? "Free trial" : `${plan.name} plan`}, until ${formatDate(plan.expiresAt)}`),
    el("dl", { className: "panel left" },
      bar("Quizzes left", plan.limit, plan.used, `${plan.used} created`),
      plan.students ? bar("Student places left", plan.students, plan.joined, full ? "Your quiz is full. Paid plans have no limit on students." : `${plural(plan.joined, "student")} started your quiz`)
        : bar("Students in each quiz", null, 0, "Your whole class can take every quiz")));
}

async function showQuizzes() {
  const [{ quizzes }, fresh] = await Promise.all([api("/studio/quizzes"), api("/staff/me")]);
  me = fresh.me;
  const plan = me.plan;
  const blocked = plan && (plan.expired || plan.used >= plan.limit);
  const newButton = () => (blocked ? el("a", { className: "btn", href: "/pricing" }, plan.students ? "Choose a plan" : plan.expired ? "Renew your plan" : "Get more quizzes") : el("a", { className: "btn", href: "#edit/new" }, "New quiz"));
  frame("quizzes",
    heading("Quizzes", { actions: newButton() }),
    me.firstPassword && el("p", { className: "notice" }, "You are using your temporary password. You can ", el("a", { href: "#account" }, "choose your own"), " whenever you like."),
    plan && (plan.expired ? el("p", { className: "notice" }, plan.students
      ? `Your free trial ended on ${formatDate(plan.expiresAt)}. Choose a plan to create or open quizzes. Your quiz and its results are still here.`
      : `Your ${plan.name} plan ended on ${formatDate(plan.expiresAt)}. Renew it to create or open quizzes.`) : planLeft(plan)),
    quizzes.length ? listing({ items: quizzes, label: "Search quizzes", words: (q) => `${q.title} ${q.code || ""}`,
      tabs: quizzes.length > 6 ? [["All", () => true], ["Open", (q) => q.open], ["Closed", (q) => !q.open]] : null,
      headings: ["Quiz", "Code", "Status", "Results", ""], row: (q) => [
        two(q.title, `${plural(q.questionCount, "question")}, ${plural(q.minutes, "minute")}`),
        q.code ? el("button", { className: "link codetext", title: "Copy a link to join this quiz", onclick: () => copyLink(q.code) }, q.code) : el("span", { className: "muted" }, "None yet"),
        state(q.open, q.open ? "Open" : "Closed"),
        q.submissionCount ? el("a", { href: `#results/${q.id}` }, plural(q.submissionCount, "student"), q.pending ? `, ${q.pending} to mark` : "") : el("span", { className: "muted" }, "None yet"),
        el("div", { className: "row" },
          el("button", { className: "btn small" + (q.open ? " plain" : ""), onclick: (e) => busy(e.target, async () => {
            const result = await api(`/studio/quizzes/${q.id}/open`, { method: "POST", data: { open: !q.open } });
            toast(q.open ? "Quiz closed. Nobody new can start it." : `Quiz open. The code is ${result.code}.`);
            await showQuizzes();
          }) }, q.open ? "Close" : "Open"),
          menu(`More for ${q.title}`, [
            { text: "Edit", why: q.open && "Close the quiz first", run: () => go(`#edit/${q.id}`) },
            q.submissionCount > 0 && { text: "Merit list and questions", run: () => go(`#report/${q.id}`) },
            { text: "Make a copy", run: () => go(`#edit/copy-${q.id}`) },
            { text: "Delete", danger: true, run: (button) => removeQuiz(button, q) }]))] })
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
  }).then((questions) => addAll(questions));
  const addAll = (questions) => {
    if (!questions?.length) return;
    quiz.questions = quiz.questions.filter((q) => !isBlank(q));
    const first = quiz.questions.length;
    quiz.questions.push(...questions);
    touch(); draw(first);
    toast(`${plural(questions.length, "question")} added. Check them, then save.`);
  };
  const fromPdf = async () => {
    if (!me.pdf.left) { toast("You have used every PDF in your plan for now. You can still paste questions."); return; }
    const answer = await pdfDialog(me.pdf);
    if (!answer) return;
    me.pdf = answer.pdf || me.pdf;
    const first = quiz.questions.filter((q) => !isBlank(q)).length;
    addAll(answer.questions);
    const unsure = answer.questions.flatMap((q, i) => (q.note ? [first + i + 1] : []));
    pdfNote.replaceChildren(el("div", { className: "notice stack" },
      el("p", {}, el("strong", {}, `${plural(answer.questions.length, "question")} from your PDF. `), "Read each one before you save: the AI can make mistakes, also in the answers."),
      unsure.length > 0 && el("p", {}, `Look closely at question${unsure.length === 1 ? "" : "s"} ${unsure.join(", ")}. The reason is on the question.`),
      answer.leftOut.length > 0 && el("div", {}, el("p", {}, "Left out:"), el("ul", {}, answer.leftOut.map((line) => el("li", {}, line))))));
  };
  const pdfNote = el("div", { role: "status" });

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
      q.note && el("p", { className: "check-this small" }, q.note),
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
    el("h2", {}, "Questions"), pdfNote, list,
    el("div", { className: "row" }, me.pdf && el("button", { type: "button", className: "btn plain", onclick: fromPdf }, "Questions from a PDF"), el("button", { type: "button", className: "btn plain", onclick: paste }, "Paste questions"), el("button", { type: "button", className: "btn plain", onclick: () => add(blankChoice()) }, "Add multiple choice"), el("button", { type: "button", className: "btn plain", onclick: () => add(blankWritten()) }, "Add written question")),
    el("div", { className: "savebar stack" }, error, el("div", { className: "row" }, save, el("a", { href: "#quizzes" }, "Cancel"))));
  draw();
  frame("quizzes", el("div", { className: "stack-lg column" }, heading(copyOf ? "Copy of a quiz" : isNew ? "New quiz" : "Edit quiz", { back: ["#quizzes", "Quizzes"] }), form));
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
  const back = [`#results/${id}`, "Results of this quiz"];
  if (!r.count) { frame("results", heading(r.quiz.title, { back }), emptyPanel("No results yet", "The report appears after the first student submits.")); return; }
  frame("results",
    el("div", { className: "stack" }, heading(r.quiz.title, { back, actions: el("button", { className: "btn plain", onclick: () => window.print() }, "Print") }),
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
  const chooser = el("select", { "aria-label": "Quiz", onchange: (e) => go(e.target.value ? `#results/${e.target.value}` : "#results") });
  frame("results",
    heading("Results", { actions: [results.length > 0 && el("a", { className: "btn plain", href: "/api/studio/results.csv" }, "Download all"), quizzes.has(quizId) && el("a", { className: "btn", href: `#report/${quizId}` }, "Merit list and questions")] }),
    shown.length ? listing({ items: shown, label: "Search students", words: (r) => `${r.student} ${r.email}`, extra: quizzes.size > 0 && chooser,
      tabs: shown.some((r) => r.pending) ? [["All", () => true], ["To mark", (r) => r.pending]] : null,
      headings: ["Student", quizId ? null : "Quiz", "Score", "Submitted", ""].filter((h) => h !== null), row: (r) => [
        el("div", { className: "who" }, r.photos.some((p) => p.id) && photo(r.id, r.photos.find((p) => p.id), r.student, true),
          el("div", {}, el("a", { className: "name", href: `#result/${r.id}` }, r.student), el("div", { className: "muted small" }, r.email), photoNote(r.photos) && el("div", { className: "small error" }, photoNote(r.photos)), r.away && el("div", { className: "small error" }, awayNote(r.away)))),
        ...(quizId ? [] : [el("span", { className: "clip", title: r.quiz }, r.quiz)]),
        el("span", { className: "num" }, el("strong", {}, `${r.percentage}%`), el("span", { className: "muted" }, ` ${r.score}/${r.total}`)), when(r.submittedAt),
        r.pending ? el("a", { className: "btn small", href: `#result/${r.id}` }, `Mark ${r.pending}`) : ""] })
      : emptyPanel("No results yet", "Results appear here as soon as a student submits."));
  if (quizzes.size) {
    chooser.append(el("option", { value: "" }, "All quizzes"), ...[...quizzes].map(([id, title]) => el("option", { value: id }, title)));
    chooser.value = quizzes.has(quizId) ? quizId : "";
  }
  if (results.length === 500) document.getElementById("view").append(el("p", { className: "muted" }, "Showing the latest 500. The CSV has every result."));
}

async function showResult(id) {
  const { result: r } = await api(`/studio/results/${id}`);
  const score = el("p", { role: "status" });
  const setScore = () => { score.textContent = `${r.score} out of ${r.total} (${r.percentage}%)` + (r.pending ? `, ${r.pending} to mark` : ""); };
  setScore();
  frame("results", el("div", { className: "stack" }, heading(r.student, { back: ["#results", "All results"], text: r.email }), score, r.away && el("p", { className: "error" }, awayNote(r.away))),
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

const copyText = async (text, done = "Copied") => { try { await navigator.clipboard.writeText(text); toast(done); } catch { toast(`Could not copy: ${text}`); } };

async function showPayments() {
  const { payments } = await api("/studio/payments");
  const waiting = payments.filter((p) => p.status === "pending"), past = payments.filter((p) => p.status !== "pending");
  me.pendingPayments = waiting.length;
  const outcome = (p) => (p.status === "rejected" ? "Not received" : !p.amount ? "Free" : p.reason ? "Received by SMS" : "Received");
  frame("payments", heading("Payments", { actions: el("a", { className: "btn plain", href: "#phone" }, "Automatic checking") }),
    el("section", { className: "stack" }, el("h2", {}, "To check"),
      waiting.length ? [el("p", { className: "muted" }, "Look for the money in your wallet app, then press Received. The teacher sees their login details straight away."),
        el("ul", { className: "checks" }, waiting.map((p) => el("li", { className: "panel" },
          el("div", { className: "row between" }, el("strong", { className: "amount num" }, `${p.amount.toLocaleString("en-GB")} BDT`), el("span", { className: "muted small" }, when(p.createdAt))),
          el("dl", {}, [[p.method, p.sender ? `from ${p.sender}` : ""], ["TrxID", el("button", { className: "link codetext", title: "Copy", onclick: () => copyText(p.trxId, "TrxID copied") }, p.trxId)], ["Teacher", p.email], ["Plan", p.plan + (p.promo ? `, with code ${p.promo}` : "")]]
            .map(([name, value]) => el("div", {}, el("dt", {}, name), el("dd", {}, value)))),
          p.promoNote && el("p", { className: "error small" }, p.promoNote), p.sms && el("p", { className: "small" }, p.sms),
          el("div", { className: "row" }, el("button", { className: "btn small", onclick: (e) => receivePayment(e.target, p) }, "Received"),
            el("button", { className: "btn small plain", onclick: (e) => refusePayment(e.target, p) }, "Not received")))))]
        : el("p", { className: "panel pad muted" }, payments.length ? "No payment is waiting." : "When a teacher pays and sends the TrxID, you check it here.")),
    past.length > 0 && el("section", { className: "stack" }, el("h2", {}, "History"),
      listing({ items: past, label: "Search email or TrxID", words: (p) => `${p.email} ${p.trxId} ${p.sender || ""} ${p.promo || ""}`,
        headings: ["Teacher", "Paid", "TrxID", "Sent", "Status"], row: (p) => [two(p.email, p.plan + " plan"),
          el("div", {}, el("strong", { className: "num" }, p.amount ? `${p.amount.toLocaleString("en-GB")} BDT` : "Free"), el("div", { className: "muted small" }, p.promo ? `Code ${p.promo}` : p.method)),
          el("span", { className: "small num" }, p.amount ? p.trxId : "None"), when(p.createdAt), state(p.status === "approved", outcome(p), p.reason)] })));
}

const localToday = () => new Date(Date.now() + 6 * 3600e3).toISOString().slice(0, 10); // the date in Bangladesh

const promoLink = (p) => `${location.origin}/pay?promo=${p.code}`;

/** Saves codes as a spreadsheet. */
function saveCodes(promos) {
  const rows = [["Code", "Discount", "Plan", "Used", "Limit", "Last day", "Working", "Link"], ...promos.map((p) => [p.code, p.percent + "%", p.plan || "Any",
    p.used, p.maxUses ?? "No limit", p.lastDay || "", p.problem ? "No" : "Yes", promoLink(p)])];
  const url = URL.createObjectURL(new Blob([rows.map((row) => row.join(",")).join("\r\n")], { type: "text/csv" }));
  el("a", { href: url, download: "quizflow-promo-codes.csv" }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function newCodes(made) {
  const note = el("p", { className: "small", role: "status" });
  const copy = async (text) => { try { await navigator.clipboard.writeText(text); note.textContent = "Copied."; } catch { note.textContent = "Could not copy. Select the codes and copy them yourself."; } };
  return dialog(`${plural(made.length, "new code")}`, (close) => [
    el("p", { className: "muted" }, "Give each code to one person or school. They also stay in your list."),
    el("textarea", { className: "codelist", readOnly: true, rows: Math.min(made.length, 10), "aria-label": "New codes", value: made.map((p) => p.code).join("\n") }),
    el("div", { className: "row" },
      el("button", { className: "btn", onclick: () => copy(made.map((p) => p.code).join("\n")) }, "Copy codes"),
      el("button", { className: "btn plain", onclick: () => copy(made.map(promoLink).join("\n")) }, "Copy links"),
      el("button", { className: "btn plain", onclick: () => saveCodes(made) }, "Download"),
      el("button", { className: "btn plain", onclick: () => close() }, "Done")), note,
  ]);
}

const promoForm = () => dialog("New promo codes", (close) => {
  const error = el("p", { className: "error", role: "alert" });
  const mode = (value, text) => el("label", {}, el("input", { type: "radio", name: "mode", value, checked: value === "many", onchange: () => swap() }), el("span", {}, text));
  const many = [field("How many codes", { name: "count", type: "number", min: 1, max: 100, value: "10" }, "Up to 100 at a time."),
    field("Start with (optional)", { name: "prefix", maxLength: 10, autocomplete: "off", placeholder: "SCHOOL" }, "SCHOOL gives codes like SCHOOL-7KM4XQ2P.")];
  const own = field("Code", { name: "code", maxLength: 20, autocomplete: "off", placeholder: "EID2027" }, "4 to 20 letters or numbers.");
  const button = el("button", { className: "btn" });
  const form = el("form", { className: "stack", noValidate: true, onsubmit: (e) => {
    e.preventDefault();
    const f = form.elements, number = (input) => input.value.trim() === "" ? null : Number(input.value);
    busy(button, async () => {
      const terms = { percent: number(f.percent), maxUses: number(f.uses), plan: f.plan.value, lastDay: f.last.value };
      if (f.mode.value === "own") {
        const { promo } = await api("/studio/promos", { method: "POST", data: { ...terms, code: f.code.value } });
        close();
        await showPromos();
        toast(`${promo.code} is ready to give out.`);
        return;
      }
      const count = number(f.count);
      if (terms.percent === 100 && count > 1 && !await confirmDialog(`Make ${count} free codes?`, `Each one gives ${terms.maxUses === null ? "any number of people" : terms.maxUses === 1 ? "one person" : `${terms.maxUses} people`} a plan without paying.`, "Generate codes")) return;
      const { promos: made } = await api("/studio/promos/generate", { method: "POST", data: { ...terms, count, prefix: f.prefix.value } });
      close();
      await showPromos();
      await newCodes(made);
    }, error);
  } },
  el("div", { className: "pick two", role: "radiogroup", "aria-label": "How to make them" }, mode("many", "Generate codes for me"), mode("own", "Choose my own code")),
  el("div", { className: "fields" }, many, own,
    field("Discount (%)", { name: "percent", type: "number", min: 1, max: 100, value: "100" }, "100 means free, with no payment."),
    field("People for each code", { name: "uses", type: "number", min: 1, value: "1" }, "Empty means no limit. Each person can use a code once."),
    el("label", { className: "field" }, el("span", {}, "Plan"), el("select", { name: "plan" }, el("option", { value: "" }, "Any plan"), ["Basic", "Standard", "Premium"].map((name) => el("option", { value: name }, name)))),
    field("Last day (optional)", { name: "last", type: "date", min: localToday() })),
  error, el("div", { className: "row" }, button, el("button", { className: "btn plain", type: "button", onclick: () => close() }, "Cancel")));
  const swap = () => {
    const generated = form.elements.mode.value === "many";
    many.forEach((node) => { node.hidden = !generated; });
    own.hidden = generated;
    button.textContent = generated ? "Generate codes" : "Create code";
    error.textContent = "";
  };
  swap();
  return [form];
}, "wide");

async function showPromos() {
  const { promos } = await api("/studio/promos");
  const add = () => el("button", { className: "btn", onclick: promoForm }, "New codes");
  const status = (p) => (!p.active ? "Off" : !p.problem ? "Working" : p.maxUses !== null && p.used >= p.maxUses ? "Used up" : "Ended");
  frame("promos", heading("Promo codes", { text: "Teachers enter a code on the payment page. A 100% code starts their plan without a payment.",
    actions: [promos.length > 0 && el("button", { className: "btn plain", onclick: () => saveCodes(promos) }, "Download all"), add()] }),
  promos.length ? listing({ items: promos, label: "Search codes", words: (p) => p.code,
    tabs: [["Working", (p) => !p.problem], ["Finished", (p) => p.problem]],
    headings: ["Code", "Discount", "Plan", "Used", "Last day", "Status", ""], row: (p) => [
      el("strong", { className: "codetext" }, p.code), p.percent === 100 ? "Free" : `${p.percent}% off`, p.plan || "Any",
      el("span", { className: "num" }, p.maxUses === null ? String(p.used) : `${p.used} of ${p.maxUses}`), p.lastDay ? formatDate(p.lastDay) : el("span", { className: "muted" }, "None"), state(!p.problem, status(p)),
      el("div", { className: "row" }, !p.problem && el("button", { className: "btn small plain", onclick: () => copyText(promoLink(p), "Link copied. It opens the payment page with the code filled in.") }, "Copy link"),
        menu(`More for ${p.code}`, [{ text: "Copy the code", run: () => copyText(p.code) },
          { text: p.active ? "Turn off" : "Turn on", danger: p.active, run: (button) => busy(button, async () => { await api(`/studio/promos/${p.id}/active`, { method: "POST", data: { active: !p.active } }); toast(`${p.code} is ${p.active ? "off" : "on"}.`); await showPromos(); }) }]))] })
    : emptyPanel("No promo codes yet", "Make some, then send a code or its link to a teacher.", add()));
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
  const intro = heading("Automatic checking", { back: ["#payments", "Payments"], text: "The Android phone that gets your bKash, Nagad and Upay SMS can pass them on to QuizFlow. When the TrxID, amount, wallet and sender number all match, the teacher gets their login details without you doing anything. Anything else waits for you on the Payments page." });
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
  const ended = (t) => new Date(t.expiresAt) < new Date();
  const reset = async (button, t) => {
    if (!await confirmDialog("Reset this password?", `${t.email} will be signed out and will need the new password.`, "Reset password")) return;
    const result = await busy(button, () => api(`/studio/teachers/${t.id}/reset-password`, { method: "POST" }));
    if (result) credentials("Password reset", result.email, result.password, "Pass these details on to the teacher.");
  };
  const allow = async (button, t) => {
    if (t.active && !await confirmDialog("Block this teacher?", `${t.email} will be signed out and cannot sign in. Their quizzes and results stay.`, "Block", true)) return;
    await busy(button, async () => { await api(`/studio/teachers/${t.id}/active`, { method: "POST", data: { active: !t.active } }); await showTeachers(); });
  };
  frame("teachers", heading("Teachers"),
    teachers.length ? listing({ items: teachers, label: "Search teachers", words: (t) => `${t.email} ${t.name}`,
      tabs: [["All", () => true], ["Current", (t) => t.active && !ended(t)], ["Ended", (t) => t.active && ended(t)], ["Blocked", (t) => !t.active]],
      headings: ["Teacher", "Plan", "Quizzes", "Runs until", "Status", ""], row: (t) => [
        t.name ? two(t.name, t.email) : two(t.email), t.plan, el("span", { className: "num" }, `${t.used} of ${t.limit}`), formatDate(t.expiresAt),
        state(t.active && !ended(t), !t.active ? "Blocked" : ended(t) ? "Ended" : "Current"),
        el("div", { className: "row" }, menu(`More for ${t.email}`, [{ text: "Reset password", run: (button) => reset(button, t) }, { text: "Copy email address", run: () => copyText(t.email) },
          { text: t.active ? "Block" : "Allow again", danger: t.active, run: (button) => allow(button, t) }]))] })
      : emptyPanel("No teachers yet", "Approving a payment creates the teacher's account."));
}

async function showEmails() {
  const { emails } = await api("/studio/emails");
  const type = { results: "Student result", reports: "Teacher report", accounts: "Payment confirmation", trials: "Free trial password" };
  const status = { pending: "Waiting", accepted: "Accepted by Resend", sent: "Sent", delivered: "Delivered", bounced: "Bounced", failed: "Failed" };
  const bad = (m) => m.status === "failed" || m.status === "bounced";
  frame("emails", heading("Emails", { text: "“Delivered” means that the email reached the inbox provider. Waiting emails are tried again automatically." }),
    emails.length ? listing({ items: emails, label: "Search recipients", words: (m) => m.recipient,
      tabs: [["All", () => true], ["Problems", bad], ["Waiting", (m) => m.status === "pending"]],
      headings: ["Recipient", "Email", "Created", "Status", ""], row: (m) => [
        el("strong", {}, m.recipient), type[m.type] || m.type, when(m.createdAt),
        el("div", {}, state(m.status === "delivered", status[m.status] || m.status), m.error && el("div", { className: "muted small wrap-text" }, m.error)),
        m.status === "failed" ? el("button", { className: "btn small plain", onclick: async (e) => {
          if (!await confirmDialog("Send this email again?", `${m.recipient} may get it twice if the first one did arrive.`, "Send again")) return;
          await busy(e.target, async () => { await api(`/studio/emails/${m.id}/retry`, { method: "POST" }); await showEmails(); });
        } }, "Send again") : ""] })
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
  else frame("account", el("div", { className: "stack-lg column" }, heading("Account"), showName(), form));
}

boot();
