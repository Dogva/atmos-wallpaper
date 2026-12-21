#version 330 core
// One high quality key of the storm deck. A key is spread over many display
// frames, then two keys are warped along the wind and blended, so the march can
// afford long rays and real light samples on a modest GPU.
// Units are kilometres. Alpha stores the mean distance for that warp.
//#include "common.glsl"
in vec2 uv;
out vec4 pixel;
uniform bool clouds;
uniform vec3 drift;      // distance travelled by the air mass
uniform float evolve;
uniform float humidity;
uniform sampler2D cover; // moisture, carried with the air mass
uniform sampler3D noise;

const float BASE=1.25, TOP=1.85;
const vec3 DUSK=normalize(vec3(-.36,.16,-1.));

float hash(vec2 p){
    vec3 q=fract(vec3(p.xyx)*.1031);
    q+=dot(q,q.yzx+33.33);
    return fract((q.x+q.y)*q.z);
}
// Where the deck prefers to open up: above the tree and low on the right.
float opening(vec2 st){
    vec2 a=(st-vec2(.215,.185))/vec2(.21,.105);
    vec2 b=(st-vec2(.80,.335))/vec2(.17,.06);
    vec2 c=(st-vec2(.52,.10))/vec2(.10,.07);
    return exp(-dot(a,a))+.55*exp(-dot(b,b))+.30*exp(-dot(c,c));
}
float density(vec3 p,float bias,float lod,bool fine){
    float h=(p.y-BASE)/(TOP-BASE);
    if(h<0.||h>1.)return 0.;
    vec3 q=p-drift;
    float moisture=texture(cover,q.xz/32.).r+bias;
    vec3 roll=q+vec3(h*.16,-evolve*.0052,evolve*.0021);
    float mass=textureLod(noise,roll/vec3(8.1,4.1,5.0),lod).r;
    float cells=textureLod(noise,(roll.zxy+vec3(.7,0.,.3))/vec3(1.45,2.15,1.45),lod).r;
    float shape=.34*mass+.66*cells;
    // Ragged, nearly flat bases and rounded tops.
    float profile=smoothstep(0.,.20,h)*(1.-smoothstep(.38,1.,h));
    float d=shape-(1.-moisture)-.30*(1.-profile);
    if(d<=-.02)return 0.;
    if(fine){
        vec3 s=roll+vec3(0.,evolve*.009,0.);
        float wisps=textureLod(noise,s/.47,lod).g*.62+textureLod(noise,s.yzx/.21,lod).b*.38;
        d-=(1.-wisps)*.215-.070;
    }
    return clamp(d*9.,0.,1.);
}
vec3 clearSky(vec2 st,vec3 ray){
    float el=max(0.,ray.y);
    float glow=exp(-dot((st-vec2(.17,.36))*vec2(1.5,3.1),(st-vec2(.17,.36))*vec2(1.5,3.1)));
    vec3 sky=mix(vec3(.048,.084,.178),vec3(.012,.040,.125),smoothstep(.04,.46,el));
    return sky*mix(.72,1.,smoothstep(1.,.2,st.x))+glow*vec3(.092,.094,.160);
}
void main(){
    vec2 st=frame.xy+vec2(uv.x,1.-uv.y)*frame.zw;
    vec3 ray=normalize(rayAt(st));
    vec3 back=clearSky(st,ray);
    if(clouds){
        // Thin ice cloud far above the deck keeps the openings from looking empty.
        vec3 high=ray*(5.2/max(ray.y,.05))-drift*.8;
        float veil=texture(noise,high.zxy/vec3(17.,11.,7.)).r*.6+texture(noise,high.xzy/vec3(5.,4.,2.1)).a*.4;
        back*=.50+.95*smoothstep(.34,.74,veil);
    }
    if(!clouds){
        // Blue hour after the front has passed, deepening quickly overhead.
        vec2 cell=st*vec2(152.,86.);
        uvec2 q=uvec2(floor(cell)+64.)*uvec2(1597334677u,3812015801u);
        uint n=(q.x^q.y)*1597334677u;
        n=(n^(n>>15))*2246822519u;
        vec3 at=vec3(n&1023u,(n>>10)&1023u,(n>>20)&1023u)/1023.;
        vec2 off=(fract(cell)-.15-.7*at.xy)*vec2(16.8,16.7);
        back*=mix(.60,.24,smoothstep(.06,.44,ray.y))*vec3(.86,1.,1.12);
        back+=vec3(.15,.18,.24)*pow(smoothstep(.72,1.,at.z),3.)*exp(-dot(off,off)*2.6)*smoothstep(.07,.34,ray.y);
        pixel=vec4(back,30.);
        return;
    }
    if(ray.y<.012){pixel=vec4(back*.5,30.);return;}
    float near=BASE/ray.y,far=min(TOP/ray.y,34.);
    near=min(near,30.);
    float bias=(humidity-.72)*.42-.066*opening(st);
    const int STEPS=100;
    float stride=(far-near)/float(STEPS);
    float t=near+stride*hash(gl_FragCoord.xy);
    float lod=clamp(log2(near*.11),0.,2.5);
    float through=1.,where=0.,weight=0.;
    vec3 light=vec3(0.);
    float facing=max(0.,dot(ray,DUSK));
    vec3 dusk=vec3(.090,.110,.210)*(.22+1.3*pow(facing,6.));
    vec3 above=vec3(.014,.060,.195);
    vec3 below=vec3(.0012,.0070,.0240);
    for(int i=0;i<STEPS;i++){
        vec3 p=ray*t;
        float d=density(p,bias,lod,true);
        if(d>0.){
            float h=(p.y-BASE)/(TOP-BASE);
            // Depth of cloud between this point and the last light in the west,
            // and between this point and the open sky overhead.
            float west=0.,up=0.;
            for(int j=1;j<=4;j++)west+=density(p+DUSK*(.045*float(j*j)),bias,lod+1.,false)*float(2*j-1)*.045;
            for(int j=1;j<=3;j++)up+=density(p+vec3(0.,.08*float(j),0.),bias,lod+1.,false)*.08;
            vec3 source=below*(1.1-.4*h)
                +above*(.75*exp(-up*11.)+.02)
                +dusk*(.85*exp(-west*20.)+.15*exp(-west*5.));
            float absorb=1.-exp(-d*stride*17.);
            light+=through*absorb*source*(1.-.35*d);
            where+=through*absorb*t;
            weight+=through*absorb;
            through*=1.-absorb;
            if(through<.012)break;
        }
        t+=stride;
    }
    where=weight>.001?where/weight:near+.35*(far-near);
    // Rain haze swallows the far deck and picks up a little city light.
    float haze=1.-exp(-max(0.,where-3.)*.047);
    vec3 air=mix(vec3(.004,.020,.064),vec3(.011,.033,.085),exp(-ray.y*9.));
    vec3 rgb=mix(light,air*(1.-through),haze)+through*back;
    pixel=vec4(rgb,where);
}
