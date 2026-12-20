mod auth;
mod manage;
mod search;
use axum::{
    Json, Router,
    extract::{Path, State},
    http::StatusCode,
    routing::get,
};
use serde::Deserialize;
use serde_json::{Value, json};
use sqlx::{
    PgPool, Row,
    postgres::{PgConnectOptions, PgPoolOptions},
};
use std::env;

#[derive(Deserialize)]
struct NewMemory {
    user_id: String,
    content: String,
}

async fn health(State(pool): State<PgPool>) -> (StatusCode, Json<Value>) {
    match sqlx::query("SELECT 1").execute(&pool).await {
        Ok(_) => (
            StatusCode::OK,
            Json(json!({
                "service": "cosa-memory",
                "version": env!("CARGO_PKG_VERSION"),
                "status": "online",
                "database": "connected"
            })),
        ),
        Err(_) => (
            StatusCode::SERVICE_UNAVAILABLE,
            Json(json!({"status": "database unavailable"})),
        ),
    }
}

async fn remember(
    State(pool): State<PgPool>,
    Json(memory): Json<NewMemory>,
) -> (StatusCode, Json<Value>) {
    if memory.content.trim().is_empty()
        || memory.user_id.trim().is_empty()
        || memory.user_id.len() > 128
        || memory.content.chars().count() > 4000
    {
        return (
            StatusCode::BAD_REQUEST,
            Json(json!({"error": "Invalid memory"})),
        );
    }

    let result = sqlx::query(
        "INSERT INTO memories (user_id, content)
         VALUES ($1, $2) RETURNING id",
    )
    .bind(&memory.user_id)
    .bind(memory.content.trim())
    .fetch_one(&pool)
    .await;

    match result {
        Ok(row) => (
            StatusCode::CREATED,
            Json(json!({
                "status": "saved",
                "id": row.get::<i64, _>("id")
            })),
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

async fn memories(
    State(pool): State<PgPool>,
    Path(user_id): Path<String>,
) -> (StatusCode, Json<Value>) {
    let result = sqlx::query(
        "SELECT id, content, category, importance
         FROM memories
         WHERE user_id = $1
         ORDER BY created_at DESC, id DESC
         LIMIT 50",
    )
    .bind(user_id)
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

            (StatusCode::OK, Json(json!(items)))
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

#[tokio::main]
async fn main() {
    dotenvy::dotenv().ok();
    tracing_subscriber::fmt::init();

    let options = PgConnectOptions::new()
        .host(&env::var("DB_HOST").expect("DB_HOST missing"))
        .port(
            env::var("DB_PORT")
                .expect("DB_PORT missing")
                .parse()
                .expect("Invalid port"),
        )
        .database(&env::var("DB_NAME").expect("DB_NAME missing"))
        .username(&env::var("DB_USER").expect("DB_USER missing"))
        .password(&env::var("DB_PASSWORD").expect("DB_PASSWORD missing"));

    let pool = PgPoolOptions::new()
        .max_connections(5)
        .connect_with(options)
        .await
        .unwrap_or_else(|_| panic!("PostgreSQL connection failed"));

    tracing::info!("PostgreSQL connected");

    let app = Router::new()
        .route("/health", get(health))
        .route("/memories", axum::routing::post(remember))
        .route("/memories/{user_id}", get(memories))
        .route("/memories/{user_id}/search", get(search::search))
        .route(
            "/memories/{user_id}/{id}",
            axum::routing::patch(manage::update).delete(manage::remove),
        )
        .route_layer(axum::middleware::from_fn(auth::authorize))
        .with_state(pool);

    let listener = tokio::net::TcpListener::bind("127.0.0.1:8090")
        .await
        .expect("Failed to bind port");

    tracing::info!("COSA Memory Engine online");

    axum::serve(listener, app).await.expect("Server failed");
}
