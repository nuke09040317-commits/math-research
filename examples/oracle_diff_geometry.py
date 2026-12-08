#!/usr/bin/env python3
"""Minimal Math-to-Code example: Differential testing against an exact Fraction oracle.

Demonstrates why theorems over R fail in naive IEEE-754 float64 when coordinates carry
large offsets (common in GIS / CAD / industrial layout drawings, e.g. X ~ 5e5, Y ~ 4e6):
  1. Naive float64 orient2d suffers catastrophic cancellation -> wrong sign / fake collinearity.
  2. Local-origin shift + conservative error-bound filter + exact Fraction fallback matches
     the exact oracle on 100% of cases while only invoking exact arithmetic on near-collinear inputs.

Pure Python standard library (zero external dependencies).
"""
from __future__ import annotations

import math
import random
from fractions import Fraction

Point = tuple[float, float]


def orient2d_oracle(a: Point, b: Point, c: Point) -> int:
    """Slow but mathematically exact orientation sign over Q using exact binary float values."""
    ax, ay = Fraction(a[0]), Fraction(a[1])
    bx, by = Fraction(b[0]), Fraction(b[1])
    cx, cy = Fraction(c[0]), Fraction(c[1])
    det = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    return 1 if det > 0 else (-1 if det < 0 else 0)


def orient2d_naive_unshifted(a: Point, b: Point, c: Point) -> int:
    """Common textbook determinant expansion (ax*by - ay*bx + ...): severe cancellation at large coords."""
    det = (a[0] * b[1] - a[1] * b[0]) + (b[0] * c[1] - b[1] * c[0]) + (c[0] * a[1] - c[1] * a[0])
    return 1 if det > 0.0 else (-1 if det < 0.0 else 0)


def orient2d_shifted_float(a: Point, b: Point, c: Point) -> int:
    """Shifted to local origin `a`, still pure float64 without exact fallback."""
    det = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return 1 if det > 0.0 else (-1 if det < 0.0 else 0)


# Conservative IEEE-754 double error-bound coefficient (larger than Shewchuk's exact 3*eps + 16*eps^2)
_EPS = math.ldexp(1.0, -53)
_ERR_COEFF = 8.0 * _EPS


def orient2d_hybrid(a: Point, b: Point, c: Point) -> tuple[int, bool]:
    """Fast IEEE-754 float64 filter with exact Fraction fallback on ambiguous/near-collinear cases.

    Returns (sign, used_exact_fallback).
    """
    adx = b[0] - a[0]
    ady = b[1] - a[1]
    bdx = c[0] - a[0]
    bdy = c[1] - a[1]
    det_left = adx * bdy
    det_right = ady * bdx
    det = det_left - det_right
    det_sum = abs(det_left) + abs(det_right)
    # Include a small extra margin for the initial coordinate subtractions under large offsets
    coord_scale = (abs(a[0]) + abs(b[0]) + abs(c[0])) * (abs(ady) + abs(bdy)) + (
        abs(a[1]) + abs(b[1]) + abs(c[1])
    ) * (abs(adx) + abs(bdx))
    err_bound = _ERR_COEFF * (det_sum + coord_scale)
    if abs(det) > err_bound:
        return (1 if det > 0.0 else -1), False
    return orient2d_oracle(a, b, c), True


def generate_cases(seed: int = 20261208) -> list[tuple[str, Point, Point, Point]]:
    rng = random.Random(seed)
    cases: list[tuple[str, Point, Point, Point]] = []
    ox, oy = 500_000.0, 4_000_000.0  # typical planar engineering coordinates

    # 1. General random triangles at large offset
    for _ in range(1000):
        a = (ox + rng.uniform(-100.0, 100.0), oy + rng.uniform(-100.0, 100.0))
        b = (ox + rng.uniform(-100.0, 100.0), oy + rng.uniform(-100.0, 100.0))
        c = (ox + rng.uniform(-100.0, 100.0), oy + rng.uniform(-100.0, 100.0))
        cases.append(('random_large_offset', a, b, c))

    # 2. Adversarial near-collinear triples at large offset
    for _ in range(1000):
        dx = rng.uniform(1.0, 50.0)
        dy = rng.uniform(1.0, 50.0)
        t = rng.uniform(0.1, 2.0)
        jitter = rng.choice([-1.0, 0.0, 1.0]) * math.ldexp(1.0, rng.randint(-30, -18))
        a = (ox, oy)
        b = (ox + dx, oy + dy)
        c = (ox + t * dx, oy + t * dy + jitter)
        cases.append(('near_collinear', a, b, c))

    # 3. Exact degenerate cases (coincident / zero-length / collinear)
    cases.extend([
        ('coincident', (ox, oy), (ox, oy), (ox, oy)),
        ('collinear_axis', (ox, oy), (ox + 1.0, oy), (ox + 3.0, oy)),
        ('shewchuk_classic', (0.0, 0.0), (1e-8, 1e-8 + 1e-24), (2e-8, 2e-8 + 2e-24)),
        ('tiny_det_1', (0.5, 0.5), (0.5 + 1e-7, 0.5 + 1e-7), (0.5 + 3e-7, 0.5 + 3e-7 + 1e-16)),
    ])
    return cases


def main() -> int:
    cases = generate_cases()
    naive_wrong = shifted_wrong = hybrid_wrong = fallbacks = 0
    for _, a, b, c in cases:
        gold = orient2d_oracle(a, b, c)
        if orient2d_naive_unshifted(a, b, c) != gold:
            naive_wrong += 1
        if orient2d_shifted_float(a, b, c) != gold:
            shifted_wrong += 1
        h_sign, fb = orient2d_hybrid(a, b, c)
        if fb:
            fallbacks += 1
        if h_sign != gold:
            hybrid_wrong += 1

    total = len(cases)
    print(f'Total cases           : {total}')
    print(f'Naive unshifted wrong : {naive_wrong} ({naive_wrong / total:.1%})')
    print(f'Shifted float64 wrong : {shifted_wrong} ({shifted_wrong / total:.1%})')
    print(f'Hybrid filter wrong   : {hybrid_wrong} (exact fallback: {fallbacks}/{total} = {fallbacks / total:.1%})')
    assert hybrid_wrong == 0, 'Hybrid oracle mismatch!'
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
