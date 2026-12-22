use crate::Result;
use std::{env, net::SocketAddr};

#[derive(Clone)]
pub struct Config {
    pub listen: SocketAddr,
    pub user: String,
    pub secret: String,
    pub admin: Option<String>,
    pub memory_key: Option<String>,
    pub models: Vec<String>,
    pub ollama: String,
    pub memory: String,
    pub searx: String,
    pub n8n: String,
    pub embed: Option<String>,
}
impl Config {
    pub fn load() -> Result<Self> {
        Self::read(|key| env::var(key).ok())
    }
    pub(crate) fn read(get: impl Fn(&str) -> Option<String>) -> Result<Self> {
        let endpoint = |name: &str, default: &str| -> Result<SocketAddr> {
            let addr: SocketAddr = get(name)
                .unwrap_or_else(|| default.to_string())
                .parse()
                .map_err(|_| "expected IP:port")?;
            if !addr.ip().is_loopback() || addr.port() == 0 {
                return Err("loopback only");
            }
            Ok(addr)
        };
        let key = |name: &str| -> Result<Option<String>> {
            let v = get(name).filter(|v| !v.is_empty());
            if v.as_ref().is_some_and(|s| {
                s.len() < 24 || s.len() > 256 || !s.bytes().all(|b| b.is_ascii_graphic())
            }) {
                return Err("invalid service key");
            }
            Ok(v)
        };
        let secret = key("COSA_WEBHOOK_SECRET")?.ok_or("missing webhook secret")?;
        let admin = key("COSA_ADMIN_KEY")?;
        let memory_key = key("MEMORY_API_KEY")?;
        if admin.as_ref() == Some(&secret)
            || memory_key.as_ref() == Some(&secret)
            || (admin.is_some() && admin == memory_key)
        {
            return Err("use distinct keys");
        }
        let user = get("TELEGRAM_ALLOWED_USER_ID").ok_or("missing owner")?;
        if user.parse::<u64>().unwrap_or(0) == 0 {
            return Err("invalid owner");
        }
        let models: Vec<_> = get("COSA_MODELS")
            .unwrap_or_else(|| "cosa:latest".into())
            .split(',')
            .map(|s| s.trim().to_string())
            .collect();
        let embed = get("COSA_EMBED_MODEL").filter(|s| !s.is_empty());
        if models.iter().chain(embed.iter()).any(|m| {
            m.is_empty()
                || m.len() > 128
                || !m
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"-_:/.".contains(&b))
        }) {
            return Err("invalid model");
        }
        Ok(Self {
            listen: endpoint("COSA_LISTEN", "127.0.0.1:8100")?,
            user,
            secret,
            admin,
            memory_key,
            models,
            embed,
            ollama: format!("http://{}", endpoint("COSA_OLLAMA", "127.0.0.1:11434")?),
            memory: format!("http://{}", endpoint("COSA_MEMORY", "127.0.0.1:8090")?),
            searx: format!("http://{}", endpoint("COSA_SEARCH", "127.0.0.1:8080")?),
            n8n: format!("http://{}", endpoint("COSA_N8N", "127.0.0.1:5678")?),
        })
    }
}
#[test]
fn fail_closed() {
    for (key, value, ok) in [
        ("COSA_LISTEN", "0.0.0.0:8100", false),
        ("COSA_OLLAMA", "example.org", false),
        ("COSA_MODELS", "", false),
        ("COSA_ADMIN_KEY", "short", false),
        ("COSA_ADMIN_KEY", "a".repeat(32).as_str(), false),
        ("COSA_LISTEN", "127.0.0.1:8100", true),
    ] {
        let result = Config::read(|k| {
            if k == key {
                Some(value.into())
            } else {
                match k {
                    "COSA_WEBHOOK_SECRET" => Some("a".repeat(32)),
                    "TELEGRAM_ALLOWED_USER_ID" => Some("42".into()),
                    _ => None,
                }
            }
        });
        assert_eq!(result.is_ok(), ok);
    }
}
