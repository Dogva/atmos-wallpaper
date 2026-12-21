#version 330 core
//#include "landscape.glsl"
//#include "cape.glsl"
uniform bool show_water, show_clouds;

void main() {
    vec2 p = plateUV();
    vec3 rgb = cape(p, texture(photo, p).rgb, show_water, show_clouds);
    pixel = vec4(rgb, opacity);
}
