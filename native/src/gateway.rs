use crate::{Result, core::Core, scheduler::Scheduler};
use axum::{
    Json, Router,
    extract::{DefaultBodyLimit, Request, State},
    http::StatusCode,
    middleware::{self, Next},
    response::{IntoResponse, Response},
    routing::{get, post},
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::time::Duration;
use subtle::ConstantTimeEq;

#[derive(Clone)]
pub struct App {
    pub core: Core,
    pub jobs: Scheduler,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Ask {
    user_id: String,
    message: String,
    model: Option<String>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Task {
    message: String,
    #[serde(default)]
    delay: u64,
    #[serde(default)]
    save: bool,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Decision {
    id: u64,
    approve: bool,
}

fn reply(result: Result<Value>) -> Response {
    match result {
        Ok(v) => Json(v).into_response(),
        Err(e) => {
            let code = match e {
                "busy" | "queue full" => StatusCode::TOO_MANY_REQUESTS,
                "timeout" => StatusCode::GATEWAY_TIMEOUT,
                "upstream rejected request"
                | "service unavailable"
                | "incomplete response"
                | "invalid JSON"
                | "invalid output"
                | "oversized response" => StatusCode::BAD_GATEWAY,
                _ => StatusCode::UNPROCESSABLE_ENTITY,
            };
            (code, Json(json!({"error":e}))).into_response()
        }
    }
}
async fn authorize(State(a): State<App>, req: Request, next: Next) -> Response {
    let cfg = &a.core.services.cfg;
    let (name, expected) = if req.uri().path() == "/webhook/cosa-telegram" {
        ("X-COSA-Secret", Some(cfg.secret.as_str()))
    } else {
        ("X-COSA-Admin", cfg.admin.as_deref())
    };
    let keys = req.headers().get_all(name);
    if keys.iter().count() != 1
        || !expected
            .is_some_and(|k| bool::from(k.as_bytes().ct_eq(keys.iter().next().unwrap().as_bytes())))
    {
        return StatusCode::UNAUTHORIZED.into_response();
    }
    let mut res = next.run(req).await;
    res.headers_mut()
        .insert("cache-control", "no-store".parse().unwrap());
    res
}
async fn ask(State(a): State<App>, Json(q): Json<Ask>) -> Response {
    if q.user_id != a.core.services.cfg.user {
        return StatusCode::FORBIDDEN.into_response();
    }
    reply(a.core.ask(&q.message, q.model.as_deref()).await)
}
async fn submit(State(a): State<App>, Json(t): Json<Task>) -> Response {
    reply(
        a.jobs
            .submit(&t.message, t.delay, t.save)
            .map(|id| json!({"id":id})),
    )
}
async fn decide(State(a): State<App>, Json(t): Json<Decision>) -> Response {
    reply(a.jobs.decide(t.id, t.approve).map(|_| json!({"ok":true})))
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct AdminQuery {
    message: String,
    model: Option<String>,
}

async fn admin_ask(State(app): State<App>, Json(query): Json<AdminQuery>) -> Response {
    reply(app.core.ask(&query.message, query.model.as_deref()).await)
}

async fn console() -> impl IntoResponse {
    const POLICY: &str = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'";
    (
        [
            ("content-security-policy", POLICY),
            ("referrer-policy", "no-referrer"),
            ("cache-control", "no-store"),
        ],
        axum::response::Html(include_str!("../web/index.html")),
    )
}
async fn javascript() -> impl IntoResponse {
    (
        [
            ("content-type", "text/javascript; charset=utf-8"),
            ("cache-control", "no-cache"),
        ],
        include_str!("../web/console.js"),
    )
}
async fn stylesheet() -> impl IntoResponse {
    (
        [
            ("content-type", "text/css; charset=utf-8"),
            ("cache-control", "no-cache"),
        ],
        include_str!("../web/console.css"),
    )
}

pub fn routes(app: App) -> Router {
    Router::new()
        .route(
            "/webhook/cosa-telegram",
            post(ask).get(|| async { Json(json!({"status":"ok"})) }),
        )
        .route(
            "/metrics",
            get(|State(a): State<App>| async move { Json(a.core.metrics()) }),
        )
        .route(
            "/health",
            get(|State(a): State<App>| async move { Json(a.core.services.health().await) }),
        )
        .route(
            "/jobs",
            get(|State(a): State<App>| async move { Json(a.jobs.list()) }).post(submit),
        )
        .route("/decide", post(decide))
        .route("/ask", post(admin_ask))
        .layer(DefaultBodyLimit::max(32768))
        .route_layer(middleware::from_fn_with_state(app.clone(), authorize))
        .route("/", get(console))
        .route("/console.js", get(javascript))
        .route("/console.css", get(stylesheet))
        .with_state(app)
}
async fn stop() {
    #[cfg(unix)]
    {
        use tokio::signal::unix::{SignalKind, signal};
        let mut term = signal(SignalKind::terminate()).expect("SIGTERM");
        tokio::select! {_=term.recv()=>{},_=tokio::signal::ctrl_c()=>{}}
    }
    #[cfg(not(unix))]
    let _ = tokio::signal::ctrl_c().await;
}
pub async fn serve(core: Core) -> Result<()> {
    let listener = tokio::net::TcpListener::bind(core.services.cfg.listen)
        .await
        .map_err(|_| "cannot bind")?;
    let app = App {
        core,
        jobs: Scheduler::default(),
    };
    let router = routes(app.clone());
    let (tx, mut rx) = tokio::sync::oneshot::channel();
    let worker = tokio::spawn(async move {
        loop {
            tokio::select! {_=&mut rx=>break,_=tokio::time::sleep(Duration::from_secs(1))=>{}}
            app.jobs.tick(&app.core).await;
        }
    });
    let result = axum::serve(listener, router)
        .with_graceful_shutdown(async move {
            stop().await;
            let _ = tx.send(());
        })
        .await;
    worker.await.map_err(|_| "job worker failed")?;
    result.map_err(|_| "gateway stopped unexpectedly")
}
