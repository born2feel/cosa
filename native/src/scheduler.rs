use crate::{
    Result,
    core::Core,
    router::{Route, route},
};
use serde_json::{Value, json};
use std::{
    collections::VecDeque,
    sync::{Arc, Mutex},
    time::Duration,
};
use tokio::time::Instant;

#[derive(Clone)]
enum Task {
    Read(String),
    Save(String),
}
struct Job {
    id: u64,
    task: Task,
    due: Instant,
    status: &'static str,
    attempts: u8,
    output: Value,
}
#[derive(Default)]
struct State {
    items: VecDeque<Job>,
    events: VecDeque<Value>,
}
impl State {
    fn log(&mut self, id: u64, status: &str) {
        if self.events.len() == 128 {
            self.events.pop_front();
        }
        self.events.push_back(json!({"id":id,"status":status}));
    }
}
#[derive(Default, Clone)]
pub struct Scheduler(Arc<Mutex<State>>);
impl Scheduler {
    pub fn submit(&self, text: &str, delay: u64, save: bool) -> Result<u64> {
        if delay > 86400 || text.trim().is_empty() || text.chars().count() > 4000 {
            return Err("invalid task");
        }
        if !save && matches!(route(text)?, Route::Workflow(_)) {
            return Err("workflow not available for jobs");
        }
        let mut s = self.0.lock().unwrap();
        // A decision from an old tab must not target the first job after a restart.
        // Limit IDs to the integers represented exactly by JSON clients in JavaScript.
        let id = loop {
            let value = getrandom::u64().map_err(|_| "randomness unavailable")? >> 11;
            if value != 0 && !s.items.iter().any(|j| j.id == value) {
                break value;
            }
        };
        if s.items.len() >= 32 {
            let i = s
                .items
                .iter()
                .position(|j| matches!(j.status, "done" | "failed" | "cancelled"))
                .ok_or("queue full")?;
            s.items.remove(i);
        }

        let status = if save { "pending" } else { "queued" };
        let task = if save {
            Task::Save(text.into())
        } else {
            Task::Read(text.into())
        };
        s.items.push_back(Job {
            id,
            task,
            due: Instant::now() + Duration::from_secs(delay),
            status,
            attempts: 0,
            output: Value::Null,
        });
        s.log(id, status);
        Ok(id)
    }
    pub fn decide(&self, id: u64, approve: bool) -> Result<()> {
        let mut s = self.0.lock().unwrap();
        let j = s.items.iter_mut().find(|j| j.id == id).ok_or("no task")?;
        let status = match (j.status, approve) {
            ("pending", true) => "queued",
            ("queued" | "pending", false) => "cancelled",
            _ => return Err("invalid transition"),
        };
        j.status = status;
        s.log(id, status);
        Ok(())
    }
    pub fn list(&self) -> Value {
        let s = self.0.lock().unwrap();
        let jobs: Vec<_> = s
            .items
            .iter()
            .map(|j| {
                let pending = match &j.task {
                    Task::Save(v) if j.status == "pending" => Some(v),
                    _ => None,
                };
                json!({
                    "id": j.id, "status": j.status, "attempts": j.attempts,
                    "output": j.output, "pending_save": pending
                })
            })
            .collect();
        json!({"jobs":jobs,"events":s.events})
    }
    pub async fn tick(&self, core: &Core) {
        let (id, task) = {
            let mut s = self.0.lock().unwrap();
            let Some(j) = s
                .items
                .iter_mut()
                .find(|j| j.status == "queued" && j.due <= Instant::now())
            else {
                return;
            };
            j.attempts += 1;
            j.status = "running";
            let pair = (j.id, j.task.clone());
            s.log(pair.0, "running");
            pair
        };
        let result = match &task {
            Task::Read(text) => core.ask(text, None).await,
            Task::Save(text) => core.services.remember(text).await,
        };
        let mut s = self.0.lock().unwrap();
        let j = s.items.iter_mut().find(|j| j.id == id).unwrap();
        let status = match result {
            Ok(v) => {
                j.output = v;
                "done"
            }
            Err("busy" | "service unavailable")
                if matches!(task, Task::Read(_)) && j.attempts < 4 =>
            {
                j.due = Instant::now() + Duration::from_secs(10 * j.attempts as u64);
                "queued"
            }
            Err(e) => {
                j.output = json!({"error":e});
                "failed"
            }
        };
        j.status = status;
        s.log(id, status);
    }
}
#[test]
fn permissions_and_capacity() {
    let q = Scheduler::default();
    let id = q.submit("remember", 0, true).unwrap();
    assert_eq!(q.list()["jobs"][0]["status"], "pending");
    q.decide(id, true).unwrap();
    assert!(q.decide(id, true).is_err());
    for _ in 1..32 {
        q.submit("monitor:", 0, false).unwrap();
    }
    assert!(q.submit("hello", 0, false).is_err());
    q.decide(id, false).unwrap();
    assert!(q.submit("hello", 0, false).is_ok());
    assert!(q.submit("n8n: hello", 0, false).is_err());
}

#[test]
fn stale_approval_does_not_authorize_another_write() {
    let old = Scheduler::default().submit("old", 0, true).unwrap();
    let fresh = Scheduler::default();
    let id = fresh.submit("different", 0, true).unwrap();
    assert!((1..(1 << 53)).contains(&id));
    assert_eq!(fresh.decide(old, true), Err("no task"));
    assert_eq!(fresh.list()["jobs"][0]["status"], "pending");
    fresh.decide(id, true).unwrap();
}
