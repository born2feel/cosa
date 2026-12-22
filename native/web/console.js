"use strict";
const el = id => document.getElementById(id);
const labels = {
  console: ["Local console", "Локальная консоль"], connect: ["Connect", "Подключиться"],
  session: ["Enter the server's admin key. The console keeps it in this tab until you lock or reload.",
            "Введи ключ администратора. Ключ останется во вкладке до блокировки или перезагрузки."],
  lock: ["Lock", "Закрыть"], prompt: ["Prompt", "Запрос"], mode: ["Mode", "Режим"],
  auto: ["Auto", "Авто"], knowledge: ["Knowledge", "База знаний"], research: ["Web search", "Веб-поиск"],
  review: ["Code review", "Ревью кода"], security: ["Security", "Безопасность"],
  example: ["Try 137 × 249", "Например, 137 × 249"], model: ["Default model", "Модель по умолчанию"],
  queue: ["Queue", "В очередь"], run: ["Run", "Отправить"], response: ["Response", "Ответ"],
  services: ["Services", "Сервисы"], refresh: ["Refresh", "Обновить"], activity: ["Activity", "Активность"],
  online: ["Online", "Доступен"], offline: ["Offline", "Недоступен"], off: ["Disabled", "Отключено"],
  requests: ["Requests", "Запросы"], tools: ["Tool calls", "Инструменты"], failures: ["Failures", "Ошибки"],
  busy: ["Busy responses", "Отказы 429"], active: ["Inference slot", "Слот модели"],
  idle: ["Free", "Свободен"], inUse: ["In use", "Занят"], elapsed_ms: ["Total time", "Общее время"],
  jobs: ["Background jobs", "Фоновые задачи"], watch: ["Watch every 15 s", "Обновлять каждые 15 с"],
  empty: ["No jobs yet.", "Задач пока нет."], approve: ["Approve write", "Подтвердить запись"],
  cancel: ["Cancel", "Отменить"], pending: ["Awaiting approval", "Нужно подтверждение"],
  queued: ["Queued", "В очереди"], running: ["Running", "В работе"], done: ["Done", "Готово"],
  cancelled: ["Cancelled", "Отменено"], failed: ["Failed", "Ошибка"],
  defaultOnly: ["Jobs use the default model.", "Задачи используют основную модель."],
  invalid: ["Check the admin key and server configuration.", "Проверь ключ и настройки сервера."],
  error: ["Request failed", "Ошибка запроса"], ms: ["ms", "мс"]
};
let ru = navigator.language.startsWith("ru");
const t = key => labels[key][Number(ru)];
let key = "", snapshot, result;
function translate() {
  document.documentElement.lang = ru ? "ru" : "en";
  document.title = "COSA · " + t("console");
  el("language").textContent = ru ? "EN" : "RU";
  document.querySelectorAll("[data-label]").forEach(n => n.textContent = t(n.dataset.label));
  document.querySelectorAll("[data-aria]").forEach(n => n.setAttribute("aria-label", t(n.dataset.aria)));
  document.querySelectorAll("[data-placeholder]").forEach(n => n.placeholder = t(n.dataset.placeholder));
  el("jobs").dataset.empty = t("empty");
  if (snapshot) render();
  if (result) showResult();
}
function action(fn) {
  return async event => {
    event?.preventDefault();
    const target = el("workspace").hidden ? el("error") : el("notice");
    target.textContent = "";
    try { await fn(); } catch (e) { target.textContent = e.message; }
  };
}
async function api(path, data) {
  const res = await fetch(path, {
    method: data ? "POST" : "GET", cache: "no-store", redirect: "error",
    headers: {"X-COSA-Admin": key, "Content-Type": "application/json"},
    body: data ? JSON.stringify(data) : undefined
  });
  if (res.status === 401) throw new Error(t("invalid"));
  if (!res.ok) throw new Error(t("error") + " · HTTP " + res.status);
  return res.json();
}
function item(tag, text, cls = "") {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
}
function render() {
  const {metrics, health, jobs} = snapshot;
  el("health").replaceChildren();
  for (const [name, up] of Object.entries({COSA: true, Ollama: health.ollama, n8n: health.n8n, Memory: health.memory})) {
    const status = up === null ? "off" : up ? "online" : "offline";
    el("health").append(item("dt", name), item("dd", t(status), up ? "up" : ""));
  }
  el("metrics").replaceChildren();
  for (const name of ["requests", "tools", "failures", "busy", "elapsed_ms", "active"]) {
    let v = metrics[name];
    if (name === "elapsed_ms") v += " " + t("ms");
    if (name === "active") v = t(v ? "inUse" : "idle");
    el("metrics").append(item("dt", t(name)), item("dd", v));
  }
  el("jobs").replaceChildren();
  for (const task of jobs) {
    const box = document.createElement("article");
    box.append(item("samp", "#" + task.id + " · " + t(task.status)));
    const output = task.pending_save ?? task.output?.output ?? task.output?.error;
    if (output != null) box.append(item("p", output));
    else if (task.output) box.append(item("p", JSON.stringify(task.output)));
    if (["pending", "queued"].includes(task.status)) {
      for (const approve of task.status === "pending" ? [true, false] : [false]) {
        const btn = item("button", t(approve ? "approve" : "cancel"));
        btn.onclick = action(async () => {
          btn.disabled = true;
          try { await api("/decide", {id: task.id, approve}); await refresh(); }
          finally { btn.disabled = false; }
        });
        box.append(btn);
      }
    }
    el("jobs").append(box);
  }
}
let version = 0;
async function refresh() {
  const current = ++version;
  const [metrics, health, list] = await Promise.all([api("/metrics"), api("/health"), api("/jobs")]);
  if (current !== version) return;
  const jobs = list.jobs.reverse();
  if (el("notify").checked && snapshot) {
    for (const job of jobs) {
      if (["failed", "done"].includes(job.status) &&
          !snapshot.jobs.some(old => old.id === job.id && old.status === job.status)) {
        el("notice").textContent = "#" + job.id + " · " + t(job.status);
        document.title = "● COSA · " + t(job.status);
      }
    }
  }
  snapshot = {metrics, health, jobs};
  render();
}
function showResult() {
  el("answer").textContent = result.output;
  el("answer").className = result.route === "calculator" ? "number" : "";
  el("route").textContent = result.route + " · " + result.elapsed_ms + " " + t("ms");
}
const message = () => el("mode").value + el("query").value.trim();
el("language").onclick = () => { ru = !ru; translate(); };
el("login").onsubmit = action(async () => {
  const button = el("login").querySelector("button");
  button.disabled = true;
  key = el("key").value.trim();
  el("key").value = "";
  try {
    await refresh();
    el("login").hidden = true;
    el("workspace").hidden = el("lock").hidden = false;
    el("query").focus();
  } catch (e) { key = ""; throw e; }
  finally { button.disabled = false; }
});
el("lock").onclick = () => {
  key = "";
  el("workspace").hidden = true;
  el("ask").reset();
  location.reload();
};
el("refresh").onclick = action(refresh);
el("ask").onsubmit = action(async () => {
  el("send").disabled = true;
  result = null;
  el("answer").textContent = "";
  el("answer").className = "";
  el("route").textContent = t("running");
  try {
    result = await api("/ask", {message: message(), model: el("model").value.trim() || null});
    showResult();
  } finally {
    el("send").disabled = false;
    if (!result) el("route").textContent = t("failed");
  }
  await refresh();
});
el("job").onclick = action(async () => {
  if (!el("ask").reportValidity()) return;
  if (el("model").value.trim()) throw new Error(t("defaultOnly"));
  el("job").disabled = true;
  try { await api("/jobs", {message: message()}); await refresh(); }
  finally { el("job").disabled = false; }
});
setInterval(() => { if (el("notify").checked && key) action(refresh)(); }, 15000);
translate();
