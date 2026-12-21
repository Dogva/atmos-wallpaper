/* Procedural sky for the portable build. Avoid shipping a full numerical
 * Python distribution for two bilinear samples per sky pixel. */
#include <math.h>
#include <stdint.h>
#define API __declspec(dllexport)
static float mix(float a, float b, float f) { return a + (b-a)*f; }
static float clamp(float x) { return x<0 ? 0 : x>1 ? 1 : x; }
static float sample(const float *p, int w, int h, double u, double v) {
    double x = floor(u), y = floor(v);
    float fx = u-x, fy = v-y;
    int col = (int64_t)x & (w-1), next = (col+1) & (w-1);
    int row = ((int64_t)y & (h-1))*w, down = ((int64_t)(y+1) & (h-1))*w;
    return mix(mix(p[row+col], p[row+next], fx), mix(p[down+col], p[down+next], fx), fy);
}
API void noise_map(float *out, float *scratch, uint32_t seed) {
    float amp = 1.25f;
    for (int n=4; n<=256; n*=2) {
        for (int j=0; j<n*n*2; ++j) {
            float sum=0;
            for(int k=0;k<6;++k) {
                seed = 1664525u*seed+1013904223u;
                sum += (seed >> 8) * (1.0f/16777216);
            }
            scratch[j] = 1.414214f*(sum-3);
        }
        for(int y=0;y<512;++y)
            for(int x=0;x<1024;++x)
                out[y*1024+x] += amp*sample(scratch, n*2,n, x*n/512.0, y*n/512.0);
        amp *= .59f;
    }
}
API void sky(const float *field, float *d, uint8_t *out, int width, int height, const double *params) {
    double t=params[0], dist=params[1], zoom=params[2], cover=params[3];
    for (int j=0; j<height+4; j++) {
        double y = j/(double)(height-1);
        double v = y*(325+y*y*y*170)*zoom;
        for(int i=0;i<width;i++) {
            double u = (i/(double)width-.5)*(490+y*y*325)*zoom;
            d[j*width+i] = sample(field,1024,512,u-dist*6-t*1.5,v)
                         + .6*sample(field,1024,512,u*1.8-dist*7+86,v*1.9+t*.7)+(cover-.55)*5;
        }
    }
    for (int j=0; j<height; j++) {
        float fade=clamp(9*(1-j/(double)(height-1)));
        for(int i=j*width;i<(j+1)*width;i++) {
            float alpha = clamp(d[i]*2.5f+.45f)*fade*255;
            float light = clamp(.96f-.34f*d[i]-.29f*d[i+4*width]);
            for (int k=0;k<3;k++) out[4*i+2-k] = clamp(mix(params[7+k],params[4+k],light))*alpha;
            out[4*i+3] = alpha;
        }
    }
}
