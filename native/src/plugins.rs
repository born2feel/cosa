//! Local compiled plugins have no network credentials in their call interface.
use crate::{
    Result,
    tools::{Calculator, Tool},
};
use std::sync::Arc;

struct WordCount;
impl Tool for WordCount {
    fn name(&self) -> &'static str {
        "words"
    }
    fn run(&self, input: &str) -> Result<String> {
        Ok(input.split_whitespace().count().to_string())
    }
}
#[derive(Clone)]
pub struct Registry(Vec<Arc<dyn Tool + Send + Sync>>);
impl Default for Registry {
    fn default() -> Self {
        Self(vec![Arc::new(Calculator), Arc::new(WordCount)])
    }
}
impl Registry {
    pub fn add(&mut self, plugin: impl Tool + Send + Sync + 'static) -> Result<()> {
        let name = plugin.name();
        if name.is_empty()
            || !name.bytes().all(|b| b.is_ascii_lowercase())
            || self.0.iter().any(|p| p.name() == name)
        {
            return Err("invalid plugin name");
        }
        self.0.push(Arc::new(plugin));
        Ok(())
    }
    pub fn run(&self, name: &str, input: &str) -> Result<(&'static str, String)> {
        let plugin = self
            .0
            .iter()
            .find(|p| p.name() == name)
            .ok_or("unknown plugin")?;
        Ok((plugin.name(), plugin.run(input)?))
    }
}
#[test]
fn allowlist() {
    let mut plugins = Registry::default();
    assert!(plugins.add(Calculator).is_err());
    assert!(plugins.run("shell", "unknown").is_err());
    assert_eq!(plugins.run("words", "один два").unwrap().1, "2");
}
