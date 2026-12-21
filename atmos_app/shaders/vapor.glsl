// A single lattice fetch gives density and its spatial derivative. The slope
// shades the sunward edge of each cloud without marching a second light ray.
vec3 vaporNoise(vec2 p) {
    uvec2 q = uvec2(ivec2(floor(p)));
    uvec4 h = q.x * 1597334677u + q.y * 3812015801u
            + uvec4(0u,1597334677u,3812015801u,1114383182u);
    h = (h ^ (h >> 16)) * 2246822519u;
    h = (h ^ (h >> 13)) * 3266489917u;
    vec4 v = vec4(h ^ (h >> 16)) * (1.0 / 4294967296.0);
    vec2 f = fract(p), a = f*f*(3.0-2.0*f);
    vec2 x = mix(v.xz,v.yw,a.x);
    vec2 slope = vec2(mix(v.y-v.x,v.w-v.z,a.y),x.y-x.x);
    return vec3(mix(x.x,x.y,a.y),6.0*f*(1.0-f)*slope);
}

// Wind carries the broad bank, with shear at shorter wavelengths and slow
// overturning in the eddies.
vec2 vaporField(vec2 p, float clock, float shear) {
    const mat2 turn = mat2(0.8,0.6,-0.6,0.8);
    vec2 curl = vec2(vaporNoise(0.73*p + vec2(0.0,clock)).x,
                     vaporNoise(0.94*p + vec2(38.1,-clock)).x) - 0.5;
    // Short eddies break up broad, smooth streamlines at their edges.
    p += 0.76*shear*curl;
    p.y += 0.19*shear*(vaporNoise(p*3.7 + vec2(clock,11.0)).x - 0.5);
    float density = 0.0, lightSlope = 0.0, weight = 0.44;
    vec2 sun = vec2(0.47,0.88);
    for (int i=0; i<5; i++) {
        vec3 tap = vaporNoise(p);
        density += weight*tap.x;
        lightSlope += weight*dot(tap.yz,sun);
        weight *= 0.59;
        p = turn*p*2.06 + vec2(5.37,13.55+clock*0.87);
        sun = turn*sun;
    }
    return vec2(density,lightSlope);
}
