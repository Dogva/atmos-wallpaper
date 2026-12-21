#version 330 core
in vec2 q;
flat in vec4 info;
out vec4 pixel;
uniform vec3 ink;
uniform int kind;
uniform float opacity,t;
void main(){
 float r=length(q),a=1.-smoothstep(.33,1.,r);
 vec3 c=ink;
 if(kind==0){a=info.x<1.?1.-smoothstep(.04,.22,abs(r-.75)):a*.62;}
 if(kind==3||kind==4)a=exp(-8.*r*r)+exp(-90.*r*r);
 if(kind==6){float y=abs(q.x)*sin(t*5.+info.y)*.65-.23*sin(3.*abs(q.x));a=(1.-smoothstep(.09,.2,abs(q.y-y)))*(1.-smoothstep(.6,1.,abs(q.x)));}
 if(kind==7){float h=(q.y+1.)*.5,w=abs(q.x);float radius=(h*.84+.03)*(.76+.24*sin(floor(h*32.)*73.6+info.y));a=max(1.-smoothstep(.02,.04,w),step(w,radius)*(1.-step(.92,h)));}
 if(kind==8){vec2 p=q;p.y+=.16*sin(5.*t+info.y+p.x*4.)*min(p.x,0.);
 float body=length((p-vec2(.2,0.))*vec2(1.4,2.4));a=1.-smoothstep(.94,1.,body);c=mod(info.w,3.)<1.?vec3(1.,.42,.1):vec3(1.,.88,.72);
 if(length(p-vec2(.4,.1))<.21||length(p-vec2(-.1,-.15))<.23)c=vec3(.97,.24,.05);
 if(length(vec2(p.x-.66,abs(p.y)-.18))<.06)c=vec3(.04,.08,.14);
 if(p.x<-.35&&abs(p.y)<(-p.x-.31)*.62){c=vec3(1.,.84,.58);a=.77;}}
 float life=info.x;
 if(kind==9){
   float age=life;
   float width=max(.018,.65*fwidth(r));
   float outer=1.-smoothstep(0.,width*1.6,abs(r-.79));
   float inner=1.-smoothstep(0.,width*1.3,abs(r-.54));
   a=(outer+.46*inner*smoothstep(.08,.29,age))*(.7+.3*cos(q.x*5.));
   life=pow(1.-age,1.35)*smoothstep(0.,.07,age);
 }
 pixel=vec4(c,clamp(a*opacity*life,0.,1.));
}
