#version 440
// Implicit rounded 3D liquid volume. Front intersections are analytic;
// transmitted rays find the back interface with a bounded tiered search.
layout(location=0) in vec2 qt_TexCoord0;
layout(location=0) out vec4 fragColor;
layout(std140,binding=0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 accent;
    vec4 specular;
    vec4 motion; // shimmer, tip bend, pulse, effects gate
    vec4 optics; // yaw (radians), body/sphere/cornea/foot variant, eye gaze x/y
    vec4 rendering; // quality tier 0..2, liquid translucency 0..0.35
    vec4 curve0;
    vec4 curve1;
    vec4 curve2;
    vec4 curve3;
    vec4 bounds;
    vec4 pose; // pitch, roll (radians), local X/Y scale minus one
};
mat2 envSpinMat;
vec3 gWhite;
vec3 gWaterLight;

// Smooth polynomial minimum eliminates hard segment creases on chibi limbs.
float smin(float a, float b, float k) {
    float h=max(k-abs(a-b),0.0)/max(k,0.00001);
    return min(a,b)-h*h*k*0.25;
}
vec4 curve(float t) {
    float u=1.0-t;
    vec3 p=curve0.xyz*u*u*u+curve1.xyz*3.0*u*u*t+curve2.xyz*3.0*u*t*t+curve3.xyz*t*t*t;
    return vec4(p,mix(curve0.w,curve3.w,t));
}
// A smooth 16-segment tapered chiral-free volume with blended spherical joins.
float field(vec3 p) {
    float d=100.0;
    const int STEPS=16;
    const float inv=1.0/16.0;
    vec4 a=curve(0.0);
    for(int i=0;i<STEPS;i++) {
        vec4 b=curve(float(i+1)*inv);
        vec3 v=b.xyz-a.xyz;float t=clamp(dot(p-a.xyz,v)/max(dot(v,v),0.00001),0.0,1.0);
        float seg=length(p-mix(a.xyz,b.xyz,t))-mix(a.w,b.w,t);
        d=smin(d,seg,0.065);
        a=b;
    }
    return d;
}
vec3 normalAt(vec3 p) {
    const vec2 e=vec2(0.001,0.0);
    return normalize(vec3(field(p+e.xyy)-field(p-e.xyy),field(p+e.yxy)-field(p-e.yxy),field(p+e.yyx)-field(p-e.yyx))+vec3(0,0,0.000001));
}
void sphereHit(vec3 o,vec3 d,vec4 s,inout float nearest,inout float along,float t) {
    vec3 p=o-s.xyz;float b=dot(p,d),h=b*b-dot(p,p)+s.w*s.w;
    if(h<0.0)return;
    float hit=-b-sqrt(h);
    if(hit>=0.0 && hit<nearest){nearest=hit;along=t;}
}
bool frontInterface(vec2 q,out vec3 p,out float along,out float minD2d,out vec4 bestCenter,out float bestAlong) {
    vec3 o=vec3(q,3.0),d=vec3(0,0,-1);float nearest=100.0;along=0.0;
    minD2d=100.0;float bestHardD2=100.0;bestCenter=curve0;bestAlong=0.0;
    const int STEPS=16;
    const float inv=1.0/16.0;
    vec4 a=curve(0.0);
    for(int i=0;i<STEPS;i++) {
        float t=float(i)*inv;
        vec4 b=curve(t+inv);
        // 2D projected tapered capsule distance for sub-pixel edge coverage.
        vec2 pa=q-a.xy,ba=b.xy-a.xy;
        float h2=clamp(dot(pa,ba)/max(dot(ba,ba),0.000001),0.0,1.0);
        float r2=mix(a.w,b.w,h2);
        float d2=length(pa-ba*h2)-r2;
        minD2d=smin(minD2d,d2,0.018);
        if(d2<bestHardD2){bestHardD2=d2;bestCenter=mix(a,b,h2);bestAlong=t+h2*inv;}

        sphereHit(o,d,a,nearest,along,t);
        vec3 axis=b.xyz-a.xyz;float len=length(axis);axis/=max(len,0.00001);
        vec3 offset=o-a.xyz;float oy=dot(offset,axis),dy=dot(d,axis),s=(b.w-a.w)/max(len,0.00001);
        vec3 ov=offset-axis*oy,dv=d-axis*dy;float radius=a.w+s*oy;
        float aa=dot(dv,dv)-s*s*dy*dy,bb=dot(dv,ov)-radius*s*dy,cc=dot(ov,ov)-radius*radius;
        float h=bb*bb-aa*cc;
        if(h>=0.0 && abs(aa)>0.00001) {
            float hit=(-bb-sqrt(h))/aa, y=oy+hit*dy;
            if(hit>=0.0 && y>=0.0 && y<=len && hit<nearest){nearest=hit;along=t+y/len*inv;}
        }
        a=b;
    }
    sphereHit(o,d,curve3,nearest,along,1.0);p=o+d*nearest;
    return nearest<99.0;
}
float backInterface(vec3 p,vec3 d) {
    float inside=0.0,outside=0.005;
    for(int i=0;i<12;i++){
        float f=field(p+d*outside);if(f>0.0)break;
        inside=outside;outside+=max(0.003,-f*.8);
    }
    for(int i=0;i<3;i++){
        float middle=(inside+outside)*.5;
        if(field(p+d*middle)<=0.0)inside=middle;else outside=middle;
    }
    return (inside+outside)*.5;
}
const vec3 L0_A=vec3(-0.889108419,0.400098801,-0.222277105);
const vec3 L0_H=vec3(-0.242535621,0.0,0.970142484);
const vec3 L0_V=vec3(0.388152838,0.916472018,0.0970382094);
const vec3 L1_A=vec3(0.792453706,0.5547176,-0.25358519);
const vec3 L1_H=vec3(-0.304775715,0.0,-0.952424169);
const vec3 L1_V=vec3(-0.528326452,0.832038701,0.169064462);
const vec3 L2_A=vec3(-0.692960799,0.61904496,0.369579077);
const vec3 L2_H=vec3(0.470588237,0.0,0.882352948);
const vec3 L2_V=vec3(0.54621613,0.785355568,-0.291315287);
const vec3 L3_A=vec3(0.880450904,0.176090181,0.440225452);
const vec3 L3_H=vec3(0.44721359,0.0,-0.89442718);
const vec3 L3_V=vec3(-0.15749985,0.984374046,-0.0787499249);
const vec3 L4_A=vec3(0.658145189,0.658145189,0.3656362);
const vec3 L4_H=vec3(0.48564294,0.0,-0.87415725);
const vec3 L4_V=vec3(-0.57532239,0.752891064,-0.31962356);
const vec3 L5_A=vec3(-0.232873216,0.931492865,-0.279447854);
const vec3 L5_H=vec3(-0.768221259,0.0,0.640184402);
const vec3 L5_V=vec3(0.596327186,0.363759607,0.715592623);
const vec3 LB_A=vec3(0.0995037183,-0.796029747,0.597022295);
const vec3 LB_H=vec3(0.986393929,0.0,-0.164398983);
const vec3 LB_V=vec3(0.130866483,0.605257511,0.785198927);
float boxLightBasis(vec3 direction, vec3 axis, vec3 horizontal, vec3 vertical, vec2 size) {
    float facing=dot(direction,axis);
    vec2 uv=vec2(dot(direction,horizontal),dot(direction,vertical))/max(0.001,facing);
    vec2 edge=abs(uv)-size;
    float distance=max(edge.x,edge.y);
    return (1.0-smoothstep(-0.045,0.055,distance))*step(0.0,facing);
}
float hash(vec2 p) { return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453); }
float ovalLightBasis(vec3 direction, vec3 axis, vec3 horizontal, vec3 vertical, vec2 size) {
    float facing=dot(direction,axis);
    vec2 uv=vec2(dot(direction,horizontal),dot(direction,vertical))/max(0.001,facing);
    uv/=size;
    return exp(-dot(uv,uv)*2.0)*step(0.0,facing);
}
vec3 environment(vec3 direction, vec3 hue) {
    direction=normalize(direction);
    // Private procedural light rig: no wallpaper/window/desktop texture.
    direction.xz=envSpinMat*direction.xz;
    vec3 sky=vec3(0.003,0.006,0.016)+hue*(0.020+0.060*pow(1.0-abs(direction.y),3.0));
    vec2 uv=vec2(atan(direction.x,direction.z)*9.0,(direction.y+0.35)*17.0);
    vec2 cell=floor(uv), local=abs(fract(uv)-0.5);
    vec2 aa=max(fwidth(uv),vec2(0.025));
    float windows=(1.0-smoothstep(0.17-aa.x,0.17+aa.x,local.x))
        *(1.0-smoothstep(0.29-aa.y,0.29+aa.y,local.y));
    windows*=step(0.68,hash(cell))*smoothstep(-0.28,0.08,direction.y)
        *(1.0-smoothstep(0.62,0.82,direction.y));
    sky+=mix(hue,gWhite,0.24)*windows*(rendering.x>1.5 ? 4.0 : rendering.x>0.5 ? 1.8 : 0.0);
    // Broad colored illumination surrounds the narrow white light catches.
    // The tint follows the material: blue gains a cyan edge, warm palettes
    // retain their amber light instead of receiving a fixed blue overlay.
    sky+=gWaterLight*ovalLightBasis(direction,L0_A,L0_H,L0_V,vec2(0.15,0.75))*26.0;
    sky+=gWaterLight*ovalLightBasis(direction,L1_A,L1_H,L1_V,vec2(0.22,0.37))*28.0;
    sky+=gWhite*ovalLightBasis(direction,L0_A,L0_H,L0_V,vec2(0.065,0.65))*100.0;
    sky+=gWhite*ovalLightBasis(direction,L1_A,L1_H,L1_V,vec2(0.12,0.25))*125.0;
    if (rendering.x>0.5) {
        sky+=gWhite*ovalLightBasis(direction,L2_A,L2_H,L2_V,vec2(0.045,0.11))*55.0;
        sky+=gWhite*ovalLightBasis(direction,L3_A,L3_H,L3_V,vec2(0.08,0.15))*110.0;
        sky+=gWhite*ovalLightBasis(direction,L4_A,L4_H,L4_V,vec2(0.055,0.10))*65.0;
    }
    sky+=gWhite*ovalLightBasis(direction,L5_A,L5_H,L5_V,vec2(0.18,0.10))*55.0;
    sky+=hue*boxLightBasis(direction,LB_A,LB_H,LB_V,vec2(0.70,0.06))*8.0;
    return sky;
}
float fresnel(float cosine) {
    float ior=optics.y>1.5 && optics.y<2.5 ? 1.376 : 1.333;
    float f0=pow((ior-1.0)/(ior+1.0),2.0);
    return f0+(1.0-f0)*pow(1.0-clamp(cosine,0.0,1.0),5.0);
}

vec3 film(vec3 color) {
    color*=1.25;
    // Compress light energy together, preserving the live panel hue instead
    // of desaturating each RGB channel into an unrelated cyan material.
    float peak=max(max(color.r,color.g),max(color.b,0.00001));
    float mapped=(peak*(2.51*peak+0.03))/(peak*(2.43*peak+0.59)+0.14);
    vec3 luminous=(color*(2.51*color+0.03))/(color*(2.43*color+0.59)+0.14);
    vec3 compressed=mix(color/peak*mapped,luminous,smoothstep(0.55,2.0,peak));
    return pow(clamp(compressed,0.0,1.0),vec3(1.0/2.2));
}

void main() {
    vec2 q=vec2(bounds.x+qt_TexCoord0.x*bounds.z,bounds.y+(1.0-qt_TexCoord0.y)*bounds.w);
    // Derivatives must stay in uniform control flow for glitch-free MSAA/SDF AA.
    float px=max(length(vec2(dFdx(q.x),dFdy(q.y))),0.006);
    float aa=px*1.15;
    vec3 surface;float along;float minD2d;vec4 bestCenter;float bestAlong;
    bool hit=frontInterface(q,surface,along,minD2d,bestCenter,bestAlong);
    float cov=1.0-smoothstep(-aa,aa,minD2d);
    if(cov<=0.002){fragColor=vec4(0);return;}
    float rotation=motion.x*0.10;
    envSpinMat=mat2(cos(rotation),-sin(rotation),sin(rotation),cos(rotation));
    vec3 hue=pow(accent.rgb/max(accent.a,.001),vec3(2.2));
    vec3 white=mix(pow(specular.rgb/max(specular.a,.001),vec3(2.2)),vec3(1),.28);
    gWhite=white;
    gWaterLight=vec3(hue.r,sqrt(hue.g*max(hue.g,hue.b)),hue.b);
    vec3 incident=vec3(0,0,-1);
    vec3 color;
    if(hit) {
        vec3 n=normalAt(surface);
        n.z=max(n.z,0.06);
        n=normalize(n);
        vec3 internal=refract(incident,n,1.0/1.333);float travel=backInterface(surface,internal);
        vec3 exitNormal=normalAt(surface+internal*travel),outgoing=refract(internal,-exitNormal,1.333);
        if(dot(outgoing,outgoing)<.001)outgoing=reflect(internal,-exitNormal);
        float f=fresnel(n.z);
        vec3 transmitted=environment(outgoing,hue);transmitted/=1.0+max(max(transmitted.r,transmitted.g),transmitted.b)*.35;
        transmitted*=exp(-((vec3(1)-hue)*1.35+.025)*travel)*.32;
        color=environment(reflect(incident,n),hue)*f+transmitted*(1.0-f);
        color+=hue*(.42+pow(1.0-clamp(n.z,0.0,1.0),2.6)*1.2);
        // Chibi pastel pearlescent suction pads along the curled underside.
        float cups=0.0;
        float cupRim=0.0;
        for(int i=0;i<4;i++) {
            float t=.28+float(i)*.17;
            float u=(along-t)*32.0;
            float v=n.x*2.2;
            float bowl=length(vec2(u,v));
            float visible=smoothstep(.34,.76,n.z);
            cups=max(cups,(1.0-smoothstep(.64,.96,bowl))*visible);
            cupRim=max(cupRim,exp(-pow((bowl-.72)*7.5,2.0))*visible);
        }
        vec3 padColor=mix(mix(hue*.78,vec3(.98,.86,.92),.62),white,.24);
        color=mix(color,padColor,cups*.42);
        color+=white*cupRim*.14;
    } else {
        // Outer sub-pixel AA fringe: shade smoothly with grazing radial normal instead of discarding.
        vec2 rad=q-bestCenter.xy;
        float rLen=max(length(rad),0.0001);
        vec3 n=normalize(vec3(rad/rLen*.96,0.28));
        float f=fresnel(n.z);
        color=environment(reflect(incident,n),hue)*f+hue*0.65;
    }
    fragColor=vec4(film(color)*cov,cov)*qt_Opacity;
}
