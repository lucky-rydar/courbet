//! A monospaced font turned into one image of glyphs, prepared once at start.

use std::{fs, ops::RangeInclusive};

use super::gpu::Quad;

pub const FONT: &str = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf";
const CHARACTERS: RangeInclusive<char> = ' '..='~';
const WIDTH: u32 = 1024;

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Size {
    Normal,
    Large,
}

impl Size {
    const ALL: [Size; 2] = [Size::Normal, Size::Large];

    fn pixels(self) -> f32 {
        match self {
            Size::Normal => 48.0,
            Size::Large => 84.0,
        }
    }
}

#[derive(Default, Clone, Copy)]
struct Glyph {
    uv: [f32; 4],
    left: i32,
    /// Top of the bitmap relative to the baseline, negative being above it.
    top: i32,
}

struct Face {
    glyphs: Vec<Glyph>,
    advance: f32,
    ascent: f32,
}

pub struct Atlas {
    pub width: u32,
    pub height: u32,
    pub pixels: Vec<u8>,
    faces: Vec<Face>,
}

impl Atlas {
    pub fn load() -> Result<Self, String> {
        let bytes = fs::read(FONT).map_err(|e| format!("{FONT}: {e}"))?;
        let font = fontdue::Font::from_bytes(bytes, fontdue::FontSettings::default())?;
        let mut pixels = Vec::new();
        let (mut x, mut y, mut row) = (0u32, 0u32, 0u32);
        let faces = Size::ALL
            .iter()
            .map(|size| {
                let glyphs = CHARACTERS
                    .map(|c| {
                        let (metrics, bitmap) = font.rasterize(c, size.pixels());
                        let (w, h) = (metrics.width as u32, metrics.height as u32);
                        if x + w > WIDTH {
                            (x, y, row) = (0, y + row + 1, 0);
                        }
                        row = row.max(h);
                        pixels.resize((WIDTH * (y + row)) as usize, 0);
                        for (line, source) in bitmap.chunks(w.max(1) as usize).take(h as usize).enumerate() {
                            let start = ((y + line as u32) * WIDTH + x) as usize;
                            pixels[start..start + source.len()].copy_from_slice(source);
                        }
                        let glyph = Glyph {
                            uv: [x as f32, y as f32, w as f32, h as f32],
                            left: metrics.xmin,
                            top: -(metrics.ymin + metrics.height as i32),
                        };
                        x += w + 1;
                        glyph
                    })
                    .collect();
                let line = font.horizontal_line_metrics(size.pixels());
                Face {
                    glyphs,
                    advance: font.metrics('0', size.pixels()).advance_width.round(),
                    ascent: line.map_or(size.pixels(), |l| l.ascent).round(),
                }
            })
            .collect();
        let height = (pixels.len() as u32 / WIDTH).max(1);
        Ok(Atlas { width: WIDTH, height, pixels, faces })
    }

    pub fn width_of(&self, text: &str, size: Size) -> f32 {
        text.chars().count() as f32 * self.faces[size as usize].advance
    }

    /// Append the glyphs of `text`, `at` being its top left corner.
    pub fn write(&self, quads: &mut Vec<Quad>, text: &str, at: [f32; 2], size: Size, color: [f32; 4]) {
        let face = &self.faces[size as usize];
        let baseline = at[1] + face.ascent;
        for (column, c) in text.chars().enumerate() {
            let c = if CHARACTERS.contains(&c) { c } else { '?' };
            let glyph = face.glyphs[c as usize - ' ' as usize];
            let [_, _, w, h] = glyph.uv;
            if w > 0.0 && h > 0.0 {
                let x = at[0] + column as f32 * face.advance + glyph.left as f32;
                quads.push(Quad { rect: [x, baseline + glyph.top as f32, w, h], uv: glyph.uv, color });
            }
        }
    }
}
