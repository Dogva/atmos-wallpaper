#version 330 core
uniform vec3 eye, rightDir, upDir, backDir;
uniform vec2 aspectFov;
uniform mat4 vp;
uniform bool rain;
uniform float span,t,advection,bend,seed,height;
out vec2 uv;
out float power;
float hash(float n){ return fract(sin(n*12.9898+seed*.013)*43758.5453); }
void main(){
    float id=float(gl_VertexID/6);
    int j=gl_VertexID%6;
    uv=vec2((j==1||j==2||j==4)?1.:-1., (j==2||j==4||j==5)?1.:-1.);
    float z=.055+hash(id+43.)*.99, phase=hash(id+251.)*6.28318;
    float x=hash(id+5.), y=hash(id+149.);
    vec2 offset;
    if(rain){
        float age=t*(.28+.19*hash(id+41.))/z+phase;
        x=fract(hash(id*61.3+floor(age)*13.)+.054*advection/z);
        y=1.-fract(age);
        power=(.38+.47*hash(id*17.))*min(1.,z*2.8);
        offset=vec2(uv.x*(.62+.43*(1.-z))-uv.y*bend*.89/max(z,.24),uv.y*4.2/max(z,.22));
    }else{
        x=fract(x+.028*sin(t*.51+phase)+.016*sin(t*1.17+id*3.)+.008*advection);
        y=.05+y*.58+.063*sin(t*.85+phase)+.017*sin(t*2.+id*5.);
        power=smoothstep(-.6,.89,sin(phase+t*(.58+hash(id+20.))))*.86;
        offset=uv*min(24.,6./z);
    }
    vec2 q=(vec2(x,y)*2.-1.)*aspectFov;
    vec3 world=eye+span*z*(rightDir*q.x+upDir*q.y-backDir);
    gl_Position=vp*vec4(world,1.);
    gl_Position.xy+=offset*vec2(aspectFov.y/aspectFov.x,1.)*gl_Position.w*2./900.;
}
