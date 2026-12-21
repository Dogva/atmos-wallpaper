#version 330 core
in vec2 uv;
out vec4 pixel;
uniform sampler2D scene;
uniform vec2 stepUV;
uniform bool bloom;
uniform bool projected;
void main(){
    vec2 st=vec2(uv.x,1.-uv.y);
    vec3 c=texture(scene,st).rgb;
    if(projected) {
        // Fixed-camera projections have their own grading. Only encode sRGB.
        c=max(c,vec3(0.));
        pixel=vec4(mix(12.92*c,1.055*pow(c,vec3(1./2.4))-.055,greaterThan(c,vec3(.0031308))),1.);
        return;
    }
    if(bloom) {
        vec3 glow=vec3(0.);
        for(int i=0;i<12;i++){
            float a=float(i)*2.39996;
            vec2 offset=vec2(sin(a),cos(a))*stepUV*(1.5+float(i)*1.6);
            vec3 tap=texture(scene,clamp(st+offset,.0,1.)).rgb;
            glow+=max(vec3(0.),tap-.86);
        }
        c+=glow*.066;
    }
    float vignette=1.-.39*dot(uv-.5,uv-.5);
    c=(c-.45)*1.08+.45;
    pixel=vec4(c*vignette,1.);
}
