#version 330 core
// A velocity-aligned quad per simulated droplet or billboard per vapor packet.
layout(location=0) in vec4 body;
layout(location=1) in vec4 axis;
layout(location=2) in vec4 state;
uniform mat4 vp;
uniform vec3 sourcePos[4];
uniform vec4 spot[4],power;
uniform vec2 resolution,fov;
out vec2 coord;
flat out vec3 energy;
flat out vec4 particle;

vec3 incident(vec3 p){
    vec3 light=vec3(.021,.028,.041);
    for(int i=0;i<4;i++){
        vec3 v=p-sourcePos[i];
        float cone=smoothstep(spot[i].w,mix(spot[i].w,1.,.80),dot(spot[i].xyz,normalize(v)));
        vec3 tint=i==0?vec3(.63,.80,1.):i==1?vec3(1.,.86,.64):vec3(1.,.57,.22);
        light+=tint*power[i]*(.048+1.32*cone)/(.39+dot(v,v));
    }
    return light;
}

void main(){
    int j=gl_VertexID;
    coord=vec2((j==1||j==2||j==4)?1.:-1.,(j==2||j==4||j==5)?1.:-1.);
    particle=state;
    if(state.x==5.){
        vec3 p=body.xyz+body.w*vec3(coord.x,0.,coord.y);
        gl_Position=vp*vec4(p,1.);
        energy=(.98*incident(body.xyz)+vec3(.014,.016,.022))*axis.w;
        return;
    }
    vec4 q=vp*vec4(body.xyz,1.);
    vec4 r=vp*vec4(body.xyz+axis.xyz,1.);
    vec2 line=(r.xy/r.w-q.xy/q.w)*resolution*.5;
    vec2 dir=length(line)>.001?normalize(line):vec2(0.,1.);
    float width=body.w*resolution.y/(2.*fov.y*q.w);
    float radius=max(state.x==3.?1.7:.98,width);
    float coverage=min(1.,width/radius);
    vec2 offset=(coord.x*vec2(dir.y,-dir.x)+coord.y*dir)*radius;
    gl_Position=mix(q,r,.5+.5*coord.y);
    gl_Position.xy+=offset*(2./resolution)*gl_Position.w;
    vec3 light=incident(body.xyz);
    if(state.x==4.){
        energy=(vec3(.016,.019,.026)+.28*light)*axis.w*axis.w*smoothstep(0.,.078,state.y);
    }else if(state.x==3.){
        energy=(light*1.95+vec3(.11,.085,.045)*power.x)*(.57+.43*cos(state.z));
    }else energy=light*axis.w*coverage*1.21;
}
