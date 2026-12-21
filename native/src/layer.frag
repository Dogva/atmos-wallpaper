#version 330 core
in vec2 uv;
out vec4 pixel;
uniform int kind;
uniform vec3 ink,low,high,mid;
uniform vec2 center,span,res,axis;
uniform float t,travel,opacity,size,coverage,seed;
uniform bool mapped;
uniform sampler2D picture;
uniform int count;
uniform vec2 points[256];
float hash(vec2 p){return fract(sin(dot(p,vec2(53.71,91.531))+seed)*12427.213);}
float field(vec2 p){vec2 a=floor(p),q=fract(p);q=q*q*(3.-2.*q);return mix(mix(hash(a),hash(a+vec2(1,0)),q.x),mix(hash(a+vec2(0,1)),hash(a+1.),q.x),q.y);}
void main(){
 vec2 d=(uv-center)*res/res.y;
 vec3 c=ink;float a=1.,aa=1./res.y;
 if(kind==0||kind==1){
 if(kind==1){bool inside=false;for(int i=0,j=count-1;i<count;j=i++){vec2 p=points[i],q=points[j];if((p.y>uv.y)!=(q.y>uv.y)&&uv.x<(q.x-p.x)*(uv.y-p.y)/(q.y-p.y)+p.x)inside=!inside;} if(!inside)discard;}
 float q=dot((uv-.5)*res,axis)/dot(res,abs(axis))+.5;
 c=mapped?texture(picture,(uv-.5)/span+.5).rgb:mix(mix(low,mid,min(1.,q*2.)),high,max(0.,q*2.-1.));
 }else if(kind==2){vec2 st=(uv-center)/span+.5;if(any(greaterThan(abs(st-.5),vec2(.5))))discard;vec4 pic=texture(picture,st);c*=pic.rgb;a=pic.a;}
 else if(kind==3){float r=length(d)/(size*(1.+.035*sin(t*2.+seed)));a=exp(-r*r*4.5);}
 else if(kind==4){a=1.-smoothstep(size-aa,size+aa,length(d));}
 else if(kind==5){float x=uv.x*6.+seed;float y=center.y+size*(.047*sin(x*1.22)+.019*sin(x*2.91)+.006*sin(x*8.)+.002*sin(x*22.));a=smoothstep(y-aa,y+aa,uv.y);}
 else if(kind==6){float x=uv.x*5.;float z=uv.y-center.y-size*(.08*sin(x+t*.28)+.05*sin(x*1.6-t*.34));a=.36*exp(-z*z*30.)+.46*pow(.5+.5*cos(130.*z),8.)*exp(-z*z*64.);}
 else if(kind==7){
 vec2 q=vec2(uv.x*res.x/res.y,uv.y*1.9)*3./size-vec2(travel*.18+t*.025,0.);
 float f=0.,k=.52;for(int j=0;j<6;j++){f+=k*field(q);k*=.51;q=mat2(1.6,1.2,-1.2,1.6)*q+vec2(2.,t*.018);}
 a=smoothstep(.62-coverage*.53,.9-coverage*.5,f)*(1.-smoothstep(.6*span.y,span.y,uv.y));
 c=mix(low,ink,smoothstep(.25,.78,f));}
 else if(kind==9){
   // The lighthouse rotates in a horizontal plane seen from slightly below.
   float phase=.78*t+.4;
   vec2 axis3=vec2(cos(phase),.17*sin(phase));
   vec2 dir=normalize(axis3);
   float along=abs(dot(d,dir));
   float crossDist=abs(dot(d,vec2(-dir.y,dir.x)));
   float range=along/(size*length(axis3));
   float spread=.066*size*range;
   float side=1.-smoothstep(0.,spread+aa,crossDist);
   float cone=side*max(0.,1.-range)*(.23+.77*abs(axis3.x));
   float flare=pow(abs(sin(phase)),24.);
   float r=length(d)/size;
   float lamp=1.-smoothstep(0.,.052+.085*flare,r);
   float core=1.-smoothstep(0.,.022,r);
   a=clamp(cone*.64+lamp*(.28+.72*flare)+core,0.,1.);
   c=mix(c,vec3(1.,1.,.91),core);
 }
 else if(kind==10){
   vec2 p=(uv-center)/span+.5;
   if(any(greaterThan(abs(p-.5),vec2(.5))))discard;
   float u=p.x;
   float fold=7.*u+.45*t+.93*sin(10.*u-.34*t);
   float curl=sin(3.*fold-.62*t+sin(21.*u+.3*t));
   float base=.71+.098*sin(fold)+.029*curl;
   float strand=119.*u+6.*curl+3.*sin(31.*u-t);
   float flux=.65+.22*curl+.08*sin(strand)+.05*sin(2.7*strand);
   float h=(p.y-base+.55)/.65;
   a=flux*min(1.,5.*min(u,1.-u))*smoothstep(0.,.84,h)*(1.-smoothstep(.84,.96,h));
   c=mix(low,ink,smoothstep(.44,.78,h));
 }
 else if(kind==11){
   float event=floor((t+.32)/3.6),age=mod(t+.32,3.6);
   if(age>=1.1)discard;
   vec2 start=vec2(.96-.22*hash(vec2(event,1.)),.05+.22*hash(vec2(event,2.)));
   vec2 velocity=vec2(-.64,.62)*span*res/res.y;
   vec2 delta=d-(start-.5)*span*res/res.y-age*velocity;
   float scale=size/900.;
   vec2 dir=normalize(velocity);
   float len=length(velocity)*min(.48,age);
   float along=-dot(delta,dir);
   float dist=abs(dot(delta,vec2(-dir.y,dir.x)));
   float tail=1.-clamp(along/max(len,aa),0.,1.);
   float r=length(delta)/scale;
   float core=1.-smoothstep(1.,2.1,r);
   float trail=1.-smoothstep(.35*scale*tail,scale*tail+aa,dist);
   trail+=.3*exp(-dist/(2.6*scale));
   a=clamp(core+.7*exp(-r*.29)+step(0.,along)*tail*trail,0.,1.)
      *min(1.,min(5.*age,(1.1-age)*2.4));
   c=mix(c,vec3(1.),core);
 }
 pixel=vec4(c,a*opacity);
}
