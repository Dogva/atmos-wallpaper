#version 330 core
in vec2 uv;
in float power;
uniform bool rain;
out vec4 pixel;
void main(){
    if(rain){
        pixel=vec4(.52,.63,.82,power*(1.-abs(uv.x))*(1.-uv.y*.5-.5));
    }else{
        float r=length(uv);
        float g=exp(-r*5.)*.6+exp(-r*r*180.);
        pixel=vec4(1.45,.93,.28,power*g);
    }
}
