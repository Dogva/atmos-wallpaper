#version 330 core
layout(location=0) in vec3 pos;
layout(location=2) in vec2 tex;
uniform mat4 model,vp;
uniform vec3 rightDir,backDir;
uniform sampler2D joints;
uniform bool wind;
uniform int surface;
out vec3 world;
out float leaf;
void main(){
    world=(model*vec4(pos,1.)).xyz;
    leaf=tex.y;
    if(surface==3 && wind){
        vec4 angle=texture(joints,vec2(tex.x,.5));
        float f=tex.y;
        float bend=f*(.50*angle.x+.29*f*angle.y+.21*f*f*angle.z);
        float size=tex.x<.5?.41:.23;
        world+=rightDir*size*bend+backDir*(size*.22*f*angle.z);
        world.y-=size*f*(.22*bend*bend+.027*angle.w+.08*angle.z);
    }
    gl_Position=vp*vec4(world,1.);
}
