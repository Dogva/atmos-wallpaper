#version 330 core
layout(location=0) in vec3 pos;
uniform mat4 model,vp;
out vec3 world;
uniform int surface;
void main(){
    if(surface==3){
        vec2 corner=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
        gl_Position=vec4(2.*corner-1.,0.,1.);
        world=vec3(0.);
        return;
    }
    world=(model*vec4(pos,1.)).xyz;
    gl_Position=vp*vec4(world,1.);
}
