#version 330 core
// Fixed-camera Cycles light transport, evaluated in linear RGB. Each atlas
// stores the in-scattered light followed by the direct light on the floor.
//#include "common.glsl"
in vec3 world;
out vec4 pixel;
uniform int surface;
uniform sampler2D backMap,frontMap,headMap,sheenMap,maskMap,motionMap;
uniform sampler2D headAtlasMap,streetAtlasMap,joints,windows,ripples,mist;
uniform sampler3D noise;
uniform bool rain,wind,water,twinkle,clouds,fog;
uniform vec2 cloudAtmos;
uniform float travel,humidity,extraSky;
//#include "foliage.glsl"

float cameraLod(){
    return max(0.,log2(float(textureSize(backMap,0).x)/resolution.x));
}
vec2 mirrorUV(vec2 p){
    return 1.-abs(1.-mod(p,2.));
}
// The high deck retains the Cycles sky's illuminated edges. The live storm
// volume casts changing shadows and transports lower cloud banks across it.
vec3 stormSky(vec2 st,vec3 original){
    vec3 low=skyAt(st,0.);
    if(!clouds)return low;
    float reach=1.-smoothstep(.255,.349,st.y);
    vec2 windUV=st*vec2(1.24,.76)-cloudAtmos*vec2(.24,.055);
    vec3 flow=texture(noise,vec3(windUV,cloudAtmos.y*.13)).agr-.5;
    vec3 curl=texture(noise,vec3(windUV*3.,cloudAtmos.y*.38)).bgr-.5;
    vec2 shift=(flow.xy*.012+curl.xy*.002)*reach;
    // Overlap moving sections of the painted deck. Phase is integrated wind
    // distance, independent of the playback clock and the display frame rate.
    float phase=cloudAtmos.x*.77+flow.z*.17+curl.y*.033;
    vec2 d=vec2(.073,.008)*reach;
    // Fade the high cloud lighting into the volumetric deck above the
    // original camera. Avoid reflecting the painted clouds across a seam.
    vec2 deck=st;
    if(extraSky>0. && st.y<.125){
        float t=clamp((st.y+extraSky)/(.125+extraSky),0.,1.);
        deck.y=.125*pow(t,1.+extraSky/.125);
    }
    vec2 a=mirrorUV(deck-shift-d*(fract(phase)-.5));
    vec2 b=mirrorUV(deck-shift-d*(fract(phase+.5)-.5));
    vec3 high=mix(textureLod(backMap,a,cameraLod()).rgb,textureLod(backMap,b,cameraLod()).rgb,
                  .5+.5*cos(6.2831853*phase));
    float scatter=dot(low,vec3(.26,.60,.14));
    float opening=smoothstep(.013,.107,scatter);
    float cover=clamp(.72-humidity,-.28,.72);
    vec3 result=high*clamp(.89+.28*opening+.12*flow.z+cover*.36,.62,1.36);
    result=mix(result,low,(.055+.064*opening)*reach);
    if(extraSky>0.)result=mix(result,low*vec3(.44,.49,.54),smoothstep(.01,.17,-st.y));
    return mix(original,result,smoothstep(.0,.17,reach));
}

vec3 backdrop(vec2 st,vec4 mask){
    vec4 scenery=texture(backMap,st);
    vec3 rgb=scenery.rgb;
    if(st.y<.54 && scenery.a<1.)rgb=mix(stormSky(st,rgb),rgb,scenery.a);
    if(mask.b>.001){
        vec2 uv=fract(st*vec2(640.,300.)/vec2(192.,32.));
        float lit=twinkle?.31+.81*texture(windows,uv).r:.07;
        rgb*=mix(1.,lit,mask.b);
    }
    vec2 px=full(st);
    float energy;
    vec2 shift=sway(st,energy);
    vec2 at=mirrorUV(st-shift);
    vec4 front=textureLod(frontMap,at,cameraLod());
    if(px.x>930.&&px.x<1350.&&px.y<846.){
        // The Cycles cutout includes the halo around the two lamp heads.
        // Restore just the metal housing and post when they lose power.
        float lamp=mix(power.x,power.y,smoothstep(1120.,1160.,px.x));
        float solid=texture(sheenMap,st).a;
        front.a=mix(solid,front.a,min(1.,lamp));
        float luma=dot(front.rgb,vec3(.21,.72,.07));
        vec3 glass=vec3(.004,.005,.006)+.006*front.rgb;
        vec3 off=mix(front.rgb*.16,glass,smoothstep(.085,.58,luma));
        off=mix(off,front.rgb,.64*smoothstep(330.,640.,px.y));
        front.rgb=mix(off,front.rgb,min(1.,lamp))*max(1.,lamp);
    }else if(wind && front.a>0.){
        float turn=texture(noise,vec3(at*vec2(10.,6.),airState.w*.03)).g;
        front.rgb*=1.+energy*(turn-.45)*.58;
    }
    return mix(rgb,front.rgb,front.a);
}

// First 5/7 of the atlas is the full frame. Last 2/7 is y=.60..1.0.
vec3 groundLight(sampler2D atlas,vec2 st){
    vec2 uv=vec2(st.x,(1.+max(.002,st.y-.60))*(5./7.));
    return textureLod(atlas,uv,cameraLod()).rgb;
}
vec3 pavement(vec2 st,vec4 mask,float head,float street){
    vec3 v=world-eye;
    float depth=max(1.,-dot(v,backDir));
    vec2 ground=vec2(dot(v,rightDir),depth);
    vec2 slope=vec2(0.);
    float crest=0.,height=0.;
    if(water){
        vec4 rings=texture(ripples,vec2(st.x,1.-st.y));
        vec3 breeze=texture(noise,vec3(ground*.075-vec2(travel/9.,0.),airState.w*.019)).rgb;
        slope=rings.xy+(breeze.gb-.5)*(.004+.005*airState.y);
        crest=rings.z;
        height=rings.w;
    }
    // Disturb only reflected light, leaving the car, painted lines and
    // concrete intact. A distant impact occupies fewer camera pixels.
    float wet=mix(.52,1.,mask.g);
    vec2 shift=clamp(slope,-.064,.064)*vec2(.62,.24)*wet/depth;
    vec2 at=vec2(st.x+shift.x,max(.614,st.y+shift.y));
    vec3 base=texture(backMap,st).rgb;
    vec3 mirror=textureLod(sheenMap,at,cameraLod()).rgb;
    vec3 lens=textureLod(headMap,at,cameraLod()).rgb;
    vec3 lights=street*groundLight(streetAtlasMap,at)+head*groundLight(headAtlasMap,at);
    float streetPatch=pool((st-vec2(.431,.958))/vec2(.05,.16));
    mirror*=mix(1.,street,smoothstep(.13,.61,streetPatch));
    vec3 lit=mirror+head*lens+lights;
    vec3 answer=base+lit;
    if(water){
        vec2 reflected=vec2(st.x,2.*horizon-st.y)+shift*3.;
        vec3 sky=skyAt(clamp(reflected,0.,.55),2.8);
        float glint=min(.16,crest)*wet;
        answer+=glint*(vec3(.128,.16,.21)+sky*1.55+lit*.85);
        float ripple=clamp(1.8*height-9.*slope.y,-.80,.90)*wet*.37;
        answer*=1.+ripple;
        answer+=vec3(.011,.014,.019)*max(0.,ripple)*(.95+2.*sky.g);
    }
    return answer;
}

void main(){
    vec2 uv=gl_FragCoord.xy/resolution;
    vec2 st=vec2(uv.x,1.-uv.y);
    vec4 mask=texture(maskMap,st);
    float head=.5*(power.z+power.w),street=.5*(power.x+power.y);
    vec4 bulb=texture(headMap,st);
    vec3 rgb;
    if(surface==3)rgb=stormSky(st,vec3(0.));
    else if(surface==0)rgb=backdrop(st,mask);
    else if(surface==1)rgb=pavement(st,mask,head,street);
    else{
        if(mask.r<.50)discard;
        rgb=texture(backMap,st).rgb+bulb.rgb*head;
    }
    if(fog){
        // Dynamic density changes the optical depth of the measured column.
        // Do not translate either beam, since its shadow belongs to the car.
        vec3 p=vec3(st*vec2(2.1,1.3)-vec2(travel/9.,0.),airState.w*.013);
        float billow=texture(noise,p).r*.70+texture(noise,p*2.+vec3(.11,.28,.0)).g*.30;
        float density=clamp(.998+(billow-.50)*.33+airState.z*.052+.034*(rainRate-1.),.68,1.36);
        if(surface==3)density*=1.-smoothstep(.0,.094,-st.y);
        float through=pow(max(.001,bulb.a),density);
        vec2 col=vec2(st.x,st.y*5./7.);
        vec3 scattering=textureLod(headAtlasMap,col,cameraLod()).rgb*head
                       +textureLod(streetAtlasMap,col,cameraLod()).rgb*street;
        rgb=rgb*through+scattering*density;
    }
    vec4 gas=texture(mist,uv);
    pixel=vec4(rgb*gas.a+gas.rgb,1.);
}
