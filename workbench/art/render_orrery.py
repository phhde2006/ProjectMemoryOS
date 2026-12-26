"""离线渲染星仪。只依赖数学采样，不读取外部图片，工作台运行时不需要这些依赖。

在包含 numpy、opencv-python 和 Pillow 的环境执行
    python workbench/art/render_orrery.py --preview <预览目录>
四张无损 WebP 为静态界面资源，节点文字和命中区域由应用负责。
"""

from argparse import ArgumentParser
from pathlib import Path
import json

import cv2
import numpy as np
from PIL import Image

OUT = Path(__file__).resolve().parents[1] / "src" / "art"
S = 2
W, H = 700 * S, 784 * S
R = 190
rng = np.random.default_rng(20261226)
y, x = np.mgrid[0:H, 0:W].astype("f")
x, y = (x + 0.5) / S, (y + 0.5) / S
u, v = x - 340, y - 360
rad = np.hypot(u, v)
phi = np.arctan2(v, u)
facing = np.cos(phi - np.radians(233)).astype("f")
ORBIT = {"cx": 340, "cy": 360, "rx": 291, "ry": 101, "tilt": -24.5, "planetRadius": R}
cos, sin = np.cos(np.radians(ORBIT["tilt"])), np.sin(np.radians(ORBIT["tilt"]))
a, b = (cos * u + sin * v).astype("f"), (-sin * u + cos * v).astype("f")


def sat(t):
    return np.clip(t, 0, 1)


def smooth(t):
    q = sat(t)
    return q * q * (3 - 2 * q)


def inv(x, k):
    return np.exp(-np.square(x / k))


def tint(x, colour):
    return np.asarray(x, "f")[..., None] * np.asarray(colour, "f")


def noise(p, q, k):
    # 只在离线阶段构造可重复的多尺度纹理。
    pixels = rng.standard_normal((1024, 1024), dtype=np.float32)
    return cv2.remap(pixels, (p / k + 490).astype("f"), (q / k + 490).astype("f"),
                     cv2.INTER_CUBIC, borderMode=cv2.BORDER_WRAP)


def fbm(p, q, k, count=6, gain=.58):
    result = np.zeros_like(p, dtype="f")
    for i in range(count):
        result += gain ** i * noise(p, q, k / 2.03 ** i)
    return result


def sky():
    canvas = np.empty((H, W, 3), "f")
    canvas[:] = (3, 6, 14)
    cloud = fbm(a, b * 1.8, 107)
    wisps = fbm(a + 23 * cloud, b * 1.3 + 14 * cloud, 69, 7)
    low = .88 + .15 * cloud + .1 * wisps
    protect = smooth((x - 14) / 72) * smooth((700 - y) / 104) * smooth((700 - x) / 50) * smooth(y / 50)
    c1 = sat(1 - np.hypot(x - 126, y - 157) / 300)
    c2 = sat(1 - np.hypot(x - 616, y - 564) / 260)
    canvas += tint(low * protect * c1 * .12, [18, 58, 107])
    canvas += tint(low * protect * c2 * .08, [14, 42, 82])
    # 细颗粒尘埃散射沿环带分布，远离环带后回归安静的暗底。
    galaxy = sat((cloud * .16 + .5 + wisps * .23)) ** 2
    dust = inv(b + 50, 184) * inv(a, 325) * protect
    canvas += tint(dust * galaxy * .64, [11, 29, 53])
    canvas += tint(inv(b - 36, 138) * inv(a - 38, 390) * low * protect, [4, 12, 24])
    canvas += tint(protect * sat(facing) * inv(rad - R, 97) * low, [11, 28, 50])
    canvas += tint(protect * rng.standard_normal((H, W), dtype="f") * .72, (1, 1, 1))
    # 背景中弥散的小型星团采用低亮度的连续尘埃分布，保留两块安静暗区和底部文字区。
    for n, sigma, energy in [(4950,.57,.68),(1346,.76,1.17),(275,1.11,1.78)]:
        xx, yy = rng.uniform(44,700,n), rng.uniform(12,697,n)
        dark = np.minimum(smooth((np.hypot(xx-597,yy-93)-69)/25),smooth((np.hypot(xx-137,yy-636)-69)/25))
        field = splat(xx,yy,energy*rng.lognormal(-.6,.75,n)*dark,sigma)
        canvas += tint(np.minimum(.63,field)*protect,(198,221,255))
    placed = 0
    while placed < 42:
        xx, yy = rng.uniform(50, 687), rng.uniform(16, 690)
        if min(np.hypot(xx - cx, yy - cy) - r for cx, cy, r in
               [(340, 360, 276), (585, 92, 80), (148, 622, 80)]) < 0:
            continue
        i, j = round(yy * S), round(xx * S)
        box = np.s_[i - 9:i + 10, j - 9:j + 10]
        rr = np.hypot(x[box] - xx, y[box] - yy)
        width = rng.uniform(.6, 1.4)
        light = rng.uniform(.25, .7) * (inv(rr, width * .47) + .052 * inv(rr, .96 * width))
        rgb = (255, 233, 201) if rng.random() < .08 else (rng.integers(191, 247), 222, 255)
        canvas[box] += tint(light, rgb)
        placed += 1
    return canvas, np.ones_like(x)


def globe():
    # 透视地表沿球面弯曲。受光面在背光方向张开，交界线是半短轴 133 的椭圆。
    z = np.sqrt(np.maximum(0, R**2 - rad**2))
    side = -.6 * u - .8 * v
    across = .8 * u - .6 * v
    d = side - .7 * np.sqrt(np.maximum(0, R**2 - across**2))
    lift = sat((d + 14) / 69)
    sun = smooth((d + 13) / 25) * smooth((facing + .1) / .45)
    diffuse = sat((side * .7 - z * .71414) / (R * .7))
    incidence = sat(facing)
    height = R - rad
    rim = sat(1 - height / 6)
    nx = R * np.arctan2(a, z + 33)
    ny = R * np.arcsin(sat((b / R + 1) / 2) * 2 - 1)
    land = noise(nx, ny, R / 4)
    ridge = noise(nx, ny, R / 14)
    grain = noise(nx, ny, R / 40)
    rough = .5 * land + .24 * ridge + .2 * grain
    weather = fbm(nx, ny * 1.45, 28, 7)
    swirl = fbm(nx + weather * 5.7, ny * 2.4 + weather * 5, 23, 6, .63)
    curl = fbm(nx + 4 * swirl, ny * 1.6 + weather * 8, 11, 5)
    base = tint(np.ones_like(x), [4, 7, 15])
    base += tint(smooth((d + 89) / 110) * (.3 + .7 * incidence), [6, 17, 33])
    base += tint(sat(.5 + rough * .32) * (.42 + .58 * smooth((d + 70) / 64)), (1.0, 1.4, 2.4))
    uneven = 1 + .05 * np.sin(3.1 * phi) + .043 * np.sin(7.7 * phi + 1.3) + rough * .06
    base += tint((sun * .28 + lift ** 1.7 * .34 + diffuse ** .78 * .42) * uneven, [23, 65, 128])
    ocean = smooth((d + 46) / 50) * (.33 + .67 * incidence) * smooth(height / 14)
    island = sat(.44 + .36 * weather + .21 * swirl + .13 * curl)
    base += tint(ocean * (island - .40), [15, 29, 43])
    # 云分成疏密不同的两道弧，主云团内部仍保留小尺度絮状纹理。
    ramp = smooth((side - 30) / 37) * smooth(height / 7)
    bands = (inv(d - 9 - 3 * weather, 18) * inv(across + 34, 95)
             + .76 * inv(d - 29 - 2 * weather, 10) * inv(across - 20, 72))
    cover = sat(.44 + .32 * swirl + .16 * weather + .12 * curl)
    cloud = ramp * bands * (.45 + .55 * np.cos(across / 18 + .8 * weather) ** 2) * cover
    base += tint((.18 * cv2.GaussianBlur(cloud, (0, 0), S * 6) + .24 * cloud) * ocean, [156, 200, 255])
    base += tint(inv(height, 15) * incidence ** 1.1 * (.83 + .07 * grain), [28, 75, 121])
    base = base * (1 - .55 * rim[..., None] ** 1.2)
    base += tint(rim ** 1.2, [.55, 1.65, 5.5])
    reflected = smooth((np.cos(phi - np.pi / 3) - .77) / .12)
    base += tint(reflected * inv(height - 1.8, 4.5) * .08, [43, 78, 128])
    contour = .023 + .072 * reflected + .79 * incidence ** 2.2
    base += tint(inv(height - .75, .96 + .26 * incidence) * contour, [191, 228, 255])
    base += tint(inv(height - 2.4, 3.1) * incidence ** 1.8, [18, 66, 126])
    # 球外空气层单独写入透明度，带宽和亮度沿方位不对称。
    width = 6 + 22 * incidence ** 1.4
    atmo = sat(1 + height / width) ** 2.6 * (.019 + .58 * incidence ** 2.7)
    atmo *= sat(.92 + .04 * rough + .04 * weather)
    alpha = smooth((height + .32) / .64)
    total = sat(alpha + (1 - alpha) * atmo)
    light = base * alpha[..., None] + tint((1 - alpha) * atmo, (79, 168, 255))
    dx, dy = x - 226, y - 208
    dist = np.hypot(dx, dy)
    halo = .63 * sat(1 - dist / 21) ** 1.45
    streak = .36 * inv(dy, .56) * sat(1 - np.abs(dx) / 75) ** 1.55
    spark = inv(dist, 1.82) + .7 * inv(dist, 3.35)
    glow = sat(halo + streak + spark)
    rgba = light * (1 - glow[..., None]) + tint(glow, [143, 208, 255])
    rgba += tint(sat(spark), [113, 49, 0])
    total = sat(total + (1 - total) * glow)
    colour = rgba / np.maximum(.0001, total[..., None])
    return colour, total


def splat(px, py, energy, sigma):
    """将亚像素级粒子以双线性权重落到屏幕，再施加镜头点扩散。"""
    j, i = px * S - .5, py * S - .5
    ix, iy = np.floor(j).astype(int), np.floor(i).astype(int)
    inside = (ix > 2) & (ix < W-3) & (iy > 2) & (iy < H-3)
    index = (iy * W + ix)[inside]
    fx, fy = (j - ix)[inside], (i - iy)[inside]
    e = energy[inside]
    points = np.zeros(H * W, "f")
    for off, frac in [(0, (1 - fx) * (1 - fy)), (1, fx * (1 - fy)),
                      (W, (1 - fx) * fy), (W + 1, fx * fy)]:
        points += np.bincount(index + off, weights=e * frac, minlength=W * H).astype("f")
    return cv2.GaussianBlur(points.reshape(H, W), (0, 0), sigma)


def belt(front):
    # 主带外加入受引力分选的细冰尘、疏松外晕与内侧窄环。反照率逐粒变化。
    axial = ORBIT["ry"] / ORBIT["rx"]
    r = np.hypot(a, b / axial)
    t = np.arctan2(b / axial, a)
    sign = 1 if front else -1
    density = np.zeros((H,W), "f")
    warm = np.zeros_like(density)
    # 半径、截面宽度、数量、单颗亮度、镜头点扩散宽、垂直起伏。
    bands = [
        (202, 1.15, 920, 1.34, .57, .19),
        (214, 4.65, 1570, 1.50, .55, .3),
        (230, 1.22, 846, 1.75, .60, .28),
        (244, 6.2, 4760, 1.86, .58, .60),
        (259, 7.0, 7150, 2.84, .58, .91),
        (271, 1.54, 1340, 2.06, .61, .54),
        (287, 4.05, 3840, 2.12, .56, .46),
        (299, 7.80, 6520, 2.51, .62, .91),
        (312, 2.65, 1680, 1.83, .56, .82),
        (325, 8.10, 2370, 1.28, .65, 1.5),
        (341, 13.2, 1680, .85, .7, 3.6),
        (294, 51.4, 3850, .83, .65, 15),
        (317, 56.6, 1900, .47, .61, 29),
    ]
    for centre, sigma, count, lum, spread, height in bands:
        phase = rng.uniform(0, np.pi, count) * sign
        radius = rng.normal(centre, sigma, count)
        xx = np.cos(phase) * radius
        yy = np.sin(phase) * radius * axial + rng.normal(0, height, count)
        px, py = 340 + xx * cos - yy * sin, 360 + xx * sin + yy * cos
        clumps = 1 + .12 * np.sin(13 * phase) + .13 * np.cos(5 * phase + 1.7)
        reflect = rng.lognormal(-.4, .91, count) * lum * clumps
        reflect *= .65 + .55 * np.abs(np.cos(phase)) ** 1.8
        reflect *= np.where((radius>277) & (radius<281), .35, 1)
        reflect *= np.where((radius>292) & (radius<294), .46, 1)
        density += splat(px, py, reflect, spread)
    # 真实的散射比环带本身更宽。暖白颗粒很少，集中在内环的边界与外部稀疏带。
    for count, centre, width, spread, power in [
        (820, 293, 44, .98, 6.5), (275, 204, 3.7, 1.07, 9.5),
        (650, 350, 42, 1.1, 2.8), (222, 293, 46, 1.50, 26),
        (175, 346, 38, 1.73, 13), (46, 300, 54, 2.01, 40)
    ]:
        phase = rng.uniform(0, np.pi, count) * sign
        radius = rng.normal(centre, width, count)
        xx = np.cos(phase) * radius
        yy = np.sin(phase) * radius * axial + rng.normal(0, width * .25, count)
        px, py = 340 + xx*cos - yy*sin, 360 + xx*sin + yy*cos
        energy = power * rng.lognormal(-.36, .81, count)
        warm += splat(px,py,energy,spread)
    mask = smooth((b * sign + .6) / 1.2)
    # 暗缝的位置随透视压缩，光晕向外逐渐衰减，远侧透过背景的散射更冷。
    strands = (.16 * inv(r - 202, 1.8) + .084 * inv(r - 215, 5.5)
               + .13 * inv(r - 229, 1.2) + .22 * inv(r - 253, 16)
               + .11 * inv(r - 271, 1.55) + .16 * inv(r - 297, 16)
               + .037 * inv(r - 321, 11))
    falloff = np.minimum(smooth((x - 3) / 29), smooth((700 - x) / 34))
    intensity = (density + warm * .81 + strands * mask) * (1 if front else .81)
    soft = cv2.GaussianBlur(intensity, (0,0), 3.4)
    broad = cv2.GaussianBlur(soft, (0,0), 22)
    blur = .17 * soft + .38 * broad
    shade = (.061 * inv(r - 302, 71) + .022 * inv(r - 360, 95)) * mask
    env = shade + blur
    value = (1 - np.exp(-(intensity * 1.36 + env))) * falloff
    colour = np.empty((H,W,3), "f")
    white = sat((intensity - .15) / 1.25) ** .72
    colour[:] = (202, 221, 251)
    colour += tint(white, (53, 34, 4))
    colour += tint(sat(warm) * (1 - white * .48), (53, 32, -67))
    colour -= tint(sat(env / (.009 + intensity)) * .85, (113, 67, 21))
    alpha = np.minimum(.994, value)
    return np.minimum(colour, 255), alpha


def run(preview):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "orbit.json").write_text(json.dumps(ORBIT) + "\n", encoding="utf-8")
    canvas = np.zeros((H, W, 3), dtype="f")
    for name, render in [("sky",sky),("far",lambda:belt(False)),("planet",globe),("near",lambda:belt(True))]:
        c, opacity = render()
        rgba = np.dstack([c, opacity * 255])
        rgba = np.clip(np.round(rgba),0,255).astype("uint8")
        Image.fromarray(rgba).save(OUT / (name + ".webp"),lossless=True,method=6)
        canvas = canvas * (1 - opacity[..., None]) + c * opacity[..., None]
    if preview:
        preview.mkdir(parents=True, exist_ok=True)
        pixels = cv2.resize(canvas, (700,784), interpolation=cv2.INTER_AREA)
        Image.fromarray(np.clip(pixels,0,255).astype("uint8")).save(preview / "orrery.png")


if __name__ == "__main__":
    flags = ArgumentParser()
    flags.add_argument("--preview", type=Path)
    run(flags.parse_args().preview)
