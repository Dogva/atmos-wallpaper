#version 330 core
in vec2 coord;
flat in vec3 energy;
flat in vec4 particle;
uniform sampler3D grain;
uniform sampler2D maskMap;
uniform vec2 resolution;
out vec4 pixel;
void main(){
    float a;
    float r=dot(coord,coord);
    if(particle.x==5.){
        vec2 uv=gl_FragCoord.xy/resolution;
        float wet=texture(maskMap,vec2(uv.x,1.-uv.y)).g;
        float edge=sqrt(r);
        float k=(edge-.82)*(1.+particle.y*2.);
        a=(exp(-k*k*141.)+.58*exp(-(k+.32)*(k+.32)*103.))*wet;
        a*=.72+.28*coord.x+.13*coord.y;
    }else if(particle.x==4.){
        vec3 q=vec3(coord*(.034+particle.y*.10),particle.z*.27+.12*particle.y);
        q.xy-=vec2(particle.w,.6)*particle.y*.05;
        float swirl=texture(grain,q).r*.66+texture(grain,2.08*q).r*.34;
        a=exp(-r*5.2)*smoothstep(.12,.83,swirl)*(1.-smoothstep(.61,1.,r));
    }else if(particle.x==3.){
        a=exp(-r*21.)+.064*exp(-r*4.);
    }else{
        a=exp(-coord.x*coord.x*4.6)*(1.-coord.y*coord.y);
        if(particle.x==0.)a*=1.-.6*coord.y;
    }
    pixel=vec4(energy,a);
}
