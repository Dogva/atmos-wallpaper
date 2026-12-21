#version 330 core
// One quad on the ground per drop impact.
layout(location=0) in vec4 body;   // position, age 0..1
layout(location=1) in vec4 shape;  // strength, reach, seed
uniform mat4 vp;
out vec2 at;
flat out vec4 wave;
void main(){
    int j=gl_VertexID;
    at=vec2((j==1||j==2||j==4)?1.:-1.,(j==2||j==4||j==5)?1.:-1.)*shape.y;
    wave=vec4(body.w,shape.xyz);
    gl_Position=vp*vec4(body.xyz+vec3(at.x,0.,at.y),1.);
}
