use crate::{
    Result,
    client::{Services, read},
};
use serde_json::json;
fn cosine(a: &[f64], b: &[f64]) -> Result<f64> {
    if a.len() != b.len() || a.is_empty() {
        return Err("invalid dimensions");
    }
    let norm = |v: &[f64]| v.iter().map(|x| x * x).sum::<f64>().sqrt();
    let score = a.iter().zip(b).map(|(x, y)| x * y).sum::<f64>() / (norm(a) * norm(b));
    if !score.is_finite() {
        return Err("invalid embedding");
    }
    Ok(score)
}
impl Services {
    pub async fn retrieve(&self, q: &str) -> Result<Vec<String>> {
        let Some(model) = &self.cfg.embed else {
            return self.recall(q).await;
        };
        if q.chars().count() > 200 {
            return Err("query too long");
        }
        let req = self
            .http
            .get(format!("{}/memories/{}", self.cfg.memory, self.cfg.user));
        let data = read(self.memory_request(req)?).await?;
        let mut inputs = vec![q.to_owned()];
        for row in data.as_array().ok_or("invalid memories")?.iter().take(12) {
            if let Some(v) = row["content"].as_str() {
                inputs.push(v.chars().take(512).collect())
            }
        }
        if inputs.len() == 1 {
            return Ok(vec![]);
        }
        let v = read(
            self.http
                .post(format!("{}/api/embed", self.cfg.ollama))
                .json(&json!({"model":model,"input":inputs,"keep_alive":"30s"})),
        )
        .await?;
        let vectors: Vec<Vec<f64>> =
            serde_json::from_value(v["embeddings"].clone()).map_err(|_| "invalid embeddings")?;
        if vectors.len() != inputs.len() {
            return Err("missing vectors");
        }
        let mut ranked = Vec::new();
        for (i, row) in vectors.iter().enumerate().skip(1) {
            let score = cosine(&vectors[0], row)?;
            if score > 0.25 {
                ranked.push((score, i))
            }
        }
        ranked.sort_by(|a, b| b.0.total_cmp(&a.0));
        Ok(ranked
            .iter()
            .take(3)
            .map(|(_, i)| inputs[*i].clone())
            .collect())
    }
}
#[test]
fn rejects_invalid_vectors() {
    assert!(cosine(&[0.0], &[1.0]).is_err());
    assert!(cosine(&[1.0], &[1.0, 0.0]).is_err());
    assert_eq!(cosine(&[1.0, 0.0], &[0.0, 1.0]), Ok(0.0));
}
