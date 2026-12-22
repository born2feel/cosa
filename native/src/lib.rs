#![forbid(unsafe_code)]
pub mod config;
pub type Result<T> = std::result::Result<T, &'static str>;
pub mod client;
pub mod core;
pub mod demo;
pub mod gateway;
pub mod knowledge;
pub mod plugins;
pub mod router;
pub mod scheduler;
pub mod tools;
