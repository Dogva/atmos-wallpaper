#version 330 core
// Surface slope of a spreading capillary wave packet. Packets add up where rings cross.
in vec2 at;
flat in vec4 wave;
uniform vec3 rightDir,backDir;
out vec4 pixel;
void main(){
    float r=length(at),reach=wave.z,age=wave.x;
    float front=reach*(.10+.80*sqrt(age));
    float width=reach*(.11+.16*age);
    float x=(r-front)/width;
    if(r>reach||x>2.6)discard;
    float behind=x<0.?exp(-x*x*.42):exp(-x*x*1.6);
    float crest=sin(x*3.4)*behind*smoothstep(0.,.22,r/reach);
    float fade=(1.-age)*(1.-age)*smoothstep(0.,.05,age);
    vec2 dir=at/max(r,1e-4);
    float s=crest*fade*(.022+.060*wave.y);
    vec3 n=vec3(dir.x,0.,dir.y)*s;
    // Signed wave height keeps the dark trough and bright lip distinct in a light pool.
    float height=cos(x*3.4)*behind*fade*wave.y*smoothstep(0.,.22,r/reach);
    pixel=vec4(dot(n,rightDir),dot(n,backDir),abs(s),height);
}
