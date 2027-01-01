//! Read the state of the machine. Paths are taken relative to `root` so tests can fake it.

use std::{collections::VecDeque, fs, path::Path};

use protocol::{Address, Battery, Limit, Status, Usage};

fn read(root: &Path, path: &str) -> String {
    fs::read_to_string(root.join(path)).unwrap_or_default().trim().to_string()
}

const BATTERY: &str = "sys/class/power_supply/qcom_qg/uevent";

/// Turns the ever growing counters of /proc/stat into a percentage.
#[derive(Default)]
pub struct Cpu {
    last: Option<(u64, u64)>,
}

impl Cpu {
    pub fn update(&mut self, stat: &str) -> Option<f32> {
        // user nice system idle iowait irq softirq steal; guest time is already in user
        let ticks: Vec<u64> = stat
            .lines()
            .find_map(|l| l.strip_prefix("cpu "))?
            .split_whitespace()
            .take(8)
            .filter_map(|v| v.parse().ok())
            .collect();
        let total: u64 = ticks.iter().sum();
        let busy = total - ticks.get(3)? - ticks.get(4)?;
        let (old_total, old_busy) = self.last.replace((total, busy))?;
        let passed = total.checked_sub(old_total).filter(|t| *t > 0)?;
        Some(busy.saturating_sub(old_busy) as f32 * 100.0 / passed as f32)
    }
}

fn supply_value(uevent: &str, key: &str) -> Option<i64> {
    uevent.lines().find_map(|l| l.strip_prefix("POWER_SUPPLY_")?.strip_prefix(key)?.strip_prefix('=')?.parse().ok())
}

/// The momentary current. The chip also offers an "average", but it is only
/// refreshed every couple of minutes, so it lags behind a charger by that much.
pub fn current_ma(root: &Path) -> Option<i64> {
    Some(supply_value(&read(root, BATTERY), "CURRENT_NOW")? / 1000)
}

/// The last readings of the current, to smooth out the spikes.
#[derive(Default)]
pub struct Recent(VecDeque<i64>);

impl Recent {
    const SAMPLES: usize = 10;

    pub fn push(&mut self, value: i64) {
        if self.0.len() == Self::SAMPLES {
            self.0.pop_front();
        }
        self.0.push_back(value);
    }

    pub fn mean(&self) -> Option<i64> {
        (!self.0.is_empty()).then(|| self.0.iter().sum::<i64>() / self.0.len() as i64)
    }
}

fn limit(uevent: &str) -> Option<Limit> {
    let percent = supply_value(uevent, "CHARGE_CONTROL_END_THRESHOLD").filter(|p| *p < 100)?;
    // uevent carries only the current behaviour, unlike the sysfs file with its list
    let holding = uevent.lines().any(|l| l == "POWER_SUPPLY_CHARGE_BEHAVIOUR=inhibit-charge");
    Some(Limit { percent, holding })
}

fn battery(uevent: &str, smoothed_ma: Option<i64>) -> Option<Battery> {
    let value = |key| supply_value(uevent, key);
    Some(Battery {
        percent: value("CAPACITY")?,
        current_ma: match smoothed_ma {
            Some(ma) => ma,
            None => value("CURRENT_NOW")? / 1000,
        },
        volts: value("VOLTAGE_NOW")? as f32 / 1e6,
        capacity_mah: value("CHARGE_FULL").filter(|c| *c > 0).unwrap_or(0) as u32 / 1000,
        celsius: value("TEMP")? as f32 / 10.0,
        limit: limit(uevent),
    })
}

fn memory(meminfo: &str) -> Usage {
    let bytes = |key: &str| -> u64 {
        meminfo
            .lines()
            .find_map(|l| l.strip_prefix(key)?.strip_prefix(':')?.split_whitespace().next()?.parse::<u64>().ok())
            .unwrap_or(0)
            * 1024
    };
    let total = bytes("MemTotal");
    Usage { used: total.saturating_sub(bytes("MemAvailable")), total }
}

fn disk() -> Usage {
    match nix::sys::statvfs::statvfs("/") {
        Ok(s) => {
            let block = s.fragment_size() as u64;
            Usage {
                used: (s.blocks() as u64 - s.blocks_free() as u64) * block,
                total: s.blocks() as u64 * block,
            }
        }
        Err(_) => Usage::default(),
    }
}

fn addresses() -> Vec<Address> {
    let Ok(interfaces) = nix::ifaddrs::getifaddrs() else { return Vec::new() };
    interfaces
        .filter(|i| i.interface_name != "lo")
        .filter_map(|i| {
            let ip = i.address?.as_sockaddr_in()?.ip();
            Some(Address { interface: i.interface_name, ip: ip.to_string() })
        })
        .collect()
}

pub fn status(
    root: &Path,
    failed_units: Option<u32>,
    smoothed_ma: Option<i64>,
    cpu_percent: Option<f32>,
) -> Status {
    let first = |text: &str| text.split_whitespace().next().and_then(|v| v.parse::<f64>().ok()).unwrap_or(0.0);
    let loadavg = read(root, "proc/loadavg");
    let mut load = loadavg.split_whitespace().map(|v| v.parse().unwrap_or(0.0));
    Status {
        hostname: read(root, "proc/sys/kernel/hostname"),
        time: chrono::Local::now().format("%H:%M:%S").to_string(),
        uptime_seconds: first(&read(root, "proc/uptime")) as u64,
        load: std::array::from_fn(|_| load.next().unwrap_or(0.0)),
        cpu_percent,
        memory: memory(&read(root, "proc/meminfo")),
        disk: disk(),
        battery: battery(&read(root, BATTERY), smoothed_ma),
        addresses: addresses(),
        failed_units,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_a_fake_machine() {
        let root = std::env::temp_dir().join(format!("cp-test-{}", std::process::id()));
        for (path, text) in [
            ("proc/sys/kernel/hostname", "courbet\n"),
            ("proc/uptime", "8100.5 1.0\n"),
            ("proc/loadavg", "1.50 1.00 0.50 1/200 99\n"),
            ("proc/meminfo", "MemTotal: 1000 kB\nMemFree: 1 kB\nMemAvailable: 600 kB\n"),
            ("sys/class/power_supply/qcom_qg/uevent",
             "POWER_SUPPLY_CAPACITY=76\nPOWER_SUPPLY_CURRENT_AVG=-9000\nPOWER_SUPPLY_CURRENT_NOW=163000\nPOWER_SUPPLY_VOLTAGE_NOW=4100000\nPOWER_SUPPLY_CHARGE_FULL=4111000\nPOWER_SUPPLY_TEMP=276\n"),
        ] {
            let file = root.join(path);
            fs::create_dir_all(file.parent().unwrap()).unwrap();
            fs::write(file, text).unwrap();
        }
        let s = status(&root, Some(2), None, Some(12.5));
        fs::remove_dir_all(&root).unwrap();
        assert_eq!((s.hostname.as_str(), s.uptime_seconds, s.load), ("courbet", 8100, [1.5, 1.0, 0.5]));
        assert_eq!(s.memory, Usage { used: 400 * 1024, total: 1000 * 1024 });
        assert_eq!(s.battery, Some(Battery { percent: 76, current_ma: 163, volts: 4.1, capacity_mah: 4111, celsius: 27.6, limit: None }));
        assert_eq!(s.failed_units, Some(2));
        assert_eq!(s.cpu_percent, Some(12.5));
    }

    #[test]
    fn cpu_usage_is_the_busy_share_since_the_last_reading() {
        let mut cpu = Cpu::default();
        assert_eq!(cpu.update("cpu  100 0 100 800 0 0 0 0 0 0\ncpu0 1 2 3 4\n"), None);
        // 100 more ticks: 30 busy, 60 idle, 10 waiting for the disk
        assert_eq!(cpu.update("cpu  120 0 110 860 10 0 0 0 0 0\n"), Some(30.0));
        assert_eq!(cpu.update(""), None);
    }

    #[test]
    fn a_charge_limit_is_reported_with_whether_it_holds() {
        let uevent = "POWER_SUPPLY_CAPACITY=81\nPOWER_SUPPLY_CURRENT_NOW=0\nPOWER_SUPPLY_VOLTAGE_NOW=4190000\nPOWER_SUPPLY_TEMP=270\nPOWER_SUPPLY_CHARGE_CONTROL_END_THRESHOLD=80\n";
        let holding = |behaviour: &str| battery(&format!("{uevent}POWER_SUPPLY_CHARGE_BEHAVIOUR={behaviour}\n"), None).unwrap().limit;
        assert_eq!(holding("auto"), Some(Limit { percent: 80, holding: false }));
        assert_eq!(holding("inhibit-charge"), Some(Limit { percent: 80, holding: true }));
        let off = uevent.replace("THRESHOLD=80", "THRESHOLD=100");
        assert_eq!(battery(&off, None).unwrap().limit, None);
    }

    #[test]
    fn a_machine_without_a_battery_has_none() {
        assert_eq!(battery("", None), None);
    }

    #[test]
    fn the_current_is_averaged_over_the_last_readings() {
        let mut recent = Recent::default();
        assert_eq!(recent.mean(), None);
        recent.push(1000);
        (0..Recent::SAMPLES).for_each(|_| recent.push(-90));
        assert_eq!(recent.mean(), Some(-90));
    }
}
