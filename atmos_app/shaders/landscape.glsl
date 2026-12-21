in vec2 uv;
out vec4 pixel;
uniform sampler2D photo;
uniform vec2 res;
uniform float t, wind, travel, opacity;

// Keep the hand-authored masks registered to the original 16:9 illustration.
vec2 plateUV() {
    float ratio = (res.x / res.y) * (9.0 / 16.0);
    return (uv - 0.5) * min(vec2(1.0), vec2(ratio, 1.0 / ratio)) + 0.5;
}
