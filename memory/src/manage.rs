use axum::{
    Json,
    extract::{Path, State},
    http::StatusCode,
};
use serde::Deserialize;
use serde_json::{Value, json};
use sqlx::PgPool;

#[derive(Deserialize)]
pub struct UpdateMemory {
    content: String,
}

pub async fn update(
    State(pool): State<PgPool>,
    Path((user_id, id)): Path<(String, i64)>,
    Json(memory): Json<UpdateMemory>,
) -> (StatusCode, Json<Value>) {
    let content = memory.content.trim();

    if content.is_empty() || content.chars().count() > 4000 {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({"error": "Invalid content"})),
        );
    }

    let result = sqlx::query(
        "UPDATE memories
         SET content = $1
         WHERE user_id = $2 AND id = $3",
    )
    .bind(content)
    .bind(&user_id)
    .bind(id)
    .execute(&pool)
    .await;

    match result {
        Ok(result) if result.rows_affected() > 0 => {
            (StatusCode::OK, Json(json!({"status": "updated", "id": id})))
        }
        Ok(_) => (
            StatusCode::NOT_FOUND,
            Json(json!({"error": "Memory not found"})),
        ),
        Err(_) => {
            tracing::error!("Database operation failed");
            (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({"error": "Database error"})),
            )
        }
    }
}

pub async fn remove(
    State(pool): State<PgPool>,
    Path((user_id, id)): Path<(String, i64)>,
) -> (StatusCode, Json<Value>) {
    let result = sqlx::query(
        "DELETE FROM memories
         WHERE user_id = $1 AND id = $2",
    )
    .bind(&user_id)
    .bind(id)
    .execute(&pool)
    .await;

    match result {
        Ok(result) if result.rows_affected() > 0 => {
            (StatusCode::OK, Json(json!({"status": "deleted", "id": id})))
        }
        Ok(_) => (
            StatusCode::NOT_FOUND,
            Json(json!({"error": "Memory not found"})),
        ),
        Err(_) => {
            tracing::error!("Database operation failed");
            (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({"error": "Database error"})),
            )
        }
    }
}
