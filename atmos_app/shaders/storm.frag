#version 330 core
in vec3 world;
in float leaf;
out vec4 pixel;
uniform int surface;
uniform sampler2D plateMap,skyMap,canopyMap,maskMap,flexMap;
uniform sampler2D skyField,mistField,horizon,joints,waves,windows;
uniform vec2 resolution;
uniform vec3 eye,rightDir,backDir,sourcePos[4];
uniform vec4 power,spot[4];
uniform mat4 vp;
uniform bool wind,water,twinkle;


float pool(vec2 p,vec2 size){
    vec2 delta=p/size;
    return exp(-dot(delta,delta));
}
vec2 screenPos(int lamp){
    vec4 p=vp*vec4(sourcePos[lamp],1.);
    return (.5+p.xy/p.w*vec2(.5,-.5))*vec2(1280.,720.);
}

vec3 backdrop(vec2 st,vec3 mask){
    float skyline=texture(horizon,vec2(st.x,.5)).r;
    float edge=smoothstep(-.002,.003,st.y-skyline);
    vec3 rgb=mix(texture(skyField,vec2(st.x,1.-st.y/.48)).rgb,texture(skyMap,st).rgb,edge);
    float flex=wind?texture(flexMap,st).r:0.;
    vec2 offset=vec2(0.);
    if(flex>.001){
        float group=st.x<.5?st.x*1.84:.5+(st.x-.73)*1.8;
        vec4 angles=texture(joints,vec2(group,.5));
        float motion=(.60*angles.x+.30*angles.y+.10*angles.z);
        offset=flex*vec2(.009*motion,.002*motion*motion+.00037*angles.w+.0009*angles.z);
    }
    vec4 canopy=texture(canopyMap,st-offset);
    // Keep the original metal housings. Replace the fixed halo in the
    // source plate with scattering driven by the instantaneous lamp power.
    vec2 px=st*vec2(1280.,720.);
    if(px.x>450. && px.x<695. && px.y<225.){
        vec2 left=px-vec2(548.,150.);
        vec2 right=px-vec2(601.,129.);
        float housing=max(pool(left,vec2(21.,11.)),pool(right,vec2(22.,12.)));
        float post=(1.-smoothstep(5.5,7.,abs(px.x-573.)))*smoothstep(132.,136.,px.y);
        float support=(1.-smoothstep(1.5,3.,abs(px.y-138.+(px.x-573.)*.39)))
                        *step(560.,px.x)*step(px.x,587.);
        canopy.a*=max(max(post,support),smoothstep(.27,.35,housing));
        canopy.rgb*=mix(.065+.935*mix(power.x,power.y,step(574.,px.x)),1.,smoothstep(164.,217.,px.y));
    }
    rgb=mix(rgb,canopy.rgb,canopy.a);
    if(mask.b>.001){
        vec2 cell=fract(st*vec2(480.,220.)/vec2(192.,32.));
        float intensity=twinkle?texture(windows,cell).r:.06;
        rgb*=mix(1.,intensity,mask.b);
    }
    for(int i=0;i<2;i++){
        vec2 delta=px-screenPos(i)-vec2(i==0?2.:0.,-7.);
        float bulb=pool(delta,vec2(17.,6.));
        vec3 tint=i==0?vec3(.71,.85,1.):vec3(1.,.91,.69);
        float fade=smoothstep(.14,.54,bulb)*canopy.a;
        rgb*=mix(1.,.012+power[i]*.988,fade);
        rgb+=power[i]*tint*(.43*bulb+.115*pool(delta,vec2(24.,21.))+.016*pool(delta,vec2(54.,51.)));
    }
    return rgb;
}

vec3 car(vec2 st){
    vec3 rgb=texture(plateMap,st).rgb;
    vec2 px=st*vec2(1280.,720.);
    for(int i=2;i<4;i++){
        vec2 delta=px-screenPos(i)-vec2(i==2?6.:9.,-1.);
        delta.y-=delta.x*.14;
        float core=pool(delta,i==2?vec2(22.,9.):vec2(12.,10.));
        float halo=pool(delta,vec2(32.,25.));
        float influence=max(smoothstep(.025,.42,core),halo);
        rgb*=mix(1.,.009+.991*power[i],influence);
        rgb+=vec3(1.,.52,.16)*power[i]*(.17*core+.012*halo);
    }
    float markers=max(pool(px-vec2(595.,522.),vec2(12.,8.)),pool(px-vec2(411.,464.),vec2(6.,10.)));
    rgb*=mix(1.,.03+.97*power.z,smoothstep(.05,.56,markers));
    return rgb;
}

vec3 pavement(vec2 st,float mask){
    vec3 v=world-eye;
    vec2 coords=vec2(dot(v,rightDir),-dot(v,backDir)-2.95);
    vec2 point=(coords*20.+vec2(192.,0.))/vec2(384.,240.);
    vec2 slope=vec2(0.);
    if(water && mask>.001 && all(greaterThan(point,vec2(0.))) && all(lessThan(point,vec2(1.)))){
        slope=vec2(textureOffset(waves,point,ivec2(1,0)).r-textureOffset(waves,point,ivec2(-1,0)).r,
                   textureOffset(waves,point,ivec2(0,1)).r-textureOffset(waves,point,ivec2(0,-1)).r);
    }
    vec2 shift=clamp(slope,-.085,.085)*vec2(.060,-.025)*mask;
    vec3 rgb=textureLod(plateMap,st+shift,max(0.,log2(textureSize(plateMap,0).x/resolution.x))).rgb;
    vec2 px=st*vec2(1280.,720.);
    float amber=smoothstep(0.,.6,(rgb.r-rgb.b)/(.002+rgb.r));
    for(int i=2;i<4;i++){
        vec2 mirror=px-vec2(screenPos(i).x+6.,643.);
        float poolMask=pool(mirror,vec2(38.,104.))*max(amber,pool(mirror,vec2(27.,69.)));
        float dark=1.-min(1.,power[i]);
        // Recover wet asphalt detail underneath the original amber reflections.
        float sheen=dot(rgb,vec3(.32,.53,.15));
        float roughness=textureLod(plateMap,st-vec2(.205,0.),0.).g;
        vec3 unlit=vec3(.60,.78,1.)*(.0018+min(.008,.60*roughness)+.005*sqrt(sheen));
        rgb=mix(rgb,unlit,dark*smoothstep(.014,.47,poolMask));
        rgb*=1.+max(0.,power[i]-1.)*poolMask;
        vec3 vLight=world-sourcePos[i];
        float cone=smoothstep(spot[i].w,.992,dot(normalize(vLight),spot[i].xyz));
        rgb+=vec3(1.,.49,.16)*power[i]*mask*cone*(.078+length(slope)*.74)/(.6+dot(vLight,vLight));
    }
    float crest=length(slope)*mask;
    rgb*=1.+crest*1.7;
    return rgb+vec3(.17,.23,.32)*crest;
}

void main(){
    vec2 st=gl_FragCoord.xy/resolution;
    vec3 mist=texture(mistField,st).rgb;
    st.y=1.-st.y;
    vec3 mask=texture(maskMap,st).rgb;
    vec3 rgb;
    if(surface==0)rgb=backdrop(st,mask);
    else if(surface==1)rgb=pavement(st,mask.g);
    else if(surface==2){
        if(mask.r<.5)discard;
        rgb=car(st);
    }else{
        rgb=mix(vec3(.00012,.00021,.00031),vec3(.00065,.0012,.0016),leaf*leaf);
    }
    pixel=vec4(rgb+mist,1.);
}
