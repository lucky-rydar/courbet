//! Turn a status into what is written to the console.

use protocol::{Battery, Status};

/// Columns left empty so the text stays clear of the camera.
const MARGIN: &str = "        ";

pub fn gib(bytes: u64) -> f64 {
    bytes as f64 / (1u64 << 30) as f64
}

/// Currents this small are noise around zero.
const IDLE_MA: i64 = 10;

pub fn direction(current_ma: i64) -> &'static str {
    match current_ma {
        ma if ma > IDLE_MA => "CHARGING",
        ma if ma < -IDLE_MA => "DISCHARGING",
        _ => "idle",
    }
}

pub fn power(b: &Battery) -> String {
    let watts = b.volts * b.current_ma as f32 / 1000.0;
    format!("{watts:+.2} W  ({:+} mA, {:.2} V)", b.current_ma, b.volts)
}

/// How fast the charge changes and when that ends, if it can be told.
pub fn rate(b: &Battery) -> Option<String> {
    let holding = b.limit.is_some_and(|l| l.holding);
    if b.capacity_mah == 0 || b.current_ma.abs() <= IDLE_MA || (holding && b.current_ma > 0) {
        return None;
    }
    let per_hour = b.current_ma as f32 * 100.0 / b.capacity_mah as f32;
    let target = b.limit.map_or(100, |l| l.percent);
    let (left, end) = match per_hour > 0.0 {
        true => (target - b.percent, if target < 100 { format!("{target}%") } else { "full".into() }),
        false => (b.percent, "empty".into()),
    };
    let minutes = (left.max(0) as f32 / per_hour.abs() * 60.0) as u32;
    Some(format!("{per_hour:+.1} %/h, {end} in {}h {:02}m", minutes / 60, minutes % 60))
}

/// What the battery is doing; says so when not charging is on purpose.
pub fn state(b: &Battery) -> String {
    match b.limit {
        Some(l) if l.holding => format!("HOLDING AT {}% LIMIT", l.percent),
        Some(l) if b.current_ma > IDLE_MA => format!("CHARGING TO {}%", l.percent),
        _ => direction(b.current_ma).into(),
    }
}

pub fn uptime(up: u64) -> String {
    format!("{}d {}h {:02}m {:02}s", up / 86400, up / 3600 % 24, up / 60 % 60, up % 60)
}

fn battery(b: &Battery) -> Vec<String> {
    let doing = match b.limit {
        Some(l) if l.holding => state(b),
        _ => direction(b.current_ma).into(),
    };
    let mut out = vec![
        format!("battery  {}%  {doing}  {:.1} C", b.percent, b.celsius),
        format!("power    {}", power(b)),
    ];
    out.extend(rate(b).map(|r| format!("rate     {r}")));
    out.extend(b.limit.map(|l| format!("limit    {}%", l.percent)));
    out
}

pub fn lines(status: &Status) -> Vec<String> {
    let mut out = vec![
        format!("{}   {}", status.hostname, status.time),
        String::new(),
        format!("uptime   {}", uptime(status.uptime_seconds)),
    ];
    if let Some(b) = &status.battery {
        out.extend(battery(b));
    }
    let [one, five, fifteen] = status.load;
    if let Some(cpu) = status.cpu_percent {
        out.push(format!("cpu      {cpu:.0} %"));
    }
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
    use protocol::{Address, Limit, Usage};

    #[test]
    fn shows_what_it_was_told() {
        let status = Status {
            hostname: "courbet".into(),
            uptime_seconds: 90061,
            battery: Some(Battery { percent: 69, current_ma: -91, volts: 4.097, capacity_mah: 4111, celsius: 28.7, limit: None }),
            addresses: vec![Address { interface: "wlan0".into(), ip: "192.0.2.5".into() }],
            memory: Usage { used: 327 << 20, total: 5475 << 20 },
            ..Status::default()
        };
        let text = frame(&lines(&status));
        for part in ["courbet", "1d 1h 01m 01s", "69%  DISCHARGING  28.7 C", "-0.37 W  (-91 mA, 4.10 V)", "-2.2 %/h, empty in 31h", "wlan0    192.0.2.5", "ram      327 / 5475 MiB"] {
            assert!(text.contains(part), "{part} missing in {text}");
        }
        assert!(!text.contains("failed units"));
    }

    #[test]
    fn charging_counts_towards_full() {
        let b = Battery { percent: 70, current_ma: 163, volts: 4.145, capacity_mah: 4111, celsius: 29.0, limit: None };
        let text = battery(&b).join("\n");
        for part in ["CHARGING", "+0.68 W", "+4.0 %/h, full in 7h"] {
            assert!(text.contains(part), "{part} missing in {text}");
        }
    }

    #[test]
    fn says_that_stopping_at_the_limit_is_intended() {
        let mut b = Battery { percent: 60, current_ma: 163, volts: 4.0, capacity_mah: 4111, celsius: 29.0, limit: Some(Limit { percent: 80, holding: false }) };
        let text = battery(&b).join("\n");
        for part in ["CHARGING  29.0 C", "limit    80%", "80% in 5h 02m"] {
            assert!(text.contains(part), "{part} missing in {text}");
        }
        (b.percent, b.current_ma, b.limit) = (81, 0, Some(Limit { percent: 80, holding: true }));
        let text = battery(&b).join("\n");
        assert!(text.contains("HOLDING AT 80% LIMIT"), "{text}");
    }
}
