"use strict";
/**
 * Reads a question paper pasted from Word: numbered questions, options A-D or ক-ঘ (one to a line, or all on
 * one line), and the answer on its own line or marked with a star. Returns { questions, problems }.
 * It only fills in the editor, so the teacher checks everything before saving.
 */
function parseQuestions(text) {
  const LATIN = "ABCDE", BANGLA = "কখগঘঙ";
  const letterIndex = (c) => { const i = LATIN.indexOf(c.toUpperCase()); return i < 0 ? BANGLA.indexOf(c) : i; };
  const NUMBER = /^(?:(?:q|question|প্রশ্ন)\s*)?[(]?([0-9০-৯]{1,3})\s*[).।:]\s*(?![0-9০-৯])/iu;
  const OPTION = /^([*✓✔]?)\s*[(]?([a-eকখগঘঙ])\s*[).।:]\s*/iu;
  const ANSWER = /^(?:correct\s+answer|correct|answer|ans|সঠিক\s+উত্তর|উত্তর|উঃ)\s*[:：.\-–=]\s*/iu;
  const questions = [], problems = [];
  let q = null, blank = false;

  /** "ঢাকা  খ) খুলনা  গ) সিলেট" holds three options. Only the next letter in line splits it. */
  const addOptions = (rest, star) => {
    for (;;) {
      const next = q.found.length + 1;
      const split = next < 5 && new RegExp(`\\s([*✓✔]?)[(]?(?:${LATIN[next]}|${LATIN[next].toLowerCase()}|${BANGLA[next]})\\s*[).।:]\\s*`, "u").exec(rest);
      const option = (split ? rest.slice(0, split.index) : rest).trim();
      const marked = star || /[*✓✔]$|\((?:correct|সঠিক)\)$/iu.test(option);
      if (marked) q.correct = q.found.length;
      q.found.push(option.replace(/\s*(?:[*✓✔]|\((?:correct|সঠিক)\))$/iu, ""));
      if (!split) return;
      star = split[1];
      rest = rest.slice(split.index + split[0].length);
    }
  };
  const start = (line) => { q = { text: line.trim(), found: [], correct: null, sample: null, closed: false }; questions.push(q); };

  for (const raw of String(text).normalize("NFC").replace(/\u00a0/g, " ").split(/\r\n|\r|\n/)) {
    const line = raw.trim();
    if (!line) { blank = true; continue; }
    const answer = q && ANSWER.exec(line), option = q && OPTION.exec(line), number = NUMBER.exec(line);
    if (answer) {
      const value = line.slice(answer[0].length).trim();
      if (q.found.length) {
        const letter = /^[(]?([a-eকখগঘঙ])(?![\p{L}\p{M}])/iu.exec(value);
        const at = letter ? letterIndex(letter[1]) : q.found.findIndex((o) => o.toLowerCase() === value.toLowerCase());
        if (at >= 0 && at < q.found.length) q.correct = at;
      } else q.sample = value;
      q.closed = true;
    } else if (option && !q.closed && letterIndex(option[2]) === q.found.length) addOptions(line.slice(option[0].length), option[1]);
    else if (number) start(line.slice(number[0].length));
    else if (!q || q.closed || (q.found.length && blank)) start(line);
    else if (q.found.length) q.found[q.found.length - 1] += " " + line;
    else q.text += "\n" + line;
    blank = false;
  }

  return { problems, questions: questions.map((item, i) => {
    const say = (what) => problems.push(`Question ${i + 1}: ${what}`);
    if (!item.text.trim()) say("the question is missing.");
    if (!item.found.length) {
      if (item.sample === null) say("no options found, so it became a written question. Add a sample answer.");
      return { type: "written", text: item.text.slice(0, 5000), sampleAnswer: (item.sample || "").slice(0, 5000), maxWords: 300 };
    }
    if (item.found.length > 4) say("only the first four options were kept.");
    if (item.found.length === 1) say("only one option found.");
    const options = item.found.slice(0, 4).map((o) => o.slice(0, 500));
    const correct = item.correct !== null && item.correct < 4 ? item.correct : null;
    if (correct === null) say("shade the correct option.");
    while (options.length < 4) options.push("");
    return { type: "multiple_choice", text: item.text.slice(0, 5000), options, correct };
  }) };
}
