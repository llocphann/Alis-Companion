#version 440
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 bubbleSize;
    float occlusion;
    float cellPx;
};
layout(binding = 1) uniform sampler2D source;

float bayer4x4(vec2 cell) {
    vec2 p = mod(floor(cell), 4.0);
    vec2 hi = floor(p * 0.5);
    vec2 lo = mod(p, 2.0);
    float b0 = mod(lo.x + lo.y, 2.0);
    float b1 = lo.y;
    float b2 = mod(hi.x + hi.y, 2.0);
    float b3 = hi.y;
    float idx = b0 * 8.0 + b1 * 4.0 + b2 * 2.0 + b3;
    return (idx + 0.5) / 16.0;
}

void main() {
    vec4 src = texture(source, qt_TexCoord0);
    float occ = clamp(occlusion, 0.0, 1.0);
    if (occ <= 0.001) {
        fragColor = src * qt_Opacity;
        return;
    }
    vec2 sz = max(bubbleSize, vec2(1.0));
    vec2 px = qt_TexCoord0 * sz;
    float thresh = bayer4x4(px / max(cellPx, 1.0));
    float keep = clamp(1.0 - occ, 0.0, 1.0);
    float ditherMask = smoothstep(thresh - 0.14, thresh + 0.14, keep);
    float baseAlpha = mix(1.0, 0.28, occ);
    float veil = mix(0.45, 0.04, occ);
    float edgeDist = min(min(px.x, sz.x - px.x), min(px.y, sz.y - px.y));
    float rimKeep = smoothstep(3.0, 0.0, edgeDist) * 0.14 * (1.0 - occ * 0.50);
    float vis = clamp(mix(veil, 1.0, ditherMask) * baseAlpha + rimKeep, 0.0, 1.0);
    float finalAlpha = mix(1.0, vis, smoothstep(0.0, 0.06, occ));
    fragColor = src * (finalAlpha * qt_Opacity);
}
