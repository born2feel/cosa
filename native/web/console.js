"use strict";
const el = id => document.getElementById(id);
async function api(path, data) {
  const key = el("key").value.trim();
  if (!key) throw new Error("Введи ключ администратора.");
  const res = await fetch(path, {
    method: data ? "POST" : "GET", cache: "no-store", redirect: "error",
    headers: {"X-COSA-Admin": key, "Content-Type": "application/json"},
    body: data ? JSON.stringify(data) : undefined
  });
  if (!res.ok) throw new Error("Ошибка запроса · " + res.status);
  return res.json();
}
function action(fn) {
  return async () => {
    try { await fn(); } catch (e) { el("notice").textContent = e.message; }
  };
}
let completed = new Set();
async function refresh() {
  const [metrics, health, jobs] = await Promise.all([api("/metrics"),api("/health"),api("/jobs")]);
  el("health").textContent = JSON.stringify({...health,...metrics},null,2);
  el("jobs").replaceChildren();
  const now = new Set();
  for (const task of jobs.jobs.reverse()) {
    const box = document.createElement("section");
    const label = document.createElement("p");
    label.textContent = "#" + task.id + " · " + task.status + "\n" +
      (task.pending_save ?? task.output?.output ?? JSON.stringify(task.output ?? ""));
    box.append(label);
    if (["failed","done"].includes(task.status)) {
      now.add(task.id);
      if (el("notify").checked && !completed.has(task.id)) {
        el("notice").textContent = "Задача #" + task.id + " · " + task.status;
        document.title = "● COSA · Задача завершена";
      }
    }
    for (const approve of task.status === "pending" ? [true,false] : task.status === "queued" ? [false] : []) {
      const btn = document.createElement("button");
      btn.textContent = approve ? "Подтвердить запись" : "Отменить";
      btn.onclick = action(async () => { await api("/decide",{id: task.id,approve}); await refresh(); });
      box.append(btn);
    }
    el("jobs").append(box);
  }
  completed = now;
}
const message = () => el("mode").value + el("query").value.trim();
el("refresh").onclick = action(refresh);
el("ask").onsubmit = event => {
  event.preventDefault();
  action(async () => {
    el("notice").textContent = "Ожидаю ответ…";
    const res = await api("/ask",{message: message(),model: el("model").value.trim() || null});
    el("answer").textContent = res.output;
    el("notice").textContent = res.route + " · " + res.elapsed_ms + " мс";
  })();
};
el("job").onclick = action(async () => {
  if (el("model").value) throw new Error("Фоновые задачи используют основную модель.");
  await api("/jobs",{message: message()});
  await refresh();
});
setInterval(action(async () => { if (el("notify").checked) await refresh(); }),15000);
