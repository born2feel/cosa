use axum::{
    Json,
    extract::Request,
    http::StatusCode,
    middleware::Next,
    response::{IntoResponse, Response},
};
use serde_json::json;
use std::env;

pub async fn authorize(request: Request, next: Next) -> Response {
    let expected = match env::var("MEMORY_API_KEY") {
        Ok(key) if !key.trim().is_empty() => key,
        _ => return StatusCode::SERVICE_UNAVAILABLE.into_response(),
    };

    let provided = request
        .headers()
        .get("X-COSA-Memory-Key")
        .and_then(|value| value.to_str().ok());

    if provided != Some(expected.as_str()) {
        return (
            StatusCode::UNAUTHORIZED,
            Json(json!({"error": "Unauthorized"})),
        )
            .into_response();
    }

    next.run(request).await
}
