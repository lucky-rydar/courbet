// Everything on the screen is a rectangle: either filled with a colour or
// shaped by a glyph from the atlas.

@group(0) @binding(0) var atlas: texture_2d<f32>;

struct Quad {
    @location(0) rect: vec4<f32>,   // x, y, width, height on the screen as it is read
    @location(1) uv: vec4<f32>,     // the same in the atlas; width 0 for a plain fill
    @location(2) color: vec4<f32>,
    @location(3) screen: vec4<f32>, // width, height, 1 if the panel is mounted sideways
}

struct Pixel {
    @builtin(position) position: vec4<f32>,
    @location(0) uv: vec2<f32>,
    @location(1) color: vec4<f32>,
    @location(2) textured: f32,
}

@vertex
fn vertex(@builtin(vertex_index) index: u32, quad: Quad) -> Pixel {
    var corners = array<vec2<f32>, 6>(
        vec2(0.0, 0.0), vec2(1.0, 0.0), vec2(0.0, 1.0),
        vec2(0.0, 1.0), vec2(1.0, 0.0), vec2(1.0, 1.0),
    );
    let corner = corners[index];
    let at = (quad.rect.xy + corner * quad.rect.zw) / quad.screen.xy;
    var target_at = at;
    if quad.screen.z > 0.5 {
        target_at = vec2(1.0 - at.y, at.x); // turn a quarter clockwise
    }
    var out: Pixel;
    out.position = vec4(target_at * 2.0 - 1.0, 0.0, 1.0);
    out.uv = quad.uv.xy + corner * quad.uv.zw;
    out.color = quad.color;
    out.textured = quad.uv.z;
    return out;
}

@fragment
fn fragment(pixel: Pixel) -> @location(0) vec4<f32> {
    var alpha = pixel.color.a;
    if pixel.textured > 0.0 {
        alpha *= textureLoad(atlas, vec2<i32>(floor(pixel.uv)), 0).r;
    }
    return vec4(pixel.color.rgb, alpha);
}
