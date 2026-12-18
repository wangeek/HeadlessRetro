// Minimal RGBA8 in -> RGBA8 out driver for the xBRZ reference algorithm.
// Input: raw bytes R,G,B,A per pixel. xBRZ ARGB (little-endian) = A<<24 | R<<16 | G<<8 | B
#include "xbrz.h"
#include <cstdio>
#include <cstdint>
#include <cstdlib>
#include <vector>

int main(int argc, char** argv) {
    if (argc < 5) { fprintf(stderr, "usage: xbrz_driver in.rgba out.rgba width height [factor]\n"); return 2; }
    const int w = atoi(argv[3]), h = atoi(argv[4]);
    const int factor = argc > 5 ? atoi(argv[5]) : 4;
    FILE* f = fopen(argv[1], "rb");
    if (!f) { perror("input"); return 3; }
    std::vector<unsigned char> in((size_t)w * h * 4);
    if (fread(in.data(), 1, in.size(), f) != in.size()) { fprintf(stderr, "short input\n"); return 4; }
    fclose(f);
    std::vector<uint32_t> src((size_t)w * h), dst((size_t)w * h * factor * factor);
    for (size_t i = 0; i < src.size(); ++i) {
        src[i] = ((uint32_t)in[i*4+3] << 24) | ((uint32_t)in[i*4] << 16) | ((uint32_t)in[i*4+1] << 8) | in[i*4+2];
    }
    xbrz::scale((size_t)factor, src.data(), dst.data(), w, h, xbrz::ColorFormat::ARGB, xbrz::ScalerCfg());
    std::vector<unsigned char> out(dst.size() * 4);
    for (size_t i = 0; i < dst.size(); ++i) {
        uint32_t v = dst[i];
        out[i*4]   = (v >> 16) & 255;
        out[i*4+1] = (v >> 8) & 255;
        out[i*4+2] = v & 255;
        out[i*4+3] = (v >> 24) & 255;
    }
    f = fopen(argv[2], "wb");
    if (!f) { perror("output"); return 5; }
    fwrite(out.data(), 1, out.size(), f); fclose(f);
    printf("xbrz %dx%d -> %dx%d\n", w, h, w * factor, h * factor);
    return 0;
}
