//! Turn a status into what is written to the console.

use protocol::Status;

/// Columns left empty so the text stays clear of the camera.
const MARGIN: &str = "        ";

fn gib(bytes: u64) -> f64 {
    bytes as f64 / (1u64 << 30) as f64
}

pub fn lines(status: &Status) -> Vec<String> {
    let up = status.uptime_seconds;
    let mut out = vec![
        format!("{}   {}", status.hostname, status.time),
        String::new(),
        format!("uptime   {}d {}h {:02}m {:02}s", up / 86400, up / 3600 % 24, up / 60 % 60, up % 60),
    ];
    if let Some(b) = &status.battery {
        out.push(format!("battery  {}%  {:+} mA  {:.1} C", b.percent, b.current_ma, b.celsius));
    }
    let [one, five, fifteen] = status.load;
    out.push(format!("load     {one:.2} {five:.2} {fifteen:.2}"));
    out.push(format!("ram      {} / {} MiB", status.memory.used >> 20, status.memory.total >> 20));
    out.push(format!("disk     {:.1} / {:.1} GiB", gib(status.disk.used), gib(status.disk.total)));
    for a in &status.addresses {
        out.push(format!("{:<8} {}", a.interface, a.ip));
    }
    if let Some(n) = status.failed_units {
        out.push(String::new());
        out.push(format!("failed units: {n}"));
    }
    out
}

/// Redraw in place: no full clear, so the screen does not flicker.
pub fn frame(lines: &[String]) -> String {
    let mut out = String::from("\x1b[H\n\n");
    for line in lines {
        out.push_str(MARGIN);
        out.push_str(line);
        out.push_str("\x1b[K\n");
    }
    out.push_str("\x1b[J");
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use protocol::{Address, Battery, Usage};

    #[test]
    fn shows_what_it_was_told() {
        let status = Status {
            hostname: "courbet".into(),
            uptime_seconds: 90061,
            battery: Some(Battery { percent: 76, current_ma: -74, celsius: 27.6 }),
            addresses: vec![Address { interface: "wlan0".into(), ip: "192.0.2.5".into() }],
            memory: Usage { used: 327 << 20, total: 5475 << 20 },
            ..Status::default()
        };
        let text = frame(&lines(&status));
        for part in ["courbet", "1d 1h 01m 01s", "76%  -74 mA  27.6 C", "wlan0    192.0.2.5", "ram      327 / 5475 MiB"] {
            assert!(text.contains(part), "{part} missing in {text}");
        }
        assert!(!text.contains("failed units"));
    }
}
