#version 330 core
// A small pyramid. Going down averages, coming back up spreads.
in vec2 uv;
out vec4 pixel;
uniform sampler2D source;
uniform vec2 texel;
uniform int stage;
void main(){
    vec3 c=vec3(0.);
    if(stage<2){
        for(int i=0;i<4;i++){
            vec2 o=vec2(i%2==0?-1.:1.,i<2?-1.:1.);
            vec3 s=texture(source,uv+o*texel).rgb;
            if(stage==0){
                float l=max(s.r,max(s.g,s.b));
                s*=smoothstep(.22,1.1,l)*min(1.,3.2/max(l,1e-4));
            }
            c+=s*.25;
        }
    }else{
        c=texture(source,uv).rgb*4.;
        c+=(texture(source,uv+vec2(texel.x,0.)).rgb+texture(source,uv-vec2(texel.x,0.)).rgb
           +texture(source,uv+vec2(0.,texel.y)).rgb+texture(source,uv-vec2(0.,texel.y)).rgb)*2.;
        c+=texture(source,uv+texel).rgb+texture(source,uv-texel).rgb
          +texture(source,uv+vec2(texel.x,-texel.y)).rgb+texture(source,uv+vec2(-texel.x,texel.y)).rgb;
        c/=16.;
    }
    pixel=vec4(c,1.);
}
