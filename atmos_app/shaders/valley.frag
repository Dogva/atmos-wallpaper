#version 330 core
//#include "landscape.glsl"
//#include "vapor.glsl"
//#include "valley.glsl"
uniform bool show_clouds, show_mist;

void main() {
    vec2 p = plateUV();
    vec3 rgb = valley(p, texture(photo, p).rgb, show_clouds, show_mist);
    pixel = vec4(rgb, opacity);
}
