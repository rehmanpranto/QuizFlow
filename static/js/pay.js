"use strict";
const form = document.getElementById("pay");
const note = document.getElementById("promo-note");
const apply = document.getElementById("apply");
let promo = null; // what the server said about the code in use

const chosenPlan = () => form.querySelector("[name=plan]:checked");
const typedCode = () => form.elements.promo.value.replace(/\s/g, "").toUpperCase();
const isFree = () => promo?.prices[chosenPlan().value] === 0;

function refresh() {
  const plan = chosenPlan(), wallet = form.querySelector("[name=method]:checked");
  const price = promo?.prices[plan.value], free = price === 0;
  if (promo) {
    note.hidden = false;
    note.className = "notice";
    note.textContent = price === undefined ? `${promo.code} is only for the ${promo.plan} plan, so this is the full price.`
      : free ? `${promo.code} makes the ${plan.value} plan free. You do not pay anything.`
        : `${promo.code} takes off ${promo.percent}%. The ${plan.value} plan is now ${price} BDT instead of ${plan.dataset.price}.`;
  }
  form.querySelectorAll("[data-paid]").forEach((node) => { node.hidden = free; });
  form.querySelectorAll("[data-free]").forEach((node) => { node.hidden = !free; });
  if (!wallet) return;
  document.getElementById("amount").textContent = (price ?? plan.dataset.price) + " BDT";
  document.getElementById("number").textContent = wallet.dataset.number;
  document.querySelectorAll("[data-wallet]").forEach((node) => { node.textContent = wallet.dataset.name; });
}

/** Asks the server about the typed code. An empty box takes the discount away again. */
async function applyCode() {
  const code = typedCode();
  promo = null;
  note.hidden = true;
  if (code) {
    apply.disabled = true;
    try {
      promo = await api("/payments/promo", { method: "POST", data: { code } });
      if (promo.plan) form.querySelector(`[name=plan][value="${promo.plan}"]`).checked = true;
    } catch (error) {
      note.hidden = false;
      note.className = "error";
      note.textContent = error.message;
    }
    apply.disabled = false;
  }
  refresh();
}
apply.addEventListener("click", applyCode);
form.elements.promo.addEventListener("keydown", (event) => {
  if (event.key === "Enter") { event.preventDefault(); applyCode(); }
});
form.addEventListener("change", (event) => { if (event.target.type === "radio") refresh(); });
document.getElementById("copy")?.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(document.getElementById("number").textContent);
    toast("Number copied");
  } catch {
    toast("Could not copy. Select the number and copy it yourself.");
  }
});
form.elements.promo.value = new URLSearchParams(location.search).get("promo") || form.elements.promo.value;
refresh(); // a reload can restore an earlier choice
if (typedCode()) applyCode();

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const errorBox = form.querySelector(".error[role=alert]");
  busy(form.querySelector("button.full"), async () => {
    if (typedCode() !== (promo?.code ?? "")) { // typed, but Apply was not pressed
      await applyCode();
      form.elements.promo.focus();
      throw new Error(promo ? "Your promo code is applied. Check the price above, then press the button again." : typedCode() ? "This promo code did not work. Correct it or clear the box." : "The promo code is removed. Check the price above, then press the button again.");
    }
    const free = isFree();
    const empty = (free ? ["email"] : ["email", "sender", "trxId"]).map((name) => form.elements[name]).find((field) => !field.value.trim());
    if (empty) {
      empty.focus();
      throw new Error(free ? "Fill in your email address." : "Fill in your email address, the number you sent from and the TrxID.");
    }
    const plan = chosenPlan().value;
    const { token } = await api("/payments", { method: "POST", data: {
      plan, email: form.email.value, name: form.elements.fullname.value,
      promo: promo && plan in promo.prices ? promo.code : "",
      ...(free ? {} : { method: form.elements.method?.value, sender: form.sender.value, trxId: form.trxId.value }) } });
    location.href = "/pay/status#" + token;
  }, errorBox);
});
