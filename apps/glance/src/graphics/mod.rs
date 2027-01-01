//! The status drawn by the GPU.

mod fb;
mod gpu;
mod scene;
mod text;

use protocol::Status;

pub struct Graphics {
    atlas: text::Atlas,
    gpu: gpu::Gpu,
    screen: fb::Framebuffer,
    _console: fb::Console,
}

impl Graphics {
    pub fn open() -> Result<Self, String> {
        let atlas = text::Atlas::load()?;
        let screen = fb::Framebuffer::open().map_err(|e| format!("framebuffer: {e}"))?;
        // the panel is upright, the picture is read sideways
        let sideways = screen.height > screen.width;
        let gpu = gpu::Gpu::new((screen.width, screen.height), sideways, &atlas, false)?;
        let console = fb::Console::graphics().map_err(|e| format!("console: {e}"))?;
        Ok(Graphics { atlas, gpu, screen, _console: console })
    }

    pub fn gpu_name(&self) -> &str {
        &self.gpu.name
    }

    pub fn draw(&mut self, status: Result<&Status, &str>) -> Result<(), String> {
        let quads = match status {
            Ok(status) => scene::status(&self.atlas, status),
            Err(message) => scene::problem(&self.atlas, message),
        };
        let pixels = self.gpu.render(&quads, scene::BACKGROUND)?;
        self.screen.show(pixels).map_err(|e| format!("framebuffer: {e}"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{env, fs, io::Write};

    /// Renders the sample screen into a PPM file, to look at it on any machine with Vulkan:
    /// `SNAPSHOT=/tmp/glance.ppm cargo test -p glance snapshot -- --ignored`
    #[test]
    #[ignore = "needs Vulkan"]
    fn snapshot() {
        let (width, height) = (2400, 1080);
        let atlas = text::Atlas::load().unwrap();
        // drawn sideways, as on the phone, then turned back to look at
        let mut gpu = gpu::Gpu::new((height, width), true, &atlas, true).unwrap();
        println!("drawn by {}", gpu.name);
        let quads = scene::status(&atlas, &scene::tests::sample());
        let pixels = gpu.render(&quads, scene::BACKGROUND).unwrap();
        let mut out = format!("P6\n{width} {height}\n255\n").into_bytes();
        for y in 0..height {
            for x in 0..width {
                let i = ((x * height + (height - 1 - y)) * 4) as usize;
                out.write_all(&[pixels[i + 2], pixels[i + 1], pixels[i]]).unwrap();
            }
        }
        fs::write(env::var("SNAPSHOT").expect("SNAPSHOT=file.ppm"), out).unwrap();
    }
}
