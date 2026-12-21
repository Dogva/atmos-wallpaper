vec2 full(vec2 st){return st*vec2(2560.,1440.);}

const vec2 CROWN[7]=vec2[7](vec2(1938.,620.),vec2(2015.,618.),vec2(2136.,612.),vec2(2186.,632.),
                            vec2(2279.,628.),vec2(2388.,648.),vec2(2542.,622.));
// Smooth turbulence. The high mip keeps neighbouring twigs together.
vec3 eddy(vec2 px,float size,float t){
    return textureLod(noise,vec3(px/size,t),3.).agr-vec3(.5,.5,.56);
}
// The original foreground matte includes pieces of the skyline between
// fronds. Anchor those pixels in plate space, including the rooftop lights
// above the skyline mask. Ease the neighbouring leaves into free motion.
float distanceToFacade(vec2 p,vec4 bounds){
    return length(max(max(bounds.xy-p,p-bounds.zw),vec2(0.)));
}
float skylineClearance(vec2 p){
    float d=distanceToFacade(p,vec4(1928.,558.,1968.,580.));
    d=min(d,distanceToFacade(p,vec4(2047.,542.,2114.,624.)));
    d=min(d,distanceToFacade(p,vec4(2049.,622.,2072.,647.)));
    d=min(d,distanceToFacade(p,vec4(2024.,650.,2034.,658.)));
    d=min(d,distanceToFacade(p,vec4(2196.,587.,2207.,611.)));
    d=min(d,distanceToFacade(p,vec4(2223.,588.,2254.,619.)));
    d=min(d,distanceToFacade(p,vec4(2192.,654.,2208.,663.)));
    d=min(d,distanceToFacade(p,vec4(2225.,639.,2235.,653.)));
    d=min(d,distanceToFacade(p,vec4(2296.,605.,2339.,628.)));
    d=min(d,distanceToFacade(p,vec4(2318.,626.,2339.,640.)));
    return max(d-2.,0.);
}
// Displacement of the photographed foliage in pixels of the 2560 plate.
vec2 sway(vec2 st,out float energy){
    vec4 amount=texture(motionMap,st);
    energy=0.;
    if(!wind||amount.r+amount.g<.004)return vec2(0.);
    vec2 px=full(st),move;
    float t=airState.w,clearance=0.;
    if(st.x<.6){
        // The crown leans from its trunk. Limbs and twigs follow at their own pace.
        vec4 j=texture(joints,vec2(clamp(px.x/740.,.01,.99)*.49,.5));
        energy=j.a;
        vec3 limb=eddy(px,760.,t*.021),twig=eddy(px+vec2(0.,900.),300.,t*.083);
        move=vec2(j.x*15.,-abs(j.x)*j.x*1.4);
        move+=vec2(44.,27.)*limb.xy*j.y;
        move+=vec2(30.,24.)*twig.yx*(.20*j.z+1.1*energy);
    }else{
        clearance=skylineClearance(px);
        if(clearance==0.)return vec2(0.);
        // Fronds swing about the top of their own trunk.
        float total=1e-4;
        move=vec2(0.);
        for(int i=0;i<7;i++){
            vec2 arm=px-CROWN[i];
            float near=exp(-dot(arm,arm)/2600.);
            vec4 j=texture(joints,vec2(.51+.48*clamp((CROWN[i].x-1890.)/670.,0.,1.),.5));
            float reach=length(arm)/55.;
            float side=eddy(vec2(atan(arm.y,arm.x)*55.+float(i)*97.,0.),420.,t*.11).x;
            float turn=(.085*j.y+.16*side*(.25+energy+.8*j.a))*min(reach,1.5);
            move+=near*(vec2(j.x*7.,0.)+vec2(-arm.y,arm.x)*turn);
            energy+=near*j.a;
            total+=near;
        }
        move/=total;energy/=total;
        move.x+=3.*eddy(px,330.,t*.06).x*energy;
        energy*=smoothstep(0.,16.,clearance);
    }
    vec3 leaf=texture(noise,vec3(px/62.+vec2(-t*.23,t*.04),t*.31)).gba-vec3(.48,.48,.5);
    vec2 flutter=leaf.xy*(st.x<.6?vec2(8.,7.):vec2(1.6,1.9))*energy;
    vec2 shift=move*amount.r+flutter*amount.g;
    if(st.x>=.6){
        // A large gust must never pull a second copy of a sign or beacon
        // into the sky. Soft-limit the complete offset, including flutter.
        float limit=.65*clearance;
        shift*=limit*inversesqrt(limit*limit+dot(shift,shift));
    }
    return shift/vec2(2560.,1440.);
}
