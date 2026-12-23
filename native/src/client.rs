use crate::{Result, config::Config};
use reqwest::{Client, RequestBuilder};
use serde_json::{Value, json};
use std::time::Duration;

pub fn http() -> Result<Client> {
    Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .connect_timeout(Duration::from_secs(3))
        .timeout(Duration::from_secs(300))
        .build()
        .map_err(|_| "HTTP unavailable")
}

pub async fn read(req: RequestBuilder) -> Result<Value> {
    let mut res = req.send().await.map_err(|e| {
        if e.is_timeout() {
            "timeout"
        } else {
            "service unavailable"
        }
    })?;
    if !res.status().is_success() {
        return Err("upstream rejected request");
    }
    let mut bytes = Vec::new();
    while let Some(chunk) = res.chunk().await.map_err(|e| {
        if e.is_timeout() {
            "timeout"
        } else {
            "incomplete response"
        }
    })? {
        if bytes.len() + chunk.len() > 1_048_576 {
            return Err("oversized response");
        }
        bytes.extend_from_slice(&chunk);
    }
    serde_json::from_slice(&bytes).map_err(|_| "invalid JSON")
}

#[derive(Clone)]
pub struct Services {
    pub cfg: Config,
    pub http: Client,
}
impl Services {
    pub fn new(cfg: Config) -> Result<Self> {
        Ok(Self { cfg, http: http()? })
    }
    pub async fn generate(&self, model: &str, system: &str, prompt: &str) -> Result<String> {
        if !self.cfg.models.iter().any(|m| m == model) {
            return Err("unknown model");
        }
        let payload = json!({"model":model,"stream":false,"think":false,"keep_alive":-1,
   "options":{"num_thread":6,"num_ctx":4096,"num_predict":384,"temperature":0.3},
   "messages":[{"role":"system","content":system},{"role":"user","content":prompt}]});
        let v = read(
            self.http
                .post(format!("{}/api/chat", self.cfg.ollama))
                .json(&payload),
        )
        .await?;
        if v["done"] != true {
            return Err("incomplete generation");
        }
        output(&v["message"]["content"])
    }
    pub async fn workflow(&self, text: &str) -> Result<String> {
        let req = self
            .http
            .post(format!("{}/webhook/cosa-telegram", self.cfg.n8n))
            .header("X-COSA-Secret", &self.cfg.secret)
            .json(&json!({"user_id":self.cfg.user,"message":text}));
        output(&read(req).await?["output"])
    }
    async fn memory_healthy(&self) -> Option<bool> {
        let key = self.cfg.memory_key.as_ref()?;
        Some(
            read(
                self.http
                    .get(format!("{}/health", self.cfg.memory))
                    .header("X-COSA-Memory-Key", key)
                    .timeout(Duration::from_secs(3)),
            )
            .await
            .is_ok_and(|v| v["status"] == "online"),
        )
    }

    pub async fn health(&self) -> Value {
        let check = |url: String| read(self.http.get(url).timeout(Duration::from_secs(3)));
        let (ollama, n8n, memory) = tokio::join!(
            check(format!("{}/api/tags", self.cfg.ollama)),
            check(format!("{}/healthz", self.cfg.n8n)),
            self.memory_healthy(),
        );
        json!({"ollama":ollama.is_ok_and(|v|v["models"].is_array()),"n8n":n8n.is_ok_and(|v|v["status"]=="ok"),"memory":memory})
    }
}
pub fn output(v: &Value) -> Result<String> {
    v.as_str()
        .map(str::trim)
        .filter(|s| !s.is_empty() && s.len() <= 32768)
        .map(str::to_owned)
        .ok_or("invalid output")
}
#[test]
fn rejects_bad_outputs() {
    for val in [json!(" "), json!(null), json!({}), json!("x".repeat(32769))] {
        assert!(output(&val).is_err())
    }
}
