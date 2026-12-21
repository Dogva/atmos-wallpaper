#version 330 core
// Streaks aligned with velocity for rain and spray, small discs for beads and moths.
//#include "common.glsl"
layout(location=0) in vec4 body;
layout(location=1) in vec4 axis;
layout(location=2) in vec4 state;
uniform bool baked;
uniform float extraSky;
out vec2 at;
flat out vec3 energy;
flat out vec4 kind;
void main(){
    int j=gl_VertexID;
    at=vec2((j==1||j==2||j==4)?1.:-1.,(j==2||j==4||j==5)?1.:-1.);
    kind=state;
    vec4 q=vp*vec4(body.xyz,1.),r=vp*vec4(body.xyz+axis.xyz,1.);
    vec2 line=(r.xy/r.w-q.xy/q.w)*resolution*.5;
    float len=length(line);
    vec2 dir=len>.01?line/len:vec2(0.,1.);
    float metre=resolution.y/(2.*lens.y*q.w);
    float width=body.w*metre;
    // The lens is focused on the car. Nearer drops spread into soft streaks.
    float blur=state.x==0.?max(0.,4.6/q.w-.62)*resolution.y/1440.*1.5:0.;
    float wide=sqrt(width*width+blur*blur);
    float least=state.x==3.?1.9:.86;
    float radius=max(least*max(1.,resolution.y/1440.),wide);
    float cover=min(1.,width/radius);
    gl_Position=mix(q,r,.5+.5*at.y);
    gl_Position.xy+=(at.x*vec2(dir.y,-dir.x)+at.y*dir)*radius*(2./resolution)*gl_Position.w;
    vec3 light=lightAt(body.xyz,.035);
    vec3 sky=vec3(.030,.042,.068);
    if(baked){
        // Match the thin rain in the original camera exposure. Light picks up
        // drops approaching the lens and those crossing the actual cones.
        if(state.x==0.){
            float focus=1.-smoothstep(7.,26.,q.w);
            vec3 fill=vec3(.018,.023,.030)*(.55+.45*focus);
            energy=(fill+light*(3.4+5.4*focus))*axis.w*cover;
        }else if(state.x==1.){
            energy=(sky*1.32+light*1.12)*axis.w*(.28+.72*cover);
        }else if(state.x==2.){
            energy=(sky+light*1.25)*axis.w*(.30+.40*state.z);
        }else{
            float beat=.65+.35*cos(state.z);
            vec3 near=vec3(0.);
            for(int i=0;i<2;i++){
                vec3 v=body.xyz-sourcePos[i];
                near+=tint(i)*power[i]/(.22+dot(v,v));
            }
            energy=(near*1.28+sky*.36)*beat;
            gl_Position.xy-=at.x*vec2(dir.y,-dir.x)*radius*(.21/resolution)*gl_Position.w;
        }
    }else if(state.x==0.){
        // Backlit water is far brighter than its surroundings.
        float far=smoothstep(27.,9.,q.w);
        energy=(sky*1.25+light*5.2)*axis.w*cover*(.35+.65*far)*1.5;
    }else if(state.x==1.){
        energy=(sky*2.1+light*3.3)*axis.w*(.35+.65*cover);
    }else if(state.x==2.){
        float glint=.35+.65*pow(fract(state.z*7.3),3.);
        energy=(sky*1.6+light*1.8+vec3(.05,.032,.014)*power.z*step(1.5,state.w))*axis.w*glint;
    }else{
        float beat=.55+.45*cos(state.z);
        vec3 near=vec3(0.);
        for(int i=0;i<2;i++){vec3 v=body.xyz-sourcePos[i];near+=tint(i)*power[i]/(.22+dot(v,v));}
        energy=(near*.62+vec3(.012,.015,.020))*beat;
    }
    // Keep the original projected raindrop width and extend the visible frustum.
    gl_Position.y=(gl_Position.y-extraSky*gl_Position.w)/(1.+extraSky);
}
