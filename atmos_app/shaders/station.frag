#version 330 core
//#include "landscape.glsl"
//#include "vapor.glsl"
//#include "station.glsl"
uniform bool show_clouds, show_mist, show_lights, show_foliage, show_puddles, show_rain;

// Project two depths of rain. The displacement is the integral of wind,
// so each streak points along the actual flight path of its drop.
float rainfall(vec2 p, vec2 pitch, float fall, float depth) {
    vec2 field = p - vec2(0.23 * travel, t) * fall;
    vec2 cell = floor(field / pitch);
    vec3 r = stHash(vec3(cell, depth));
    vec2 d = field - (cell + 0.22 + 0.56 * r.xy) * pitch;
    float lengthPx = pitch.y * (0.13 + 0.24 * r.z);
    float along = d.y / lengthPx + 0.5;
    if (along <= 0.0 || along >= 1.0) return 0.0;
    float width = max(0.54 * depth, 0.52 * stFrame.y / res.y);
    float offset = (d.x - d.y * (0.23 * wind + 0.018 * (r.y - 0.5))) / width;
    return exp2(-offset * offset) * along * (1.0 - smoothstep(0.84, 1.0, along))
         * (0.18 + r.z) * depth / width;
}

vec3 rainLight(vec2 p, vec3 rgb) {
    float drops = rainfall(p, vec2(47.0, 72.0), 640.0, 0.67)
                + rainfall(p, vec2(89.0, 129.0), 1050.0, 1.21);
    if (drops < 0.001) return rgb;
    vec4 gain = show_lights ? 1.0 + stPower() : vec4(1.0);
    vec4 cones = vec4(stFalloff((p - vec2(836, 277)) / vec2(78, 153)),
                      stFalloff((p - vec2(1179, 375)) / vec2(115, 129)),
                      stFalloff((p - vec2(1430, 363)) / vec2(115, 129)),
                      stFalloff((p - vec2(1550, 417)) / vec2(67, 111)));
    vec3 light = vec3(0.46, 0.64, 0.87) + stAmber * dot(cones.xyz, gain.xyz) + stAqua * cones.w * gain.w;
    return rgb + (1.0 - rgb) * light * drops * 0.32;
}

void main() {
    vec2 p = plateUV();
    vec3 rgb = station(p, texture(photo, p).rgb, show_lights, show_foliage, show_puddles);
    if (show_clouds || show_mist) rgb = stWeather(p * stFrame, rgb, show_clouds, show_mist);
    if (show_rain) rgb = rainLight(p * stFrame, rgb);
    pixel = vec4(rgb, opacity);
}
