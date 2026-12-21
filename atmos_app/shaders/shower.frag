#version 330 core
in vec2 coord;
in vec3 energy;
out vec4 pixel;
uniform int kind;
void main() {
    float a;
    if(kind==4) {
        float r=dot(coord,coord);
        a=exp(-r*25.)+.055*exp(-r*4.);
    } else {
        a=exp(-coord.x*coord.x*4.4)*(1.-abs(coord.y)*abs(coord.y));
        if(kind==0||kind==3) a*=1.-.55*coord.y;
    }
    pixel=vec4(energy,a);
}
