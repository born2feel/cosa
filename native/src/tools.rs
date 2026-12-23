use crate::{
    Result,
    client::{Services, read},
};
use serde_json::{Value, json};
use std::time::Duration;

pub trait Tool {
    fn name(&self) -> &'static str;
    fn run(&self, input: &str) -> Result<String>;
}
pub struct Calculator;
impl Tool for Calculator {
    fn name(&self) -> &'static str {
        "calculator"
    }
    fn run(&self, input: &str) -> Result<String> {
        if input.len() > 256 {
            return Err("expression too long");
        }
        let normalized = input.replace('×', "*").replace('÷', "/").replace('−', "-");
        let mut p = Parser(normalized.trim());
        let value = p.expr(0, 0)?;
        if !p.0.trim().is_empty() {
            return Err("invalid expression");
        }
        Ok(value.to_string())
    }
}
struct Parser<'a>(&'a str);
impl Parser<'_> {
    fn take(&mut self, c: char) -> bool {
        self.0 = self.0.trim_start();
        if let Some(r) = self.0.strip_prefix(c) {
            self.0 = r;
            true
        } else {
            false
        }
    }
    fn expr(&mut self, min: u8, depth: u8) -> Result<i128> {
        if depth > 16 {
            return Err("too deep");
        }
        let negative = self.take('-');
        let mut n = if self.take('(') {
            let v = self.expr(0, depth + 1)?;
            if !self.take(')') {
                return Err("missing )");
            }
            v
        } else {
            let count = self.0.bytes().take_while(u8::is_ascii_digit).count();
            let (a, b) = self.0.split_at(count);
            self.0 = b;
            a.parse::<i128>().map_err(|_| "expected integer")?
        };
        if negative {
            n = n.checked_neg().ok_or("overflow")?
        }
        loop {
            self.0 = self.0.trim_start();
            let op = self.0.as_bytes().first().copied();
            let precedence = match op {
                Some(b'+' | b'-') => 1,
                Some(b'*' | b'/') => 2,
                _ => break,
            };
            if precedence < min {
                break;
            }
            self.0 = &self.0[1..];
            let rhs = self.expr(precedence + 1, depth + 1)?;
            n = match op {
                Some(b'+') => n.checked_add(rhs),
                Some(b'-') => n.checked_sub(rhs),
                Some(b'*') => n.checked_mul(rhs),
                _ if n.checked_rem(rhs) == Some(0) => n.checked_div(rhs),
                _ => return Err("division must be exact and nonzero"),
            }
            .ok_or("overflow")?;
        }
        Ok(n)
    }
}
impl Services {
    pub(crate) fn memory_request(
        &self,
        req: reqwest::RequestBuilder,
    ) -> Result<reqwest::RequestBuilder> {
        Ok(req
            .header(
                "X-COSA-Memory-Key",
                self.cfg.memory_key.as_ref().ok_or("memory disabled")?,
            )
            .timeout(Duration::from_secs(6)))
    }
    pub async fn remember(&self, content: &str) -> Result<Value> {
        let req = self
            .http
            .post(format!("{}/memories", self.cfg.memory))
            .json(&json!({"user_id":self.cfg.user,"content":content}));
        let v = read(self.memory_request(req)?).await?;
        if !v["id"].as_i64().is_some_and(|id| id > 0)
            || !matches!(v["status"].as_str(), Some("saved" | "existing"))
        {
            return Err("save unconfirmed");
        }
        Ok(json!({"id":v["id"],"status":v["status"]}))
    }
    pub async fn recall(&self, q: &str) -> Result<Vec<String>> {
        if q.chars().count() > 200 {
            return Err("query too long");
        }
        let req = self
            .http
            .get(format!(
                "{}/memories/{}/search",
                self.cfg.memory, self.cfg.user
            ))
            .query(&[("q", q)]);
        let v = read(self.memory_request(req)?).await?;
        Ok(v["memories"]
            .as_array()
            .ok_or("invalid memories")?
            .iter()
            .filter_map(|m| m["content"].as_str())
            .take(10)
            .map(|s| s.chars().take(400).collect())
            .collect())
    }
    pub async fn search(&self, q: &str) -> Result<Vec<String>> {
        if q.chars().count() > 300 {
            return Err("query too long");
        }
        let req = self
            .http
            .get(format!("{}/search", self.cfg.searx))
            .query(&[("format", "json"), ("q", q)])
            .timeout(Duration::from_secs(15));
        let v = read(req).await?;
        let mut results = vec![];
        for item in v["results"]
            .as_array()
            .ok_or("invalid search response")?
            .iter()
            .take(5)
        {
            let Some(url) = item["url"]
                .as_str()
                .and_then(|s| reqwest::Url::parse(s).ok())
            else {
                continue;
            };
            if !matches!(url.scheme(), "https" | "http")
                || url.as_str().len() > 400
                || !url.username().is_empty()
                || url.password().is_some()
            {
                continue;
            }
            let snippet = item["content"]
                .as_str()
                .or(item["title"].as_str())
                .unwrap_or_default();
            results.push(format!(
                "{} {}",
                url,
                snippet.chars().take(300).collect::<String>()
            ));
        }
        Ok(results)
    }
}
#[test]
fn exact_math() {
    for (input, expected) in [
        ("137 × 249", "34113"),
        ("2 + 3*4", "14"),
        ("-(10-4)/3", "-2"),
        ("12/2/3", "2"),
    ] {
        assert_eq!(Calculator.run(input).unwrap(), expected)
    }
    for input in [
        "",
        "1 2",
        "3/0",
        "1/2",
        "1+",
        "eval(2)",
        "2**8",
        &format!("{}+1", i128::MAX),
        &"(".repeat(80),
    ] {
        assert!(Calculator.run(input).is_err())
    }
}
