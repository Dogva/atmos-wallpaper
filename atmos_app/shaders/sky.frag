#version 330 core
in vec2 uv;
out vec4 pixel;
uniform vec3 rightDir, upDir, backDir, sun;
uniform vec2 aspectFov;
uniform float t, advection;
uniform bool clouds,rain;
float rand(vec2 p) {
    vec3 p3=fract(p.xyx*.1031);
    p3+=dot(p3, p3.yzx+33.33);
    return fract((p3.x + p3.y)*p3.z);
}
float noise(vec2 p){
    vec2 g=floor(p),q=fract(p); q=q*q*(3.-2.*q);
    return mix(mix(rand(g),rand(g+vec2(1,0)),q.x),mix(rand(g+vec2(0,1)),rand(g+1.),q.x),q.y);
}
float field(vec2 p) {
    float s=0.,a=.55;
    for(int i=0;i<5;i++){
        s+=a*noise(p);
        p=mat2(1.6,1.2,-1.2,1.6)*p+vec2(11.,t*.018);
        a*=.5;
    }
    return s;
}
void main(){
    vec3 ray=normalize(rightDir*(uv.x*2.-1.)*aspectFov.x+upDir*(uv.y*2.-1.)*aspectFov.y-backDir);
    float h=max(ray.y,0.);
    float d=length(ray-sun);
    vec3 sky=mix(vec3(1.,.54,.36),vec3(.57,.29,.48),smoothstep(.0,.19,h));
    sky=mix(sky,vec3(.075,.11,.28),smoothstep(.08,.52,h));
    sky+=vec3(.35,.23,.075)*exp(-d*3.6);
    sky+=vec3(.5,.43,.25)*exp(-d*14.);
    sky=mix(sky,vec3(1.3,1.15,.8),1.-smoothstep(.053,.055,d));
    if(clouds && h>.01){
        vec2 p=ray.xz/(h+.09)*.88+vec2(advection*.035+t*.012,0.);
        p.y*=1.5;
        float f=field(p);
        float cover=smoothstep(.45,.66,f)*smoothstep(.01,.12,h);
        float edge=clamp(.5+(field(p+vec2(-.018,-.055))-f)*4.,0.,1.);
        vec3 tint=mix(vec3(.24,.17,.39),vec3(.98,.49,.38),edge);
        tint+=vec3(.4,.22,.1)*exp(-d*4.);
        sky=mix(sky,tint,cover*.84);
    }
    if(rain) sky=mix(sky,vec3(.22,.29,.41)+.12*sky,.47);
    pixel=vec4(sky,1.);
}
