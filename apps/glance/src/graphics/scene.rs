//! Where everything goes on the 2400 x 1080 picture.

use protocol::Status;

use super::{
    gpu::Quad,
    text::{Atlas, Size},
};
use crate::render;

pub const BACKGROUND: [f32; 3] = [0.05, 0.06, 0.08];
const TEXT: [f32; 4] = [0.92, 0.94, 0.96, 1.0];
const DIM: [f32; 4] = [0.55, 0.60, 0.66, 1.0];
const TRACK: [f32; 4] = [0.15, 0.17, 0.21, 1.0];
const GOOD: [f32; 4] = [0.25, 0.78, 0.47, 1.0];
const WARN: [f32; 4] = [0.95, 0.70, 0.20, 1.0];
const BAD: [f32; 4] = [0.92, 0.30, 0.28, 1.0];

/// Room for the camera on the left.
const LEFT: f32 = 170.0;
const RIGHT: f32 = 2310.0;
const BAR_LEFT: f32 = LEFT + 220.0;
const BAR_WIDTH: f32 = 1180.0;
const BAR_HEIGHT: f32 = 44.0;

fn fill(x: f32, y: f32, width: f32, height: f32, color: [f32; 4]) -> Quad {
    Quad { rect: [x, y, width, height], uv: [0.0; 4], color }
}

struct Page<'a> {
    atlas: &'a Atlas,
    quads: Vec<Quad>,
}

impl Page<'_> {
    fn text(&mut self, text: &str, x: f32, y: f32, color: [f32; 4]) {
        self.atlas.write(&mut self.quads, text, [x, y], Size::Normal, color);
    }

    fn right(&mut self, text: &str, y: f32, size: Size, color: [f32; 4]) {
        let x = RIGHT - self.atlas.width_of(text, size);
        self.atlas.write(&mut self.quads, text, [x, y], size, color);
    }

    fn bar(&mut self, row: usize, label: &str, fraction: f32, color: [f32; 4], value: &str) {
        let y = 350.0 + row as f32 * 120.0;
        self.text(label, LEFT, y, DIM);
        self.quads.push(fill(BAR_LEFT, y, BAR_WIDTH, BAR_HEIGHT, TRACK));
        let filled = (BAR_WIDTH * fraction.clamp(0.0, 1.0)).round();
        if filled > 0.0 {
            self.quads.push(fill(BAR_LEFT, y, filled, BAR_HEIGHT, color));
        }
        self.text(value, BAR_LEFT + BAR_WIDTH + 40.0, y, TEXT);
    }
}

/// Colour for something that is worse the fuller it is.
fn load_color(fraction: f32) -> [f32; 4] {
    match fraction {
        f if f >= 0.9 => BAD,
        f if f >= 0.7 => WARN,
        _ => GOOD,
    }
}

fn charge_color(percent: i64) -> [f32; 4] {
    match percent {
        p if p <= 15 => BAD,
        p if p <= 35 => WARN,
        _ => GOOD,
    }
}

fn share(used: u64, total: u64) -> f32 {
    if total == 0 {
        0.0
    } else {
        used as f32 / total as f32
    }
}

pub fn problem(atlas: &Atlas, message: &str) -> Vec<Quad> {
    let mut page = Page { atlas, quads: Vec::new() };
    page.text(message, LEFT, 500.0, BAD);
    page.quads
}

pub fn status(atlas: &Atlas, status: &Status) -> Vec<Quad> {
    let mut page = Page { atlas, quads: Vec::new() };
    atlas.write(&mut page.quads, &status.hostname, [LEFT, 60.0], Size::Large, TEXT);
    page.right(&status.time, 60.0, Size::Large, TEXT);
    page.text(&format!("uptime {}", render::uptime(status.uptime_seconds)), LEFT, 200.0, DIM);
    for (row, a) in status.addresses.iter().take(2).enumerate() {
        page.right(&format!("{} {}", a.interface, a.ip), 200.0 + row as f32 * 60.0, Size::Normal, DIM);
    }

    match status.cpu_percent {
        Some(percent) => {
            let f = percent / 100.0;
            page.bar(0, "CPU", f, load_color(f), &format!("{percent:.0} %"));
        }
        None => page.bar(0, "CPU", 0.0, GOOD, "-"),
    }
    let ram = share(status.memory.used, status.memory.total);
    let value = format!("{} / {} MiB", status.memory.used >> 20, status.memory.total >> 20);
    page.bar(1, "RAM", ram, load_color(ram), &value);
    let disk = share(status.disk.used, status.disk.total);
    let value = format!("{:.1} / {:.1} GiB", render::gib(status.disk.used), render::gib(status.disk.total));
    page.bar(2, "DISK", disk, load_color(disk), &value);

    if let Some(b) = &status.battery {
        let value = format!("{} %  {}", b.percent, render::state(b));
        page.bar(3, "BATT", b.percent as f32 / 100.0, charge_color(b.percent), &value);
        let mut details = format!("{}  {:.1} C", render::power(b), b.celsius);
        if let Some(rate) = render::rate(b) {
            details.push_str("  ");
            details.push_str(&rate);
        }
        page.text(&details, LEFT, 850.0, DIM);
    }
    let [one, five, fifteen] = status.load;
    page.text(&format!("load {one:.2} {five:.2} {fifteen:.2}"), LEFT, 950.0, DIM);
    if let Some(n) = status.failed_units {
        page.right(&format!("failed units: {n}"), 950.0, Size::Normal, if n > 0 { BAD } else { DIM });
    }
    page.quads
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use protocol::{Address, Battery, Limit, Usage};

    pub fn sample() -> Status {
        Status {
            hostname: "courbet".into(),
            time: "14:32:07".into(),
            uptime_seconds: 11545,
            load: [0.12, 0.08, 0.05],
            cpu_percent: Some(25.0),
            memory: Usage { used: 612 << 20, total: 5475 << 20 },
            disk: Usage { used: 38 << 30, total: 105 << 30 },
            battery: Some(Battery { percent: 74, current_ma: 159, volts: 4.16, capacity_mah: 4111, celsius: 29.2, limit: None }),
            addresses: vec![Address { interface: "wlan0".into(), ip: "192.0.2.5".into() }],
            failed_units: Some(0),
        }
    }

    fn widths(quads: &[Quad], color: [f32; 4]) -> Vec<f32> {
        quads.iter().filter(|q| q.color == color && q.uv[2] == 0.0).map(|q| q.rect[2]).collect()
    }

    #[test]
    fn bars_are_as_long_as_the_share_they_show() {
        let atlas = Atlas::load().unwrap();
        let quads = status(&atlas, &sample());
        assert_eq!(widths(&quads, TRACK), [BAR_WIDTH; 4]);
        // cpu 25 %, ram 11 %, disk 36 %, battery 74 %
        assert_eq!(widths(&quads, GOOD), [295.0, 132.0, 427.0, 873.0]);
    }

    #[test]
    fn everything_stays_on_the_screen_and_right_of_the_camera() {
        let atlas = Atlas::load().unwrap();
        let mut full = sample();
        full.uptime_seconds = 999 * 86400;
        full.battery = Some(Battery { percent: 100, current_ma: -2000, volts: 4.4, capacity_mah: 4111, celsius: 45.5, limit: None });
        full.disk = Usage { used: 999 << 30, total: 999 << 30 };
        for q in status(&atlas, &full) {
            let [x, y, w, h] = q.rect;
            assert!(x >= LEFT - 10.0 && y >= 0.0 && x + w <= 2400.0 && y + h <= 1080.0, "{q:?}");
        }
        // the longest wording: holding at the limit while the phone outdraws the charger
        let b = full.battery.as_mut().unwrap();
        b.limit = Some(Limit { percent: 80, holding: true });
        for q in status(&atlas, &full) {
            let [x, y, w, h] = q.rect;
            assert!(x + w <= 2400.0 && y + h <= 1080.0, "{x} {y} {w} {h}");
        }
    }
}
