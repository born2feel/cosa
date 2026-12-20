use axum::{
    Json,
    extract::{Path, Query, State},
    http::StatusCode,
};
use serde::Deserialize;
use serde_json::{Value, json};
use sqlx::{PgPool, Row};

#[derive(Deserialize)]
pub struct SearchParams {
    q: String,
}

pub async fn search(
    State(pool): State<PgPool>,
    Path(user_id): Path<String>,
    Query(params): Query<SearchParams>,
) -> (StatusCode, Json<Value>) {
    let query = params.q.trim();

    if query.is_empty() || query.chars().count() > 200 {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({"error": "Invalid search query"})),
        );
    }

    let result = sqlx::query(
        "SELECT id, content, category, importance
         FROM memories
         WHERE user_id = $1
         AND strpos(lower(content), lower($2)) > 0
         ORDER BY importance DESC, created_at DESC, id DESC
         LIMIT 10",
    )
    .bind(&user_id)
    .bind(query)
    .fetch_all(&pool)
    .await;

    match result {
        Ok(rows) => {
            let items: Vec<Value> = rows
                .iter()
                .map(|row| {
                    json!({
                        "id": row.get::<i64, _>("id"),
                        "content": row.get::<String, _>("content"),
                        "category": row.get::<String, _>("category"),
                        "importance": row.get::<i16, _>("importance")
                    })
                })
                .collect();

            (
                StatusCode::OK,
                Json(json!({
                    "query": query,
                    "count": items.len(),
                    "memories": items
                })),
            )
        }
        Err(_) => {
            tracing::error!("Database operation failed");

            (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({"error": "Database error"})),
            )
        }
    }
}
