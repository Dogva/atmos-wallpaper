// Far Side: heights in the original 1672 x 941 painting, sampled every 32 px.
// Columns are the skyline, high pass, glacier and near ridge. Interpolating
// four depth boundaries keeps the vapor moving *between* bands of terrain.
const vec4 valleyRidges[54] = vec4[54](
    vec4(522,580,652,812), vec4(525,566,666,824), vec4(520,551,671,823), vec4(518,550,673,820),
    vec4(534,557,667,832), vec4(526,559,655,845), vec4(523,558,651,842), vec4(515,562,644,845),
    vec4(507,553,652,842), vec4(493,551,646,845), vec4(482,561,640,841), vec4(461,582,667,834),
    vec4(466,591,685,826), vec4(471,601,690,821), vec4(484,604,704,830), vec4(491,608,705,853),
    vec4(496,616,697,856), vec4(508,618,711,854), vec4(520,619,736,855), vec4(518,635,751,871),
    vec4(531,629,753,880), vec4(535,624,770,885), vec4(533,625,781,896), vec4(529,618,794,901),
    vec4(523,608,815,900), vec4(521,586,830,916), vec4(525,592,819,918), vec4(524,584,812,909),
    vec4(517,571,800,897), vec4(501,563,779,889), vec4(495,579,769,879), vec4(483,590,751,876),
    vec4(497,597,745,880), vec4(504,601,730,886), vec4(514,607,707,895), vec4(522,614,697,895),
    vec4(531,619,706,890), vec4(528,625,713,890), vec4(529,630,718,890), vec4(539,639,721,890),
    vec4(543,643,729,890), vec4(547,638,728,890), vec4(544,626,712,890), vec4(543,624,722,890),
    vec4(539,617,716,890), vec4(541,607,710,890), vec4(535,602,701,890), vec4(539,602,704,890),
    vec4(531,602,711,890), vec4(552,602,719,890), vec4(547,602,710,890), vec4(544,602,700,890),
    vec4(542,602,707,890), vec4(542,602,707,890)
);

// A shallow layer of suspended ice. Its optical depth tapers with altitude
// and distance from the wind channel. Lit edges pick up the pink dawn light.
vec3 valleyBank(vec3 rgb, vec2 p, float altitude, float span, float mask, float speed) {
    if (mask <= 0.0 || abs(altitude) > span) return rgb;
    float z = altitude/span;
    vec2 pos = vec2((p.x - speed*(27.0*travel - 3.0*t)) / (1.66*span), z*2.5);
    vec2 vapor = vaporField(pos + vec2(17.5,32.0)*speed, t*0.053*speed, 1.0);
    float depth = smoothstep(0.34,0.74,vapor.x-0.46*z*z) * (1.0-smoothstep(0.76,1.0,abs(z)));
    float glow = clamp(0.53 + vapor.y*1.4 - z*0.44,0.0,1.0);
    vec3 scatter = mix(vec3(0.39,0.53,0.74),vec3(0.84,0.84,1.0),glow);
    return mix(rgb,scatter, (1.0-exp(-1.8*depth))*mask);
}

vec3 valley(vec2 uv, vec3 base, bool clouds, bool mist) {
    vec2 p = uv*vec2(1672.0,941.0);
    if (p.y < 160.0) return base;
    float column = p.x/32.0;
    int i = clamp(int(column),0,52);
    vec4 ridges = mix(valleyRidges[i],valleyRidges[i+1],fract(column));
    vec3 rgb = base;
    if (clouds && p.y < ridges.x) {
        // A thin shelf of high cirrus. Clear toward space and the planet's
        // sunlit limb. The suited observer stands above the skyline.
        float air = smoothstep(160.0,435.0,p.y) * smoothstep(0.0,22.0,ridges.x-p.y);
        air *= smoothstep(550.0,1030.0,p.x) + 0.53*(1.0-smoothstep(0.0,250.0,p.x));
        float lookout = 1.0-smoothstep(18.0,150.0,abs(p.x-1356.0));
        air *= 1.0-lookout*smoothstep(432.0,513.0,p.y);
        vec2 coord = vec2(p.x-travel*29.0+2.0*t, p.y+0.057*p.x);
        vec2 cloud = vaporField(coord/vec2(238.0,73.0),t*0.034, 1.0);
        float amount = smoothstep(0.374,0.735,cloud.x);
        vec3 light = mix(vec3(0.28,0.39,0.60),vec3(0.78,0.79,0.98),
                         clamp(0.45+cloud.y*1.6,0.0,1.0));
        rgb = mix(rgb,light,amount*air*0.56);
    }
    if (!mist || p.y < 475.0 || p.x > 1300.0) return rgb;

    // Foreground cliff steps. The right exclusion also holds the space suit
    // and the lookout clear of the vapor blowing past the far wall.
    float cliff = 1288.0-16.0*smoothstep(608.0,662.0,p.y);
    cliff -= 38.0*smoothstep(718.0,790.0,p.y);
    cliff -= 103.0*smoothstep(782.0,827.0,p.y) + 146.0*smoothstep(855.0,934.0,p.y);
    float clear = 1.0-smoothstep(cliff-32.0,cliff,p.x);
    float shelter = smoothstep(12.0,40.0,p.y-ridges.x);
    float upper = 1.0-smoothstep(ridges.y-17.0,ridges.y+4.0,p.y);
    float middle = 1.0-smoothstep(ridges.z-12.0,ridges.z+3.0,p.y);
    float lower = 1.0-smoothstep(ridges.w-10.0,ridges.w+3.0,p.y);
    // Speeding up the flow lifts the channels' windward shoulders.
    float lift = min(1.0,abs(wind));
    float pass = 572.0 + (26.0+5.0*lift)*sin(0.0047*p.x-1.7);
    float channel = 648.0 + (27.0+8.0*lift)*sin(0.0052*p.x+2.9) + 0.012*p.x;
    float basin = 821.0 - (30.0+10.0*lift)*cos(0.0061*p.x-1.1);
    rgb = valleyBank(rgb,p,p.y-pass,62.0,0.8*clear*upper*shelter,0.55);
    rgb = valleyBank(rgb,p,p.y-channel,71.0,clear*middle*shelter,0.94);
    rgb = valleyBank(rgb,p,p.y-basin,96.0,clear*lower,1.44);
    return rgb;
}
