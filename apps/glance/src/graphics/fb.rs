//! Put a finished picture into the framebuffer, and keep the text console off it.

use std::{
    fs::{self, File, OpenOptions},
    io,
    os::{fd::AsRawFd, unix::fs::FileExt},
};

const SYSFS: &str = "/sys/class/graphics/fb0";
const KDSETMODE: libc::c_ulong = 0x4B3A;
const KD_TEXT: libc::c_int = 0;
const KD_GRAPHICS: libc::c_int = 1;

fn attribute(name: &str) -> io::Result<String> {
    Ok(fs::read_to_string(format!("{SYSFS}/{name}"))?.trim().to_string())
}

fn number(text: &str) -> io::Result<u32> {
    text.parse().map_err(|e| io::Error::other(format!("{text:?}: {e}")))
}

pub struct Framebuffer {
    device: File,
    pub width: u32,
    pub height: u32,
    rows: Vec<u8>,
    stride: usize,
}

impl Framebuffer {
    pub fn open() -> io::Result<Self> {
        let size = attribute("virtual_size")?;
        let (width, height) = size.split_once(',').ok_or_else(|| io::Error::other("odd virtual_size"))?;
        let (width, height) = (number(width)?, number(height)?);
        let bits = attribute("bits_per_pixel")?;
        if bits != "32" {
            return Err(io::Error::other(format!("framebuffer has {bits} bits per pixel, not 32")));
        }
        let stride = number(&attribute("stride")?)? as usize;
        let device = OpenOptions::new().write(true).open("/dev/fb0")?;
        Ok(Framebuffer { device, width, height, rows: vec![0; stride * height as usize], stride })
    }

    /// `pixels` are tightly packed rows of the screen's size.
    pub fn show(&mut self, pixels: &[u8]) -> io::Result<()> {
        pad(pixels, self.width as usize * 4, self.stride, &mut self.rows);
        self.device.write_all_at(&self.rows, 0)
    }
}

/// The hardware's rows are longer than what is visible of them.
fn pad(pixels: &[u8], visible: usize, stride: usize, rows: &mut [u8]) {
    for (row, source) in rows.chunks_exact_mut(stride).zip(pixels.chunks_exact(visible)) {
        row[..visible].copy_from_slice(source);
    }
}

/// While this exists the console does not draw; dropping it brings the text back.
pub struct Console(File);

impl Console {
    pub fn graphics() -> io::Result<Self> {
        let tty = OpenOptions::new().read(true).write(true).open("/dev/tty1")?;
        set_mode(&tty, KD_GRAPHICS)?;
        Ok(Console(tty))
    }
}

impl Drop for Console {
    fn drop(&mut self) {
        let _ = set_mode(&self.0, KD_TEXT);
    }
}

fn set_mode(tty: &File, mode: libc::c_int) -> io::Result<()> {
    // SAFETY: KDSETMODE takes the mode by value and the descriptor is open
    match unsafe { libc::ioctl(tty.as_raw_fd(), KDSETMODE as _, mode) } {
        0 => Ok(()),
        _ => Err(io::Error::last_os_error()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rows_are_padded_to_the_stride() {
        let mut rows = vec![0; 12];
        pad(&[1, 2, 3, 4, 5, 6, 7, 8], 4, 6, &mut rows);
        assert_eq!(rows, [1, 2, 3, 4, 0, 0, 5, 6, 7, 8, 0, 0]);
    }
}
