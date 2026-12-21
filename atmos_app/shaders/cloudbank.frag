#version 330 core
// Integrate extinction and moonlight through layers of suspended water.
// The transported water field supplies the large structures. Noise in world
// space resolves smaller features below the atmospheric grid spacing.
in vec2 uv;
out vec4 pixel;
uniform bool clouds;
uniform vec4 airState;
uniform sampler2D air;
uniform sampler3D grain,cells;

float noise3(vec3 p){return texture(grain,(p+.5)/64.).r;}
float roundness(vec3 p){return texture(cells,p/8.).r;}
float bank(vec3 p){
    return .43*noise3(p)+.27*noise3(p.yzx*2.07)+.18*noise3(p.zxy*4.24)+.12*noise3(p*9.25);
}

void main(){
    vec2 st=vec2(uv.x,(1.-uv.y)*.48);
    vec2 sky=vec2(st.x-.5,.545-st.y);
    float horizon=1.-smoothstep(.04,.59,sky.y);
    vec2 toMoon=(st-vec2(.239,.185))*vec2(1.41,2.27);
    float gleam=exp(-dot(toMoon,toMoon)*3.65);
    vec3 clear=mix(vec3(.0015,.004,.015),vec3(.014,.031,.068),horizon);
    clear+=gleam*vec3(.014,.024,.055);
    if(!clouds){
        vec2 cell=st*vec2(943.,531.);
        float star=fract(dot(floor(cell),vec2(.712673,.033559))+noise3(vec3(floor(cell),7.)));
        clear+=vec3(.068,.090,.13)*smoothstep(.992,1.,star)*exp(-15.*dot(fract(cell)-.5,fract(cell)-.5));
        pixel=vec4(clear,1.);
        return;
    }
    vec4 a=texture(air,vec2(.05+.90*st.x,.08+st.y*1.75));
    float moisture=.245*(a.g-.265)+.042*a.b;
    float offset=airState.z*1.7;
    vec3 ray=vec3(sky.x*1.74,sky.y,1.)/(sky.y+.18);
    vec3 p=ray*7.1+vec3(12.-offset,8.+.083*offset,19.+.13*offset);
    vec3 light=vec3(-.47,.64,.70);
    float distortion=noise3(p*2.76+vec3(0.,offset*.51,0.));
    p+=vec3(distortion-.5,0.,distortion*.35)*.43;
    p+=.043*(noise3(16.*p)-.5);
    float transmit=1.;
    vec3 radiance=vec3(0.);
    vec3 rim=vec3(.024,.061,.138)+gleam*vec3(.210,.251,.37)+vec3(.048,.036,.039)*horizon;
    vec3 shade=mix(vec3(.0012,.005,.020),vec3(.009,.019,.042),horizon);
    for(int i=0;i<12;i++){
        float h=float(i)/11.;
        vec3 samplePos=p+ray*(h-.5)*.64;
        samplePos.y+=h*1.10+a.b*.16;
        float envelope=abs(2.*h-1.);
        float base=bank(samplePos);
        vec3 edge=samplePos*1.81+vec3(base*.59,base*.91,airState.y*.026);
        float shape=.57*roundness(edge)+.27*roundness(edge*2.53)+.16*roundness(edge*5.19);
        float f=.57*base+.43*shape;
        f+=.045*(noise3(samplePos*19.+vec3(offset*.54,0.,0.))-.5);
        float density=clamp((f+moisture-.466-.16*envelope*envelope)*10.,0.,1.);
        float shadow=.64*bank(samplePos+.37*light)+.36*roundness(edge+.56*light);
        float scatter=exp(-max(0.,(shadow+moisture-.427)*18.))
                       *(.35+.65*h);
        vec3 source=shade+rim*(scatter*.82+.021)*(1.-density*.61);
        float opacity=1.-exp(-1.11*density);
        radiance+=transmit*source*opacity;
        transmit*=1.-opacity;
        if(transmit<.007)break;
    }
    float veil=bank(p*1.66+vec3(2.71,offset*.37,12.));
    vec3 skyLight=clear+rim*(.07+.39*gleam)*(.31+1.18*veil);
    pixel=vec4(radiance+transmit*skyLight,1.);
}
