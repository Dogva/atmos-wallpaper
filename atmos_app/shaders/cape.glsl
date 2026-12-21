// Ember Cape. The original print supplies the cliffs, tower and islands.
// Distances in the sea are measured in camera heights from the water plane.
float capeNoise(vec2 p) {
    vec2 f = fract(p);
    f *= f * (3.0 - 2.0*f);
    uvec2 cell = uvec2(ivec2(floor(p)));
    uvec4 h = cell.x + cell.y * 65537u + uvec4(0u, 1u, 65537u, 65538u);
    h = (h ^ (h >> 16u)) * 2246822519u;
    h = (h ^ (h >> 13u)) * 3266489917u;
    vec4 corner = vec4(h) * (1.0 / 4294967296.0);
    vec2 row = mix(corner.xz, corner.yw, f.x);
    return mix(row.x, row.y, f.y);
}

vec3 capeSky(vec2 p, vec3 base) {
    // Compress distant cloud streets towards the horizon. Each tier has its
    // own advection and internal shear, with a finer edge on the lower deck.
    float h = .68 - p.y;
    vec2 cloud = vec2((p.x-.5)*1.78, 1.0) / h;
    float drift = .030*travel + .016*t;
    vec2 a = cloud * vec2(1.83, 5.6) - vec2(1.83*drift, .017*t);
    a.y += .46*a.x;
    float veil = .56*capeNoise(a) + .25*capeNoise(a*2.3 + .04*t)
               + .12*capeNoise(a*6.4 - .08*t) + .07*capeNoise(a*14. + .1*t);

    vec2 b = cloud * vec2(1.52, 2.62) - vec2(2.7*drift, .029*t) + vec2(-.52,.467);
    b.y += .52*b.x;
    float fluff = capeNoise(2.1*b + vec2(.034*t, .032*t));
    b += .24*fluff;
    float deck = .52*capeNoise(b) + .25*fluff
               + .13*capeNoise(b*4.3 - .04*t)
               + .07*capeNoise(b*9.2 + .067*t) + .03*capeNoise(b*22.);
    float haze = smoothstep(.21,.525,p.y);
    float amber = smoothstep(.464,.48,veil);
    float red = smoothstep(.52,.542,deck);
    vec3 sky = mix(vec3(.965,.36,.18), vec3(.998,.634,.308),amber);
    vec3 shadow = mix(vec3(.98,.339,.161),vec3(.91,.252,.152),smoothstep(.51,.75,deck));
    sky = mix(sky,shadow,red);
    sky = mix(sky, vec3(.984,.445,.292), haze*.83);

    // The fixed solar disk shines through the layers of cloud.
    vec2 q = (p-vec2(.273,.377))*vec2(1.68,1.);
    float disk = 1.-smoothstep(.182,.184,length(q));
    vec3 sun = mix(vec3(.94,.085,.023),vec3(1.,.29,.07),smoothstep(.24,.48,p.y));
    sun += vec3(.032,.15,.036)*amber*smoothstep(.27,.40,p.y)*(1.-.85*red);
    sky = mix(sky,sun,disk);
    // Fine scud in front of the sun takes on an apricot edge.
    float scud = smoothstep(.81,.852,fluff*.43+veil*.57);
    sky = mix(sky,vec3(1.,.541,.195),scud*.75*smoothstep(.12,.36,p.y));

    // Retain the texture of the woodblock and let it meet the original
    // distant hills through aerial haze. Hold the lantern and headland out.
    sky += .104*(capeNoise(p*vec2(1311.,766.))-.5);
    sky += .041*(capeNoise(p*vec2(373.,216.))-.5);
    float coverage = 1.-smoothstep(.435,.502,p.y);
    if(p.x>.71 && p.y>.246) {
        // Hold the glass and balcony at their authored coordinates. Key
        // the masonry against the sky to preserve the fine roof silhouette.
        float dist = abs(p.x-.871);
        float key = max(1.-smoothstep(.81,.935,base.r),smoothstep(.59,.68,base.g));
        float roof = (1.-smoothstep(.011,.014,dist))*key;
        float radius = .009 + .0066*smoothstep(.311,.314,p.y);
        radius -= .0035*smoothstep(.329,.335,p.y)*(1.-smoothstep(.34,.39,p.y));
        float glass = (1.-smoothstep(radius,radius+.0009,dist))*smoothstep(.284,.292,p.y);
        float edge = .49-.052*smoothstep(.71,.748,p.x)-.073*smoothstep(.737,.826,p.x);
        float coast = smoothstep(edge-.028,edge,p.y)*smoothstep(.71,.735,p.x);
        coverage *= 1.-max(max(roof,glass),coast);
    }
    return mix(base,sky,coverage);
}

vec3 capeWater(vec2 p, vec3 base) {
    // Follow the exposed waterline. The rocks occlude the waves and the
    // thin band of foam remains in front of the shading at the shoreline.
    float weight = smoothstep(.559,.570,p.y);
    if(p.x>.48 && p.y<.717) {
        float foam = .634+.012*smoothstep(.53,.69,p.x)+.024*smoothstep(.72,.75,p.x)
                         +.012*smoothstep(.75,.83,p.x);
        float wet = max(smoothstep(.08,.16,base.b-base.r),smoothstep(foam,foam+.018,p.y));
        weight *= mix(1.,wet,smoothstep(.48,.52,p.x));
    }
    if(weight<=0.) return base;

    float y = p.y-.559;
    float depth = y+.124;
    vec2 world = vec2((p.x-.273)*1.7778,1.)/depth;
    // Break up the crests with two moving wave groups. Shorter waves have
    // higher angular frequency but lower phase velocity (deep water).
    vec2 swell = vec2(capeNoise(world*vec2(1.8,3.6)+vec2(-.12,.21)*t),
                      capeNoise(world*vec2(3.4,7.3)+vec2(.18,.32)*t));
    vec2 chop = vec2(capeNoise(world*vec2(7.1,14.8)+vec2(-.14,.53)*t),
                     capeNoise(world*vec2(8.2,22.3)+vec2(.24,.71)*t));
    vec2 ripple = vec2(capeNoise(world*vec2(15.,52.)+vec2(-.34*travel,.63*t)),
                       capeNoise(world*vec2(22.,74.)+vec2(.44*travel,1.2*t)));
    float warp = 1.35*swell.x+.53*swell.y+.44*chop.x;
    vec2 slope=vec2(0.);
    float k=10.1;
    vec2 dir=vec2(.06,.998);
    float footprint=1./(depth*depth*res.y);
    for(int i=0;i<7;i++) {
        float band = 1.-smoothstep(1.3,3.6,k*footprint);
        float wave = k*dot(dir,world) + sqrt(k*.33)*t + warp*(1.5+.51*float(i));
        slope += cos(wave)*vec2(dir.x,dir.y)*band;
        dir=vec2(-.77*dir.x+.06*sin(float(i)*3.5),.995);
        k*=1.68;
    }
    slope *= .338;
    // Teal, backlit wave faces. The path of the setting sun breaks into
    // long copper facets as the surface normal turns away from the light.
    float slopeZ = slope.y + .58*(swell.y-.5) + .68*(chop.x-.5) + .56*(chop.y-.5);
    float rough = (.32+.14*abs(wind))*(ripple.x+ripple.y-1.)*(1.-smoothstep(.012,.046,footprint));
    slopeZ += rough;
    float lit = smoothstep(-1.4,1.35,slopeZ);
    vec3 sea = mix(vec3(.061,.222,.279),vec3(.149,.335,.366),lit);
    sea += .060*(swell.x-.5) + .044*(chop.y-.5) - .135*(y-.15) + .089*rough;
    sea += .072*(capeNoise(p*vec2(1330.,804.))-.5);
    float axis = p.x-.273 + .136*slope.x + .046*(swell.x-.5) + .020*(chop.y-.5);
    float spec = slopeZ + .55 - 3.35*y - 88.*axis*axis;
    float sun = smoothstep(-.36,.44,spec);
    vec3 copper = mix(vec3(.856,.208,.081),vec3(1.,.417,.052),smoothstep(-.28,1.25,spec-1.65*y));
    copper += vec3(.018,.159,.064)*smoothstep(1.45,2.3,spec+rough);
    sea = mix(sea,copper,sun);
    return mix(base,sea,weight);
}

vec3 cape(vec2 uv, vec3 base, bool water, bool clouds) {
    if(water && uv.y>.559) return capeWater(uv,base);
    if(clouds && uv.y<.502) return capeSky(uv,base);
    return base;
}
