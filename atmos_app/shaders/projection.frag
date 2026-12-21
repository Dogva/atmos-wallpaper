#version 330 core
// The original camera projects the clean photograph onto depth-tested geometry.
// Work in scene-linear RGB. The two light groups are isolated Cycles passes.
in vec3 world;
out vec4 pixel;
uniform int surface;
uniform vec2 resolution;
uniform vec3 eye,rightDir,backDir,outlet,flow;
uniform float t,bend,travel,skyEdge,seed,density;
uniform bool wind,water,lights,clouds,fog,rain,twinkle,exhaust;
uniform sampler2D plateMap,skyMap,canopyMap,maskMap,flexMap,beamsMap,lampsMap;

float hash(vec2 p) {
    vec3 q=fract(p.xyx*vec3(.1031,.1030,.0973));
    q+=dot(q,q.yzx+33.33);
    return fract((q.x+q.y)*q.z);
}
float noise2(vec2 p) {
    vec2 i=floor(p),f=fract(p);
    f=f*f*(3.-2.*f);
    return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),
               mix(hash(i+vec2(0,1)),hash(i+1.),f.x),f.y);
}
float turbulence(vec2 p) {
    mat2 r=mat2(1.68,1.26,-1.26,1.68);
    float v=noise2(p)*.53;
    p=r*p+17.; v+=noise2(p)*.265;
    p=r*p+39.; v+=noise2(p)*.135;
    return v+.07*noise2(r*p);
}
vec3 sky(vec2 uv) {
    float falloff=1.-smoothstep(skyEdge*.45,skyEdge,uv.y);
    if(!clouds||falloff<=0.) return texture(skyMap,uv).rgb;
    // Advect texture detail under a second, evolving bank of low cloud.
    float a=.038*t+.022*travel;
    vec2 p=uv*vec2(5.,8.5)-vec2(a*1.24,.018*t);
    vec2 curl=vec2(noise2(p+vec2(.015*t,0.)),noise2(p.yx+vec2(5.3,.014*t)))-.5;
    vec2 flowUV=uv+curl*vec2(.02,.036)*falloff;
    vec2 drift=vec2(.154,.036)*falloff;
    vec2 v0=flowUV-drift*(fract(a)-.5);
    vec2 v1=flowUV-drift*(fract(a+.5)-.5);
    // Mirror once at frame edges to avoid stretched sky streaks.
    vec3 upper=mix(texture(skyMap,1.-abs(1.-abs(v0))).rgb,
                   texture(skyMap,1.-abs(1.-abs(v1))).rgb,.5+.5*cos(a*6.283185));
    float wisps=turbulence(p*1.41+curl*2.1+vec2(0,.033*t));
    return mix(upper*(1.+.29*(wisps-.5)*falloff),vec3(.006,.015,.039),
               falloff*smoothstep(.415,.84,wisps)*.51);
}

vec3 backdrop(vec2 uv,vec3 masks) {
    vec3 rgb;
    if(!clouds && !wind) {
        rgb=texture(plateMap,uv).rgb;
    } else {
        float flex=wind?texture(flexMap,uv).r:0.;
        vec2 offset=vec2(0.);
        if(flex>.0001) {
            vec2 branch=uv*vec2(23.,13.);
            float swell=noise2(branch-vec2(t*.83,.22*t))-.5;
            float flutter=noise2(branch*3.1-vec2(t*1.76,t*.77))-.5;
            offset=flex*vec2(.0062*bend+.004*swell+.0023*flutter,
                              .0013*abs(bend)+.0018*swell+.002*flutter);
        }
        vec4 canopy=texture(canopyMap,uv-offset);
        rgb=mix(sky(uv),canopy.rgb,canopy.a);
    }
    if(twinkle && masks.b>0.) {
        vec2 cell=floor(uv*vec2(560.,290.));
        float phase=hash(cell)*58.;
        float warm=noise2(vec2(phase,t*(.26+.31*hash(cell+67.))));
        float dim=smoothstep(.80,.98,noise2(vec2(phase*27.,t*.09)));
        rgb*=1.+masks.b*(.52*(warm-.5)-.51*dim);
    }
    return rgb;
}

// One finite wave packet per impact. Choose a new centre and delay each time.
vec3 rings(vec2 q,float clock) {
    vec2 tile=floor(q);
    float h=hash(tile);
    float time=clock*(.77+.49*h)+hash(tile+9.)*8.;
    vec2 event=tile+vec2(floor(time)*17.,floor(time)*37.);
    vec2 center=.26+.48*vec2(hash(event+2.3),hash(event+6.1));
    vec2 delta=fract(q)-center;
    float age=fract(time);
    float d=length(delta);
    float radius=.245*sqrt(age);
    float crest=(d-radius)*138.;
    float k=exp(-abs(crest)*.38)*(1.-age)*smoothstep(0.,.08,age);
    return vec3(delta/max(d,.001)*sin(crest),cos(crest))*k;
}

vec3 pavement(vec2 uv,float mask) {
    if(!water || mask<.001) return texture(plateMap,uv).rgb;
    vec2 q=vec2(dot(world,rightDir),dot(world,backDir));
    float depth=max(1.,dot(eye-world,backDir));
    vec2 f=q*vec2(3.1,6.5)+vec2(-travel*.22,.35*t);
    vec2 shimmer=vec2(noise2(f+vec2(-.24*t,0)),noise2(f*.74+vec2(.5*t,41.)))-.5;
    vec3 wave=vec3(0.);
    if(rain && density>0.) {
        wave=rings(q*2.1,t*1.48);
        wave+=rings(q*3.4+vec2(8.9,.34),t*1.82)*.74;
        wave+=rings(q*1.45-vec2(1.7,11.4),t*1.12)*.63;
        wave*=min(density,1.65);
    }
    vec2 d=(shimmer*vec2(.005,.003)+wave.xy*vec2(.018,.009))*mask/depth;
    vec3 color=textureLod(plateMap,uv+d,max(0.,log2(textureSize(plateMap,0).x/resolution.x))).rgb;
    float crest=wave.z*mask;
    color*=1.+crest*.24;
    return color+vec3(.015,.021,.032)*max(crest,0.);
}

vec3 vapor(vec3 ray,float subject) {
    // Distance along a rising, wind-sheared jet at the ray's closest approach.
    vec3 start=outlet-eye;
    float b=dot(ray,flow);
    float s=(b*dot(start,ray)-dot(start,flow))/max(.001,dot(flow,flow)-b*b);
    if(s<=0. || s>=3.3 || subject>.96) return vec3(0.);
    vec3 axis=start+flow*s;
    axis.y+=.068*s*s;
    axis+=rightDir*(.095*s*s*bend);
    vec3 rel=ray*dot(ray,axis)-axis;
    float width=.034+.17*s;
    float h=dot(rel,vec3(0,1,0));
    vec2 plume=vec2(s-.74*t,h+.14*t);
    float curl=noise2(plume*vec2(2.3,4.5))-.5;
    rel.y+=curl*width*.72;
    float fade=smoothstep(.08,.38,s)*(1.-smoothstep(.87,3.25,s));
    float billow=turbulence(plume*vec2(3.2,5.4)+vec2(.014*t,curl*.8));
    float v=exp(-dot(rel,rel)/(width*width))*fade*(1.-subject);
    v*=mix(.08,1.,smoothstep(.24,.78,billow))/(.58+.48*s);
    return vec3(.072,.081,.10)*v;
}

void main() {
    vec2 uv=gl_FragCoord.xy/resolution;
    uv.y=1.-uv.y;
    vec3 masks=texture(maskMap,uv).rgb;
    vec3 rgb;
    if(surface==0) rgb=backdrop(uv,masks);
    else if(surface==1) rgb=pavement(uv,masks.g);
    else {
        if(masks.r<.50) discard;
        rgb=texture(plateMap,uv).rgb;
    }
    // Mist is illuminated by the original light groups, each drifting independently.
    if(fog) {
        vec3 lamp=texture(lampsMap,uv).rgb;
        float v=noise2(uv*vec2(14.,8.)-vec2(travel*.26+.14*t,.18*t));
        rgb+=lamp*(.90+.21*v);
    }
    if(lights) {
        vec3 beam=texture(beamsMap,uv).rgb;
        vec2 advect=uv*vec2(13.,7.)-vec2(.2*t+.23*travel,.117*t);
        rgb+=beam*(.72+.51*turbulence(advect));
    }
    if(exhaust) rgb+=vapor(normalize(world-eye),masks.r);
    pixel=vec4(rgb,1.);
}
