#pragma once
#include <math.h>
#include "ver002_joints.hpp"

namespace clearance {
// Ver_002 v12. Bound medial reach in mm over the whole box of joint
// angles from measured position, through current goal, to final target.
// This deliberately assumes no synchronization between axes or legs.
struct Span {
    float lo, hi;
    Span plus(Span b) const { return {lo+b.lo,hi+b.hi}; }
    float maxAbs() const { return fmaxf(fabsf(lo),fabsf(hi)); }
    float minCos() const { return cosf(fminf(3.141593f,maxAbs())); }
    float maxSinMagnitude() const { return sinf(fminf(1.570797f,maxAbs())); }
};
inline Span sweep(uint16_t actual,uint16_t goal,uint16_t target) {
    constexpr float rad=6.283185307f/4096;
    return {(fminf(actual,fminf(goal,target))-2048)*rad,
            (fmaxf(actual,fmaxf(goal,target))-2048)*rad};
}
inline float reach(const Span* q) {
    const auto thigh=q[1], shin=thigh.plus(q[2]), ankle=shin.plus(q[3]);
    // Vertical coordinate before hip roll, positive downward. Include
    // projections above the hip when the leg is folded back.
    const float knee=64+303*thigh.minCos();
    const float heel=knee+290*shin.minCos();
    const float sole=heel+77*ankle.minCos()-255*ankle.maxSinMagnitude()-92;
    const float up=fmaxf(0,-fminf(sole,fminf(knee,heel)-55));
    const float inward=sinf(fmaxf(0,-q[0].lo));
    const float outward=sinf(fmaxf(0,q[0].hi));
    // FootPlate extends 85 mm either side and 35 mm below ankle roll.
    // 64+303+290+hypot(77+92,255) < 964 mm even with the toe folded.
    // Bound vertical reach by 1000 mm in either direction.
    const float width=fminf(92,85+35*q[4].maxSinMagnitude());
    return width+fmaxf(1000*inward,up*outward);
}
inline float gap(const Span (&pose)[10]) {
    return 210-reach(pose)-reach(pose+5);
}
constexpr float minimumGap=8; // provisional CAD clearance, not a stopping distance
}
