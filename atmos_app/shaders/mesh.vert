#version 330 core
layout(location=0) in vec3 pos;
layout(location=1) in vec3 norm;
layout(location=2) in vec2 tex;
layout(location=3) in vec4 tint;
uniform mat4 model, vp;
uniform float t, bend, bottom, tall, span;
uniform bool foliage;
out vec3 p,n;
out vec4 color;
out vec2 uv;
void main(){
    p=(model*vec4(pos,1.)).xyz;
    n=transpose(inverse(mat3(model)))*norm;
    uv=tex; color=tint;
    if(foliage){
        float flex=clamp((p.y-bottom)/max(tall,.0001),0.,1.);
        float phase=dot(p.xz,vec2(9.3,4.7))/span;
        float gust=bend*.072+sin(t*1.68+phase)*.019+sin(t*3.59+phase*3.)*.009;
        p.xz+=vec2(gust,.016*cos(phase+t*1.81))*tall*flex*flex;
        p.y-=gust*gust*tall*flex*.7;
    }
    gl_Position=vp*vec4(p,1.);
}
