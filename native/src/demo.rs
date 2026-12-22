//! A single authenticated request through the real router, with no listening socket.
use crate::{
    Result,
    client::Services,
    config::Config,
    core::Core,
    gateway::{self, App},
};
use axum::{
    body::{Body, to_bytes},
    http::Request,
};
use serde_json::{Value, json};
use tower::ServiceExt;

pub async fn run() -> Result<Value> {
    // In-memory fixture only. Never read the user's keys or start a server here.
    let cfg = Config::read(|key| match key {
        "TELEGRAM_ALLOWED_USER_ID" => Some("42".into()),
        "COSA_WEBHOOK_SECRET" => Some("in-process-demo".repeat(2)),
        _ => None,
    })?;
    let request = Request::post("/webhook/cosa-telegram")
        .header("X-COSA-Secret", &cfg.secret)
        .header("Content-Type", "application/json")
        .body(Body::from(
            json!({"user_id":cfg.user, "message":"137 × 249"}).to_string(),
        ))
        .map_err(|_| "could not build demo request")?;
    let app = gateway::routes(App {
        core: Core::new(Services::new(cfg)?),
        jobs: Default::default(),
    });
    let response = app.oneshot(request).await.unwrap();
    if !response.status().is_success() {
        return Err("demo request failed");
    }
    let body = to_bytes(response.into_body(), 4096)
        .await
        .map_err(|_| "demo response too large")?;
    serde_json::from_slice(&body).map_err(|_| "invalid demo response")
}
