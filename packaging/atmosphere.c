// Fixed 60 Hz atmospheric and particle simulation. Each player owns one state.
// World coordinates are metres, Y up, as in the exported glTF scene.
#include <math.h>
#include <stdint.h>
#include <string.h>
#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API
#endif

#define DT (1.f / 60.f)
#define NX 160
#define NY 64
#define WX 384
#define WY 240
#define BRANCHES 96
#define WINDOWS (192 * 32)
#define DROPS 42000
#define SPRAY 2200
#define PUFFS 192
#define MOTHS 42
#define BEADS 480
#define RINGS 896
#define MAX_PARTICLES (DROPS + SPRAY + PUFFS + MOTHS + BEADS + RINGS + 64)
enum {
    RAIN = 1,
    SKY = 2,
    WIND = 4,
    WATER = 8,
    LAMP = 16,
    HEAD = 32,
    FOG = 64,
    VAPOR = 128,
    BUGS = 256,
    CITY = 512
};
typedef struct {
    float x, y, z;
} Vec;
typedef struct {
    Vec eye, right, back;
    float halfwidth, halfheight;
    Vec lamp[2], beam[2], outlet, jet;
    Vec bounds[4], patch[20];
    float eave[64][4];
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
    float vapor, cloud, lift, mist;
} Air;
typedef struct {
    float angle, speed;
} Joint;
typedef struct {
    Joint stem, limb, tip;
    float gust;
} Branch;
typedef struct {
    Vec port;
    float x, y, wet, slip;
    int panel;
} Bead;
typedef struct {
    Body body;
    Vec destination;
    float until, phase;
    int lamp;
} Moth;
typedef struct {
    Layout rig;
    uint32_t random[8], tick;
    float wind, change, drift, cloudflow, condensed, supply, engine, pulse, tail;
    float power[4], temperature[4], blow[4];
    Air air[NX * NY], advected[NX * NY], visible[NX * NY];
    float currents[NX * NY][2];
    float waves[2][WX * WY];
    float signals[WINDOWS], windows[WINDOWS];
    Branch branches[BRANCHES];
    float joints[BRANCHES][4];
    Body rain[DROPS], spray[SPRAY], smoke[PUFFS], drip[64];
    Body rings[RINGS];
    float pool[64];
    Bead beads[BEADS];
    Moth moths[MOTHS];
    int active, waterEnabled;
    uint32_t splash, puff, bead, groundHits, bodyHits, ring;
    Particle draw[MAX_PARTICLES];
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
static Vec lerp(Vec a, Vec b, float t) {
    return plus(a, mul(sub(b, a), t));
}
static float dot(Vec a, Vec b) {
    return a.x * b.x + a.y * b.y + a.z * b.z;
}
static float clamp(float x, float a, float b) {
    return x < a ? a : x > b ? b : x;
}
static float unit(float x) {
    return clamp(x, 0.f, 1.f);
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
static Vec variation(uint32_t *s) {
    float x = jitter(s), y = jitter(s), z = jitter(s);
    return (Vec){x, y, z};
}
static void spring(Joint *j, float target, float stiffness, float friction) {
    j->speed += ((target - j->angle) * stiffness - j->speed * friction) * DT;
    j->angle += j->speed * DT;
}
static Air mix_air(Air a, Air b, float f) {
    return (Air){a.vapor + f * (b.vapor - a.vapor), a.cloud + f * (b.cloud - a.cloud),
                 a.lift + f * (b.lift - a.lift), a.mist + f * (b.mist - a.mist)};
}
// Wind transports water content and suspended droplets. Updrafts cool moist
// air to saturation. Condensation releases heat, precipitation removes water.
static void atmosphere(State *s, Params p) {
    uint32_t *r = &s->random[0];
    float rising = 0;
    for (int y = 0; y < NY; y++)
        for (int x = 0; x < NX; x++) {
            int i = y * NX + x;
            Air a = s->air[i];
            float dx = s->currents[i][0] + (s->wind * 2.1f + 2.85f) * (1.26f - .55f * y / NY);
            float dy = s->currents[i][1] - a.lift * .81f;
            float u = x - dx * .1f, v = y - dy * .1f;
            u = clamp(u, 0, NX - 1.001f);
            v = clamp(v, 0, NY - 1.001f);
            int l = (int)u, k = (int)v, j = k * NX + l;
            Air b = mix_air(mix_air(s->air[j], s->air[j + 1], u - l),
                            mix_air(s->air[j + NX], s->air[j + NX + 1], u - l), v - k);
            float rate = (x < 2 || x > NX - 3 || y < 2 || y > NY - 3) ? .16f : .014f;
            float feed = p.humidity + .10f * s->currents[i][0] + .05f * s->supply;
            b.vapor += rate * (feed - b.vapor) + .005f * jitter(r);
            float saturation = .50f + .12f * y / NY - .19f * b.lift;
            float exchange = clamp((b.vapor - saturation) * .18f, -b.cloud * .085f, .055f);
            b.vapor -= exchange;
            b.cloud = clamp(b.cloud + exchange - .024f * b.cloud * b.cloud, 0, 1);
            b.lift = clamp(.96f * b.lift + .033f * s->currents[i][1] + .046f * jitter(r) +
                               .38f * exchange - .014f * b.cloud,
                           -1, 1);
            b.mist = unit(.954f * b.mist + .046f * (.43f + b.lift * .35f + .21f * s->currents[i][1]) +
                          .022f * jitter(r));
            s->advected[i] = b;
            rising += b.cloud;
        }
    memcpy(s->air, s->advected, sizeof(s->air));
    s->condensed = rising / (NX * NY);
    s->supply = .983f * s->supply + .078f * jitter(r);
    // Add slowly evolving eddies to the lower and upper air.
    for (int n = 0; n < 3; n++) {
        float x = rand01(r) * NX, y = rand01(r) * NY, force = .14f * jitter(r);
        for (int j = (int)y - 12; j <= (int)y + 12; j++)
            for (int i = (int)x - 12; i <= (int)x + 12; i++) {
                if (i < 0 || j < 0 || i >= NX || j >= NY)
                    continue;
                float u = i - x, v = j - y, k = force * unit(1 - (u * u + v * v) / 144.f);
                s->currents[j * NX + i][0] =
                    clamp(.96f * s->currents[j * NX + i][0] - v * k, -2.5f, 2.5f);
                s->currents[j * NX + i][1] =
                    clamp(.96f * s->currents[j * NX + i][1] + u * k, -2.5f, 2.5f);
            }
    }
}

static void canopy(State *s) {
    uint32_t *r = &s->random[1];
    for (int i = 0; i < BRANCHES; i++) {
        Branch *b = &s->branches[i];
        int parent = i / 8 * 8;
        float flex = .85f + .07f * (i % 5);
        b->gust = .94f * b->gust + .096f * jitter(r);
        float local = s->wind + s->air[NX * 33 + i * NX / BRANCHES].lift * .21f;
        spring(&b->stem, local + s->branches[parent].gust * .47f, 19 * flex, 4.2f);
        spring(&b->limb, .55f * b->stem.angle + .45f * local + b->gust * .78f, 58 * flex, 6.1f);
        spring(&b->tip, b->limb.angle + .16f * b->limb.speed + .23f * jitter(r) + .35f * b->gust,
               182 * flex, 9.2f);
        float *v = s->joints[i];
        v[0] = b->stem.angle;
        v[1] = b->limb.angle;
        v[2] = b->tip.angle;
        v[3] = b->tip.speed;
    }
}
static void lighting(State *s, Params p) {
    uint32_t *r = &s->random[2];
    s->engine += (p.rpm - s->engine) * .037f + .003f * jitter(r);
    s->change = .983f * s->change + .018f * jitter(r);
    for (int i = 0; i < 4; i++) {
        int on = p.flags & (i < 2 ? LAMP : HEAD);
        float target = (i < 2 ? p.lamps : p.beams);
        float supply =
            i < 2 ? 1.f + .035f * s->change : 1.f + .08f * s->change + .055f * (s->engine - 1);
        s->blow[i] = .961f * s->blow[i] + jitter(r) * .009f;
        float voltage = on ? target * clamp(supply + s->blow[i], .74f, 1.2f) : 0;
        // The lamp driver and headlamp filament respond on different time scales.
        s->temperature[i] += (voltage - s->temperature[i]) * (i < 2 ? .13f : .22f);
        s->power[i] = on ? s->temperature[i] : 0;
    }
    if ((p.flags & CITY) && !(s->tick % 5)) {
        r = &s->random[7];
        for (int i = 0; i < WINDOWS; i++) {
            if (rand01(r) < .004f)
                s->signals[i] = rand01(r) < .25f ? .041f : .59f + .62f * rand01(r);
            s->windows[i] += (s->signals[i] - s->windows[i]) * .45f;
        }
    }
}

// Damped height wave on a 5 cm grid, excited at the points where rain lands.
static void water(State *s) {
    for (int i = 0; i < RINGS; i++)
        if (s->rings[i].life > 0)
            s->rings[i].life -= DT;
    float *h = s->waves[s->tick & 1], *next = s->waves[1 - (s->tick & 1)];
    for (int y = 1; y < WY - 1; y++)
        for (int x = 1; x < WX - 1; x++) {
            int i = y * WX + x;
            float lap = h[i - 1] + h[i + 1] + h[i - WX] + h[i + WX] - 4 * h[i];
            next[i] = h[i] + .893f * (h[i] - next[i]) + .154f * lap - .0022f * h[i];
        }
    uint32_t *r = &s->random[3];
    for (int n = 0; n < 18; n++) {
        int i = WX + 1 + (int)(rand01(r) * (WX * (WY - 2) - 2));
        if (i % WX > 0 && i % WX < WX - 1)
            next[i] += (.0009f + .004f * fabsf(s->wind)) * jitter(r);
    }
}
static void spray(State *s, Vec pos, float strength) {
    uint32_t *r = &s->random[4];
    for (int j = 0; j < 4; j++) {
        Body *a = &s->spray[s->splash++ % SPRAY];
        a->pos = pos;
        a->vel = mul(variation(r), .54f);
        a->vel.y = (.41f + rand01(r) * .88f) * strength;
        a->life = a->vel.y * (2.f / 9.81f);
        a->size = .006f + .008f * rand01(r);
    }
}
static void impact(State *s, Vec pos, float strength) {
    Vec v = sub(pos, s->rig.eye);
    int x = (int)(WX * .5f + 20 * dot(v, s->rig.right)), y = (int)(20 * (-dot(v, s->rig.back) - 2.95f));
    if (x > 1 && x < WX - 2 && y > 1 && y < WY - 2) {
        int i = y * WX + x;
        if (s->waterEnabled)
            s->waves[s->tick & 1][i] -= .095f * strength;
        if (rand01(&s->random[4]) < .23f * strength) {
            spray(s, pos, 1);
            pos.y = .006f;
            if (s->waterEnabled)
                s->rings[s->ring++ % RINGS] = (Body){.pos = pos, .size = strength, .life = 1};
        }
        s->groundHits++;
    }
}
static void spawn(State *s, Body *a, int fill) {
    uint32_t *r = &s->random[4];
    Layout *q = &s->rig;
    float z = 2.75f + 26.7f * sqrtf(rand01(r));
    float x = jitter(r) * z * q->halfwidth * 1.18f;
    a->pos = plus(q->eye, sub(mul(q->right, x), mul(q->back, z)));
    a->pos.y = (q->eye.y + q->halfheight * z + .35f) * (fill ? rand01(r) : 1);
    a->size = .0027f + .0058f * rand01(r);
    a->life = 4.7f + 480.f * a->size; // terminal speed
    a->vel = mul(q->right, s->wind * 1.45f + jitter(r) * .23f);
    a->vel.y = -a->life;
}
static int inside(Vec p, Vec lo, Vec hi) {
    return p.x >= lo.x && p.x <= hi.x && p.z >= lo.z && p.z <= hi.z;
}
static Vec on_panel(Layout *r, int k, float u, float v) {
    Vec *q = &r->patch[4 * k];
    return lerp(lerp(q[0], q[1], u), lerp(q[3], q[2], u), v);
}
static void panel_hit(State *s, int panel, float u, float v, float strength) {
    uint32_t *r = &s->random[4];
    Vec pos = on_panel(&s->rig, panel, u, v);
    if (rand01(r) < .27f)
        spray(s, pos, panel == 4 ? 1.55f : .77f);
    Bead *a = &s->beads[s->bead++ % BEADS];
    *a = (Bead){pos, u, v, strength, .0f, panel};
    s->bodyHits++;
    if (s->rig.count) {
        int start = panel == 4 ? 0 : 20, count = panel == 4 ? 20 : 10;
        int i = (start + (int)(u * count)) % s->rig.count;
        s->pool[i] += .16f * strength;
    }
}
static void rain(State *s, Params p) {
    Layout *q = &s->rig;
    uint32_t *r = &s->random[4];
    float factor = p.flags & SKY ? clamp(.74f + 1.22f * s->condensed, .70f, 1.28f) : 1.f;
    int count = (int)clamp(14100 * p.rain * factor, 0, DROPS);
    for (int i = s->active; i < count; i++)
        spawn(s, &s->rain[i], !s->active);
    s->active = count;
    for (int i = 0; i < count; i++) {
        Body *a = &s->rain[i];
        Vec v = sub(a->pos, q->eye);
        float d = -dot(v, q->back);
        float air = s->air[(i % NY) * NX + (i % NX)].lift;
        float change =
            (s->wind * 1.65f + .41f * air - dot(a->vel, q->right)) * (.033f + .021f * a->size * 100);
        a->vel = plus(a->vel, mul(q->right, change));
        a->vel.y += 9.81f * (a->vel.y * a->vel.y / (a->life * a->life) - 1) * DT;
        float prev = a->pos.y;
        a->pos = plus(a->pos, mul(a->vel, DT));
        Vec pos = a->pos;
        if (pos.y <= 0) {
            pos.y = 0;
            impact(s, pos, 135 * a->size);
            spawn(s, a, 0);
        } else if (pos.y < q->bounds[3].y && inside(pos, q->bounds[0], q->bounds[1])) {
            Vec lo = q->bounds[0], hi = q->bounds[1], cab = q->bounds[3];
            int top = inside(pos, q->bounds[2], cab);
            int panel = top ? 0 : pos.x < q->bounds[2].x ? 3 : pos.x < cab.x + .68f ? 1 : 2;
            float h = top          ? cab.y
                      : panel == 1 ? hi.y + (cab.y - hi.y) * unit((cab.x + .68f - pos.x) / .68f)
                                   : hi.y;
            if (pos.y <= h) {
                if (prev > h)
                    panel_hit(s, panel, unit((hi.z - pos.z) / (hi.z - lo.z)), rand01(r), a->size * 130);
                spawn(s, a, 0);
            }
        } else if (d > 26.f && d < 29.f && pos.y <= q->patch[16].y && prev > q->patch[16].y) {
            float u = dot(sub(pos, q->patch[16]), q->right) /
                      fmaxf(1, dot(sub(q->patch[19], q->patch[16]), q->right));
            if (u > 0 && u < 1) {
                panel_hit(s, 4, u, rand01(r), a->size * 130);
                spawn(s, a, 0);
            }
        }
    }
    for (int i = 0; i < SPRAY; i++) {
        Body *a = &s->spray[i];
        if (a->life <= 0)
            continue;
        a->life -= DT;
        a->vel.y -= 9.81f * DT;
        a->pos = plus(a->pos, mul(a->vel, DT));
    }
    for (int i = 0; i < BEADS; i++) {
        Bead *b = &s->beads[i];
        if (b->wet <= 0)
            continue;
        b->wet -= DT * .31f;
        b->slip += DT * ((b->panel == 1 ? .78f : .15f) * b->wet - b->slip * .7f);
        b->x = unit(b->x + DT * s->wind * .012f);
        b->y += b->slip * DT;
        if (b->y > 1)
            b->wet = 0;
        b->port = on_panel(q, b->panel, b->x, b->y);
    }
    for (int i = 0; i < q->count; i++) {
        Body *a = &s->drip[i];
        if (a->life > 0) {
            a->vel.y -= 9.81f * DT;
            a->pos = plus(a->pos, mul(a->vel, DT));
            if (a->pos.y <= 0) {
                impact(s, a->pos, .62f);
                a->life = 0;
            }
        } else if (s->pool[i] > 1.f) {
            s->pool[i] = 0;
            a->pos = (Vec){q->eave[i][0], q->eave[i][1], q->eave[i][2]};
            a->vel = mul(q->right, s->wind * .11f);
            a->life = 1;
        }
    }
}

static void exhaust(State *s) {
    uint32_t *r = &s->random[5];
    // The engine emits packets of warm vapor. As these entrain surrounding
    // air they cool, rise and lose forward momentum to the crosswind.
    s->pulse += (s->engine + .087f * jitter(r)) * DT * 5.2f;
    if (s->pulse > 1) {
        s->pulse -= 1;
        s->tail += 2.7f + 2.6f * rand01(r);
    }
    while (s->tail >= 1) {
        Body *a = &s->smoke[s->puff++ % PUFFS];
        a->pos = plus(s->rig.outlet, mul(variation(r), .022f));
        a->vel =
            plus(mul(s->rig.jet, 1.65f + .71f * s->engine + .76f * jitter(r)), mul(variation(r), .18f));
        a->size = .035f + .025f * rand01(r);
        a->life = 1;
        s->tail -= 1;
    }
    for (int i = 0; i < PUFFS; i++) {
        Body *a = &s->smoke[i];
        if (a->life <= 0)
            continue;
        float age = 1 - a->life;
        Vec air = mul(s->rig.right, s->wind * 1.32f);
        a->vel = lerp(a->vel, air, DT * (.98f + .55f * age));
        a->vel.y += DT * (.47f * a->life + .22f);
        a->vel = plus(a->vel, mul(variation(r), .041f));
        a->pos = plus(a->pos, mul(a->vel, DT));
        a->size += DT * (.171f + .088f * age);
        a->life -= DT * (.30f + .086f * fabsf(s->wind));
    }
}
static void flight(State *s) {
    uint32_t *r = &s->random[6];
    for (int i = 0; i < MOTHS; i++) {
        Moth *m = &s->moths[i];
        Body *a = &m->body;
        m->until -= DT;
        if (m->until <= 0) {
            if (rand01(r) < .086f)
                m->lamp = 1 - m->lamp;
            Vec goal = variation(r);
            goal.y = goal.y * .64f - .41f;
            m->destination =
                plus(s->rig.lamp[m->lamp], mul(goal, s->power[m->lamp] > .1f ? .97f : 1.59f));
            m->until = .28f + rand01(r) * 1.31f;
        }
        Vec accel = mul(sub(m->destination, a->pos), 2.15f + 1.95f * s->power[m->lamp]);
        for (int j = 0; j < MOTHS; j++)
            if (j != i) {
                Vec sep = sub(a->pos, s->moths[j].body.pos);
                float d = dot(sep, sep);
                if (d < .095f)
                    accel = plus(accel, mul(sep, .46f / (d + .003f)));
            }
        accel = plus(accel, mul(s->rig.right, 1.15f * s->wind));
        a->vel = plus(mul(a->vel, .968f), plus(mul(accel, DT), mul(variation(r), .069f)));
        a->pos = plus(a->pos, mul(a->vel, DT));
        m->phase += DT * (16.f + .37f * i + 1.6f * jitter(r));
        if (m->phase > 6.2831853f)
            m->phase -= 6.2831853f;
    }
}
API int weather_bytes(void) {
    return (int)sizeof(State);
}
API int rig_bytes(void) {
    return (int)sizeof(Layout);
}
API void weather_init(State *s, const Layout *rig, uint32_t seed) {
    memset(s, 0, sizeof(*s));
    s->rig = *rig;
    for (int i = 0; i < 8; i++)
        s->random[i] = (seed * 9781u + (i + 1u) * 0x9e3779b9u) | 1u;
    uint32_t *r = &s->random[7];
    s->engine = 1;
    float knots[12][23][3];
    for (int i = 0; i < 12; i++)
        for (int j = 0; j < 23; j++)
            for (int k = 0; k < 3; k++)
                knots[i][j][k] = jitter(r);
    for (int y = 0; y < NY; y++)
        for (int x = 0; x < NX; x++) {
            int i = y * NX + x;
            float u = x / 8.1f, v = y / 6.8f, k[3];
            int l = (int)u, m = (int)v;
            u -= l;
            v -= m;
            for (int c = 0; c < 3; c++) {
                float a = knots[m][l][c] * (1 - u) + knots[m][l + 1][c] * u;
                float b = knots[m + 1][l][c] * (1 - u) + knots[m + 1][l + 1][c] * u;
                k[c] = a * (1 - v) + b * v;
            }
            s->currents[i][0] = k[0];
            s->currents[i][1] = k[1];
            s->air[i] = (Air){.58f + .17f * k[0], .16f + .15f * k[2], .73f * k[1], .5f + .38f * k[2]};
        }
    for (int i = 0; i < MOTHS; i++) {
        s->moths[i].lamp = i % 2;
        s->moths[i].body.pos = plus(rig->lamp[i % 2], variation(r));
        s->moths[i].phase = rand01(r) * 6.283185f;
    }
    for (int i = 0; i < WINDOWS; i++) {
        s->signals[i] = s->windows[i] = rand01(r) < .18f ? .036f : .53f + .75f * rand01(r);
    }
}
API void weather_step(State *s, const Params *params, float wind) {
    Params p = *params;
    s->wind += (wind - s->wind) * .097f;
    if (!(p.flags & WIND))
        s->wind = 0;
    if (p.flags & (SKY | FOG | WIND)) {
        if (!(s->tick % 6))
            atmosphere(s, p);
        for (int i = 0; i < NX * NY; i++) {
            s->visible[i] = mix_air(s->visible[i], s->air[i], .24f);
        }
    }
    if (p.flags & (SKY | FOG)) {
        s->cloudflow += DT * (.085f + .052f * s->wind);
        s->drift += DT * s->wind;
    }
    if (p.flags & WIND)
        canopy(s);
    lighting(s, p);
    if (s->waterEnabled && !(p.flags & WATER)) {
        memset(s->waves, 0, sizeof(s->waves));
        memset(s->rings, 0, sizeof(s->rings));
    }
    s->waterEnabled = p.flags & WATER;
    if (p.flags & RAIN)
        rain(s, p);
    else if (s->active) {
        s->active = 0;
        memset(s->spray, 0, sizeof(s->spray));
        memset(s->beads, 0, sizeof(s->beads));
        memset(s->drip, 0, sizeof(s->drip));
        memset(s->pool, 0, sizeof(s->pool));
    }
    if (p.flags & WATER)
        water(s);
    if (p.flags & VAPOR)
        exhaust(s);
    if (p.flags & BUGS)
        flight(s);
    s->tick++;
}
API void *weather_field(State *s, int field) {
    switch (field) {
    case 0:
        return s->visible;
    case 1:
        return s->waves[s->tick & 1];
    case 2:
        return s->joints;
    case 3:
        return s->windows;
    case 4:
        return s->power;
    case 5:
        return s->draw;
    case 6:
        return &s->wind;
    case 7:
        return &s->groundHits;
    default:
        return NULL;
    }
}
API int weather_particles(State *s, int flags) {
    int n = 0;
    if (flags & RAIN) {
        for (int i = 0; i < s->active; i++) {
            Body a = s->rain[i];
            float k = a.size * 110.f;
            s->draw[n++] = (Particle){
                a.pos, a.size, mul(a.vel, -(.014f + k * .023f)), .24f + .68f * k, 0, 0, 0, 0};
        }
        for (int i = 0; i < SPRAY; i++)
            if (s->spray[i].life > 0) {
                Body a = s->spray[i];
                s->draw[n++] =
                    (Particle){a.pos, a.size, mul(a.vel, .018f), unit(a.life * 11) * 2.85f, 1, 0, 0, 0};
            }
        for (int i = 0; i < s->rig.count; i++)
            if (s->drip[i].life > 0) {
                Body a = s->drip[i];
                s->draw[n++] = (Particle){a.pos, .012f, mul(a.vel, -.029f), 1.12f, 0, 0, 0, 0};
            }
        for (int i = 0; i < BEADS; i++)
            if (s->beads[i].wet > 0) {
                Bead a = s->beads[i];
                s->draw[n++] = (Particle){
                    a.port, .006f, (Vec){0, .004f + a.slip * .02f, 0}, .38f * a.wet, 2, 0, 0, 0};
            }
    }
    if (flags & BUGS)
        for (int i = 0; i < MOTHS; i++) {
            Moth m = s->moths[i];
            s->draw[n++] = (Particle){m.body.pos, .049f, mul(m.body.vel, .003f), 1.f, 3, 0, m.phase, 0};
        }
    if (flags & VAPOR)
        for (int i = 0; i < PUFFS; i++)
            if (s->smoke[i].life > 0) {
                Body a = s->smoke[i];
                s->draw[n++] = (Particle){a.pos, a.size * 2.12f, (Vec){0, 0, 0}, a.life,
                                          4,     1 - a.life,     (float)i,       a.vel.x};
            }
    if (flags & WATER)
        for (int i = 0; i < RINGS; i++)
            if (s->rings[i].life > 0) {
                Body a = s->rings[i];
                float age = 1 - a.life;
                s->draw[n++] = (Particle){
                    a.pos, .023f + age * .26f, {0, 0, 0}, a.size * a.life * a.life, 5, age, 0, 0};
            }
    return n;
}

// Periodic Worley basis for the rounded interiors of convective clouds.
// Generated once and sampled by the volume shader, without frame textures.
API void weather_cells(uint8_t *data) {
    Vec offsets[8][8][8];
    uint32_t seed = 0xc8726f47;
    for (int z = 0; z < 8; z++)
        for (int y = 0; y < 8; y++)
            for (int x = 0; x < 8; x++)
                offsets[z][y][x] = mul(variation(&seed), .415f);
    for (int k = 0; k < 96; k++)
        for (int j = 0; j < 96; j++)
            for (int i = 0; i < 96; i++) {
                float d2 = 2.f;
                Vec pos = {i / 12.f - .5f, j / 12.f - .5f, k / 12.f - .5f};
                for (int z = k / 12 - 1; z <= k / 12 + 1; z++)
                    for (int y = j / 12 - 1; y <= j / 12 + 1; y++)
                        for (int x = i / 12 - 1; x <= i / 12 + 1; x++) {
                            Vec delta = sub(sub(pos, (Vec){x, y, z}),
                                            offsets[(z + 8) % 8][(y + 8) % 8][(x + 8) % 8]);
                            float d = dot(delta, delta);
                            if (d2 > d)
                                d2 = d;
                        }
                *data++ = (uint8_t)(unit(1.04f - sqrtf(d2)) * 255);
            }
}
