#version 330 core
uniform int kind;
uniform vec2 center,span,res;
uniform float size,t,bend,travel,seed,ground;
uniform bool splashes;
out vec2 q;
flat out vec4 info;
float hash(float x){return fract(sin(x*53.73+seed)*4138.312);}
void main(){
 int j=gl_VertexID%6;float i=float(gl_VertexID/6);
 q=vec2((j==1||j==2||j==4)?1.:-1.,(j==2||j==4||j==5)?1.:-1.);
 float u=hash(i+1.),v=hash(i+774.),z=hash(i+62.),r=hash(i+342.),a=r*6.28318,depth=.42+z*.7;
 vec2 p=vec2(u,v),s=vec2(.003)*depth*size;float tilt=0.,life=1.;
 if(kind==0){
 float f=v+t*(.74+z*.89),cycle=floor(f);u=hash(i*32.+cycle);float h=mix(ground,1.,hash(i*8.+cycle));
 float age=fract(f);p=vec2(fract(u+travel*.093),age*h*1.22);s=vec2(.00075,.017)*depth*size;tilt=-bend*.26;
 if(age>.82){life=splashes?(1.-age)/.18:0.;s=vec2(.013,.003)*(1.-life)*depth*size;p.y=h;tilt=0.;}
 }else if(kind==1||kind==2){p=fract(p+vec2(.024*travel+.024*sin(t*1.7+a),t*.07*depth));if(kind==2){s*=vec2(2.2,.94);tilt=a+t*depth;}}
 else if(kind==3||kind==4||kind==5){life=.58+.42*sin(t*(.9+z*2.)+a);s*=2.;
 if(kind==3){p+=vec2(sin(.42*t+a)+.36*sin(t*.87+a),cos(.51*t+a*5.))*.074;s*=2.;}
 if(kind==5){s*=vec2(3.2,.31);p.x+=.016*sin(a+t*.81);}}
 else if(kind==6){p=vec2(fract(u+t*.047+.005*travel),v+.045*sin(t*.43+a));s*=vec2(3.,2.);}
 else if(kind==7){p=vec2(u,.5);s=vec2(.2,.5)*size*depth;p.y-=s.y/span.y;}
 else if(kind==8){float time=t*(.16+.056*r)+a;
 p=vec2(.5+.35*sin(time)+.092*cos(2.3*time+a),.5+.36*cos(time+a)+.09*sin(time*1.3));
 tilt=atan(-.36*sin(time+a)+.117*cos(time*1.3),.35*cos(time)-.212*sin(2.3*time+a));
 s=vec2(.044,.023)*size*depth;}
 if(kind==9){
   // Keep each impact fixed as the wavefront travels across the puddle.
   float cycle=v+t*(.65+.36*z);
   p=vec2(hash(i*31.+floor(cycle)),hash(i*61.+floor(cycle)+371.));
   float age=fract(cycle);
   s=vec2(.048,.0086)*size*depth*(.10+age);
   life=age;
 }
 p=center+(p-.5)*span;
 vec2 d=mat2(cos(tilt),sin(tilt),-sin(tilt),cos(tilt))*(q*s);
 if(kind==7)d.x+=(1.-q.y)*s.y*(.04*bend+.009*sin(t*1.7+a));
 gl_Position=vec4(2.*(p+d*vec2(res.y/res.x,1.))-1.,0.,1.);
 info=vec4(life,a,z,i);
}
