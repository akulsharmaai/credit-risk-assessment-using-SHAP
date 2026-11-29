const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

const form = $("#form"), result = $("#result"), steps = $$(".step"), tabs = $$("[data-go]");
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
let current = 0, version = 0;

// Values sent to the API must match the categories used in training.
const choices = {
  person_home_ownership: "RENT", loan_intent: "PERSONAL",
  loan_grade: "B", cb_person_default_on_file: "N",
};

const samples = {
  steady: { person_age: 35, person_income: 95000, person_home_ownership: "MORTGAGE", person_emp_length: 9,
    loan_intent: "HOMEIMPROVEMENT", loan_grade: "A", loan_amnt: 8000, loan_int_rate: 7.5,
    cb_person_default_on_file: "N", cb_person_cred_hist_length: 11 },
  stretched: { person_age: 23, person_income: 28000, person_home_ownership: "RENT", person_emp_length: 1,
    loan_intent: "DEBTCONSOLIDATION", loan_grade: "E", loan_amnt: 15000, loan_int_rate: 17.9,
    cb_person_default_on_file: "Y", cb_person_cred_hist_length: 2 },
};

/* ---------- chips (radio groups) ---------- */
$$(".chips").forEach(group => {
  const name = group.dataset.name;
  group.setAttribute("role", "radiogroup");
  group.setAttribute("aria-label", name.replaceAll("_", " "));
  group.dataset.options.split(",").forEach(pair => {
    const [value, text] = pair.split(":");
    const b = document.createElement("button");
    Object.assign(b, { type: "button", textContent: text, value });
    b.setAttribute("role", "radio");
    b.onclick = () => { choices[name] = value; paintChips(); markStale(); };
    group.append(b);
  });
});
function paintChips() {
  $$(".chips").forEach(g => $$("button", g).forEach(b =>
    b.setAttribute("aria-checked", choices[g.dataset.name] === b.value)));
}

/* ---------- sliders and live ratio ---------- */
function paintSlider(range) {
  const fill = (range.value - range.min) / (range.max - range.min) * 100;
  range.style.setProperty("--fill", fill + "%");
}
function syncAll() {
  $$("input[type=range]").forEach(r => { r.value = form.elements[r.dataset.for].value; paintSlider(r); });
  paintChips();
  updateRatio();
}
function ratio() {
  const income = Number(form.elements.person_income.value);
  const amount = Number(form.elements.loan_amnt.value);
  return income > 0 && amount > 0 ? amount / income : 0;
}
function updateRatio() {
  const r = ratio();
  const pctVal = Math.round(r * 100);
  $("#ratioText").textContent = pctVal + "%";
  $("#ratioBar").style.width = Math.min(pctVal, 100) + "%";

  const alert = $("#ratioAlert");
  const income = Number(form.elements.person_income.value);
  if (alert && income > 0) {
    const maxSafe = Math.round(income * 0.30);
    alert.style.display = "block";
    if (r > 0.30) {
      alert.className = "ratio-alert warn";
      $("#ratioBar").style.background = "#DF5B57";
      alert.innerHTML = `⚠️ <b>High Debt-to-Income (${pctVal}%):</b> Exceeds the recommended 30% borrowing cap (Safe max: $${maxSafe.toLocaleString()}). Loans above 30% carry extreme default risk and are typically rejected.`;
    } else {
      alert.className = "ratio-alert safe";
      $("#ratioBar").style.background = "";
      alert.innerHTML = `✓ <b>Safe Debt Ratio (${pctVal}%):</b> Within the recommended 30% cap ($${maxSafe.toLocaleString()} max).`;
    }
  }
}
form.addEventListener("input", e => {
  const t = e.target;
  if (t.type === "range") { form.elements[t.dataset.for].value = t.value; paintSlider(t); }
  else {
    const r = $(`[data-for="${t.name}"]`);
    if (r) { r.value = t.value; paintSlider(r); }
  }
  t.classList.remove("bad");
  $("#error").textContent = "";
  updateRatio();
  markStale();
});

/* ---------- steps ---------- */
function showStep(i) {
  const back = i < current;
  current = i;
  steps.forEach((s, n) => { s.classList.toggle("active", n === i); s.classList.toggle("reverse", back); });
  tabs.forEach((t, n) => {
    t.classList.toggle("on", n === i);
    t.classList.toggle("done", n < i);
    t.setAttribute("aria-current", n === i ? "step" : "false");
  });
  $("#progress").style.width = (i + 1) / steps.length * 100 + "%";
  $("#back").disabled = i === 0;
  $("#next").hidden = i === steps.length - 1;
  $("#submit").hidden = i !== steps.length - 1;
  $("#error").textContent = "";
}
function validStep(i) {
  const bad = $$("input[type=number]", steps[i]).find(input => !input.checkValidity());
  if (!bad) return true;
  showStep(i);
  const label = bad.parentElement.firstChild.textContent.trim();
  $("#error").textContent = `${label}: ${bad.validationMessage}`;
  bad.classList.remove("bad"); void bad.offsetWidth; bad.classList.add("bad");
  bad.focus();
  return false;
}
// Move forward only if every earlier step is valid.
function goTo(i) {
  for (let n = 0; n < i; n++) if (!validStep(n)) return;
  showStep(i);
}
tabs.forEach(t => t.onclick = () => goTo(Number(t.dataset.go)));
$("#next").onclick = () => goTo(current + 1);
$("#back").onclick = () => showStep(current - 1);

$$("[data-sample]").forEach(b => b.onclick = () => {
  Object.entries(samples[b.dataset.sample]).forEach(([key, value]) => {
    if (key in choices) choices[key] = value;
    else form.elements[key].value = value;
  });
  $$(".bad").forEach(el => el.classList.remove("bad"));
  syncAll(); markStale(); showStep(2);
});

/* ---------- result panel ---------- */
const pct = n => (n * 100).toFixed(1) + "%";

function setGauge(p) {
  $("#arc").style.strokeDashoffset = 100 - p * 100;
  $("#arc").style.opacity = p > 0 ? 1 : 0;
  $("#needle").style.transform = `rotate(${p * 180 - 90}deg)`;
}
function setPanel(state, verdict, explain) {
  result.dataset.state = state;
  $("#verdict").textContent = verdict;
  $("#explain").textContent = explain;
}
let frame;
function resetReadout() {
  cancelAnimationFrame(frame);
  setGauge(0);
  $("#percent").textContent = "--";
  $("#threshold").textContent = $("#gap").textContent = "--";
  const rSec = $("#reasonsSection");
  if (rSec) rSec.hidden = true;
}
// Any edit makes the shown (or pending) result out of date.
function markStale() {
  version++;
  if (result.dataset.state === "idle") return;
  resetReadout();
  setPanel("idle", "Details changed", "Select Analyse risk to get a new reading.");
}
function countUp(target) {
  const start = performance.now(), duration = reduceMotion ? 0 : 1300;
  const tick = now => {
    const t = duration ? Math.min(Math.max((now - start) / duration, 0), 1) : 1;
    $("#percent").textContent = pct(target * (1 - (1 - t) ** 3));
    if (t < 1) frame = requestAnimationFrame(tick);
  };
  frame = requestAnimationFrame(tick);
}
function burst() {
  if (reduceMotion) return;
  const box = $("#verdict").getBoundingClientRect();
  const colours = ["#FBE4D8", "#DFB6B2", "#854F6C"];
  for (let i = 0; i < 36; i++) {
    const s = document.createElement("i");
    s.className = "spark";
    s.style.left = box.x + box.width / 2 + "px";
    s.style.top = box.y + box.height / 2 + "px";
    s.style.background = colours[i % 3];
    document.body.append(s);
    const angle = Math.random() * Math.PI * 2, dist = 60 + Math.random() * 140;
    s.animate([
      { transform: "none", opacity: 1 },
      { transform: `translate(${Math.cos(angle) * dist}px, ${Math.sin(angle) * dist}px) scale(0)`, opacity: 0 },
    ], { duration: 700 + Math.random() * 600, easing: "cubic-bezier(.15,.8,.3,1)" }).onfinish = () => s.remove();
  }
}
function showResult(data, payload) {
  const p = data.default_probability, th = data.threshold;
  const high = data.Result === "High Risk";
  setPanel(high ? "high" : "low", (high ? "⚠ " : "✓ ") + data.Result,
    high ? "The estimate is at or above the model's cut-off. Review this application carefully."
         : "The estimate is below the model's cut-off for default risk.");
  setGauge(p);
  $("#marker").style.transform = `rotate(${th * 180 - 90}deg)`;
  countUp(p);
  $("#threshold").textContent = pct(th);
  $("#gap").textContent = `${(Math.abs(p - th) * 100).toFixed(1)} points ${p >= th ? "above" : "below"}`;
  if (!high) burst();

  // Populate Key Drivers and Reasons
  const reasonsSection = $("#reasonsSection");
  const reasonsList = $("#reasonsList");
  const recCard = $("#recommendationCard");
  if (reasonsSection && Array.isArray(data.reasons)) {
    reasonsList.innerHTML = "";
    data.reasons.forEach(r => {
      const li = document.createElement("li");
      li.className = `reason-item ${r.type}`;
      const icon = r.type === "positive" ? "✓" : r.type === "negative" ? "⚠" : "ℹ";
      li.innerHTML = `<span class="reason-icon">${icon}</span><div><b>${r.factor}:</b> ${r.detail}</div>`;
      reasonsList.appendChild(li);
    });
    if (recCard && data.recommendation) {
      recCard.innerHTML = `<b>Recommendation:</b> ${data.recommendation}`;
    }
    reasonsSection.hidden = false;
  }

  const row = document.createElement("li");
  row.className = "log";
  row.innerHTML = "<span></span><b></b>";
  row.children[0].textContent = `Grade ${payload.loan_grade}, loan $${payload.loan_amnt.toLocaleString()}`;
  row.children[1].textContent = `${pct(p)} ${high ? "⚠" : "✓"}`;
  $("#history").prepend(row);
  while ($("#history").children.length > 4) $("#history").lastChild.remove();
  $("#historyBox").hidden = false;
}

/* ---------- API call ---------- */
function buildPayload() {
  const data = { ...choices };
  $$("input[type=number]", form).forEach(i => data[i.name] = Number(i.value));
  data.loan_percent_income = Number(ratio().toFixed(2));
  return data;
}
form.addEventListener("submit", async e => {
  e.preventDefault();
  // Pressing Enter on an earlier step should just continue.
  if (current < steps.length - 1) return goTo(current + 1);
  for (let n = 0; n < steps.length; n++) if (!validStep(n)) return;

  const button = $("#submit"), payload = buildPayload();
  resetReadout();
  const sent = ++version;
  button.classList.add("loading"); button.disabled = true;
  $("#error").textContent = "";
  setPanel("loading", "Analysing…", "Running the model.");
  if (innerWidth <= 820) result.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth" });

  const slow = setTimeout(() => {
    if (sent === version) $("#explain").textContent = "The server may be waking up. This can take about a minute.";
  }, 4000);
  const abort = new AbortController();
  const limit = setTimeout(() => abort.abort(), 90000);

  try {
    let res;
    const fetchOpts = {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: abort.signal,
    };
    try {
      res = await fetch("/api/predict", fetchOpts);
      if (!res.ok && (res.status === 404 || res.status === 405)) {
        res = await fetch("/predict", fetchOpts);
      }
    } catch {
      res = await fetch("/predict", fetchOpts);
    }
    if (!res.ok) {
      const body = await res.json().catch(() => null);
      const detail = Array.isArray(body?.detail)
        ? body.detail.map(d => `${d.loc.at(-1)}: ${d.msg}`).join("; ")
        : `Server error ${res.status}. Please try again.`;
      throw new Error(detail);
    }
    const data = await res.json();
    if (sent === version) showResult(data, payload);
  } catch (err) {
    if (sent !== version) return;
    const message = err.name === "AbortError" ? "The request timed out. Try again."
      : err instanceof TypeError ? "Could not reach the server. Check your connection and try again."
      : err.message;
    $("#error").textContent = message;
    setPanel("idle", "No reading", "The request did not complete.");
  } finally {
    clearTimeout(slow); clearTimeout(limit);
    button.classList.remove("loading"); button.disabled = false;
  }
});

showStep(0);
syncAll();