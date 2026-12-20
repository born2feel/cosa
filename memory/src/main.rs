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

    match save(&pool, &memory).await {
        Ok((id, true)) => (StatusCode::CREATED, Json(json!({"status":"saved","id":id}))),
        Ok((id, false)) => (StatusCode::OK, Json(json!({"status":"existing","id":id}))),
        Err(_) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({"error":"Database error"})),
        ),
    }
}

// Serialise concurrent inserts for the same owner without changing existing tables.
async fn save(pool: &PgPool, m: &NewMemory) -> Result<(i64, bool), sqlx::Error> {
    let mut tx = pool.begin().await?;
    sqlx::query("SELECT pg_advisory_xact_lock(hashtext($1)::bigint)")
        .bind(&m.user_id)
        .execute(&mut *tx)
        .await?;
    let existing: Option<i64> = sqlx::query_scalar(
        "SELECT id FROM memories WHERE user_id=$1 AND content=$2 ORDER BY id LIMIT 1",
    )
    .bind(&m.user_id)
    .bind(m.content.trim())
    .fetch_optional(&mut *tx)
    .await?;
    let result = if let Some(id) = existing {
        (id, false)
    } else {
        let id: i64 =
            sqlx::query_scalar("INSERT INTO memories(user_id,content) VALUES($1,$2) RETURNING id")
                .bind(&m.user_id)
                .bind(m.content.trim())
                .fetch_one(&mut *tx)
                .await?;
        (id, true)
    };
    tx.commit().await?;
    Ok(result)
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
        .layer(axum::extract::DefaultBodyLimit::max(32768))
        .route_layer(axum::middleware::from_fn(auth::authorize))
        .with_state(pool);

    let port = env::var("MEMORY_PORT")
        .unwrap_or_else(|_| "8090".into())
        .parse::<u16>()
        .expect("bad MEMORY_PORT");
    let listener = tokio::net::TcpListener::bind((std::net::Ipv4Addr::LOCALHOST, port))
        .await
        .expect("Failed to bind port");

    tracing::info!("COSA Memory Engine online");

    axum::serve(listener, app).await.expect("Server failed");
}
