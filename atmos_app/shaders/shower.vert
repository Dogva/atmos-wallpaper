#version 330 core
// World space in metres. Every impact gets a fresh random key. A drop and
// its spray use the same key, so they meet at the same depth and instant.
uniform mat4 vp;
uniform vec3 eye,rightDir,backDir;
uniform vec2 resolution,aspectFov,shift;
uniform float seed,t,travel,bend;
uniform int kind,lampCount,beamCount,patchPointCount;
uniform vec3 lamp[8],beam[8],patchPoint[64];
uniform vec4 drip[64];
uniform bool lights,fog;
out vec2 coord;
out vec3 energy;

uint mixBits(uint x) {
    x^=x>>16; x*=0x7feb352du; x^=x>>15; x*=0x846ca68bu; x^=x>>16;
    return x;
}
float rand(uint key) { return float(mixBits(key)>>8)*.000000059604645; }
float wander(uint key,float time) {
    uint k=uint(floor(time));
    return mix(rand(key+k),rand(key+k+1u),smoothstep(.0,1.,fract(time)))-.5;
}
vec3 incident(vec3 p) {
    vec3 light=vec3(.014,.018,.026);
    if(fog) for(int i=0;i<lampCount;i++) {
        vec3 v=p-lamp[i];
        float cone=smoothstep(.55,.97,-v.y*inversesqrt(dot(v,v)+.01));
        light+=mix(vec3(.76,.88,1.),vec3(1.,.83,.58),float(i%2))*
               (.034+.44*cone)/(.46+dot(v,v));
    }
    if(lights) for(int i=0;i<beamCount;i++) {
        vec3 v=p-beam[i];
        float cone=smoothstep(.83,.98,v.x*inversesqrt(dot(v,v)+.015));
        light+=vec3(1.,.59,.22)*(.043+.65*cone)/(.41+dot(v,v));
    }
    return light;
}
void main() {
    int j=gl_VertexID%6;
    int id=gl_VertexID/6;
    coord=vec2((j==1||j==2||j==4)?1.:-1.,(j==2||j==4||j==5)?1.:-1.);
    int eventIndex=kind==1?id/4:kind==2?id/5:id;
    uint key=mixBits(uint(seed)+uint(eventIndex)*317u+uint(max(0,kind-1))*881u);
    vec3 p=vec3(0.), axis=vec3(0.);
    float gain=1.,width=.004;
    bool alive=true;
    if(kind==0 || kind==1) {
        float z=2.25+26.9*sqrt(rand(key+1u));
        float height=eye.y+z*aspectFov.y*(1.-shift.y)+.42;
        float speed=mix(5.7,9.3,rand(key+2u));
        float period=height/speed;
        float phase=t/period+rand(key+3u);
        float age=fract(phase)*period;
        // Spray is born at the end of the preceding fall.
        uint event=key+113u*uint(floor(phase)+1.-float(kind));
        float x=(rand(event+4u)*2.-1.)*aspectFov.x*z*1.16;
        float drift=(rand(event+5u)-.5)*.23;
        float when=kind==0?travel:travel-age*bend;
        x=mod(x+when*1.35+aspectFov.x*z*1.16,2.32*aspectFov.x*z)-aspectFov.x*z*1.16;
        p=eye-backDir*z+rightDir*(x+drift*(kind==0?age:period));
        p.y=0.;
        if(kind==0) {
            p.y=height-age*speed;
            axis=(vec3(0.,speed,0.)-rightDir*(bend*1.35+drift))*(.018+.022*rand(event+8u));
            width=.0028+.0056*rand(event+12u);
            gain=(.32+.59*rand(event+15u))*smoothstep(1.,5.,z);
        } else {
            key=event+uint(id%4)*13u;
            float v=.64+.76*rand(key+7u);
            float a=rand(key+12u)*6.283;
            vec3 vel=vec3(cos(a)*.52,v,sin(a)*.52);
            p+=vel*age;
            p.y-=4.905*age*age;
            alive=age<2.*v/9.81;
            axis=(vel-vec3(0.,9.81*age,0.))*.018;
            width=.014;
            gain=(.8+4.15*rand(key+23u))*(1.-age*2.);
        }
    } else if(kind==5) {
        // Small beads cling, merge and slide down each wet patch. They pick
        // up the light above instead of uniformly brightening the bodywork.
        float phase=t*(.18+.3*rand(key+5u))+rand(key+3u);
        uint event=key+41u*uint(floor(phase));
        float age=fract(phase);
        int k=4*(id%(max(4,patchPointCount)/4));
        float x=rand(event+5u);
        float run=smoothstep(.42+.26*rand(event+7u),1.,age);
        float y=rand(event+9u)+run*run*.43;
        x+=.013*run*sin(y*35.+6.283*x);
        p=mix(mix(patchPoint[k],patchPoint[k+1],x),mix(patchPoint[k+3],patchPoint[k+2],x),y);
        float fade=smoothstep(.0,.16,age)*(1.-smoothstep(.81,1.,age))*(1.-smoothstep(.93,1.,y));
        width=.003+rand(event+18u)*.004;
        axis=vec3(0.,.002+.016*run,0.);
        gain=fade*(.038+.58*pow(rand(event+8u),3.));
    } else if(kind==2) {
        float period=.65+1.5*rand(key+5u);
        float phase=t/period+rand(key+3u);
        uint event=key+71u*uint(floor(phase));
        float age=(fract(phase)-.47)*period;
        int k=4*(eventIndex%(max(4,patchPointCount)/4));
        float x=rand(event+1u), y=rand(event+2u);
        p=mix(mix(patchPoint[k],patchPoint[k+1],x),mix(patchPoint[k+3],patchPoint[k+2],x),y);
        if(id%5==0) {
            alive=age<0.;
            axis=vec3(0.,7.,0.)-rightDir*bend*1.35;
            p-=axis*age;
            axis*=.026;
            width=.004;
            gain=.36;
        } else {
            key=event+uint(id%5)*7u;
            float v=.47+.64*rand(key+10u);
            alive=age>=0. && age<2.*v/9.81;
            vec3 vel=rightDir*(rand(key+6u)-.5)*1.16+vec3(0.,v,0.);
            p+=vel*age-vec3(0.,4.905*age*age,0.);
            axis=(vel-vec3(0.,9.81*age,0.))*.014;
            gain=(.8+2.75*rand(key+8u))*(1.-age*2.);
            width=.011;
        }
    } else if(kind==3) {
        vec4 start=drip[id];
        float period=1.9+rand(key)*1.6;
        float phase=t/period+rand(key+1u);
        float age=fract(phase)*period-rand(key+13u*uint(floor(phase)))*.83;
        alive=age>=0. && age<(start.w>.2?.87:.22);
        p=start.xyz-vec3(0.,4.905*age*age,0.)+rightDir*(bend*age*age*.24);
        axis=vec3(0.,start.w*(age+.24),0.);
        gain=.67;
        width=.012;
    } else {
        // Each moth circles its own light, changing height, radius and heading
        // as it wanders between independent targets.
        vec3 pivot=lamp[id%max(1,lampCount)];
        float speed=.52+.85*rand(key+7u);
        float q=t*speed;
        float a=6.283*rand(key)+q*(rand(key+3u)>.5?1.06:-1.06)+wander(key+4u,q*.68)*1.35;
        float r=.15+.76*rand(key+9u)+.34*wander(key+31u,q*.79);
        vec3 v=vec3(cos(a)*r,-.03-.93*rand(key+13u)+.62*wander(key+19u,q*.58),sin(a)*r);
        v+=vec3(wander(key+51u,q*2.),wander(key+56u,q*2.3),wander(key+61u,q*1.72))*.093;
        p=pivot+v+rightDir*(bend*.24);
        float flutter=.52+.48*pow(cos(t*(10.+rand(key+29u)*7.)+a),2.);
        float facing=dot(normalize(v),vec3(0.,-1.,0.));
        gain=flutter*(.075+1.23*smoothstep(.23,.96,facing))/(.59+dot(v,v));
        width=.044+.024*rand(key+71u);
    }
    if(!alive) {gl_Position=vec4(2.,2.,2.,1.); energy=vec3(0.); return;}
    vec4 q=vp*vec4(p,1.);
    vec4 r=vp*vec4(p+axis,1.);
    vec2 line=(r.xy/r.w-q.xy/q.w)*resolution*.5;
    vec2 dir=length(line)>.001?normalize(line):vec2(0.,1.);
    float projectedWidth=width*resolution.y/(2.*aspectFov.y*q.w);
    float radius=max(kind==4?1.8:1.0,projectedWidth);
    float coverage=min(1.,projectedWidth/radius);
    vec2 across=vec2(dir.y,-dir.x);
    vec2 offset=coord.x*radius*across+dir*coord.y*radius;
    gl_Position=mix(q,r,.5+.5*coord.y);
    gl_Position.xy+=offset*(2./resolution)*gl_Position.w;
    if(kind==4) energy=vec3(1.,.90,.72)*gain;
    else if(kind==5) energy=vec3(.073,.082,.10)*gain*coverage;
    else energy=incident(p)*gain*coverage;
}
