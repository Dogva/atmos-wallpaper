// Blue Hour: the fixed 60 Hz weather behind a relit Blender camera projection.
// Every display owns one State. World units are metres, Y up, as exported to glTF.
// All motion is integrated from the same wind, so a gust that leans the rain also
// rolls across the trees, pushes the exhaust and reaches the moths.
#include <math.h>
#include <stdint.h>
#include <string.h>
#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API
#endif

static float clampf(float x, float a, float b) {
    return x < a ? a : x > b ? b : x;
}
static float unit(float x) {
    return clampf(x, 0.f, 1.f);
}
static float mixf(float a, float b, float t) {
    return a + (b - a) * t;
}
static float ease(float t) {
    return t * t * t * (t * (6 * t - 15) + 10);
}
static float rand01(uint32_t *s) {
    uint32_t x = *s;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *s = x;
    return (float)(x >> 8) * (1.f / 16777216.f);
}
static float jitter(uint32_t *s) {
    return 2 * rand01(s) - 1;
}

// ------------------------------------------------------------ cloud noise volume
#define VOL 128
static uint32_t hash3(int x, int y, int z, uint32_t salt) {
    uint32_t h = (uint32_t)x * 73856093u ^ (uint32_t)y * 19349663u ^ (uint32_t)z * 83492791u ^ salt;
    h = (h ^ (h >> 15)) * 0x2c1b3c6du;
    h = (h ^ (h >> 12)) * 0x297a2d39u;
    return h ^ (h >> 15);
}
static float corner(uint32_t h, float x, float y, float z) {
    float u = (h & 15) < 8 ? x : y, v = (h & 15) < 4 ? y : (h & 15) == 12 || (h & 15) == 14 ? x : z;
    return ((h & 1) ? -u : u) + ((h & 2) ? -v : v);
}
static float perlin(float x, float y, float z, int period, uint32_t salt) {
    int i = (int)x, j = (int)y, k = (int)z;
    float u = x - i, v = y - j, w = z - k, c[2][2][2];
    for (int a = 0; a < 2; a++)
        for (int b = 0; b < 2; b++)
            for (int d = 0; d < 2; d++)
                c[a][b][d] = corner(hash3((i + a) % period, (j + b) % period, (k + d) % period, salt),
                                    u - a, v - b, w - d);
    float s = ease(u), t = ease(v), r = ease(w);
    return mixf(mixf(mixf(c[0][0][0], c[1][0][0], s), mixf(c[0][1][0], c[1][1][0], s), t),
                mixf(mixf(c[0][0][1], c[1][0][1], s), mixf(c[0][1][1], c[1][1][1], s), t), r);
}
static float cellular(float x, float y, float z, const float *points, int period) {
    int i = (int)x, j = (int)y, k = (int)z;
    float best = 9.f;
    for (int c = k - 1; c <= k + 1; c++)
        for (int b = j - 1; b <= j + 1; b++)
            for (int a = i - 1; a <= i + 1; a++) {
                int n = ((c + period) % period * period + (b + period) % period) * period +
                        (a + period) % period;
                float u = a + points[3 * n] - x, v = b + points[3 * n + 1] - y,
                      w = c + points[3 * n + 2] - z;
                float d = u * u + v * v + w * w;
                if (d < best)
                    best = d;
            }
    return 1 - sqrtf(best > 1 ? 1 : best);
}
// Tiling RGBA volume. R billowing base, G medium cells, B fine cells, A soft turbulence.
API void bh_noise(uint8_t *out) {
    static float points[3][32 * 32 * 32 * 3];
    const int period[3] = {8, 16, 32};
    uint32_t seed = 0x5eed1e55;
    for (int o = 0; o < 3; o++)
        for (int i = 0; i < period[o] * period[o] * period[o] * 3; i++)
            points[o][i] = rand01(&seed);
    for (int k = 0; k < VOL; k++)
        for (int j = 0; j < VOL; j++)
            for (int i = 0; i < VOL; i++) {
                float x = (i + .5f) / VOL, y = (j + .5f) / VOL, z = (k + .5f) / VOL;
                float p = 0, gain = .54f;
                for (int o = 0, f = 4; o < 5; o++, f *= 2, gain *= .5f)
                    p += gain * perlin(x * f, y * f, z * f, f, 977u * o);
                float c[3];
                for (int o = 0; o < 3; o++)
                    c[o] = cellular(x * period[o], y * period[o], z * period[o], points[o], period[o]);
                float turbulence = unit(.5f + .75f * p);
                float cells = .625f * c[0] + .25f * c[1] + .125f * c[2];
                // Remap the turbulence by the cells to get connected, billowing masses.
                float billow = unit((turbulence - (cells - 1)) / (2 - cells) * 1.0f);
                billow = unit((billow - .35f) * 1.75f);
                float out4[4] = {billow, .62f * c[1] + .38f * c[2], c[2], turbulence};
                for (int n = 0; n < 4; n++)
                    *out++ = (uint8_t)(255.f * unit(out4[n]) + .5f);
            }
}

// ------------------------------------------------------------------- simulation
#define DT (1.f / 60.f)
#define TAU 6.2831853f
#define SKY 128
#define JOINTS 96
#define CITYX 192
#define CITYY 32
#define DROPS 33000
#define SPRAY 3600
#define MOTHS 34
#define BEADS 420
#define RINGS 2800
#define EAVES 64
#define SX 176
#define SY 104
#define CELL .02f
#define PAST 1024
#define MAX_PARTICLES (DROPS + SPRAY + MOTHS + BEADS + EAVES)
enum { RAIN = 1, CLOUD = 2, WIND = 4, WATER = 8, LAMP = 16, HEAD = 32, FOG = 64, VAPOR = 128, BUGS = 256, CITY = 512 };
typedef struct {
    float x, y, z;
} Vec;
typedef struct { // keep in step with atmosphere.Layout
    Vec eye, right, back;
    float halfwidth, halfheight;
    Vec lamp[2], beam[2], outlet, jet;
    Vec bounds[4], patch[20];
    float eave[EAVES][4];
    int count;
} Layout;
typedef struct {
    int flags;
    float rain, humidity, rpm, lamps, beams;
} Params;
typedef struct {
    Vec pos, vel;
    float size, life;
} Body;
typedef struct {
    Vec pos;
    float size;
    Vec axis;
    float gain;
    float type, age, phase, spin;
} Particle;
typedef struct {
    Vec pos;
    float age, strength, reach, rate, seed;
} Ring;
typedef struct {
    float angle, speed;
} Joint;
typedef struct {
    int panel;
    float u, v, wet, slip, seed;
} Bead;
typedef struct {
    Body body;
    float angle, pace, reach, lift, phase, wing;
    int lamp;
} Moth;
typedef struct {
    float u, v, vapor, heat;
} Gas;
typedef struct {
    Layout rig;
    uint32_t seed[8];
    int tick;
    // Exposed to the shaders as one block, see bh_field(6).
    float wind, gust, squall, engine, shimmer, breeze;
    double drift[2], evolve, travel;
    double air[5]; // snapshot for the renderer
    float power[4], level[4], hum[4];
    float lattice[3][32 * 32], cover[SKY * SKY];
    float past[PAST];
    Joint joint[JOINTS][3];
    float bend[JOINTS][4];
    float goal[CITYX * CITYY], window[CITYX * CITYY];
    Body rain[DROPS], spray[SPRAY], drip[EAVES];
    float pool[EAVES];
    int active;
    uint32_t sprays, rings, beads, hits[2];
    float drizzle, patter;
    Ring ring[RINGS];
    Bead bead[BEADS];
    Moth moth[MOTHS];
    Gas gas[SY][SX], next[SY][SX];
    float pressure[SY][SX], swirl[SY][SX], plume[SY][SX];
    Particle draw[MAX_PARTICLES];
    float circles[RINGS][8];
} State;

static Vec plus(Vec a, Vec b) {
    return (Vec){a.x + b.x, a.y + b.y, a.z + b.z};
}
static Vec sub(Vec a, Vec b) {
    return (Vec){a.x - b.x, a.y - b.y, a.z - b.z};
}
static Vec mul(Vec a, float s) {
    return (Vec){s * a.x, s * a.y, s * a.z};
}
static float dot(Vec a, Vec b) {
    return a.x * b.x + a.y * b.y + a.z * b.z;
}
static Vec blend(Vec a, Vec b, float t) {
    return plus(a, mul(sub(b, a), t));
}
static Vec scatter(uint32_t *s) {
    float x = jitter(s), y = jitter(s), z = jitter(s);
    return (Vec){x, y, z};
}
static Vec at(const Layout *q, float x, float y, float depth) {
    Vec p = plus(q->eye, sub(mul(q->right, x), mul(q->back, depth)));
    p.y = y;
    return p;
}
static void spring(Joint *j, float target, float stiffness, float friction) {
    j->speed += ((target - j->angle) * stiffness - j->speed * friction) * DT;
    j->angle += j->speed * DT;
}
// Gusts cross the scene from left to right at about nine metres a second.
static float wind_at(const State *s, float x) {
    float back = clampf((x + 32) / 9.f * 60.f, 0, PAST - 2);
    int i = (int)back;
    const float *p = s->past;
    int now = s->tick & (PAST - 1);
    return mixf(p[(now - i) & (PAST - 1)], p[(now - i - 1) & (PAST - 1)], back - i);
}

// Moisture of the air mass. It travels with the wind, so it needs no advection and
// never blurs. Each scale breathes at its own pace and never returns to a past state.
static void moisture(State *s) {
    static const int size[3] = {8, 16, 32};
    static const float gain[3] = {.062f, .050f, .034f};
    memset(s->cover, 0, sizeof(s->cover));
    for (int o = 0; o < 3; o++) {
        int n = size[o], m = SKY / n;
        for (int y = 0; y < SKY; y++)
            for (int x = 0; x < SKY; x++) {
                int i = x / m, j = y / m;
                float u = (x % m) / (float)m, v = (y % m) / (float)m;
                u = u * u * (3 - 2 * u);
                v = v * v * (3 - 2 * v);
                const float *k = s->lattice[o];
                int a = (i + 1) % n, b = (j + 1) % n;
                s->cover[y * SKY + x] +=
                    gain[o] * mixf(mixf(k[j * n + i], k[j * n + a], u), mixf(k[b * n + i], k[b * n + a], u), v);
            }
    }
    for (int i = 0; i < SKY * SKY; i++)
        s->cover[i] += .566f + .022f * s->squall;
}
static void clouds(State *s) {
    s->drift[0] += (.0250 + .0110 * s->breeze) / 60.;
    s->drift[1] += .0100 / 60.;
    s->evolve += 1 / 60.;
    if (s->tick % 30)
        return;
    uint32_t *r = &s->seed[0];
    static const int size[3] = {8, 16, 32};
    static const float life[3] = {210.f, 120.f, 60.f};
    for (int o = 0; o < 3; o++) {
        float keep = 1 - .5f / life[o], kick = sqrtf((1 - keep * keep) * 3.f);
        for (int i = 0; i < size[o] * size[o]; i++)
            s->lattice[o][i] = keep * s->lattice[o][i] + kick * jitter(r);
    }
}
static void foliage(State *s) {
    uint32_t *r = &s->seed[1];
    for (int i = 0; i < JOINTS; i++) {
        // Half the joints span the big crown on the left, half the palms.
        int tree = i < JOINTS / 2;
        float f = (i % (JOINTS / 2)) / (float)(JOINTS / 2);
        float w = wind_at(s, tree ? -21.f + 13.f * f : 8.f + 13.f * f);
        float push = w * (.55f + .75f * fabsf(w));
        float flex = .86f + .07f * ((i * 5) % 7);
        Joint *j = s->joint[i];
        spring(&j[0], push, (tree ? 9.f : 15.f) * flex, tree ? 2.1f : 2.3f);
        spring(&j[1], .6f * push + .4f * j[0].angle + .9f * fabsf(w) * jitter(r), 46 * flex, 3.6f);
        spring(&j[2], j[1].angle + (.5f + 2.6f * fabsf(w)) * jitter(r), 260 * flex, 7.f);
        float *b = s->bend[i];
        b[0] = j[0].angle;
        b[1] = j[1].angle;
        b[2] = j[2].angle;
        b[3] += (clampf(fabsf(w) * 1.3f + .12f * fabsf(j[1].speed), 0.f, 1.6f) - b[3]) * .06f;
    }
}
static void lights(State *s, Params p) {
    uint32_t *r = &s->seed[2];
    s->engine += (p.rpm - s->engine) * .03f + .004f * jitter(r);
    s->shimmer = .985f * s->shimmer + .02f * jitter(r);
    for (int i = 0; i < 4; i++) {
        int street = i < 2;
        float on = p.flags & (street ? LAMP : HEAD) ? 1.f : 0.f;
        s->hum[i] = .95f * s->hum[i] + .006f * jitter(r);
        float supply = street ? 1 + .3f * s->hum[i] : 1 + .05f * s->shimmer + .6f * s->hum[i];
        float target = on * supply * (street ? p.lamps : p.beams);
        s->level[i] += (target - s->level[i]) * (street ? .11f : .20f);
        s->power[i] = on > 0 ? s->level[i] : 0;
    }
    if ((p.flags & CITY) && !(s->tick % 4)) {
        r = &s->seed[7];
        for (int i = 0; i < CITYX * CITYY; i++) {
            if (rand01(r) < .0011f)
                s->goal[i] = rand01(r) < .30f ? .05f : .65f + .55f * rand01(r);
            s->window[i] += (s->goal[i] - s->window[i]) * .22f;
        }
    }
}

static void ring(State *s, Vec pos, float strength) {
    uint32_t *r = &s->seed[3];
    pos.y = 0;
    s->ring[s->rings++ % RINGS] =
        (Ring){pos, 0, strength, .07f + .13f * strength + .05f * rand01(r), 1.f / (.50f + .40f * strength), rand01(r)};
}
static void splash(State *s, Vec pos, int count, float lift, float size) {
    uint32_t *r = &s->seed[3];
    for (int j = 0; j < count; j++) {
        Body *a = &s->spray[s->sprays++ % SPRAY];
        float angle = TAU * rand01(r), out = (.14f + .42f * rand01(r)) * sqrtf(lift);
        a->pos = pos;
        a->vel = plus(mul(s->rig.right, cosf(angle) * out + .25f * s->wind), mul(s->rig.back, sinf(angle) * out));
        a->vel.y = (.45f + .85f * rand01(r)) * lift;
        a->life = 1.9f * a->vel.y / 9.81f;
        a->size = size * (.55f + .75f * rand01(r));
    }
}
static void spawn(State *s, Body *a, int fill) {
    uint32_t *r = &s->seed[4];
    const Layout *q = &s->rig;
    float depth = 1.55f + 26.f * powf(rand01(r), .64f);
    float top = q->eye.y + q->halfheight * depth + .4f;
    float y = top * (fill ? rand01(r) : 1.f + .06f * rand01(r));
    float lean = s->wind * 2.5f, fall = 5.2f + 3.8f * rand01(r);
    // Start upwind of the frame so that leaning rain still fills both sides.
    float x = jitter(r) * (depth * q->halfwidth * 1.06f + .4f) - .5f * lean * y / fall;
    a->pos = at(q, x, y, depth);
    a->size = .00085f + .00135f * rand01(r) * rand01(r);
    a->life = fall;
    a->vel = mul(q->right, lean + .12f * jitter(r));
    a->vel.y = -fall;
}
static Vec on_panel(const Layout *r, int k, float u, float v) {
    const Vec *q = &r->patch[4 * k];
    return blend(blend(q[0], q[1], u), blend(q[3], q[2], u), v);
}
static void panel_hit(State *s, int k, float u, float v, float strength) {
    uint32_t *r = &s->seed[4];
    Vec pos = on_panel(&s->rig, k, u, v);
    splash(s, pos, 2 + (int)(2.4f * rand01(r)), k == 4 ? 1.1f : .62f, k == 4 ? .0052f : .0023f);
    if (k < 4 && rand01(r) < .35f)
        s->bead[s->beads++ % BEADS] = (Bead){k, u, v, .55f + .45f * rand01(r), 0, rand01(r)};
    s->hits[1]++;
    if (s->rig.count) {
        int n = k == 4 ? (s->rig.count < 20 ? s->rig.count : 20) : s->rig.count;
        int i = (int)(rand01(r) * n) % s->rig.count;
        s->pool[i] += .10f * strength;
    }
}
static int inside(Vec p, Vec lo, Vec hi) {
    return p.x >= lo.x && p.x <= hi.x && p.z >= lo.z && p.z <= hi.z;
}
static void rainfall(State *s, Params p) {
    const Layout *q = &s->rig;
    uint32_t *r = &s->seed[4];
    float rate = p.rain * clampf(1.f + .42f * s->squall, .45f, 1.6f);
    int count = (int)clampf(14500 * rate, 0, DROPS);
    for (int i = s->active; i < count; i++)
        spawn(s, &s->rain[i], !s->active || i % 2);
    s->active = count;
    float lean = s->wind * 2.5f;
    for (int i = 0; i < count; i++) {
        Body *a = &s->rain[i];
        float before = a->pos.y;
        // Small drops answer a gust first.
        float follow = DT * (1.7f + .0028f / a->size);
        a->vel = plus(a->vel, mul(q->right, (lean - dot(a->vel, q->right)) * follow));
        a->pos = plus(a->pos, mul(a->vel, DT));
        Vec pos = a->pos;
        float power = unit(a->size * 460.f);
        if (pos.y <= 0) {
            Vec v = sub(pos, q->eye);
            float depth = -dot(v, q->back);
            if (depth > 2.9f && depth < 19.f) {
                ring(s, pos, power);
                if (rand01(r) < .30f + .55f * power)
                    splash(s, (Vec){pos.x, .004f, pos.z}, 2 + (int)(3 * power), .55f + .75f * power, .0038f);
            }
            s->hits[0]++;
            spawn(s, a, 0);
        } else if (pos.y < q->bounds[3].y && inside(pos, q->bounds[0], q->bounds[1])) {
            int cabin = inside(pos, q->bounds[2], q->bounds[3]);
            float h = cabin ? q->bounds[3].y : q->bounds[1].y;
            if (pos.y <= h) {
                if (before > h) {
                    float f = unit((pos.x - q->bounds[0].x) / (q->bounds[1].x - q->bounds[0].x));
                    panel_hit(s, f < .25f ? 3 : f < .55f ? 0 : f < .68f ? 1 : 2, rand01(r), rand01(r), power);
                }
                spawn(s, a, 0);
            }
        }
    }
    // Drops too fine to see in the air still pit the standing water.
    for (s->drizzle += DT * 1500.f * rate; s->drizzle >= 1; s->drizzle -= 1) {
        float depth = sqrtf(mixf(3.2f * 3.2f, 12.5f * 12.5f, powf(rand01(r), 1.25f)));
        ring(s, at(q, jitter(r) * depth * q->halfwidth * 1.02f, 0, depth), .10f + .42f * rand01(r) * rand01(r));
    }
    for (s->patter += DT * 470.f * rate; s->patter >= 1; s->patter -= 1) {
        static const float share[5] = {.24f, .44f, .78f, .84f, 1.f};
        float pick = rand01(r);
        int k = 0;
        while (pick > share[k])
            k++;
        panel_hit(s, k, rand01(r), rand01(r), rand01(r));
    }
    for (int i = 0; i < BEADS; i++) {
        Bead *b = &s->bead[i];
        if (b->wet <= 0)
            continue;
        b->wet -= DT * .24f;
        // Beads creep, let go, and catch again on their way down the glass.
        float grip = b->panel == 1 ? .50f : .10f;
        b->slip += DT * (grip * (fabsf(sinf(b->seed * 40.f + b->v * 21.f)) - .30f) - 1.8f * b->slip);
        if (b->slip < 0)
            b->slip = 0;
        b->v += b->slip * DT * 1.6f;
        b->u = unit(b->u + DT * s->wind * .010f * b->slip);
        if (b->v > 1)
            b->wet = 0;
    }
    for (int i = 0; i < q->count; i++) {
        Body *a = &s->drip[i];
        if (a->life > 0) {
            a->vel.y -= 9.81f * DT;
            a->pos = plus(a->pos, mul(a->vel, DT));
            if (a->pos.y <= 0) {
                a->pos.y = .004f;
                ring(s, a->pos, .9f);
                splash(s, a->pos, 4, 1.2f, .0042f);
                a->life = 0;
            }
        } else if (s->pool[i] > 1.f) {
            s->pool[i] = 0;
            a->pos = (Vec){q->eave[i][0], q->eave[i][1], q->eave[i][2]};
            a->vel = mul(q->right, s->wind * .2f);
            a->life = 1;
        }
    }
}
static void airborne(State *s) {
    for (int i = 0; i < SPRAY; i++) {
        Body *a = &s->spray[i];
        if (a->life <= 0)
            continue;
        a->life -= DT;
        a->vel.y -= 9.81f * DT;
        a->pos = plus(a->pos, mul(a->vel, DT));
    }
    for (int i = 0; i < RINGS; i++)
        if (s->ring[i].strength > 0) {
            s->ring[i].age += DT * s->ring[i].rate;
            if (s->ring[i].age >= 1)
                s->ring[i].strength = 0;
        }
}

// Warm exhaust as an incompressible fluid on a 3.5 by 2 metre sheet behind the car.
static Gas sample(Gas g[SY][SX], float x, float y) {
    x = clampf(x, 0, SX - 1.001f);
    y = clampf(y, 0, SY - 1.001f);
    int i = (int)x, j = (int)y;
    float u = x - i, v = y - j;
    float k[4] = {(1 - u) * (1 - v), u * (1 - v), (1 - u) * v, u * v};
    Gas *c[4] = {&g[j][i], &g[j][i + 1], &g[j + 1][i], &g[j + 1][i + 1]}, o = {0, 0, 0, 0};
    for (int n = 0; n < 4; n++) {
        o.u += k[n] * c[n]->u;
        o.v += k[n] * c[n]->v;
        o.vapor += k[n] * c[n]->vapor;
        o.heat += k[n] * c[n]->heat;
    }
    return o;
}
#define OUTX 148
#define OUTY 14
static void exhaust(State *s) {
    const float dt = DT * 2;
    uint32_t *r = &s->seed[5];
    Gas(*g)[SX] = s->gas;
    float gust = .34f * s->wind + .05f * s->shimmer;
    // A straight six at idle: uneven soft pulses rather than a steady jet.
    float beat = s->tick * DT * (4.1f + 2.3f * s->engine);
    float pulse = .62f + .38f * sinf(beat) + .22f * sinf(beat * .37f + 1.7f) + .25f * jitter(r);
    float sway = .16f * sinf(beat * .21f) + .2f * jitter(r);
    for (int j = 0; j < 13; j++)
        for (int i = -7; i <= 5; i++) {
            float d = (i * i + (j - 6) * (j - 6)) / 9.f;
            if (d > 3.f)
                continue;
            float k = expf(-d);
            Gas *c = &g[OUTY - 6 + j][OUTX + i];
            c->u = mixf(c->u, -(1.05f + .62f * s->engine) * (.6f + .6f * pulse), .5f * k);
            c->v = mixf(c->v, .10f + sway, .4f * k);
            c->vapor = fminf(1.5f, c->vapor + dt * 8.5f * k * pulse * (.5f + .5f * s->engine));
            c->heat = fminf(1.2f, c->heat + dt * 8.f * k * pulse);
        }
    for (int n = 0; n < 3; n++) {
        int x = 12 + (int)(rand01(r) * (SX - 24)), y = 6 + (int)(rand01(r) * (SY - 16));
        float force = jitter(r) * (.05f + .10f * fabsf(s->wind));
        for (int j = -5; j <= 5; j++)
            for (int i = -9; i <= 9; i++)
                if (y + j > 0 && y + j < SY && x + i > 0 && x + i < SX) {
                    float k = force * expf(-(i * i + j * j) / 18.f);
                    g[y + j][x + i].u -= j * k;
                    g[y + j][x + i].v += i * k;
                }
    }
    for (int j = 1; j < SY - 1; j++)
        for (int i = 1; i < SX - 1; i++)
            s->swirl[j][i] = .5f * (g[j][i + 1].v - g[j][i - 1].v - g[j + 1][i].u + g[j - 1][i].u);
    for (int j = 2; j < SY - 2; j++)
        for (int i = 2; i < SX - 2; i++) {
            Gas *c = &g[j][i];
            float x = fabsf(s->swirl[j][i + 1]) - fabsf(s->swirl[j][i - 1]);
            float y = fabsf(s->swirl[j + 1][i]) - fabsf(s->swirl[j - 1][i]);
            float n = 1.f / (sqrtf(x * x + y * y) + 1e-4f), w = s->swirl[j][i];
            c->u += .30f * y * n * w;
            c->v -= .30f * x * n * w;
            c->v += dt * (1.15f * c->heat - .05f * c->vapor);
            c->u += dt * 1.15f * (gust * (.5f + .7f * j / SY) - c->u);
            c->v -= dt * .55f * c->v;
        }
    memset(s->pressure, 0, sizeof(s->pressure));
    for (int i = 0; i < SX; i++)
        g[0][i].v = 0;
    for (int n = 0; n < 22; n++)
        for (int j = 1; j < SY - 1; j++)
            for (int i = 1 + ((j + n) & 1); i < SX - 1; i += 2) {
                float div = .5f * (g[j][i + 1].u - g[j][i - 1].u + g[j + 1][i].v - g[j - 1][i].v);
                float below = j > 1 ? s->pressure[j - 1][i] : s->pressure[j][i];
                float p = .25f * (s->pressure[j][i + 1] + s->pressure[j][i - 1] + s->pressure[j + 1][i] + below - div);
                s->pressure[j][i] += 1.7f * (p - s->pressure[j][i]);
            }
    for (int j = 1; j < SY - 1; j++)
        for (int i = 1; i < SX - 1; i++) {
            g[j][i].u -= .5f * (s->pressure[j][i + 1] - s->pressure[j][i - 1]);
            g[j][i].v -= .5f * (s->pressure[j + 1][i] - s->pressure[j - 1][i]);
        }
    float fade = 1 - dt * .30f, cool = 1 - dt * .85f;
    for (int j = 0; j < SY; j++)
        for (int i = 0; i < SX; i++) {
            Gas c = g[j][i];
            c = sample(g, i - c.u * dt / CELL, j - c.v * dt / CELL);
            float rim = unit(fminf(fminf(i, SX - 1 - i), SY - 1 - j) / 14.f);
            c.vapor = fmaxf(0, c.vapor * fade - dt * .012f) * mixf(.90f, 1, rim);
            c.heat *= cool;
            s->next[j][i] = c;
            s->plume[j][i] = c.vapor;
        }
    memcpy(s->gas, s->next, sizeof(s->gas));
}
static void flight(State *s) {
    uint32_t *r = &s->seed[6];
    for (int i = 0; i < MOTHS; i++) {
        Moth *m = &s->moth[i];
        Body *a = &m->body;
        if (rand01(r) < .0016f)
            m->lamp ^= 1;
        if (rand01(r) < .012f)
            m->pace = (m->pace > 0 ? 1 : -1) * (.8f + 1.9f * rand01(r)) * (rand01(r) < .12f ? -1 : 1);
        m->reach += (.22f + .75f * rand01(r) - m->reach) * .006f;
        m->lift += (-.62f * rand01(r) + .12f - m->lift) * .006f;
        m->angle += DT * m->pace;
        // Spiral around the lit lens, wander off when it is dark.
        float lit = unit(s->power[m->lamp] * 1.6f), reach = m->reach * (1.9f - .9f * lit);
        Vec goal = plus(s->rig.lamp[m->lamp], plus(mul(s->rig.right, cosf(m->angle) * reach), mul(s->rig.back, sinf(m->angle) * reach)));
        goal.y += m->lift - .12f + .13f * sinf(m->angle * 2.3f + i);
        Vec pull = mul(sub(goal, a->pos), 5.5f + 3.f * lit);
        pull = plus(pull, mul(s->rig.right, 1.3f * s->wind));
        pull = plus(pull, mul(scatter(r), 8.5f));
        a->vel = plus(mul(a->vel, .955f), mul(pull, DT));
        a->pos = plus(a->pos, mul(a->vel, DT));
        m->phase += DT * (46.f + 1.1f * i);
        if (m->phase > TAU)
            m->phase -= TAU;
    }
}

API int bh_bytes(void) {
    return (int)sizeof(State);
}
API int bh_layout(void) {
    return (int)sizeof(Layout);
}
API void bh_init(State *s, const Layout *rig, uint32_t seed, int tick) {
    memset(s, 0, sizeof(*s));
    s->rig = *rig;
    s->tick = tick;
    for (int i = 0; i < 8; i++) {
        s->seed[i] = (seed * 9781u + (i + 1u) * 0x9e3779b9u) | 1u;
        for (int n = 0; n < 8; n++)
            rand01(&s->seed[i]);
    }
    uint32_t *r = &s->seed[0];
    s->engine = 1;
    s->squall = .25f;
    s->evolve = 40 + tick / 60.;
    s->drift[0] = 8.f * rand01(r) + .0282 * tick / 60.;
    s->drift[1] = 8.f * rand01(r) + .0100 * tick / 60.;
    for (int o = 0; o < 3; o++)
        for (int i = 0; i < 32 * 32; i++)
            s->lattice[o][i] = (jitter(r) + jitter(r) + jitter(r));
    for (int i = 0; i < MOTHS; i++) {
        Moth *m = &s->moth[i];
        m->lamp = i % 2;
        m->angle = TAU * rand01(r);
        m->pace = (1 + rand01(r)) * (i % 3 ? 1 : -1);
        m->reach = .3f + .6f * rand01(r);
        m->body.pos = plus(rig->lamp[i % 2], mul(scatter(r), .5f));
        m->phase = TAU * rand01(r);
    }
    for (int i = 0; i < 4; i++)
        s->level[i] = 1;
    for (int i = 0; i < CITYX * CITYY; i++)
        s->goal[i] = s->window[i] = rand01(r) < .22f ? .05f : .65f + .55f * rand01(r);
}
API void bh_step(State *s, const Params *params, float wind) {
    Params p = *params;
    if (!(p.flags & WIND))
        wind = 0;
    s->wind += (wind - s->wind) * .055f;
    s->breeze += (wind - s->breeze) * .0015f;
    s->travel += (.14 + .55 * s->wind) / 60.;
    s->travel -= 9. * floor(s->travel / 9.);
    s->gust = .98f * s->gust + .02f * fabsf(wind);
    s->past[s->tick & (PAST - 1)] = s->wind;
    s->squall = .99965f * s->squall + .0265f * jitter(&s->seed[7]);
    if (p.flags & CLOUD)
        clouds(s);
    if (p.flags & WIND)
        foliage(s);
    lights(s, p);
    if (p.flags & RAIN)
        rainfall(s, p);
    else if (s->active) {
        s->active = 0;
        memset(s->bead, 0, sizeof(s->bead));
        memset(s->drip, 0, sizeof(s->drip));
        memset(s->pool, 0, sizeof(s->pool));
    }
    airborne(s);
    if ((p.flags & VAPOR) && !(s->tick & 1))
        exhaust(s);
    if (p.flags & BUGS)
        flight(s);
    s->tick++;
}
API void *bh_field(State *s, int field) {
    switch (field) {
    case 0:
        moisture(s);
        return s->cover;
    case 1:
        return s->bend;
    case 2:
        return s->window;
    case 3:
        return s->plume;
    case 4:
        return s->draw;
    case 5:
        return s->circles;
    case 6:
        s->air[0] = s->drift[0], s->air[1] = s->drift[1], s->air[2] = s->evolve;
        s->air[3] = s->travel, s->air[4] = s->tick / 60.;
        return s->air;
    case 7:
        return s->power;
    case 8:
        return s->hits;
    case 9:
        return &s->wind;
    default:
        return 0;
    }
}
API int bh_rings(State *s) {
    int n = 0;
    for (int i = 0; i < RINGS; i++) {
        Ring a = s->ring[i];
        if (a.strength <= 0)
            continue;
        float *o = s->circles[n++];
        o[0] = a.pos.x, o[1] = a.pos.y, o[2] = a.pos.z, o[3] = a.age;
        o[4] = a.strength, o[5] = a.reach, o[6] = a.seed, o[7] = 0;
    }
    return n;
}
API int bh_particles(State *s, int flags) {
    int n = 0;
    Particle *d = s->draw;
    if (flags & RAIN) {
        for (int i = 0; i < s->active; i++) {
            Body a = s->rain[i];
            d[n++] = (Particle){a.pos, a.size, mul(a.vel, -.030f), .40f + 300.f * a.size, 0, 0, (i % 61) / 61.f, 0};
        }
        for (int i = 0; i < s->rig.count; i++)
            if (s->drip[i].life > 0) {
                Body a = s->drip[i];
                d[n++] = (Particle){a.pos, .0035f, plus(mul(a.vel, -.018f), (Vec){0, .012f, 0}), 1.5f, 0, 0, .5f, 0};
            }
        for (int i = 0; i < BEADS; i++)
            if (s->bead[i].wet > 0) {
                Bead b = s->bead[i];
                d[n++] = (Particle){on_panel(&s->rig, b.panel, b.u, b.v), .0021f, {0, .003f + b.slip * .10f, 0}, b.wet, 2, 0, b.seed, b.panel};
            }
    }
    for (int i = 0; i < SPRAY; i++)
        if (s->spray[i].life > 0) {
            Body a = s->spray[i];
            d[n++] = (Particle){a.pos, a.size, mul(a.vel, .013f), unit(a.life * 14), 1, 0, 0, 0};
        }
    if (flags & BUGS)
        for (int i = 0; i < MOTHS; i++) {
            Moth m = s->moth[i];
            d[n++] = (Particle){m.body.pos, .0115f, mul(m.body.vel, .016f), 1, 3, 0, m.phase, i};
        }
    return n;
}
