#version 330 core
// Light scattered toward the camera by humid air, and the exhaust plume.
// rgb is added to the picture, alpha is how much of the picture remains.
//#include "common.glsl"
in vec2 uv;
out vec4 pixel;
uniform sampler2D maskMap,plume;
uniform sampler3D noise;
uniform vec3 outlet;
uniform float travel;
uniform bool fog,exhaust,baked;

// Ordered pattern that cancels exactly over the 4x4 filter in scene.frag.
float dither4(){
    ivec2 p=ivec2(gl_FragCoord.xy)&3;
    int x=p.x^p.y,v=((x&1)<<3)|((p.y&1)<<2)|((x>>1&1)<<1)|(p.y>>1&1);
    return (float(v)+.5)/16.;
}
float bank(vec3 p){
    vec3 q=p+vec3(-travel,airState.w*.018,airState.w*.045);
    return .68*texture(noise,q/9.).r+.32*texture(noise,q.zxy/3.).r;
}
vec4 cubic(sampler2D map,vec2 u,vec2 size){
    vec2 p=u*size-.5,f=fract(p);p=floor(p);
    vec2 f2=f*f,f3=f2*f;
    vec2 w0=(1.-f)*(1.-f)*(1.-f)/6.,w1=(4.-6.*f2+3.*f3)/6.,w3=f3/6.,w2=1.-w0-w1-w3;
    vec2 s0=w0+w1,s1=w2+w3,t0=(p-.5+w1/s0)/size+vec2(0.),t1=(p+1.5+w3/s1)/size;
    return (texture(map,vec2(t0.x,t0.y))*s0.x+texture(map,vec2(t1.x,t0.y))*s1.x)*s0.y
          +(texture(map,vec2(t0.x,t1.y))*s0.x+texture(map,vec2(t1.x,t1.y))*s1.x)*s1.y;
}
void main(){
    vec2 st=vec2(uv.x,1.-uv.y);
    vec3 local=rayAt(st);
    vec3 ray=rightDir*local.x+vec3(0.,local.y,0.)-backDir;
    float depth=min(30.,ray.y<0.?eye.y/-ray.y:30.);
    bool body=texture(maskMap,st).r>.5;
    if(body)depth=min(depth,8.75);
    float scale=length(ray),dither=dither4();
    vec3 glow=vec3(0.);
    float through=1.;
    float humid=(fog?1.:0.)+.30*rainRate;
    if(!baked && humid>0.){
        for(int i=0;i<4;i++){
            if(power[i]<.002)continue;
            bool head=i>1;
            vec3 to=sourcePos[i]-eye;
            float centre=-dot(to,backDir),reach=head?5.6:7.5;
            float a=max(.4,centre-reach),b=min(depth,centre+(head?.25:reach));
            if(b<=a)continue;
            vec3 miss=ray*clamp(dot(ray,to)/dot(ray,ray),a,b)-to;
            if(dot(miss,miss)>(head?18.:58.))continue;
            // Equi-angular steps follow the inverse square falloff, so a few
            // samples resolve the bright throat of the beam without grain.
            float sum=0.,gap=max(length(miss),.02);
            float middle=dot(ray,to)/dot(ray,ray);
            float from=atan((a-middle)*scale/gap),until=atan((b-middle)*scale/gap);
            const int N=18;
            for(int k=0;k<N;k++){
                float x=gap*tan(mix(from,until,(float(k)+dither)/float(N)));
                float d=middle+x/scale,r2=x*x+gap*gap,r=sqrt(r2);
                vec3 p=eye+ray*d,v=p-sourcePos[i];
                float cone=smoothstep(spot[i].w,mix(spot[i].w,1.,head?.95:.72),dot(spot[i].xyz,v)/r);
                cone*=cone;
                if(cone<=.001)continue;
                // Droplets throw most light forward, so beams brighten toward the lens.
                float facing=dot(v,-ray)/(r*scale);
                float phase=head?.35+1.5*pow(max(facing,0.),3.):.85+.3*facing;
                float media=.30+1.25*bank(p);
                sum+=cone*phase*media*r2/((head?.30:.85)+r2)*exp(-r*(head?.30:.085));
            }
            glow+=tint(i)*power[i]*sum/float(N)*(until-from)/gap*(head?.034:.092)*humid;
        }
        if(fog){
            // A low, drifting layer over the wet concrete.
            float layer=0.;
            for(int k=0;k<7;k++){
                float d=mix(2.5,depth,(float(k)+dither)/7.);
                vec3 p=eye+ray*d;
                layer+=exp(-max(p.y,0.)*1.55)*smoothstep(.40,.85,bank(p*vec3(1.,1.6,1.)))*min(1.,d*.09);
            }
            layer*=max(0.,depth-2.5)*scale/7.*.030;
            float amount=1.-exp(-layer);
            vec3 tone=vec3(.012,.024,.050)+.9*lightAt(eye+ray*min(depth,13.),.25)*.16;
            glow+=tone*amount;
            through*=1.-.75*amount;
        }
    }
    if(exhaust){
        vec3 to=outlet-eye;
        float d=-dot(to,backDir);
        if(d<depth||(!body&&d<depth+1.)){
            vec3 p=eye+ray*d;
            vec2 q=vec2(dot(p-outlet,rightDir)/.02+148.,(p.y-outlet.y)/.02+14.);
            vec2 u=(q+.5)/vec2(176.,104.);
            if(all(greaterThan(u,vec2(.004)))&&all(lessThan(u,vec2(.996)))){
                float gas=cubic(plume,u,vec2(176.,104.)).r;
                if(gas>.002){
                    float curl=texture(noise,vec3(q/150.+vec2(airState.w*.045,-airState.w*.02),airState.w*.04)).g;
                    gas*=.62+.80*curl;
                    float cover=1.-exp(-gas*1.7);
                    vec3 tone=vec3(.052,.066,.098)+lightAt(p,.20)*5.5;
                    tone+=vec3(.15,.016,.008)*power.z*exp(-3.2*length(p-outlet-vec3(0.,.45,0.)));
                    // Thicker folds shade themselves.
                    tone*=mix(1.12,.66,smoothstep(.15,1.,gas));
                    float opacity=cover*(baked?.39:.70);
                    glow=mix(glow,tone,opacity);
                    through*=1.-opacity;
                }
            }
        }
    }
    pixel=vec4(glow,through);
}
