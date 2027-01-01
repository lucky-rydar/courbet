//! The screen and the power button.

use std::{fs, io, io::Read, path::PathBuf, thread, time::Duration};

use tokio::sync::mpsc;

const KEY_NAME: &str = "pm8941_pwrkey";
const EV_KEY: u16 = 1;
const KEY_POWER: u16 = 116;
/// Backlight level while the screen is on; this panel goes up to 2047.
const BRIGHTNESS: u32 = 400;

/// One Linux input_event on a 64-bit machine: 16 bytes of time, type, code, value.
pub fn is_power_press(event: &[u8; 24]) -> bool {
    let kind = u16::from_ne_bytes([event[16], event[17]]);
    let code = u16::from_ne_bytes([event[18], event[19]]);
    let value = i32::from_ne_bytes([event[20], event[21], event[22], event[23]]);
    kind == EV_KEY && code == KEY_POWER && value == 1
}

fn key_device() -> io::Result<PathBuf> {
    for entry in fs::read_dir("/sys/class/input")? {
        let entry = entry?;
        let name = entry.file_name().to_string_lossy().into_owned();
        if name.starts_with("event")
            && fs::read_to_string(entry.path().join("device/name")).is_ok_and(|n| n.trim() == KEY_NAME)
        {
            return Ok(PathBuf::from("/dev/input").join(name));
        }
    }
    Err(io::Error::other(format!("no input device named {KEY_NAME}")))
}

/// One message per press of the power button.
pub fn power_button() -> io::Result<mpsc::Receiver<()>> {
    let mut file = fs::File::open(key_device()?)?;
    let (sender, receiver) = mpsc::channel(4);
    thread::spawn(move || {
        let mut event = [0u8; 24];
        while file.read_exact(&mut event).is_ok() {
            if is_power_press(&event) && sender.blocking_send(()).is_err() {
                break;
            }
        }
    });
    Ok(receiver)
}

pub struct Screen {
    backlight: PathBuf,
    brightness: u32,
}

impl Screen {
    pub fn open() -> io::Result<Self> {
        let backlight = fs::read_dir("/sys/class/backlight")?
            .next()
            .ok_or_else(|| io::Error::other("no backlight"))??
            .path();
        let max: u32 = fs::read_to_string(backlight.join("max_brightness"))?
            .trim()
            .parse()
            .map_err(io::Error::other)?;
        // Powering the panel off and on once brings it to life. Doing it later does
        // not work with this display driver, so afterwards only the backlight changes.
        for state in ["0", "4", "0"] {
            let _ = fs::write("/sys/class/graphics/fb0/blank", state);
            thread::sleep(Duration::from_secs(1));
        }
        // keep kernel messages off the screen
        let _ = fs::write("/proc/sys/kernel/printk", "1");
        let screen = Screen { backlight, brightness: BRIGHTNESS.min(max) };
        screen.write("\x1b[?25l")?; // no cursor
        Ok(screen)
    }

    pub fn write(&self, text: &str) -> io::Result<()> {
        fs::write("/dev/tty1", text)
    }

    pub fn light(&self, on: bool) -> io::Result<()> {
        let level = if on { self.brightness } else { 0 };
        fs::write(self.backlight.join("brightness"), level.to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_a_press_of_power_counts() {
        let event = |kind: u16, code: u16, value: i32| {
            let mut e = [0u8; 24];
            e[16..18].copy_from_slice(&kind.to_ne_bytes());
            e[18..20].copy_from_slice(&code.to_ne_bytes());
            e[20..24].copy_from_slice(&value.to_ne_bytes());
            e
        };
        assert!(is_power_press(&event(1, 116, 1)));
        assert!(!is_power_press(&event(1, 116, 0))); // release
        assert!(!is_power_press(&event(1, 114, 1))); // another key
        assert!(!is_power_press(&event(0, 0, 0))); // sync
    }
}
