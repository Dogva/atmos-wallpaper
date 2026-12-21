#version 330 core
// Finite spot lights integrated along the camera ray, cut short by the floor
// and the projected car. Scattering changes with rain and moving mist.
in vec2 uv;
out vec4 pixel;
uniform sampler2D maskMap,air;
uniform sampler3D grain;
uniform vec3 sourcePos[4],eye,rightDir,backDir;
uniform vec4 power,spot[4],airState;
uniform vec2 fov,shift;
uniform bool fog;
uniform float rainRate;
void main(){
    vec2 st=vec2(uv.x,1.-uv.y);
    vec2 image=(uv*2.-1.-shift)*fov;
    vec3 ray=rightDir*image.x+vec3(0.,image.y,0.)-backDir;
    float depth=min(30.,eye.y/max(.001,-ray.y));
    if(texture(maskMap,st).r>.5)depth=min(depth,8.75);
    vec4 weather=texture(air,st);
    float mist=weather.a;
    float w=fog?(.45+mist*.82):0.;
    vec3 radiance=vec3(.002,.0036,.0064)*w*min(1.,depth*.033)*(.55+mist);
    vec3 wind=rightDir*(.59*airState.y+airState.z*1.25)+vec3(0.,.35*airState.z,0.);
    for(int i=0;i<4;i++){
        if(power[i]<.001)continue;
        bool head=i>=2;
        vec3 toLamp=sourcePos[i]-eye;
        float centre=-dot(toLamp,backDir);
        float near=max(.25,centre-(head?6.5:7.));
        float far=min(depth,centre+(head?.18:6.5));
        if(far<=near)continue;
        // Reject rays that miss the scattering volume.
        vec3 closest=ray*clamp(dot(ray,toLamp)/dot(ray,ray),near,far)-toLamp;
        if(dot(closest,closest)>(head?24.:79.))continue;
        float integral=0.;
        for(int j=0;j<16;j++){
            float u=(float(j)+.5)/16.;
            float d=far-(far-near)*(head?u*u:u);
            vec3 delta=ray*d-toLamp;
            float r2=dot(delta,delta);
            float cosAngle=dot(delta,spot[i].xyz)*inversesqrt(max(.00001,r2));
            float cone=smoothstep(spot[i].w,mix(spot[i].w,1.,.82),cosAngle);
            if(cone<=0.)continue;
            vec3 a=(eye+ray*d-wind)*.047;
            float local=texture(grain,a).r*.73+texture(grain,a*2.41).r*.27;
            float media=w*(.24+local*1.32)+rainRate*.098;
            integral+=media*cone*(head?2.*u:1.)/((head?.3:.7)+r2);
        }
        vec3 tint=head?vec3(1.,.68,.34):i==0?vec3(.57,.76,1.):vec3(1.,.86,.54);
        radiance+=power[i]*tint*integral*((far-near)/16.)*(head?.080:.050);
    }
    pixel=vec4(radiance,1.);
}
