#version 330 core
// Relight the photographic layers with the simulated sky, water and lamps.
//#include "common.glsl"
in vec3 world;
out vec4 pixel;
uniform int surface;
uniform sampler2D backMap,frontMap,headMap,sheenMap,maskMap,motionMap,shellMap;
uniform sampler2D joints,windows,ripples,mist;
uniform sampler3D noise;
uniform bool rain,wind,water,twinkle,clouds;

//#include "foliage.glsl"
vec3 lampLayer(vec2 st,vec3 rgb){
    vec2 px=full(st);
    float p=mix(power.x,power.y,step(1140.,px.x));
    if(px.y>300.)p=max(power.x,power.y)*.75+.25*power.x;
    float l=dot(rgb,vec3(.21,.72,.07));
    float glass=smoothstep(.42,.85,l);
    vec3 off=mix(rgb*vec3(.030,.038,.055)+vec3(.0004,.0009,.0021),vec3(.010,.014,.022),glass);
    if(px.y>560.)off=mix(off,rgb,.6);
    vec3 housing=mix(rgb,rgb*.42*mix(vec3(1.),COOL,.5),(1.-glass)*(1.-smoothstep(300.,330.,px.y))*smoothstep(.02,.30,l));
    vec3 lit=housing+glass*(px.x<1140.?COOL:WARM)*.75;
    return mix(off,lit,min(p,1.))*max(1.,p);
}
vec3 backdrop(vec2 st){
    float gust;
    vec2 px=full(st);
    vec4 scenery=texture(backMap,st);
    vec4 mask=texture(maskMap,st);
    vec3 sky=st.y<.55?skyAt(st,0.):vec3(0.);
    vec3 far=scenery.rgb;
    if(px.y<740.){
        // Windows switch on and off, obstruction lights breathe out of step.
        float lit=twinkle?texture(windows,fract(st*vec2(640.,300.)/vec2(192.,32.))).r:.0;
        far*=mix(1.,lit,mask.b*(twinkle?.85:.93));
        float beat=twinkle?.5+.5*sin(airState.w*1.897522+floor(px.x/47.)*2.4):0.;
        far*=mix(1.,.12+1.9*beat*beat*beat,mask.a);
        far+=mask.b*far*.40*lit;
        // Rain curtains drift between the car park and the city.
        float curtain=texture(noise,vec3(px.x/2100.-airState.w*.006,px.y/5200.,airState.w*.004)).r;
        float veil=(1.-exp(-rainRate*(.10+.34*curtain*curtain)))*texture(motionMap,st).a;
        far=mix(far,vec3(.013,.033,.078)*(.7+.6*curtain),veil*smoothstep(1.,.0,mask.b*.6));
    }
    vec3 rgb=mix(sky,far,scenery.a);
    vec2 off=sway(st,gust);
    // Foliage swaying in from outside the photograph continues as a mirror image.
    vec2 from=abs(st-off);
    from=1.-abs(1.-from);
    vec4 front=texture(frontMap,from);
    if(px.x>1030.&&px.x<1262.&&px.y<846.){
        front=texture(frontMap,st);
        front.rgb=lampLayer(st,front.rgb);
    }else if(front.a>.003){
        // Leaves turn their pale undersides as a gust passes over the crown.
        float turn=texture(noise,vec3((px-off*2560.)/155.+vec2(-airState.w*.20,0.),airState.w*.10)).g;
        float lamp=power.x*pool((px-vec2(1090.,330.))/vec2(760.,420.));
        float under=smoothstep(.46,.82,turn)*gust;
        float upper=px.x<1200.?smoothstep(702.,600.,px.y):smoothstep(742.,690.,px.y);
        vec3 leaves=front.rgb*(1.+upper*(.45+1.9*under+5.*lamp));
        leaves+=vec3(.0011,.0026,.0042)*under*smoothstep(730.,420.,px.y);
        front.rgb=leaves+vec3(.0006,.0011,.0019)*upper;
    }
    rgb=mix(rgb,front.rgb,front.a);
    if(px.y>640.){
        vec4 m=texture(motionMap,st);
        if(m.g>.01&&px.y>690.){
            vec3 leafy=texture(backMap,st-off).rgb;
            // Street lights in the hedge blink as leaves cross them.
            float gap=texture(noise,vec3(px/36.,airState.w*(wind?.24:0.))).b;
            leafy*=mix(1.,.25+2.1*smoothstep(.28,.72,gap),m.b*(wind?1.:0.));
            rgb=mix(rgb,leafy,step(700.,px.y)*step(front.a,.5));
        }
    }
    return rgb;
}

vec3 pavement(vec2 st,vec4 mask){
    vec3 toEye=eye-world;
    float depth=dot(toEye,backDir),range=length(toEye);
    float graze=toEye.y/range;
    vec2 ground=vec2(dot(world-eye,rightDir),depth);
    vec2 slope=vec2(0.);
    if(water){
        slope=texture(ripples,vec2(st.x,1.-st.y)).rg;
        // Breeze crossing the standing water, finer and stronger in the gusts.
        float t=airState.w;
        vec3 a=texture(noise,vec3(ground*vec2(.42,.36)+vec2(-t*.050,t*.012),t*.035)).gba;
        vec3 b=texture(noise,vec3(ground.yx*vec2(1.31,1.47)+vec2(t*.07,-t*.17),t*.11)).gba;
        float calm=.30+.95*airState.y+.35*abs(airState.x);
        slope+=((a.xy-vec2(.48))*.012+(b.yz-vec2(.48,.5))*.0060)*calm;
    }
    // A tilted facet moves a mirrored light twice its angle, and the grazing
    // view stretches that along the ray. Lines and concrete never move.
    vec2 shift=vec2(slope.x*graze*2.4,slope.y*2.1)*(1565./vec2(2560.,1440.));
    shift=clamp(shift,vec2(-.030,-.085),vec2(.030,.085));
    vec3 base=texture(backMap,st).rgb;
    vec3 mirrored=vec3(0.),lamps=vec3(0.);
    for(int i=0;i<4;i++){
        vec2 p=st+shift*(.45+.36*float(i));
        p.y=max(p.y,.6165);
        mirrored+=texture(sheenMap,p).rgb;
        lamps+=texture(headMap,p).rgb;
    }
    mirrored*=.25;lamps*=.25;
    // The pale streak left of the car belongs to the street lamps.
    vec2 px=full(st);
    float street=pool((px-vec2(1100.,1390.))/vec2(125.,190.));
    mirrored*=mix(1.,.06+.94*max(power.x,power.y),smoothstep(.12,.6,street));
    vec3 rgb=base+mirrored+lamps*power.z;

    // The moving deck, reflected wherever water stands.
    float fresnel=.02+.98*pow(1.-graze,5.);
    vec2 up=vec2(st.x,2.*horizon-st.y)+vec2(-shift.x,shift.y*.8);
    vec3 sky=skyAt(clamp(up,vec2(0.,.0),vec2(1.,.55)),2.5);
    vec2 card=up+vec2(0.,156./1440.);
    float hidden=max(texture(backMap,card).a,texture(frontMap,card,2.).a);
    if(card.y>.49)hidden=1.;
    hidden=mix(hidden,0.,smoothstep(.10,.0,card.y));
    float light=dot(sky,vec3(.3,.4,.3));
    float wet=mask.g;
    vec3 reflected=sky*(1.-hidden);
    rgb*=mix(1.,clamp(.62+9.5*light*(1.-hidden),.55,1.65),wet*.62);
    rgb+=reflected*fresnel*(.16+.95*wet);

    // Direct light from the lamps and headlights on damp concrete.
    vec3 direct=vec3(0.);
    for(int i=0;i<4;i++){
        vec3 v=world-sourcePos[i];
        float r2=dot(v,v),c=dot(spot[i].xyz,v)*inversesqrt(r2);
        float cone=smoothstep(spot[i].w,mix(spot[i].w,1.,.75),c);
        direct+=tint(i)*power[i]*cone*sourcePos[i].y*inversesqrt(r2)/(i<2?30.+r2:2.2+r2)*(i<2?9.:1.5);
    }
    rgb+=(base*3.2+.0035)*direct*(1.+6.*abs(slope.y));
    // Crests of fresh rings catch the open sky.
    rgb+=(vec3(.10,.15,.25)*(.25+6.*light)+direct*.6)*clamp(-slope.y,0.,.05)*(.8+2.2*fresnel);
    return rgb;
}
vec3 bodywork(vec2 st,vec4 mask){
    vec4 shell=texture(shellMap,st);      // nose and up components, glass, gloss
    vec2 px=full(st);
    vec2 run=vec2(0.);
    if(rain&&shell.b>.02){
        // Water creeping down the glass bends what lies behind it.
        float t=airState.w;
        vec3 film=texture(noise,vec3(px.x/74.+airState.x*.02,px.y/210.-t*.047,t*.021)).gba-vec3(.48,.48,.5);
        vec3 trail=texture(noise,vec3(px.x/31.,px.y/330.-t*.013,t*.009)).gba-vec3(.48,.48,.5);
        run=(film.xy*vec2(5.5,4.)+trail.xy*vec2(5.,3.))*shell.b*min(1.5,rainRate);
    }
    vec2 at=st+run/vec2(2560.,1440.);
    vec3 rgb=texture(backMap,at).rgb+texture(headMap,at).rgb*power.z;
    if(shell.a>.01){
        vec3 n=vec3(shell.r*2.-1.,shell.g*2.-1.,0.);
        n.z=sqrt(max(0.,1.-dot(n.xy,n.xy)));       // the side that faces the lens
        n.xy+=run*.012;
        n=normalize(n);
        vec3 local=rayAt(st);
        vec3 ray=normalize(rightDir*local.x+vec3(0.,local.y,0.)-backDir);
        vec3 r=reflect(ray,n);
        float facing=clamp(dot(-ray,n),0.,1.);
        float fresnel=.045+.955*pow(1.-facing,5.);
        vec3 seen=vec3(dot(r,rightDir),max(r.y,.02),dot(r,backDir));
        // Toward the scene the live sky is visible, behind the camera a mirrored one stands in.
        seen.z=-max(abs(seen.z),.35);
        vec2 look=rowOf(seen);
        look.x=abs(fract(look.x*.5)*2.-1.);look.x=1.-look.x;
        vec3 sky=skyAt(vec2(look.x,clamp(look.y,-.03,.53)),3.2);
        float open=smoothstep(.02,.20,r.y)*smoothstep(.45,.92,n.y+.30*shell.b);
        rgb+=sky*open*fresnel*shell.a*(.40+.16*min(1.,rainRate))*(1.-.45*shell.b);
    }
    return rgb;
}
void main(){
    vec2 uv=gl_FragCoord.xy/resolution;
    vec2 st=vec2(uv.x,1.-uv.y);
    if(surface==3){ pixel=vec4(skyAt(st,0.),1.); return; }
    // Four taps cover the 4x4 dither of the half resolution air.
    vec2 tap=1./vec2(textureSize(mist,0));
    vec4 air=.25*(texture(mist,uv+tap*vec2(1.,1.))+texture(mist,uv+tap*vec2(-1.,1.))
                 +texture(mist,uv+tap*vec2(1.,-1.))+texture(mist,uv-tap));
    vec4 mask=texture(maskMap,st);
    vec3 rgb;
    if(surface==0)rgb=backdrop(st);
    else if(surface==1)rgb=pavement(st,mask);
    else{
        if(mask.r<.5)discard;
        rgb=bodywork(st,mask);
    }
    pixel=vec4(rgb*air.a+air.rgb,1.);
}
