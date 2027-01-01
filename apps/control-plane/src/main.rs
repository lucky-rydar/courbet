mod collect;
mod server;

use std::{
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
    time::Duration,
};

use tokio::process::Command;

async fn failed_units() -> Option<u32> {
    let out = Command::new("systemctl").args(["--failed", "--no-legend", "--plain"]).output().await.ok()?;
    out.status.success().then(|| String::from_utf8_lossy(&out.stdout).lines().count() as u32)
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> std::io::Result<()> {
    let path = std::env::args().nth(1).map(PathBuf::from).unwrap_or_else(|| protocol::SOCKET.into());
    let listener = server::bind(&path)?;

    // asking systemd is comparatively expensive, so do it now and then
    let failed = Arc::new(Mutex::new(None));
    let cache = failed.clone();
    tokio::spawn(async move {
        loop {
            let count = failed_units().await;
            *cache.lock().unwrap() = count;
            tokio::time::sleep(Duration::from_secs(15)).await;
        }
    });

    let recent = Arc::new(Mutex::new(collect::Recent::default()));
    let samples = recent.clone();
    let usage = Arc::new(Mutex::new(None));
    let latest = usage.clone();
    tokio::spawn(async move {
        let mut cpu = collect::Cpu::default();
        let mut tick = tokio::time::interval(Duration::from_secs(1));
        loop {
            tick.tick().await;
            if let Some(ma) = collect::current_ma(Path::new("/")) {
                samples.lock().unwrap().push(ma);
            }
            let stat = std::fs::read_to_string("/proc/stat").unwrap_or_default();
            *latest.lock().unwrap() = cpu.update(&stat);
        }
    });

    let source: server::Source = Arc::new(move || {
        let smoothed = recent.lock().unwrap().mean();
        collect::status(Path::new("/"), *failed.lock().unwrap(), smoothed, *usage.lock().unwrap())
    });
    server::serve(listener, source).await;
    Ok(())
}
