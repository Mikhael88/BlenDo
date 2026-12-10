# Code-generated icon set for the blender-addons repo.
# Pure stdlib: supersampled rasterizer -> 64x64 PNG per plugin + contact sheet.
import math, os, struct, zlib, json

SS = 4          # supersample factor
N = 64          # output size
WS = r"C:\Users\morga\Documents\blender-addons"

BG      = (0x23/255, 0x26/255, 0x2B/255)
BORDER  = (0x3A/255, 0x3F/255, 0x47/255)
WHITE   = (0xF2/255, 0xF4/255, 0xF7/255)

CAT = {
    "mesh":   (0xF5/255, 0xA6/255, 0x23/255),
    "object": (0x4F/255, 0xA3/255, 0xE3/255),
    "camera": (0x58/255, 0xC4/255, 0x72/255),
    "render": (0xB0/255, 0x7F/255, 0xE8/255),
    "uv":     (0x3F/255, 0xC1/255, 0xC9/255),
    "sculpt": (0xE8/255, 0x6A/255, 0x6A/255),
    "io":     (0xE3/255, 0xC5/255, 0x52/255),
    "view":   (0x9A/255, 0xA5/255, 0xB1/255),
    "anim":   (0xF5/255, 0x85/255, 0xB0/255),
    "mat":    (0xE8/255, 0x92/255, 0x5A/255),
}

class Canvas:
    def __init__(self):
        self.n = N * SS
        self.buf = [0.0] * (self.n * self.n * 4)

    def _blend(self, x, y, col, a):
        if a <= 0 or x < 0 or y < 0 or x >= self.n or y >= self.n:
            return
        i = (y * self.n + x) * 4
        b = self.buf
        ia = 1.0 - a
        b[i]   = col[0] * a + b[i] * ia
        b[i+1] = col[1] * a + b[i+1] * ia
        b[i+2] = col[2] * a + b[i+2] * ia
        b[i+3] = a + b[i+3] * ia

    def _bbox(self, pts, pad):
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        return (max(0, int((min(xs)-pad)*SS)), max(0, int((min(ys)-pad)*SS)),
                min(self.n, int((max(xs)+pad)*SS)+1), min(self.n, int((max(ys)+pad)*SS)+1))

    def poly(self, pts, col, a=1.0):
        x0, y0, x1, y1 = self._bbox(pts, 1)
        pts = [(x*SS, y*SS) for x, y in pts]
        m = len(pts)
        for y in range(y0, y1):
            yc = y + 0.5
            xs = []
            for i in range(m):
                ax, ay = pts[i]; bx, by = pts[(i+1) % m]
                if (ay <= yc < by) or (by <= yc < ay):
                    xs.append(ax + (yc - ay) * (bx - ax) / (by - ay))
            xs.sort()
            for k in range(0, len(xs)-1, 2):
                for x in range(int(xs[k]), int(xs[k+1])+1):
                    self._blend(x, y, col, a)

    def _sdf_shape(self, x0, y0, x1, y1, sdf, col, a=1.0):
        for y in range(y0, y1):
            for x in range(x0, x1):
                d = sdf(((x+0.5)/SS, (y+0.5)/SS))
                if d < 0.5/SS:
                    cov = min(1.0, (0.5/SS - d) * SS + 0.5)
                    self._blend(x, y, col, a * cov)

    def circle(self, c, r, col, a=1.0):
        cx, cy = c
        x0, y0, x1, y1 = self._bbox([(cx-r, cy-r), (cx+r, cy+r)], 1)
        self._sdf_shape(x0, y0, x1, y1,
            lambda p: math.hypot(p[0]-cx, p[1]-cy) - r, col, a)

    def ring(self, c, r, w, col, a=1.0):
        cx, cy = c
        x0, y0, x1, y1 = self._bbox([(cx-r-w, cy-r-w), (cx+r+w, cy+r+w)], 1)
        self._sdf_shape(x0, y0, x1, y1,
            lambda p: abs(math.hypot(p[0]-cx, p[1]-cy) - r) - w/2, col, a)

    def rrect(self, x, y, w, h, rad, col, a=1.0):
        cx, cy = x + w/2, y + h/2
        hw, hh = w/2 - rad, h/2 - rad
        def sdf(p):
            qx = abs(p[0]-cx) - hw; qy = abs(p[1]-cy) - hh
            return math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - rad
        x0, y0, x1, y1 = self._bbox([(x, y), (x+w, y+h)], 1)
        self._sdf_shape(x0, y0, x1, y1, sdf, col, a)

    def rect(self, x, y, w, h, col, a=1.0):
        self.poly([(x, y), (x+w, y), (x+w, y+h), (x, y+h)], col, a)

    def line(self, p1, p2, w, col, a=1.0):
        ax, ay = p1; bx, by = p2
        dx, dy = bx-ax, by-ay
        L2 = dx*dx + dy*dy
        def sdf(p):
            if L2 == 0:
                return math.hypot(p[0]-ax, p[1]-ay) - w/2
            t = max(0.0, min(1.0, ((p[0]-ax)*dx + (p[1]-ay)*dy) / L2))
            return math.hypot(p[0]-(ax+t*dx), p[1]-(ay+t*dy)) - w/2
        x0, y0, x1, y1 = self._bbox([p1, p2], w/2 + 1)
        self._sdf_shape(x0, y0, x1, y1, sdf, col, a)

    def dash(self, p1, p2, w, col, dash=3.0, gap=2.2, a=1.0):
        ax, ay = p1; bx, by = p2
        L = math.hypot(bx-ax, by-ay)
        if L == 0: return
        ux, uy = (bx-ax)/L, (by-ay)/L
        t = 0.0
        while t < L:
            e = min(t + dash, L)
            self.line((ax+ux*t, ay+uy*t), (ax+ux*e, ay+uy*e), w, col, a)
            t = e + gap

    def arc(self, c, r, a0, a1, w, col, a=1.0):
        steps = max(8, int(abs(a1-a0) * r * 2))
        pts = [(c[0]+r*math.cos(a0+(a1-a0)*i/steps),
                c[1]+r*math.sin(a0+(a1-a0)*i/steps)) for i in range(steps+1)]
        for i in range(len(pts)-1):
            self.line(pts[i], pts[i+1], w, col, a)

    def arrow(self, p1, p2, w, col, head=4.5, a=1.0):
        self.line(p1, p2, w, col, a)
        ax, ay = p1; bx, by = p2
        L = math.hypot(bx-ax, by-ay)
        if L == 0: return
        ux, uy = (bx-ax)/L, (by-ay)/L
        px, py = -uy, ux
        base = (bx-ux*head, by-uy*head)
        self.poly([(bx, by),
                   (base[0]+px*head*0.55, base[1]+py*head*0.55),
                   (base[0]-px*head*0.55, base[1]-py*head*0.55)], col, a)

    def downsample(self):
        out = bytearray(N * N * 4)
        n = self.n
        for y in range(N):
            for x in range(N):
                r = g = b = al = 0.0
                for sy in range(SS):
                    for sx in range(SS):
                        i = ((y*SS+sy)*n + (x*SS+sx)) * 4
                        r += self.buf[i]; g += self.buf[i+1]; b += self.buf[i+2]; al += self.buf[i+3]
                k = SS*SS
                o = (y*N+x)*4
                out[o]   = int(min(1.0, r/k) * 255)
                out[o+1] = int(min(1.0, g/k) * 255)
                out[o+2] = int(min(1.0, b/k) * 255)
                out[o+3] = int(min(1.0, al/k) * 255)
        return bytes(out)

def write_png(path, rgba, w, h):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    raw = b"".join(b"\x00" + rgba[y*w*4:(y+1)*w*4] for y in range(h))
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)

def base(c):
    c.rrect(1.5, 1.5, 61, 61, 13, BORDER)
    c.rrect(2.5, 2.5, 59, 59, 12, BG)

# ---------------------------------------------------------------- glyphs
def g_ail_fx(c, a):
    # neon cube edge
    hexa = [(32,10),(51,21),(51,43),(32,54),(13,43),(13,21)]
    for i in range(6):
        c.line(hexa[i], hexa[(i+1)%6], 2.2, WHITE, 0.55)
    c.line(hexa[0], hexa[1], 3.4, a)
    c.line(hexa[1], hexa[2], 3.4, a)
    for ang in (-0.5, 0.1, 0.7):
        c.line((51+4*math.cos(ang), 32+4*math.sin(ang)),
               (51+9*math.cos(ang), 32+9*math.sin(ang)), 1.6, a, 0.8)

def g_arch_camera_match(c, a):
    c.poly([(14,50),(14,24),(26,16),(26,50)], WHITE, 0.35)
    c.poly([(30,50),(30,20),(44,12),(44,50)], WHITE, 0.5)
    c.line((8,52),(56,52), 2.2, WHITE, 0.8)
    c.circle((50,40), 4.5, a)
    c.rect(44,36,4,8, a)
    c.dash((26,16),(50,40), 1.2, a, 2.5, 2)
    c.dash((44,12),(50,40), 1.2, a, 2.5, 2)

def g_auto_align_ground(c, a):
    c.line((10,50),(54,50), 2.6, WHITE, 0.85)
    c.rect(22,26,20,20, a)
    c.arrow((32,8),(32,22), 2.4, WHITE, 4)
    c.line((16,46),(20,50), 1.4, WHITE, 0.5)
    c.line((48,46),(44,50), 1.4, WHITE, 0.5)

def g_auto_bridge(c, a):
    for x in (18, 46):
        for y in (16, 32, 48):
            c.circle((x, y), 2.6, WHITE, 0.9)
        c.line((x,16),(x,48), 1.8, WHITE, 0.6)
    for y in (16, 32, 48):
        c.line((18,y),(46,y), 2.4, a)
    c.poly([(18,16),(46,16),(46,32),(18,32)], a, 0.18)
    c.poly([(18,32),(46,32),(46,48),(18,48)], a, 0.18)

def g_boolean_bulk_toggle(c, a):
    c.rect(12,12,24,24, WHITE, 0.45)
    c.rect(24,24,24,24, a, 0.85)
    c.rrect(14,44,36,12,6, WHITE, 0.25)
    c.circle((44,50), 4.4, a)

def g_continuous_bridge(c, a):
    for i, x in enumerate((15, 32, 49)):
        c.ring((x, 32), 8, 2.4, a if i == 1 else WHITE, 0.95 if i == 1 else 0.7)
    c.line((23,28),(24,28), 2, a)
    c.line((40,28),(41,28), 2, a)
    c.arc((32,32), 15, -0.9, 0.9, 1.6, WHITE, 0.4)

def g_cycles_fixed_ipr(c, a):
    c.ring((28,32), 16, 2.6, WHITE, 0.8)
    c.poly([(23,24),(23,40),(37,32)], a)
    c.rrect(42,42,14,12,3, a)
    c.arc((49,42), 4.5, math.pi, 2*math.pi, 2.2, a)

def g_edge_angle_selector(c, a):
    c.line((12,50),(32,14), 2.6, WHITE, 0.85)
    c.line((32,14),(52,50), 2.6, a)
    c.arc((32,14), 18, math.pi/2 - 0.55, math.pi/2 + 0.55, 1.8, a, 0.9)
    c.circle((32,14), 3, a)

def g_electric_flow_arrows(c, a):
    c.poly([(34,8),(18,34),(28,34),(24,56),(46,26),(34,26),(42,8)], a)
    c.arrow((46,44),(56,44), 2.2, WHITE, 4)

def g_geo_clipper(c, a):
    hexa = [(32,10),(51,21),(51,43),(32,54),(13,43),(13,21)]
    for i in range(6):
        c.line(hexa[i], hexa[(i+1)%6], 2.0, WHITE, 0.6)
    c.line((13,21),(32,32), 1.6, WHITE, 0.4)
    c.line((51,21),(32,32), 1.6, WHITE, 0.4)
    c.line((32,32),(32,54), 1.6, WHITE, 0.4)
    c.dash((8,32),(56,32), 2.4, a, 4, 2.6)
    c.poly([(32,10),(51,21),(32,32),(13,21)], a, 0.25)

def g_mesh_prep_kit(c, a):
    # clean quad grid with a merge edge and a done badge
    c.rect(10,14,30,30, WHITE, 0.35)
    for t in (20, 30):
        c.line((t,14),(t,44), 1.1, WHITE, 0.35)
        c.line((10,t),(40,t), 1.1, WHITE, 0.35)
    c.line((20,14),(30,44), 1.6, a, 0.55)
    c.circle((20,14), 1.7, a)
    c.circle((30,44), 1.7, a)
    c.circle((47,45), 11, WHITE, 0.16)
    c.line((41,45),(45,50), 2.6, a)
    c.line((45,50),(54,39), 2.6, a)

def g_modo_passes(c, a):
    for i, dy in enumerate((0, 9, 18)):
        col = a if i == 2 else WHITE
        al = 0.95 if i == 2 else 0.4 + 0.2*i
        c.poly([(32,12+dy),(52,22+dy),(32,32+dy),(12,22+dy)], col, al)

def g_modo_workflow_suite(c, a):
    c.ring((32,32), 21, 1.8, WHITE, 0.35)
    c.arrow((32,32),(50,32), 2.4, a, 4)          # X
    c.arrow((32,32),(32,13), 2.4, WHITE, 4)      # Y up
    c.arrow((32,32),(19,45), 2.4, WHITE, 3.6)    # Z
    c.circle((32,32), 3, a)

def g_multi_object_material_assign(c, a):
    c.rect(10,14,18,18, WHITE, 0.4)
    c.rect(16,32,18,18, WHITE, 0.55)
    c.circle((44,26), 11, a)
    c.arc((44,26), 6.5, -2.4, -0.9, 1.8, WHITE, 0.7)

def g_multires_hotkeys(c, a):
    c.rect(14,20,24,24, WHITE, 0.4)
    c.line((26,20),(26,44), 1.4, WHITE, 0.5)
    c.line((14,32),(38,32), 1.4, WHITE, 0.5)
    c.arrow((48,38),(48,18), 2.6, a, 4.5)
    c.arrow((56,26),(56,46), 2.6, WHITE, 4.5)

def g_modo_view_pie(c, a):
    c.ring((32,32), 20, 2, WHITE, 0.6)
    for k in range(8):
        ang = k * math.pi/4
        c.line((32+7*math.cos(ang), 32+7*math.sin(ang)),
               (32+19*math.cos(ang), 32+19*math.sin(ang)), 1.4, WHITE, 0.45)
    c.poly([(32,32),(32+20*math.cos(-math.pi/2-0.39),(32+20*math.sin(-math.pi/2-0.39))),
            (32+20*math.cos(-math.pi/2+0.39),(32+20*math.sin(-math.pi/2+0.39)))], a, 0.9)
    c.circle((32,32), 4.5, a)

def g_quick_camera_gizmo(c, a):
    c.rrect(10,22,30,22,4, WHITE, 0.75)
    c.poly([(40,28),(52,20),(52,46),(40,38)], WHITE, 0.75)
    c.circle((25,33), 6.5, a)
    c.arrow((46,52),(56,52), 2, a, 3.5)

def g_real_world_uv_scale(c, a):
    c.rect(12,12,26,26, WHITE, 0.35)
    for t in (20.6, 29.3):
        c.line((t,12),(t,38), 1.1, WHITE, 0.35)
        c.line((12,t),(38,t), 1.1, WHITE, 0.35)
    c.line((14,52),(52,40), 3, a)
    for i in range(5):
        t = i/4
        x = 14+38*t; y = 52-12*t
        c.line((x,y),(x-1.2,y-4), 1.4, WHITE, 0.8)

def g_rizomuv_bridge(c, a):
    c.rrect(8,18,18,28,7, WHITE, 0.55)
    c.rrect(38,18,18,28,7, a, 0.85)
    c.arrow((27,28),(37,28), 2, WHITE, 3.5)
    c.arrow((37,38),(27,38), 2, WHITE, 3.5)

def g_batch_camera_render(c, a):
    for i, (x, y) in enumerate(((8,12),(16,22),(24,32))):
        col = a if i == 2 else WHITE
        al = 0.95 if i == 2 else 0.35 + 0.2*i
        c.rrect(x,y,24,16,3, col, al)
        c.circle((x+10,y+8), 4, BG, al)
        c.ring((x+10,y+8), 4, 1.4, col, al)
    c.poly([(44,40),(44,56),(58,48)], a)

def g_sculpt_alt_invert(c, a):
    c.arc((24,36), 14, math.pi*0.75, math.pi*1.9, 3.2, WHITE, 0.8)
    c.circle((24,36), 4, a)
    c.arc((42,26), 10, -0.6, 2.2, 2.4, a)
    c.arrow((42+10*math.cos(2.2), 26+10*math.sin(2.2)),
            (42+10*math.cos(2.5), 26+10*math.sin(2.5)), 2.4, a, 3.5)

def g_select_through_enclosed(c, a):
    c.dash((12,12),(52,12), 1.8, WHITE, 3, 2.4)
    c.dash((52,12),(52,52), 1.8, WHITE, 3, 2.4)
    c.dash((52,52),(12,52), 1.8, WHITE, 3, 2.4)
    c.dash((12,52),(12,12), 1.8, WHITE, 3, 2.4)
    for p in ((24,24),(38,30),(28,42)):
        c.circle(p, 3.4, a)
    c.circle((57,45), 3, WHITE, 0.4)

def g_selection_memory(c, a):
    c.circle((14,20), 3.4, a)
    c.line((26,14),(40,26), 2.6, a)
    c.rect(44,14,12,12, a, 0.85)
    c.rrect(12,36,40,16,4, WHITE, 0.3)
    c.poly([(20,36),(28,36),(28,46),(24,42),(20,46)], a)

def g_smoothing_groups(c, a):
    c.arc((32,32), 18, math.pi/2, math.pi*1.5, 2.6, WHITE, 0.9)
    pts = [(32,14),(45,20),(50,32),(45,44),(32,50)]
    for i in range(len(pts)-1):
        c.line(pts[i], pts[i+1], 2.6, a)
    c.line((32,14),(32,50), 1.6, WHITE, 0.5)
    c.line((32,32),(45,20), 1.2, a, 0.6)
    c.line((32,32),(45,44), 1.2, a, 0.6)

def g_srg_geometry_tags(c, a):
    c.rect(10,12,14,14, WHITE, 0.55)
    c.rect(27,12,14,14, WHITE, 0.55)
    c.rect(10,29,14,14, WHITE, 0.55)
    c.circle((48,36), 8, a)
    c.poly([(34,48),(54,48),(58,54),(34,54)], a, 0.8)
    c.circle((37,51), 1.4, BG)

def g_srg_hierarchy(c, a):
    c.circle((32,13), 5.5, a)
    c.line((32,18),(32,28), 2, WHITE, 0.65)
    c.line((16,28),(48,28), 2, WHITE, 0.65)
    for x in (16, 32, 48):
        c.line((x,28),(x,38), 2, WHITE, 0.65)
        c.circle((x,43), 4.5, WHITE, 0.85)
    c.circle((16,43), 4.5, a)

def g_srg_instance_locator(c, a):
    c.line((32,10),(32,54), 1.8, WHITE, 0.5)
    c.line((10,32),(54,32), 1.8, WHITE, 0.5)
    c.rect(14,14,16,16, WHITE, 0.45)
    c.rect(30,30,16,16, a, 0.9)
    c.circle((32,32), 2.6, WHITE)

def g_srg_locator(c, a):
    c.arrow((32,34),(52,34), 2.6, a, 4.5)
    c.arrow((32,34),(32,12), 2.6, WHITE, 4.5)
    c.arrow((32,34),(16,50), 2.6, WHITE, 4)
    c.circle((32,34), 3.4, a)

def g_asset_optimizer(c, a):
    c.poly([(32,10),(52,20),(52,42),(32,52),(12,42),(12,20)], WHITE, 0.4)
    c.line((32,10),(32,52), 1.4, WHITE, 0.4)
    c.line((12,20),(32,30), 1.4, WHITE, 0.4)
    c.line((52,20),(32,30), 1.4, WHITE, 0.4)
    c.arrow((16,16),(26,26), 2.4, a, 4)
    c.arrow((48,16),(38,26), 2.4, a, 4)
    c.arrow((32,58),(32,44), 2.4, a, 4)

def g_multi_loop_slice(c, a):
    c.arc((32,58), 34, -math.pi*0.82, -math.pi*0.18, 2.6, WHITE, 0.8)
    for dx in (-12, 0, 12):
        c.line((32+dx,12),(32+dx*0.7,38), 2.4, a)
        c.circle((32+dx,12), 2, a)

def g_modo_mirror(c, a):
    c.dash((32,8),(32,56), 1.8, WHITE, 3, 2.4)
    c.poly([(12,20),(28,32),(12,44)], a)
    c.poly([(52,20),(36,32),(52,44)], WHITE, 0.5)

def g_quick_material_assign(c, a):
    c.circle((28,30), 14, a)
    c.arc((28,30), 8.5, -2.5, -1.0, 2, WHITE, 0.7)
    c.rrect(40,40,16,16,4, WHITE, 0.85)
    c.line((44,52),(44,44), 1.8, BG)
    c.line((44,44),(48,49), 1.8, BG)
    c.line((48,49),(52,44), 1.8, BG)
    c.line((52,44),(52,52), 1.8, BG)

def g_glb_optimizer_pro(c, a):
    c.poly([(32,10),(50,20),(50,42),(32,52),(14,42),(14,20)], WHITE, 0.45)
    c.line((14,20),(32,30), 1.4, WHITE, 0.45)
    c.line((50,20),(32,30), 1.4, WHITE, 0.45)
    c.line((32,30),(32,52), 1.4, WHITE, 0.45)
    c.poly([(36,16),(24,34),(31,34),(28,48),(42,28),(34,28),(40,16)], a)

def g_modo_slice(c, a):
    c.poly([(14,16),(46,16),(46,48),(14,48)], WHITE, 0.35)
    c.dash((10,48),(54,16), 2.4, a, 3.5, 2.0)
    c.poly([(32,27),(37,32),(32,37),(27,32)], WHITE, 0.95)
    c.circle((14,44), 3.0, a)
    c.circle((50,20), 3.0, a)

def g_modo_uv_transform(c, a):
    c.rect(11,14,18,18, WHITE, 0.45)
    c.line((17,14),(17,32), 1.2, WHITE, 0.7)
    c.line((23,14),(23,32), 1.2, WHITE, 0.7)
    c.line((11,20),(29,20), 1.2, WHITE, 0.7)
    c.line((11,26),(29,26), 1.2, WHITE, 0.7)
    c.arrow((31,24),(40,34), 2.2, a, 4.2)
    c.arc((48,46), 14, math.pi*0.95, math.pi*1.55, 2.8, a, 0.95)
    c.arc((50,48), 10, math.pi*0.95, math.pi*1.55, 2.0, WHITE, 0.85)

def g_modo_wall_mode(c, a):
    c.poly([(14,46),(14,20),(34,20),(34,34),(50,34),(50,46)], WHITE, 0.32)
    c.line((14,46),(14,20), 3.2, a)
    c.line((14,20),(34,20), 3.2, a)
    c.line((34,20),(34,34), 3.2, a)
    c.line((34,34),(50,34), 3.2, a)
    for pt in ((14,46),(14,20),(34,20),(34,34),(50,34)):
        c.circle(pt, 2.8, WHITE, 0.95)

def g_outliner_parent_focus(c, a):
    c.rrect(12,13,40,9,2.5, (0.88, 0.28, 0.28), 0.92)
    c.line((20,22),(20,46), 2.0, WHITE, 0.65)
    c.line((20,31),(28,31), 2.0, WHITE, 0.65)
    c.line((20,45),(28,45), 2.0, WHITE, 0.65)
    c.rrect(28,27,22,8,2, WHITE, 0.55)
    c.rrect(28,41,22,8,2, a, 0.9)

def g_outliner_task_color(c, a):
    c.rrect(11,11,42,12,2.5, a, 0.88)
    c.rrect(11,26,42,12,2.5, WHITE, 0.26)
    c.rrect(11,41,42,11,2.5, (0.30, 0.66, 0.92), 0.88)
    for y in (17, 32, 46):
        c.circle((17,y), 2.3, WHITE, 0.88)
        c.rect(23,y-1,21,2, WHITE, 0.82)

def g_qs_command_palette(c, a):
    c.rrect(11,13,42,10,3, WHITE, 0.85)
    c.circle((17,18), 2.4, a)
    c.rrect(11,26,42,24,3, WHITE, 0.25)
    c.rrect(13,28,38,7,2, a, 0.92)
    c.rect(14,38,26,3, WHITE, 0.55)
    c.rect(14,44,32,3, WHITE, 0.4)

def g_n_panel_quick_toggle(c, a):
    c.rrect(12,12,40,40,4, WHITE, 0.22)
    c.rrect(32,14,18,36,3, WHITE, 0.48)
    c.rrect(16,24,20,16,8, a, 0.95)
    c.circle((29,32), 5.5, WHITE, 0.95)

def g_selection_ux(c, a):
    # dashed front occluder + highlighted back target + through-pick ray
    c.rrect(24,22,28,28,3, a, 0.88)
    c.dash((12,12),(38,12), 1.8, WHITE, 3.0, 2.2, 0.75)
    c.dash((38,12),(38,38), 1.8, WHITE, 3.0, 2.2, 0.75)
    c.dash((38,38),(12,38), 1.8, WHITE, 3.0, 2.2, 0.75)
    c.dash((12,38),(12,12), 1.8, WHITE, 3.0, 2.2, 0.75)
    c.arrow((10,54),(34,34), 2.4, WHITE, 4.2, 0.95)
    c.circle((36,33), 3.0, WHITE, 0.95)

GLYPHS = {
    "ail_fx": ("object", g_ail_fx),
    "arch_camera_match": ("camera", g_arch_camera_match),
    "auto_align_ground": ("object", g_auto_align_ground),
    "auto_bridge": ("mesh", g_auto_bridge),
    "boolean_bulk_toggle": ("object", g_boolean_bulk_toggle),
    "continuous_bridge": ("mesh", g_continuous_bridge),
    "cycles_fixed_ipr": ("render", g_cycles_fixed_ipr),
    "edge_angle_selector": ("mesh", g_edge_angle_selector),
    "electric_flow_arrows": ("anim", g_electric_flow_arrows),
    "geo_clipper": ("render", g_geo_clipper),
    "mesh_prep_kit": ("mesh", g_mesh_prep_kit),
    "modo_passes": ("render", g_modo_passes),
    "modo_workflow_suite": ("view", g_modo_workflow_suite),
    "multi_object_material_assign": ("mat", g_multi_object_material_assign),
    "multires_hotkeys": ("sculpt", g_multires_hotkeys),
    "modo_view_pie": ("view", g_modo_view_pie),
    "quick_camera_gizmo": ("camera", g_quick_camera_gizmo),
    "real_world_uv_scale": ("uv", g_real_world_uv_scale),
    "rizomuv_bridge": ("uv", g_rizomuv_bridge),
    "batch_camera_render": ("render", g_batch_camera_render),
    "sculpt_alt_invert": ("sculpt", g_sculpt_alt_invert),
    "select_through_enclosed": ("view", g_select_through_enclosed),
    "selection_memory": ("mesh", g_selection_memory),
    "selection_ux": ("view", g_selection_ux),
    "smoothing_groups": ("mesh", g_smoothing_groups),
    "srg_geometry_tags": ("object", g_srg_geometry_tags),
    "srg_hierarchy": ("object", g_srg_hierarchy),
    "srg_instance_locator": ("object", g_srg_instance_locator),
    "srg_locator": ("object", g_srg_locator),
    "asset_optimizer": ("io", g_asset_optimizer),
    "multi_loop_slice": ("mesh", g_multi_loop_slice),
    "modo_mirror": ("mesh", g_modo_mirror),
    "quick_material_assign": ("mat", g_quick_material_assign),
    "glb_optimizer_pro": ("io", g_glb_optimizer_pro),
    "modo_slice": ("mesh", g_modo_slice),
    "modo_uv_transform": ("uv", g_modo_uv_transform),
    "modo_wall_mode": ("mesh", g_modo_wall_mode),
    "n_panel_quick_toggle": ("view", g_n_panel_quick_toggle),
    "outliner_parent_focus": ("view", g_outliner_parent_focus),
    "outliner_task_color": ("view", g_outliner_task_color),
    "qs_command_palette": ("view", g_qs_command_palette),
}

def main():
    ex = set()
    exp = os.path.join(WS, "tools", "excluded.json")
    if os.path.isfile(exp):
        import json
        with open(exp, encoding="utf-8") as f:
            ex = set(json.load(f)["names"])
    names = sorted(n for n in GLYPHS if n not in ex)
    sheet_cols = 6
    rows = (len(names) + sheet_cols - 1) // sheet_cols
    pad = 8
    sw = sheet_cols * (N + pad) + pad
    sh = rows * (N + pad) + pad
    sheet = bytearray(sw * sh * 4)
    for i in range(sw * sh):
        sheet[i*4] = 0x1A; sheet[i*4+1] = 0x1C; sheet[i*4+2] = 0x20; sheet[i*4+3] = 255
    for idx, name in enumerate(names):
        cat, fn = GLYPHS[name]
        c = Canvas()
        base(c)
        fn(c, CAT[cat])
        rgba = c.downsample()
        d = os.path.join(WS, "addons", "mikhael_suite", "tools", name, "icons")
        os.makedirs(d, exist_ok=True)
        write_png(os.path.join(d, "icon.png"), rgba, N, N)
        # paste into contact sheet (alpha over)
        gx = pad + (idx % sheet_cols) * (N + pad)
        gy = pad + (idx // sheet_cols) * (N + pad)
        for y in range(N):
            for x in range(N):
                si = (y * N + x) * 4
                di = ((gy + y) * sw + (gx + x)) * 4
                al = rgba[si+3] / 255
                for k in range(3):
                    sheet[di+k] = int(rgba[si+k] * al + sheet[di+k] * (1 - al))
    write_png(os.path.join(WS, "tools", "contact_sheet.png"), bytes(sheet), sw, sh)
    print("generated", len(names), "icons + contact sheet")

if __name__ == "__main__":
    main()
