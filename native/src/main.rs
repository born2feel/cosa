#![forbid(unsafe_code)]
use clap::{Parser, Subcommand};
use cosa::{
    Result,
    client::{Services, read},
    config::Config,
    core::Core,
    gateway,
};
use serde_json::json;
#[derive(Parser)]
#[command(
    version,
    about = "Run a personal assistant or talk to a local COSA server"
)]
struct Cli {
    #[command(subcommand)]
    command: Action,
}
#[derive(Subcommand)]
enum Action {
    /// Run one offline calculator request without starting a server.
    Demo,
    /// Start the HTTP API, web console and background worker.
    Serve,
    /// Check the connected services.
    Health,
    /// Show process-local request counters.
    Metrics,
    /// List tasks, pending writes and recent events.
    Jobs,
    /// Send a message to the running server. Use - to read from stdin.
    Ask {
        message: String,
        #[arg(long)]
        model: Option<String>,
    },
    /// Queue one read-only task. Delay is in seconds.
    Schedule {
        message: String,
        #[arg(long, default_value_t = 0)]
        delay: u64,
    },
    /// Propose a memory write for review. Use - to read from stdin.
    Remember { message: String },
    /// Approve a pending memory write by ID.
    Approve { id: u64 },
    /// Cancel a pending or queued job by ID.
    Cancel { id: u64 },
}
fn message_input(message: String) -> Result<String> {
    use std::io::Read;
    if message != "-" {
        return Ok(message);
    }
    let mut value = String::new();
    std::io::stdin()
        .take(16385)
        .read_to_string(&mut value)
        .map_err(|_| "expected UTF-8 input")?;
    if value.len() > 16384 {
        return Err("input too long");
    }
    Ok(value.trim_end_matches(['\r', '\n']).to_owned())
}

async fn run() -> Result<()> {
    let cmd = Cli::parse().command;
    if matches!(cmd, Action::Demo) {
        println!("{}", cosa::demo::run().await?);
        return Ok(());
    }
    let s = Services::new(Config::load()?)?;
    let cfg = &s.cfg;
    let base = format!("http://{}", cfg.listen);
    let req = match cmd {
        Action::Demo => unreachable!(),
        Action::Serve => return gateway::serve(Core::new(s)).await,
        Action::Ask { message, model } => {
            let q = s
                .http
                .post(format!("{base}/webhook/cosa-telegram"))
                .header("X-COSA-Secret", &cfg.secret)
                .json(&json!({"user_id":cfg.user,"message":message_input(message)?,"model":model}));
            println!("{}", read(q).await?);
            return Ok(());
        }
        Action::Health => s.http.get(format!("{base}/health")),
        Action::Metrics => s.http.get(format!("{base}/metrics")),
        Action::Jobs => s.http.get(format!("{base}/jobs")),
        Action::Schedule { message, delay } => s
            .http
            .post(format!("{base}/jobs"))
            .json(&json!({"message":message_input(message)?,"delay":delay})),
        Action::Remember { message } => s
            .http
            .post(format!("{base}/jobs"))
            .json(&json!({"message":message_input(message)?,"save":true})),
        Action::Approve { id } | Action::Cancel { id } => s
            .http
            .post(format!("{base}/decide"))
            .json(&json!({"id":id,"approve":matches!(cmd,Action::Approve{..})})),
    };
    println!(
        "{}",
        read(req.header("X-COSA-Admin", cfg.admin.as_ref().ok_or("admin disabled")?)).await?
    );
    Ok(())
}
#[tokio::main]
async fn main() -> std::process::ExitCode {
    if let Err(e) = run().await {
        eprintln!("COSA: {e}");
        return std::process::ExitCode::FAILURE;
    }
    std::process::ExitCode::SUCCESS
}
