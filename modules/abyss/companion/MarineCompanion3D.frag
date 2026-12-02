#version 440
// Liquid-water marine companions: Finn (dolphin), Moby (whale), Raya (manta)
// and Chomp (shark) are sculpted from the same living water as Aqua and Octo.
// Each chibi body is an orthographic sphere-traced signed-distance volume that
// shares Aqua's pose channels (yaw/pitch/roll + gait squash) and is lit by the
// exact WaterDropletMaterial optics: Fresnel reflection of the private studio
// rig, refraction through the volume with a traced back interface, Beer-law
// absorption of the panel accent, luminous core, rim catch and inner bubbles.
// Fins, flukes and wings are smooth-blended limbs bent by the QML animation.
layout(location=0) in vec2 qt_TexCoord0;
layout(location=0) out vec4 fragColor;
layout(std140,binding=0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 accent;      // liquid accent (sRGB), same as Aqua's material
    vec4 specular;    // reflection colour (sRGB)
    vec4 foam;        // milky belly water tint (sRGB)
    vec4 star;        // glowing detail colour (Raya's stars)
    vec4 pose;        // yaw, pitch, roll (radians), facing (+1 / -1)
    vec4 anim;        // flipper, tail, wing (radians), species 0..3
    vec4 frame;       // item origin x,y in body px, item width,height in px
    vec4 rendering;   // quality tier 0..2, pose scale x-1, y-1, translucency 0..0.35
    vec4 extra;       // shimmer, pulse, star glow 0..1, effects gate
};

const float UNIT = 30.0;            // body px per model unit
const vec2 ORIGIN = vec2(38.0, 46.5); // body px of the model origin
const float NEAR = 1.75;

mat3 R;     // world <- model rotation, assigned once in main()
mat3 Rinv;  // transpose(R), assigned once in main()
vec3 S;     // gait squash scale, assigned once in main()
vec3 invS;  // 1.0 / S, assigned once in main()
mat2 envSpinMat;
vec3 gWhite;
vec2 csFlip, csWhaleFlip, csTail, csWing;
const vec2 csDorsalFin = vec2(0.90044713, 0.434965521);
const vec2 csFlipperLobe = vec2(0.852524519, 0.522687256);
const vec2 csWhaleFin = vec2(0.87758255, 0.47942555);
const vec2 csMantaWing = vec2(0.980066597, 0.198669329);
const vec2 csSharkFin = vec2(0.928664625, 0.370920479);
const vec2 csSharkFlip = vec2(0.825335622, 0.564642489);
const vec2 csSharkTop = vec2(0.497571051, -0.867423236);
const vec2 csSharkBot = vec2(0.796083808, 0.605186403);
const vec2 csTailTop = vec2(0.581683099, -0.813415527);
const vec2 csTailBot = vec2(0.731688857, 0.681638777);

float sdEllipsoid(vec3 p, vec3 r) {
    float k0 = length(p / r);
    float k1 = length(p / (r * r));
    return k0 * (k0 - 1.0) / max(k1, 1e-5);
}
float sdCapsule(vec3 p, vec3 a, vec3 b, float ra, float rb) {
    vec3 pa = p - a, ba = b - a;
    float h = clamp(dot(pa, ba) / dot(ba, ba), 0.0, 1.0);
    return length(pa - ba * h) - mix(ra, rb, h);
}
vec2 rotCS(vec2 v, vec2 cs) {
    return vec2(cs.x * v.x - cs.y * v.y, cs.y * v.x + cs.x * v.y);
}
// Smooth union that also blends the "fin" material weight across the seam.
vec2 opU(vec2 a, vec2 b, float k) {
    float h = clamp(0.5 + 0.5 * (b.x - a.x) / k, 0.0, 1.0);
    return vec2(mix(b.x, a.x, h) - k * h * (1.0 - h), mix(b.y, a.y, h));
}
float smin(float a, float b, float k) {
    float h = clamp(0.5 + 0.5 * (b - a) / k, 0.0, 1.0);
    return mix(b, a, h) - k * h * (1.0 - h);
}
// Flattened ellipsoid limb rotated in the body plane about its own centre.
float limbCS(vec3 p, vec3 c, vec3 r, vec2 cs) {
    vec3 q = p - c;
    q.xy = rotCS(q.xy, cs);
    return sdEllipsoid(q, r);
}
// Rotate a sample point about a body-plane pivot (the limb's joint).
vec3 pivotCS(vec3 p, vec2 joint, vec2 cs) {
    return vec3(joint + rotCS(p.xy - joint, cs), p.z);
}

vec2 tailFluke(vec3 p, vec2 joint, vec3 a, vec3 b, float ra, float rb,
               vec3 upperC, vec3 upperR, vec2 upperCS, vec3 lowerC, vec3 lowerR, vec2 lowerCS) {
    vec3 t = pivotCS(p, joint, csTail);
    float stalk = sdCapsule(t, a, b, ra, rb);
    float lobes = min(limbCS(t, upperC, upperR, upperCS), limbCS(t, lowerC, lowerR, lowerCS));
    return vec2(smin(stalk, lobes, 0.06), 1.0);
}

vec2 dolphin(vec3 p) {
    vec2 res = vec2(sdEllipsoid(p, vec3(0.88, 0.98, 0.80)), 0.0);
    res = opU(res, vec2(limbCS(p, vec3(0.14, 0.98, -0.14), vec3(0.27, 0.30, 0.075), csDorsalFin), 1.0), 0.09);
    vec3 s = vec3(abs(p.x), p.yz);
    vec3 f = pivotCS(s, vec2(0.66, -0.27), csFlip);
    res = opU(res, vec2(limbCS(f, vec3(0.92, -0.40, 0.22), vec3(0.30, 0.11, 0.15), csFlipperLobe), 1.0), 0.07);
    res = opU(res, tailFluke(p, vec2(0.45, -0.55),
        vec3(0.40, -0.52, -0.32), vec3(0.98, -0.62, -0.45), 0.17, 0.09,
        vec3(1.16, -0.42, -0.46), vec3(0.24, 0.10, 0.06), csTailTop,
        vec3(1.13, -0.84, -0.46), vec3(0.22, 0.09, 0.06), csTailBot), 0.10);
    return res;
}

vec2 whale(vec3 p) {
    vec2 res = vec2(sdEllipsoid(p - vec3(0.0, -0.05, 0.0), vec3(1.02, 0.93, 0.86)), 0.0);
    // Tiny blowhole dimple on the crown.
    float hole = length(p - vec3(0.0, 0.88, 0.10)) - 0.065;
    res.x = -smin(-res.x, hole, 0.03);
    vec3 s = vec3(abs(p.x), p.yz);
    vec3 f = pivotCS(s, vec2(0.85, -0.33), csWhaleFlip);
    res = opU(res, vec2(limbCS(f, vec3(1.03, -0.45, 0.24), vec3(0.23, 0.10, 0.13), csWhaleFin), 1.0), 0.06);
    res = opU(res, tailFluke(p, vec2(0.55, -0.58),
        vec3(0.50, -0.55, -0.35), vec3(1.02, -0.60, -0.48), 0.19, 0.12,
        vec3(1.18, -0.40, -0.48), vec3(0.23, 0.11, 0.07), csTailTop,
        vec3(1.15, -0.82, -0.48), vec3(0.22, 0.10, 0.07), csTailBot), 0.10);
    return res;
}

vec2 manta(vec3 p) {
    vec2 res = vec2(sdEllipsoid(p - vec3(0.0, -0.05, 0.0), vec3(0.74, 0.68, 0.62)), 0.0);
    vec3 s = vec3(abs(p.x), p.yz);
    vec3 w = pivotCS(s, vec2(0.45, 0.05), csWing);
    // Broad plush wings melt into the mantle (same material, wide blend).
    res = opU(res, vec2(limbCS(w, vec3(0.80, 0.00, -0.04), vec3(0.58, 0.24, 0.17), csMantaWing), 0.0), 0.20);
    // Short, plump curled cephalic lobes (chibi "ears", not antennae).
    res = opU(res, vec2(sdCapsule(s, vec3(0.28, 0.50, 0.30), vec3(0.38, 0.72, 0.34), 0.115, 0.095), 1.0), 0.08);
    // Ribbon tail swaying with the tail channel.
    float sway = anim.y * 0.35;
    res = opU(res, vec2(sdCapsule(p, vec3(0.0, -0.60, -0.22), vec3(0.06 + sway, -1.32, -0.28), 0.05, 0.022), 1.0), 0.05);
    return res;
}

vec2 shark(vec3 p) {
    vec2 res = vec2(sdEllipsoid(p, vec3(0.92, 0.97, 0.82)), 0.0);
    res = opU(res, vec2(limbCS(p, vec3(0.10, 1.06, -0.14), vec3(0.26, 0.42, 0.075), csSharkFin), 1.0), 0.09);
    vec3 s = vec3(abs(p.x), p.yz);
    vec3 f = pivotCS(s, vec2(0.68, -0.27), csFlip);
    res = opU(res, vec2(limbCS(f, vec3(0.95, -0.38, 0.22), vec3(0.30, 0.11, 0.15), csSharkFlip), 1.0), 0.07);
    res = opU(res, tailFluke(p, vec2(0.55, -0.55),
        vec3(0.48, -0.52, -0.32), vec3(1.00, -0.58, -0.45), 0.17, 0.09,
        vec3(1.22, -0.30, -0.46), vec3(0.27, 0.10, 0.06), csSharkTop,
        vec3(1.12, -0.86, -0.46), vec3(0.18, 0.09, 0.06), csSharkBot), 0.10);
    return res;
}

vec3 modelPoint(vec3 world) {
    vec3 p = (Rinv * world) * invS;
    p.x *= pose.w;
    return p;
}

vec2 mapWorld(vec3 world) {
    vec3 p = modelPoint(world);
    float species = anim.w;
    vec2 res = species < 0.5 ? dolphin(p) : species < 1.5 ? whale(p) : species < 2.5 ? manta(p) : shark(p);
    res.x *= min(S.x, min(S.y, S.z));
    return res;
}

vec3 normalAt(vec3 pos) {
    const vec2 e = vec2(1.0, -1.0) * 0.0025;
    return normalize(e.xyy * mapWorld(pos + e.xyy).x + e.yyx * mapWorld(pos + e.yyx).x
        + e.yxy * mapWorld(pos + e.yxy).x + e.xxx * mapWorld(pos + e.xxx).x);
}

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
const vec3 L0_A = vec3(-0.889108419, 0.400098801, -0.222277105);
const vec3 L0_H = vec3(-0.242535621, 0.0, 0.970142484);
const vec3 L0_V = vec3(0.388152838, 0.916472018, 0.0970382094);
const vec3 L1_A = vec3(0.792453706, 0.5547176, -0.25358519);
const vec3 L1_H = vec3(-0.304775715, 0.0, -0.952424169);
const vec3 L1_V = vec3(-0.528326452, 0.832038701, 0.169064462);
const vec3 L2_A = vec3(-0.692960799, 0.61904496, 0.369579077);
const vec3 L2_H = vec3(0.470588237, 0.0, 0.882352948);
const vec3 L2_V = vec3(0.54621613, 0.785355568, -0.291315287);
const vec3 L3_A = vec3(0.880450904, 0.176090181, 0.440225452);
const vec3 L3_H = vec3(0.44721359, 0.0, -0.89442718);
const vec3 L3_V = vec3(-0.15749985, 0.984374046, -0.0787499249);
const vec3 L4_A = vec3(0.658145189, 0.658145189, 0.3656362);
const vec3 L4_H = vec3(0.48564294, 0.0, -0.87415725);
const vec3 L4_V = vec3(-0.57532239, 0.752891064, -0.31962356);
const vec3 L5_A = vec3(-0.232873216, 0.931492865, -0.279447854);
const vec3 L5_H = vec3(-0.768221259, 0.0, 0.640184402);
const vec3 L5_V = vec3(0.596327186, 0.363759607, 0.715592623);
const vec3 LB_A = vec3(0.0995037183, -0.796029747, 0.597022295);
const vec3 LB_H = vec3(0.986393929, 0.0, -0.164398983);
const vec3 LB_V = vec3(0.130866483, 0.605257511, 0.785198927);
float ovalLightBasis(vec3 direction, vec3 axis, vec3 horizontal, vec3 vertical, vec2 size) {
    float facing = dot(direction, axis);
    vec2 uv = vec2(dot(direction, horizontal), dot(direction, vertical)) / max(0.001, facing);
    uv /= size;
    return exp(-dot(uv, uv) * 2.0) * step(0.0, facing);
}
float boxLightBasis(vec3 direction, vec3 axis, vec3 horizontal, vec3 vertical, vec2 size) {
    float facing = dot(direction, axis);
    vec2 uv = vec2(dot(direction, horizontal), dot(direction, vertical)) / max(0.001, facing);
    vec2 edge = abs(uv) - size;
    return (1.0 - smoothstep(-0.045, 0.055, max(edge.x, edge.y))) * step(0.0, facing);
}
vec3 whiteLight() { return mix(pow(specular.rgb / max(specular.a, 0.001), vec3(2.2)), vec3(1.0), 0.28); }
// Same private procedural light rig as WaterDropletMaterial (no desktop texture).
vec3 environment(vec3 direction, vec3 hue, vec3 envWaterLight) {
    direction = normalize(direction);
    direction.xz = envSpinMat * direction.xz;
    vec3 sky = vec3(0.003, 0.006, 0.016) + hue * (0.020 + 0.060 * pow(1.0 - abs(direction.y), 3.0));
    vec2 uv = vec2(atan(direction.x, direction.z) * 9.0, (direction.y + 0.35) * 17.0);
    vec2 cell = floor(uv), local = abs(fract(uv) - 0.5);
    vec2 aa = max(fwidth(uv), vec2(0.025));
    float windows = (1.0 - smoothstep(0.17 - aa.x, 0.17 + aa.x, local.x))
        * (1.0 - smoothstep(0.29 - aa.y, 0.29 + aa.y, local.y));
    windows *= step(0.68, hash(cell)) * smoothstep(-0.28, 0.08, direction.y) * (1.0 - smoothstep(0.62, 0.82, direction.y));
    sky += mix(hue, gWhite, 0.24) * windows * (rendering.x > 1.5 ? 4.0 : rendering.x > 0.5 ? 1.8 : 0.0);
    sky += envWaterLight * ovalLightBasis(direction, L0_A, L0_H, L0_V, vec2(0.15, 0.75)) * 26.0;
    sky += envWaterLight * ovalLightBasis(direction, L1_A, L1_H, L1_V, vec2(0.22, 0.37)) * 28.0;
    sky += gWhite * ovalLightBasis(direction, L0_A, L0_H, L0_V, vec2(0.065, 0.65)) * 100.0;
    sky += gWhite * ovalLightBasis(direction, L1_A, L1_H, L1_V, vec2(0.12, 0.25)) * 125.0;
    if (rendering.x > 0.5) {
        sky += gWhite * ovalLightBasis(direction, L2_A, L2_H, L2_V, vec2(0.045, 0.11)) * 55.0;
        sky += gWhite * ovalLightBasis(direction, L3_A, L3_H, L3_V, vec2(0.08, 0.15)) * 110.0;
        sky += gWhite * ovalLightBasis(direction, L4_A, L4_H, L4_V, vec2(0.055, 0.10)) * 65.0;
    }
    sky += gWhite * ovalLightBasis(direction, L5_A, L5_H, L5_V, vec2(0.18, 0.10)) * 55.0;
    sky += hue * boxLightBasis(direction, LB_A, LB_H, LB_V, vec2(0.70, 0.06)) * 8.0;
    return sky;
}
float fresnel(float cosine) {
    const float f0 = 0.0200593; // ((1.333 - 1) / (1.333 + 1))^2
    return f0 + (1.0 - f0) * pow(1.0 - clamp(cosine, 0.0, 1.0), 5.0);
}
vec3 softTransmission(vec3 direction, vec3 hue, vec3 envWaterLight) {
    vec3 light = environment(direction, hue, envWaterLight);
    float peak = max(max(light.r, light.g), light.b);
    return light / (1.0 + peak * 0.35);
}
float backInterface(vec3 entry, vec3 direction) {
    float inside = 0.0, outside = 0.02;
    int steps = rendering.x > 1.5 ? 28 : rendering.x > 0.5 ? 18 : 12;
    for (int i = 0; i < 28; i++) {
        if (i >= steps) break;
        float d = mapWorld(entry + direction * outside).x;
        if (d > 0.0) break;
        inside = outside;
        outside += max(0.02, -d * 0.85);
    }
    for (int i = 0; i < 5; i++) {
        float middle = (inside + outside) * 0.5;
        if (mapWorld(entry + direction * middle).x < 0.0) inside = middle; else outside = middle;
    }
    return max(0.002, (inside + outside) * 0.5);
}
vec3 film(vec3 color) {
    color *= 1.25;
    float peak = max(max(color.r, color.g), max(color.b, 0.00001));
    float mapped = (peak * (2.51 * peak + 0.03)) / (peak * (2.43 * peak + 0.59) + 0.14);
    vec3 luminous = (color * (2.51 * color + 0.03)) / (color * (2.43 * color + 0.59) + 0.14);
    vec3 compressed = mix(color / peak * mapped, luminous, smoothstep(0.55, 2.0, peak));
    return pow(clamp(compressed, 0.0, 1.0), vec3(1.0 / 2.2));
}
vec3 lin(vec4 c) { return pow(max(c.rgb / max(c.a, 0.001), vec3(0.0)), vec3(2.2)); }
vec3 worldVector(vec3 p) { p.x *= pose.w; return R * (p * S); }

void main() {
    vec2 px = frame.xy + qt_TexCoord0 * frame.zw;
    vec2 q = vec2(px.x - ORIGIN.x, ORIGIN.y - px.y) / UNIT;
    // Derivatives must be taken in uniform control flow (before any return).
    float pixel = max(fwidth(q.x), 1e-4);
    if (dot(q, q) > 2.25 * 2.25) { fragColor = vec4(0.0); return; }

    float cy = cos(pose.x), sy = sin(pose.x), cp = cos(pose.y), sp = sin(pose.y), cr = cos(pose.z), sr = sin(pose.z);
    R = mat3(cr * cy, sr * cy, -sy,
        cr * sy * sp - sr * cp, sr * sy * sp + cr * cp, cy * sp,
        cr * sy * cp + sr * sp, sr * sy * cp - cr * sp, cy * cp);
    Rinv = transpose(R);
    vec2 sc = max(vec2(0.4), vec2(1.0) + rendering.yz);
    S = vec3(sc, 1.0 / (sc.x * sc.y));
    invS = 1.0 / S;
    float spin = extra.x * 0.10;
    envSpinMat = mat2(cos(spin), -sin(spin), sin(spin), cos(spin));
    float species = anim.w;
    if (species < 0.5 || species >= 2.5) {
        csFlip = vec2(cos(-anim.x), sin(-anim.x));
        csTail = vec2(cos(-anim.y), sin(-anim.y));
    } else if (species < 1.5) {
        csWhaleFlip = vec2(cos(-anim.x * 0.8), sin(-anim.x * 0.8));
        csTail = vec2(cos(-anim.y), sin(-anim.y));
    } else {
        csWing = vec2(cos(-anim.z), sin(-anim.z));
    }

    int steps = rendering.x > 1.5 ? 80 : rendering.x > 0.5 ? 64 : 48;
    float t = 0.0, minD = 1e3, tMin = 0.0, finAtMin = 0.0;
    bool hit = false;
    for (int i = 0; i < 80; i++) {
        if (i >= steps) break;
        vec2 m = mapWorld(vec3(q, NEAR - t));
        float d = m.x;
        if (d < minD) { minD = d; tMin = t; finAtMin = m.y; }
        if (d < 0.0012) { hit = true; tMin = t; finAtMin = m.y; break; }
        t += max(d * 0.9, 0.004);
        if (t > NEAR * 2.0) break;
    }
    float cover = hit ? 1.0 : 1.0 - smoothstep(0.0, pixel * 1.15, minD);
    vec3 hue = lin(accent);
    float halo = minD > 0.0 ? exp(-minD * 40.0) * (1.0 - cover) * 0.12 * extra.w * (1.0 + extra.y) : 0.0;
    if (cover < 0.003) {
        fragColor = vec4(pow(hue, vec3(1.0 / 2.2)) * halo, halo) * qt_Opacity;
        return;
    }

    vec3 pos = vec3(q, NEAR - tMin);
    vec3 n = normalAt(pos);
    vec3 p = modelPoint(pos);
    float finness = clamp(finAtMin, 0.0, 1.0);
    if (extra.w > 0.5) {
        // Settling-liquid surface ripple bends the reflections like Aqua's skin.
        vec3 wave = worldVector(vec3(sin(p.y * 16.0 + p.z * 9.0 + extra.x * 1.7),
            sin(p.x * 13.0 - p.z * 8.0 - extra.x * 1.3), sin(p.x * 11.0 + p.y * 9.0 + extra.x * 1.1)));
        n = normalize(n + (wave - n * dot(wave, n)) * 0.016);
    }

    // Species identity masks.
    vec3 s = vec3(abs(p.x), p.yz);
    float bellyMask;
    if (species < 0.5 || species > 2.5) {
        float e = length(vec2(p.x / 0.66, (p.y + 0.56) / 0.50));
        bellyMask = (1.0 - smoothstep(0.86, 1.0, e)) * smoothstep(0.05, 0.35, p.z);
    } else if (species < 1.5) {
        float e = length(vec2(p.x / 0.82, (p.y + 0.60) / 0.46));
        bellyMask = (1.0 - smoothstep(0.88, 1.0, e)) * smoothstep(0.05, 0.35, p.z);
    } else {
        float e = length(vec2(p.x / 0.50, (p.y + 0.32) / 0.36));
        bellyMask = (1.0 - smoothstep(0.84, 1.0, e)) * smoothstep(0.10, 0.40, p.z);
    }
    bellyMask *= 1.0 - finness;

    vec3 incident = vec3(0.0, 0.0, -1.0);
    float f = fresnel(n.z);
    vec3 white = whiteLight();
    gWhite = white;
    vec3 waterLight = vec3(hue.r, sqrt(hue.g * max(hue.g, hue.b)), hue.b);
    vec3 volumeHue = pow(hue, vec3(1.45));
    vec3 volumeWaterLight = vec3(volumeHue.r, sqrt(volumeHue.g * max(volumeHue.g, volumeHue.b)), volumeHue.b);
    vec3 internal = refract(incident, n, 1.0 / 1.333);
    float travel = backInterface(pos, internal);
    // Thin fins/flukes get a virtual water thickness so they read as plump
    // liquid limbs (like Octo's tentacles) instead of hollow glass outlines.
    float body = max(travel, finness * 0.55);
    vec3 exitNormal = normalAt(pos + internal * travel);
    vec3 reflected = environment(reflect(incident, n), hue, waterLight);
    vec3 outgoing = refract(internal, -exitNormal, 1.333);
    vec3 extinction = (vec3(1.0) - volumeHue) * 1.35 + vec3(0.025);
    vec3 through = dot(outgoing, outgoing) < 0.001 ? vec3(0.0)
        : softTransmission(outgoing, volumeHue, volumeWaterLight) * exp(-extinction * travel) * (1.0 - fresnel(abs(dot(internal, exitNormal))));
    through *= 0.32;
    through += volumeHue * (1.0 - exp(-body * 0.95)) * 0.28;
    through += mix(waterLight, white, 0.06) * finness * 0.42;
    through *= mix(1.0, 0.62, smoothstep(-0.10, 0.50, q.y));
    // Luminous water core low in the belly, just like Aqua.
    vec3 middle = modelPoint(pos + internal * travel * 0.5);
    vec3 localCore = (middle - vec3(0.0, -0.55, 0.0)) / vec3(0.80, 0.38, 1.0);
    float core = exp(-dot(localCore, localCore) * 1.4);
    through += mix(waterLight, white, 0.015) * core * (1.30 + extra.y * 0.25) * (1.0 - finness * 0.55);
    // Milky foam belly keeps each sea creature readable.
    through = mix(through, lin(foam) * 0.62 + waterLight * 0.22, bellyMask * 0.55);
    // Base caustic catches.
    vec2 leftFocus = (q - vec2(-0.40, -0.80)) / vec2(0.13, 0.035);
    vec2 rightFocus = (q - vec2(0.40, -0.80)) / vec2(0.13, 0.035);
    through += mix(waterLight, white, 0.50) * (exp(-dot(leftFocus, leftFocus) * 1.5) + exp(-dot(rightFocus, rightFocus) * 1.5)) * 1.6;

    vec3 color = reflected * f + through * (1.0 - f);
    float grazing = 1.0 - clamp(n.z, 0.0, 1.0);
    color += waterLight * pow(grazing, 2.6) * 1.25 + white * pow(grazing, 5.0) * 0.55;

    if (species > 0.5 && species < 1.5) {
        // Moby: soft belly pleats and a little blowhole shadow.
        float pleat = smoothstep(0.80, 1.0, abs(sin(p.x * 9.5)));
        color *= 1.0 - pleat * bellyMask * 0.22;
        float hole = (1.0 - smoothstep(0.035, 0.07, length(p.xz - vec2(0.0, 0.10)))) * step(0.70, p.y);
        color = mix(color, volumeHue * 0.25, hole * 0.7);
    }
    if (species > 2.5) {
        // Chomp: two cute gill strokes per cheek, carved as deeper water.
        float gills = 0.0;
        for (int g = 0; g < 2; g++) {
            float xs = g == 0 ? 0.80 : 0.72;
            float dx = s.x - (xs + (0.02 - p.y) * 0.45);
            gills += (1.0 - smoothstep(0.008, 0.022, abs(dx))) * step(-0.10, p.y) * step(p.y, 0.08);
        }
        color = mix(color, volumeHue * 0.30, clamp(gills, 0.0, 1.0) * step(0.0, p.z) * (1.0 - finness) * 0.7);
    }
    if (species > 1.5 && species < 2.5) {
        // Raya: starlight sparkles suspended inside the water.
        float stars = 0.0;
        stars += 1.0 - smoothstep(0.028, 0.068, length(s.xy - vec2(0.84, 0.06)));
        stars += 1.0 - smoothstep(0.022, 0.056, length(s.xy - vec2(0.54, 0.32)));
        stars += 1.0 - smoothstep(0.020, 0.050, length(p.xy - vec2(0.0, 0.52)));
        color += lin(star) * clamp(stars, 0.0, 1.0) * step(0.0, p.z) * (0.55 + 0.45 * extra.z) * 2.2;
    }

    if (extra.w > 0.5) {
        // Tiny bubbles drifting inside the creature's water volume.
        int candidates = rendering.x > 1.5 ? 32 : rendering.x > 0.5 ? 14 : 0;
        for (int i = 0; i < 32; i++) {
            if (i >= candidates) break;
            float index = float(i);
            vec3 bubble = vec3((hash(vec2(index, 1.0)) - 0.5) * 1.1,
                -0.55 + hash(vec2(index, 2.0)) * 1.1, (hash(vec2(index, 3.0)) - 0.5) * 0.8);
            bubble.y += fract(extra.x * 0.018 + hash(vec2(index, 5.0))) * 0.08;
            bubble = worldVector(bubble);
            float along = dot(bubble - pos, internal);
            if (along < 0.0 || along > travel) continue;
            float offset = length(pos + internal * along - bubble);
            float radius = 0.008 + hash(vec2(index, 4.0)) * 0.018;
            float attenuation = exp(-along * 0.70);
            color += mix(waterLight, white, 0.25) * exp(-abs(offset - radius) * 170.0) * 0.30 * attenuation;
            color += mix(waterLight, white, 0.20) * exp(-offset * offset / (radius * radius * 0.08)) * 0.50 * attenuation;
        }
    }

    float opacity = mix(0.82, 0.98, clamp(body * 0.55, 0.0, 1.0));
    opacity *= 1.0 - clamp(rendering.w, 0.0, 0.35) * 0.55;
    float reflectedPeak = max(reflected.r, max(reflected.g, reflected.b)) * f;
    opacity = mix(opacity, 0.995, clamp(f * 0.80 + reflectedPeak * 0.20, 0.0, 1.0));
    opacity = mix(opacity, 0.97, bellyMask * 0.5);
    float alpha = cover * opacity;
    fragColor = (vec4(film(color) * alpha, alpha) + vec4(pow(hue, vec3(1.0 / 2.2)) * halo, halo)) * qt_Opacity;
}
