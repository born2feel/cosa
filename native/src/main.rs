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
#[command(version, about = "Personal COSA control plane")]
struct Cli {
    #[command(subcommand)]
    command: Action,
}
#[derive(Subcommand)]
enum Action {
    Serve,
    Health,
    Metrics,
    Jobs,
    Ask {
        message: String,
        #[arg(long)]
        model: Option<String>,
    },
    Schedule {
        message: String,
        #[arg(long, default_value_t = 0)]
        delay: u64,
    },
    Remember {
        message: String,
    },
    Approve {
        id: u64,
    },
    Cancel {
        id: u64,
    },
}
async fn run() -> Result<()> {
    let cmd = Cli::parse().command;
    let s = Services::new(Config::load()?)?;
    let cfg = &s.cfg;
    let base = format!("http://{}", cfg.listen);
    let req = match cmd {
        Action::Serve => return gateway::serve(Core::new(s)).await,
        Action::Ask { message, model } => {
            let q = s
                .http
                .post(format!("{base}/webhook/cosa-telegram"))
                .header("X-COSA-Secret", &cfg.secret)
                .json(&json!({"user_id":cfg.user,"message":message,"model":model}));
            println!("{}", read(q).await?);
            return Ok(());
        }
        Action::Health => s.http.get(format!("{base}/health")),
        Action::Metrics => s.http.get(format!("{base}/metrics")),
        Action::Jobs => s.http.get(format!("{base}/jobs")),
        Action::Schedule { message, delay } => s
            .http
            .post(format!("{base}/jobs"))
            .json(&json!({"message":message,"delay":delay})),
        Action::Remember { message } => s
            .http
            .post(format!("{base}/jobs"))
            .json(&json!({"message":message,"save":true})),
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
