// Last Train. All landmarks are in the 1672 x 941 station illustration.
// One power signal per fixture drives its direct light and every reflected path.
const vec2 stFrame = vec2(1672.0, 941.0);
const vec3 stAmber = vec3(1.0, 0.52, 0.16);
const vec3 stAqua = vec3(0.23, 0.89, 1.0);

vec3 stPhoto(vec2 p) {
    return textureLod(photo, clamp(p / stFrame, vec2(0.001), vec2(0.999)),
                      max(0.0, log2(stFrame.y / res.y))).rgb;
}

vec3 stHash(vec3 q) {
    q = fract(q * vec3(0.1031, 0.1030, 0.0973));
    q += dot(q, q.yxz + 33.33);
    return fract((q.xxy + q.yxx) * q.zyx);
}

float stNoise(float x) {
    float s = floor(x);
    return mix(stHash(vec3(s)).x, stHash(vec3(s + 1.0)).x,
               smoothstep(0.0, 1.0, fract(x))) * 2.0 - 1.0;
}

float stFalloff(vec2 d) {
    return exp2(-dot(d, d));
}

vec4 stPower() {
    // Shared line voltage, slow warm-up drift and a worn ballast on the left.
    // Short brownouts occur at a different time and depth in each interval.
    float line = 0.045 * stNoise(0.82 * t) + 0.017 * stNoise(4.1 * t + 21.0);
    vec3 event = stHash(vec3(floor(t / 8.3), 6.0, 3.0));
    float elapsed = mod(t, 8.3) - 1.1 - 5.2 * event.x;
    float sag = (0.36 + 0.25 * event.y) *
                smoothstep(-0.16, 0.02, elapsed) *
                (1.0 - smoothstep(0.09, 0.59 + 0.38 * event.z, elapsed));
    return vec4(0.155 * stNoise(t * 1.19 + 32.0) + 0.033 * stNoise(t * 3.9),
                0.057 * stNoise(t * 2.9 + 76.0) - sag,
                0.068 * stNoise(t * 1.43 + 105.0),
                0.133 * stNoise(t * 0.53 - 8.0)) + line;
}

// Angular deflection about a stem, with a faster response at the leaf tips.
vec2 stBranch(vec2 p, vec2 root, float phase, float scale) {
    vec2 arm = p - root;
    float force = wind + 0.44 * sin(2.16 * t + phase - 0.32 * travel)
                       + 0.21 * sin(3.71 * t - phase * 0.7 + 0.17 * travel);
    float angle = scale * force;
    float c = cos(angle), s = sin(angle);
    vec2 q = mat2(c, s, -s, c) * arm;
    float flutter = sin(5.3 * t - p.x * 0.054 + phase) *
                    sin(2.7 * t + p.y * 0.026);
    q += scale * vec2(-arm.y, arm.x) * flutter * 0.19;
    return q - arm;
}

vec3 stLeaves(vec2 p, vec3 original) {
    vec2 shift = vec2(0.0);
    float weight = 0.0;
    if (p.x < 602.0 && p.y < 213.0) {
        // Three overhanging branches against sky. Blend joints in the gaps.
        vec2 a = stBranch(p, vec2(4.0, 21.0), 0.1, 0.072);
        vec2 b = stBranch(p, vec2(156.0, -9.0), 1.4, 0.057);
        vec2 c = stBranch(p, vec2(411.0, -6.0), 2.8, 0.061);
        shift = mix(mix(a, b, smoothstep(188.0, 214.0, p.x)), c,
                    smoothstep(354.0, 380.0, p.x));
        weight = smoothstep(0.0, 44.0, p.y);
        // Feather in clear sky, never on individual fine leaf edges. The top
        // wire runs beneath these branches and must stay completely still.
        float extent = 201.0 - 58.0 * smoothstep(188.0, 215.0, p.x)
                             - 37.0 * smoothstep(353.0, 380.0, p.x);
        weight *= 1.0 - smoothstep(extent - 12.0, extent, p.y);
        weight *= 1.0 - smoothstep(580.0, 601.0, p.x);
    } else if (p.x > 1300.0 && p.y < 187.0) {
        // Golden leaf clusters over the roof; keep the roof ridge fixed.
        weight = smoothstep(1300.0, 1360.0, p.x) * smoothstep(18.0, 96.0, p.y)
               * (1.0 - smoothstep(155.0, 171.0, p.y + 0.101 * (p.x - 1300.0)));
        shift = stBranch(p, vec2(1583.0, 0.0), 4.9, -0.036);
    } else if (p.x < 520.0 && p.y >= 680.0) {
        // Hydrangeas and grass grow toward the track from the bottom left.
        float contour = 707.0 + 0.16 * p.x + 105.0 * smoothstep(182.0, 269.0, p.x);
        weight = smoothstep(contour - 9.0, contour + 35.0, p.y)
               * (1.0 - smoothstep(389.0, 515.0, p.x));
        shift = stBranch(p, vec2(125.0, 955.0), 0.64, -0.043);
    } else if (p.x < 852.0 && p.y > 170.0 && p.y < 575.0) {
        // Layered treetops. Exclude power lines, lamp, fence and masonry.
        float crown = smoothstep(282.0, 333.0, p.y)
                    * (1.0 - smoothstep(390.0, 430.0, p.y));
        float edge = 509.0 - 0.54 * (p.x - 511.0);
        float wood = smoothstep(edge - 75.0, edge, p.y)
                   * (1.0 - smoothstep(448.0, 468.0, p.y))
                   * (1.0 - smoothstep(787.0, 812.0, p.x));
        float grass = smoothstep(498.0, 550.0, p.y)
                    * (1.0 - smoothstep(548.0, 575.0, p.y))
                    * smoothstep(120.0, 157.0, abs(p.x - 116.0))
                    * (1.0 - smoothstep(480.0, 519.0, p.x));
        weight = max(max(crown, wood), grass) * (1.0 - smoothstep(811.0, 851.0, p.x));
        float bend = wind + 0.48 * sin(2.2 * t - p.x * 0.031)
                          + 0.21 * sin(4.2 * t - p.x * 0.054 + p.y * 0.042);
        shift = vec2(-bend, 0.31 * bend * sin(p.x * 0.057)) *
                (1.45 + 2.7 * wood + 2.9 * grass);
    }
    if (weight <= 0.0) return original;
    return stPhoto(p + shift * weight);
}

// Slopes from damped capillary waves. Each cell has a new impact location and
// timing per event. A wave dies before its front leaves the 3x3 neighbourhood.
vec2 stSlopes(vec2 plane) {
    vec2 id = floor(plane), local = fract(plane);
    vec2 slope = vec2(0.0);
    // Match the crest width to the projected pixel footprint on small displays.
    float bandwidth = mix(0.61, 1.0, smoothstep(270.0, 900.0, res.y));
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec2 cell = vec2(float(i), float(j));
            vec2 k = id + cell;
            float cycle = t * 0.76 + stHash(vec3(k, 38.0)).z;
            vec3 event = stHash(vec3(k, floor(cycle)));
            float age = fract(cycle) * 1.34;
            vec2 d = local - cell - event.xy;
            float r = length(d);
            float dist = (r - 0.73 * age) * bandwidth;
            if (age < 1.0 && dist < 0.13 && dist > -0.46) {
                float envelope = (1.0 - smoothstep(0.04, 1.0, age))
                               * smoothstep(0.0, 0.08, age)
                               * exp2(-abs(dist) * 7.0)
                               * (1.0 - smoothstep(0.0, 0.13, dist));
                slope += (d / max(r, 0.008)) * envelope * (0.45 + 0.75 * event.z)
                       * cos(dist * 29.0);
            }
        }
    }
    slope += 0.042 * sin(plane * vec2(6.7, 3.2) + plane.yx * 2.1 - travel * 2.4 + t * 1.7);
    return slope;
}

// Lamp, left and right fluorescents, and vending machine, in optical order.
vec4 stLanes(float x, bool platform) {
    vec4 dx = x - vec4(platform ? 812.0 : 836.0, 1180.0, 1432.0, 1550.0);
    vec4 width = vec4(51.0, 69.0, 59.0, 38.0);
    return exp2(-dx * dx / (width * width));
}

vec3 stWet(vec2 p, vec3 base, vec4 power, bool puddles, bool platform, float wet) {
    vec2 slope = vec2(0.0);
    if (puddles && wet > 0.001) {
        // Perspective projection makes the wavefronts narrower toward the rails.
        float depth = max(0.5, (p.y - 458.0) / 385.0);
        // Break up the pavement reflection with wind-driven capillary waves
        // where individual rings would be smaller than a pixel.
        if (platform) {
            vec2 q = p * vec2(0.047, 0.76);
            slope = wet * (0.13 * sin(q + 0.89 * sin(1.6 * q.yx + t) - 2.3 * travel)
                         + 0.08 * cos(1.63 * q.yx + q + 2.8 * t));
        } else {
            vec2 plane = vec2(p.x - 836.0, -1800.0) / (96.0 * depth);
            slope = stSlopes(plane) * wet;
        }
        vec2 offset = slope * vec2(24.0, 13.0) * depth;
        vec3 ray = stPhoto(p + offset);
        base = mix(base, ray, 0.86 * wet);
    }
    vec4 lanes = stLanes(p.x + 17.0 * slope.x, platform);
    float amber = lanes.x + lanes.y + lanes.z;
    float energy = dot(lanes, power) * (platform ? wet : smoothstep(742.0, 779.0, p.y));
    float reflection = smoothstep(0.035, 0.39, max(base.r, base.g));
    base *= 1.0 + energy * (0.15 + 0.85 * reflection);
    // Wave crests catch the sky between the warmer reflected fixtures.
    vec3 light = mix(vec3(0.32, 0.54, 0.92), stAmber, min(1.0, amber));
    light = mix(light, stAqua, lanes.w);
    float highlight = max(0.0, 1.08 * slope.y - 0.32 * slope.x) + 0.18 * abs(slope.x);
    base *= 1.0 - 0.32 * max(0.0, -slope.y);
    base += light * (1.0 + energy) * (0.46 + 0.32 * (amber + lanes.w)) * highlight;
    return base;
}

vec3 station(vec2 uv, vec3 base, bool lights, bool foliage, bool puddles) {
    vec2 p = uv * stFrame;
    if (foliage) base = stLeaves(p, base);
    if (!lights && !puddles) return base;
    vec4 power = lights ? stPower() : vec4(0.0);
    if (p.y > 742.0) {
        float y = p.y - 739.0 - p.x * 0.052;
        float wet = smoothstep(1.0, 15.0, y) * (1.0 - smoothstep(49.0, 76.0, y));
        float leftBank = 190.0 + 124.0 * smoothstep(760.0, 823.0, p.y);
        wet *= smoothstep(leftBank, leftBank + 23.0, p.x);
        wet *= 1.0 - smoothstep(1588.0, 1647.0, p.x);
        base = stWet(p, base, power, puddles, false, wet);
    } else if (p.y > 564.0 && p.y < 634.0) {
        float top = 581.0 - p.x * 0.014;
        float bottom = 591.0 + p.x * 0.019;
        float wet = smoothstep(top, top + 6.0, p.y) *
                    (1.0 - smoothstep(bottom - 7.0, bottom, p.y));
        wet *= 1.0 - smoothstep(1595.0, 1610.0, p.x);
        base = stWet(p, base, power, puddles, true, wet);
    } else if (lights && p.y > 634.0) {
        // Only the warm rail edges pick up the lights above.
        base *= 1.0 + dot(power, stLanes(p.x, false)) * smoothstep(0.08, 0.32, base.r - base.b);
    } else if (lights && p.x > 548.0) {
        vec2 pole = p - vec2(836.0, 223.0);
        vec2 left = p - vec2(1179.0, 326.0);
        vec2 right = p - vec2(1430.0, 315.0);
        vec2 vendor = p - vec2(1550.0, 417.0);
        vec4 local = vec4(stFalloff(pole / vec2(91.0, 144.0)),
                          stFalloff(left / vec2(127.0, 138.0)),
                          stFalloff(right / vec2(124.0, 138.0)),
                          stFalloff(vendor / vec2(51.0, 75.0)));
        float warm = max(smoothstep(0.02, 0.23, base.r - base.b),
                         smoothstep(0.68, 0.92, min(base.r, base.g)));
        float cool = smoothstep(0.08, 0.33, base.g - base.r);
        float spill = dot(local.xyz, power.xyz);
        base *= 1.0 + spill * warm + power.w * local.w * cool;
        float lamp = stFalloff(pole / vec2(55.0, 49.0));
        float tubeA = stFalloff(left / vec2(86.0, 26.0));
        float tubeB = stFalloff(right / vec2(90.0, 26.0));
        vec3 emission = max(vec3(0.0), vec3(0.145, 0.075, 0.075) + power.xyz * 0.28);
        base += stAmber * dot(emission, vec3(lamp, tubeA, tubeB));
        base += stAqua * (0.058 + 0.18 * power.w) * local.w;
    }
    return clamp(base, 0.0, 1.0);
}
