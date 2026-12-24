"use strict";
const form = document.getElementById("try");
form.addEventListener("submit", (event) => {
  event.preventDefault();
  busy(form.querySelector("button"), async () => {
    const email = form.email.value.trim();
    await api("/trial", { method: "POST", data: { email, name: form.fullname.value } });
    sendWaitingEmails();
    const title = el("h1", { tabIndex: -1 }, "Check your email");
    form.replaceWith(el("div", { className: "sheet timing stack" }, title,
      el("p", {}, "We are sending your password to ", el("strong", {}, email), "."),
      el("a", { className: "btn full", href: "/admin" }, "Sign in"),
      el("p", { className: "muted" }, "Nothing after a few minutes? Look in your spam folder. If the address had a trial or an account before, no email comes: sign in with the password you already have."),
      el("p", {}, el("a", { href: "/try" }, "Use a different address"))));
    title.focus();
  }, form.querySelector(".error"));
});
