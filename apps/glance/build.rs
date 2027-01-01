//! Compile the shader to SPIR-V on the build machine, so the phone needs no compiler.

use std::{env, fs, path::PathBuf};

use naga::{
    back::spv,
    valid::{Capabilities, ValidationFlags, Validator},
};

fn main() {
    println!("cargo:rerun-if-changed=src/graphics/quad.wgsl");
    let source = fs::read_to_string("src/graphics/quad.wgsl").expect("read the shader");
    let module = naga::front::wgsl::parse_str(&source).unwrap_or_else(|e| panic!("{}", e.emit_to_string(&source)));
    let info = Validator::new(ValidationFlags::all(), Capabilities::all())
        .validate(&module)
        .expect("validate the shader");
    // no flags: coordinates are written as Vulkan means them, y pointing down
    let options = spv::Options {
        lang_version: (1, 0),
        flags: spv::WriterFlags::empty(),
        ..spv::Options::default()
    };
    let words = spv::write_vec(&module, &info, &options, None).expect("write SPIR-V");
    let bytes: Vec<u8> = words.iter().flat_map(|w| w.to_le_bytes()).collect();
    let out = PathBuf::from(env::var("OUT_DIR").unwrap()).join("quad.spv");
    fs::write(out, bytes).expect("write the shader");
}
