#version 330 core
layout(location=0) in vec3 pos;
uniform mat4 model,vp;
out vec3 world;
void main() {
    world=(model*vec4(pos,1.)).xyz;
    gl_Position=vp*vec4(world,1.);
}
