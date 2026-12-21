// Shared camera, sky and light helpers. Image space has its origin at the top left.
uniform mat4 vp;
uniform vec3 eye,rightDir,backDir;
uniform vec2 lens,resolution;
uniform float horizon;          // image row of the horizon
uniform vec3 sourcePos[4];      // two street lamps, two headlights
uniform vec4 spot[4],power;
uniform vec4 frame;             // sky window covered by the cloud keys
uniform sampler2D keyA,keyB;
uniform vec3 sinceA,sinceB;     // air travel between each key and now
uniform float keyMix;
uniform vec4 airState;          // wind, gust, squall, seconds
uniform float rainRate;

const vec3 COOL=vec3(.80,.91,1.),WARM=vec3(1.,.90,.70),HALOGEN=vec3(1.,.60,.24);
vec3 tint(int i){return i==0?COOL:i==1?WARM:HALOGEN;}
vec3 rayAt(vec2 st){return vec3((st.x*2.-1.)*lens.x,(horizon-st.y)*2.*lens.y,-1.);}
vec2 rowOf(vec3 p){return vec2(.5-.5*p.x/(p.z*lens.x),horizon+.5*p.y/(p.z*lens.y));}
vec2 keyUV(vec2 st){vec2 u=(st-frame.xy)/frame.zw;return vec2(u.x,1.-u.y);}
vec3 skyAt(vec2 st,float lod){
    vec3 ray=normalize(rayAt(st));
    vec2 u=keyUV(st);
    float da=textureLod(keyA,u,1.5).a,db=textureLod(keyB,u,1.5).a;
    vec3 a=textureLod(keyA,keyUV(rowOf(ray*da-sinceA)),lod).rgb;
    vec3 b=textureLod(keyB,keyUV(rowOf(ray*db-sinceB)),lod).rgb;
    return mix(a,b,keyMix);
}
float pool(vec2 d){return exp(-dot(d,d));}
// Light reaching a point in the air, without the albedo.
vec3 lightAt(vec3 p,float spread){
    vec3 sum=vec3(0.);
    for(int i=0;i<4;i++){
        vec3 v=p-sourcePos[i];
        float r2=dot(v,v);
        float c=dot(spot[i].xyz,v)*inversesqrt(r2+1e-5);
        float cone=smoothstep(spot[i].w-.06,mix(spot[i].w,1.,i<2?.55:.8),c);
        sum+=tint(i)*power[i]*(spread+cone)/((i<2?1.2:.35)+r2);
    }
    return sum;
}
