//! What control-plane and its clients say to each other: one request per line,
//! one JSON answer per line.

use serde::{Deserialize, Serialize};

pub const SOCKET: &str = "/run/control-plane/control-plane.sock";
pub const STATUS_REQUEST: &str = "status";

#[derive(Debug, Default, Clone, PartialEq, Serialize, Deserialize)]
pub struct Status {
    pub hostname: String,
    pub time: String,
    pub uptime_seconds: u64,
    pub load: [f32; 3],
    /// Share of all cores that was busy during the last second.
    pub cpu_percent: Option<f32>,
    pub memory: Usage,
    pub disk: Usage,
    pub battery: Option<Battery>,
    pub addresses: Vec<Address>,
    pub failed_units: Option<u32>,
}

#[derive(Debug, Default, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct Usage {
    pub used: u64,
    pub total: u64,
}

#[derive(Debug, Default, Clone, PartialEq, Serialize, Deserialize)]
pub struct Battery {
    pub percent: i64,
    /// Averaged over the last seconds; positive while charging.
    pub current_ma: i64,
    pub volts: f32,
    /// What the battery holds when full; 0 if unknown.
    pub capacity_mah: u32,
    pub celsius: f32,
    /// Set when the kernel stops charging short of full.
    #[serde(default)]
    pub limit: Option<Limit>,
}

#[derive(Debug, Default, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct Limit {
    pub percent: i64,
    /// Charging is switched off because the level has been reached.
    pub holding: bool,
}

#[derive(Debug, Default, Clone, PartialEq, Serialize, Deserialize)]
pub struct Address {
    pub interface: String,
    pub ip: String,
}
