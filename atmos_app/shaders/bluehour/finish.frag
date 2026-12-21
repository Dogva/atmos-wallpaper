#version 330 core
// Lens glow, a soft shoulder for the lamps, sRGB and a dither that hides banding.
in vec2 uv;
out vec4 pixel;
uniform sampler2D scene,glow;
float hash(vec2 p){
    vec3 q=fract(vec3(p.xyx)*.1031);
    q+=dot(q,q.yzx+33.33);
    return fract((q.x+q.y)*q.z);
}
void main(){
    vec2 st=vec2(uv.x,1.-uv.y);
    vec3 c=max(texture(scene,st).rgb,vec3(0.))+texture(glow,st).rgb*.21;
    vec2 v=uv-.5;
    c*=1.-.34*dot(v,v);
    vec3 over=max(c-.62,vec3(0.));
    c=min(c,vec3(.62))+.38*(1.-exp(-over/.38));
    c=mix(12.92*c,1.055*pow(c,vec3(1./2.4))-.055,greaterThan(c,vec3(.0031308)));
    c+=(hash(gl_FragCoord.xy)+hash(gl_FragCoord.xy+71.3)-1.)/255.;
    pixel=vec4(c,1.);
}
