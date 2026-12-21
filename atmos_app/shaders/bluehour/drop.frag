#version 330 core
in vec2 at;
flat in vec3 energy;
flat in vec4 kind;
out vec4 pixel;
void main(){
    float a;
    if(kind.x==3.)a=exp(-dot(at,at)*3.2);
    else{
        a=exp(-at.x*at.x*3.6);
        // Soft tail, brighter leading end.
        float along=.5-.5*at.y;
        a*=kind.x==0.?smoothstep(0.,.75,along)*(1.-smoothstep(.90,1.,along)):1.-at.y*at.y;
    }
    pixel=vec4(energy*a,1.);
}
