//! Read the state of the machine. Paths are taken relative to `root` so tests can fake it.

use std::{fs, path::Path};

use protocol::{Address, Battery, Status, Usage};

fn read(root: &Path, path: &str) -> String {
    fs::read_to_string(root.join(path)).unwrap_or_default().trim().to_string()
}

fn battery(uevent: &str) -> Option<Battery> {
    let value = |key: &str| -> Option<i64> {
        uevent.lines().find_map(|l| l.strip_prefix("POWER_SUPPLY_")?.strip_prefix(key)?.strip_prefix('=')?.parse().ok())
    };
    Some(Battery {
        percent: value("CAPACITY")?,
        current_ma: value("CURRENT_AVG")? / 1000,
        celsius: value("TEMP")? as f32 / 10.0,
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

pub fn status(root: &Path, failed_units: Option<u32>) -> Status {
    let first = |text: &str| text.split_whitespace().next().and_then(|v| v.parse::<f64>().ok()).unwrap_or(0.0);
    let loadavg = read(root, "proc/loadavg");
    let mut load = loadavg.split_whitespace().map(|v| v.parse().unwrap_or(0.0));
    Status {
        hostname: read(root, "proc/sys/kernel/hostname"),
        time: chrono::Local::now().format("%H:%M:%S").to_string(),
        uptime_seconds: first(&read(root, "proc/uptime")) as u64,
        load: std::array::from_fn(|_| load.next().unwrap_or(0.0)),
        memory: memory(&read(root, "proc/meminfo")),
        disk: disk(),
        battery: battery(&read(root, "sys/class/power_supply/qcom_qg/uevent")),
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
             "POWER_SUPPLY_CAPACITY=76\nPOWER_SUPPLY_CURRENT_AVG=-74615\nPOWER_SUPPLY_TEMP=276\n"),
        ] {
            let file = root.join(path);
            fs::create_dir_all(file.parent().unwrap()).unwrap();
            fs::write(file, text).unwrap();
        }
        let s = status(&root, Some(2));
        fs::remove_dir_all(&root).unwrap();
        assert_eq!((s.hostname.as_str(), s.uptime_seconds, s.load), ("courbet", 8100, [1.5, 1.0, 0.5]));
        assert_eq!(s.memory, Usage { used: 400 * 1024, total: 1000 * 1024 });
        assert_eq!(s.battery, Some(Battery { percent: 76, current_ma: -74, celsius: 27.6 }));
        assert_eq!(s.failed_units, Some(2));
    }

    #[test]
    fn a_machine_without_a_battery_has_none() {
        assert_eq!(battery(""), None);
    }
}
