#version 330 core
in vec3 p,n;
in vec4 color;
in vec2 uv;
out vec4 pixel;
uniform vec4 base;
uniform vec3 emission,eye,sun;
uniform float t,span,level,rough,cutoff,shine;
uniform bool wet, waves, mirror, fog, lamps, textured, lamp, rain;
uniform sampler2D albedo, reflected;
uniform mat4 reflectedVP;
uniform int numLights;
uniform vec4 bulbs[8];
uniform vec3 tones[8];
float hash(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5);}
float ripple(vec2 pt){
    vec2 q=fract(pt)-.5;
    float age=fract(hash(floor(pt))+t*1.27);
    return sin((length(q)-age*.43)*95.)*(1.-age)*exp(-abs(length(q)-age*.42)*19.);
}
void main(){
    if(mirror && p.y<level) discard;
    vec4 diffuse=base*color;
    if(textured) diffuse*=texture(albedo,uv);
    if(diffuse.a<cutoff) discard;
    vec3 view=normalize(eye-p);
    vec3 normal=length(n)<.0001? normalize(cross(dFdx(p),dFdy(p))) : normalize(n);
    if(dot(normal,view)<0.) normal=-normal;
    float dist=length(eye-p)/span;
    float l=max(0.,dot(normal,sun));
    float rim=pow(1.-abs(dot(normal,view)),3.);
    vec3 ambient=mix(vec3(.23,.19,.32),vec3(.63,.60,.82),normal.y*.5+.5);
    vec3 albedoRGB=pow(max(diffuse.rgb,vec3(.0)),vec3(.454545));
    vec3 rgb=albedoRGB*(ambient+vec3(.95,.62,.41)*l);
    rgb+=vec3(.94,.68,.52)*pow(max(0.,dot(normal,normalize(sun+view))),mix(90.,7.,rough))*(1.-rough)*.68;
    rgb+=vec3(.22,.10,.085)*rim*max(0.,dot(sun,-view));
    if(lamps) {
        vec3 spill=vec3(0.);
        for(int j=0;j<numLights;j++){
            vec3 delta=bulbs[j].xyz-p;
            float distance2=dot(delta,delta);
            float energy=bulbs[j].w/(.42+distance2);
            spill+=tones[j]*energy*(.22+.78*max(0.,dot(normal,delta*inversesqrt(.001+distance2))));
        }
        if(!lamp) rgb+=spill*(albedoRGB+.18)*.82;
        rgb+=pow(max(emission,vec3(0.)),vec3(.454545))*shine;
        if(lamp) rgb+=albedoRGB*vec3(1.32,1.,.52)*shine;
    }
    if(wet) {
        vec4 q=reflectedVP*vec4(p,1.);
        vec2 coord=q.xy/q.w*.5+.5;
        vec2 v=p.xz/span*32.;
        float time=waves?t:0.;
        float strips=sin(v.y*17.+sin(v.x*.7+time*.41)*3.+time*1.8);
        float detail=sin(v.y*33.+v.x*2.-time*2.3)+sin(v.y*11.-v.x*.61+time*.8);
        float wave=strips*.54+detail*.31;
        if(rain) wave+=.55*ripple(v*1.8)+.38*ripple(v*2.7+4.);
        vec3 reflectedColor=texture(reflected,clamp(coord+vec2(.003*detail,.009*wave)/max(.6,dist),.001,.999)).rgb;
        float fresnel=pow(1.-clamp(view.y,0.,1.),3.);
        rgb=mix(albedoRGB*vec3(.41,.65,.88),reflectedColor*vec3(.92,.91,1.),.42+.45*fresnel);
        float sparkle=pow(max(0.,dot(normalize(vec3(.016*detail,1.,.14*wave)),normalize(sun+view))),420.);
        rgb+=vec3(1.,.64,.32)*sparkle;
        rgb+=vec3(.12,.135,.16)*smoothstep(.85,1.15,wave);
    }
    if(fog){
        float haze=1.-exp(-.32*dist*dist);
        float mist=.13*exp(-abs(p.y-level)/(.041*span))*smoothstep(.32,1.15,dist);
        haze+=mist*(.7+.3*sin(p.x*.47+t*.42+sin(.84*p.z+t*.25)));
        rgb=mix(rgb,mix(vec3(.73,.38,.47),vec3(.99,.59,.41),pow(max(dot(-view,sun),0.),14.)),min(.90,haze));
    }
    if(rain) rgb=mix(rgb,rgb*vec3(.72,.84,.92)+vec3(.017,.024,.035),.78);
    pixel=vec4(rgb,1.);
}
