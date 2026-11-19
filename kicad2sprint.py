#!/usr/bin/env python3
"""kicad2sprint.py - convert KiCad footprints to Sprint-Layout 6 macros (.LMK).

Usage:
    python kicad2sprint.py MyLib.pretty  out_folder          # whole library
    python kicad2sprint.py part.kicad_mod out_folder --board # one file, plus a .lay6 to check

Single file, standard library only (Python 3.8+). The Sprint-Layout writer below is the
lay6 module decoded in the "Sprint Layout experiments" project; the converter follows it.
"""
import base64, struct

UNIT = 10000.0           # stored units per mm
COUNT_OFS = 0x21A        # u32 object count; records start right after
COPPER, SILK = 1, 2      # layer byte at +0x16 of every object
# Sprint-Layout 6 layers: 1 = C1 top copper, 2 = S1 top silk, 3 = C2 bottom copper (verified);
# also verified: 4 = S2 bottom silk, 7 = O outline; expected, unverified: 5 = I1, 6 = I2
C1, S1, C2, S2, I1, I2, OUTLINE = 1, 2, 3, 4, 5, 6, 7


def _b(*parts):
    return base64.b64decode("".join(parts))


HEAD = _b(
    "BjOq/wEAAAAHQm9hcmQgMUZAAMWNQADQ+p4B8EJJAPhCSQAAAAAAYHjUCUBCDwBAQg8AAAAAAAAA"
    "AAAAAAAAzshAL26jAbwFYj83AgAAqwEAAAEAAAABAQEBAAABAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABYAgAAWAIAAAAAAAAAAAAA"
    "AAAAAAAAAAAA/wAAAP8AAAAAAADAvfD/AA==")  # 538 bytes
TAIL = _b(
    "APqeAYA7aQZ8+p4BQlVWAJj6ngGAO2kGjPqeAUJVVgC7D7kB7GJuBoA7aQZ0FHIGgDtpBpj6ngFv"
    "VkkA7GJuBoA7aQao+p4Bb1ZJAIA7aQYSsAAAAAAAAAAAAAAAAAAA1PqeAYoA+p4BgDtpBnz6ngFC"
    "VVYAmPqeAYA7aQaM+p4BQlVWALsPuQHsYm4GgDtpBnQUcgaAO2kGmPqeAW9WSQDsYm4GgDtpBqj6"
    "ngFvVkkAgDtpBhKwAAAAAAAAAAAAAAAAAADU+p4BigD6ngGAO2kGfPqeAUJVVgCY+p4BgDtpBoz6"
    "ngFCVVYAuw+5AexibgaAO2kGdBRyBoA7aQaY+p4Bb1ZJAOxibgaAO2kGqPqeAW9WSQCAO2kGErAA"
    "AAAAAAAAAAAAAAAAANT6ngGKAAAAAA==")  # 307 bytes
PAD = _b(
    "CAA+30gA0qXIAEAcRgBAHEYAAAAAAAEA2HXUCQAAAFUAAAAwddQJAACgDwAAIHbUCQAAAABkAAAA"
    "AAEAAAAVzVsHAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAEAAAAAM3cSABho8gAr+FIAGGjyACv4UgA"
    "Q6jIAM3cSABDqMg=")  # 125 bytes
LINE = _b(
    "BgAAAABkAAAAAAB6RgAA+kTcBQAAAAIAID35EQAAAAA5MAAIPfkRArygDwAAeHmEAgAwMAAAAAAb"
    "AAAAAAAAAAsAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")  # 89 bytes
CIRCLE = _b(
    "BVUxCUmQXOXIAEgKRgCgcEUgvwIAAAIAAAAAAAAAACC/AgDIWPkRAACgDwAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")  # 89 bytes
TEXT_HDR = _b(
    "B4AK2UgA1ePIAECcRgAAgD8BAAAAAAIAAAAAAAAAAAAAAABgZdwOAAGgDwAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAA=")  # 77 bytes
STROKE_HDR = _b(
    "BgAAAAAAAAAAAAAAAAAAAACuCAAAAAIAMGXcDgAAAAAAAAAQZNwOAACgDwAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAA=")  # 77 bytes


# --------------------------------------------------------------------------- objects
def _f(v_mm):
    return v_mm * UNIT


def pad(x, y, w, h, canvas_h=100.0, layer=COPPER):
    """Rectangular SMD pad centred at (x, y), size w x h. 125 bytes."""
    r = bytearray(PAD)
    X, Y, W, H = _f(x), _f(y - canvas_h), _f(w), _f(h)
    struct.pack_into("<4f", r, 0x01, X, Y, W, H)
    r[0x16] = layer
    pts = [(X - W/2, Y + H/2), (X + W/2, Y + H/2), (X + W/2, Y - H/2), (X - W/2, Y - H/2)]
    struct.pack_into("<8f", r, 0x5D, *[c for p in pts for c in p])
    return bytes(r)


def line(points, width=0.2, canvas_h=100.0, layer=SILK):
    """Polyline through points [(x, y), ...]. 2-point lines verified; app itself writes 3-5 points.
    Width is stored as u32 (0.1 um units) at +0x11 - verified against app-saved files. NOTE: the
    f32 field at +0x0D is NOT the width (it is stale memory residue in real files); writing the
    width there (an earlier version of this writer) makes every line render at 0.15 mm."""
    r = bytearray(LINE)
    r[0x16] = layer
    struct.pack_into("<I", r, 0x11, int(round(_f(width))))
    r += struct.pack("<I", len(points))
    for x, y in points:
        r += struct.pack("<2f", _f(x), _f(y - canvas_h))
    return bytes(r)


def rect(x0, y0, x1, y1, width=0.2, canvas_h=100.0, layer=SILK):
    c = [(x0, y1), (x1, y1), (x1, y0), (x0, y0)]
    return [line([c[i], c[(i + 1) % 4]], width, canvas_h, layer) for i in range(4)]


def circle(x, y, canvas_h=100.0, layer=SILK, radius=None, width=None):
    """Full circle. Without radius/width: the app's pin-1 dot (radius 0.635, line 0.5 mm)."""
    if radius is None and width is None:
        r = bytearray(CIRCLE)                      # verbatim template (stores 180/180 = full)
        r[0x16] = layer
        struct.pack_into("<2f", r, 0x01, _f(x), _f(y - canvas_h))
        return bytes(r)
    return arc(x, y, radius if radius is not None else 0.635, width if width is not None else 0.5,
               0, 0, canvas_h, layer)


def arc(x, y, radius, width, start, end, canvas_h=100.0, layer=SILK):
    """Arc / circle, type 5, 89 bytes. Angles in degrees, 0 = +X (right), counter-clockwise
    from start to end; start == end gives a full circle.
    Stored: +0x01/+0x05 centre, +0x09 OUTER radius, +0x0D INNER radius (f32),
            +0x11 END angle, +0x1F START angle (u32 millidegrees).
    Verified in the app: quarter, half and three-quarter arcs, full circles."""
    r = bytearray(CIRCLE)
    r[0x16] = layer
    struct.pack_into("<4f", r, 0x01, _f(x), _f(y - canvas_h),
                     _f(radius + width / 2), _f(radius - width / 2))
    struct.pack_into("<I", r, 0x11, int(round((end % 360) * 1000)))
    struct.pack_into("<I", r, 0x1F, int(round((start % 360) * 1000)))
    return bytes(r)


def text(label, strokes, x, y, canvas_h=100.0, height=None, layer=SILK):
    """Text object. label = ASCII string shown in the app's edit box.
    strokes = list of polylines [(x, y), ...] in UI mm - this is what the app DRAWS.
    The app does not re-render on load; if the user edits the label in the app,
    it re-renders the strokes from the label with its own font."""
    h = bytearray(TEXT_HDR)
    struct.pack_into("<2f", h, 0x01, _f(x), _f(y - canvas_h))
    if height is not None: struct.pack_into("<f", h, 0x09, _f(height))
    h[0x16] = layer
    r = bytes(h) + struct.pack("<I", len(label)) + label.encode("ascii")
    r += struct.pack("<III", 0, 0, len(strokes))
    for s in strokes:
        r += STROKE_HDR + struct.pack("<I", len(s))
        r += b"".join(struct.pack("<2f", _f(px), _f(py - canvas_h)) for px, py in s)
    return r


THT = _b(
    "AgA+30gAbtfIAEAcRgBAnEUAAAAAAAEB0FvWDgAAAFVVVVXIY9YOAACgDwAA6FvWDgAAAABkAAAA"
    "AAEAAAAVzVsHAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")  # 89 bytes: through-hole pad header, no point list


# through-hole pad shape byte (+0x17); 'rounded' = the app's "rounded" option
THT_SHAPES = {"round": 1, "octagon": 2, "square": 3, "rounded": 4}


def tht_pad(x, y, outer, drill, canvas_h=100.0, plated=False, thermal=False,
            shape="round", layer=C1, length=None, angle=0.0):
    """Through-hole pad, type 2. outer / drill are DIAMETERS in mm (as in the app's dialog).
    Stored: +0x01/+0x05 centre, +0x09 outer RADIUS, +0x0D drill RADIUS (f32), then a point
    list (the outline). Counts as a pad in the per-pad tail list. All variants below were
    reproduced byte for byte from app-saved files (except pointers / selection flag).
      shape    round / octagon / square / rounded   u8 at +0x17 (1/2/3/4); point list = outline:
             round: 2 points (x-r, y)-(x+r, y), ignored when drawing; square 4 corners;
             octagon 8 corners at 0.415*r (app's rounding); rounded = OBLONG: the segment
             between its 2 points swept by the pad radius. App default: points at +-r on X,
             i.e. 2*outer long, 1*outer wide - ALWAYS: other lengths display on load but the app
             rebuilds them to +-r when the pad is edited, so `length` is ignored. angle (deg, CCW
             from +X) is kept by the app - verified horizontal, vertical, 45 deg.
      layer    copper side, u8 at +0x16 (C1 = 1 top, C2 = 3 bottom)
      plated   "through pad" (hole metallisation)  u8 at +0x39 - unplated holes do NOT connect
               top and bottom copper. CAUTION: in app-saved boards only ~9% of THT pads have
               +0x39 = 1 (all via-sized), so this byte may actually be the app's "Via" flag
               rather than plating; the mapping here is the original RE reading (unverified).
      thermal  "thermal pad" (thermal relief)     u8 at +0x32; the app also set +0x39 with it,
               so thermal=True implies plated=True here (same as the app's saved file)."""
    r = bytearray(THT)
    X, Y, R, D = _f(x), _f(y - canvas_h), _f(outer) / 2, _f(drill) / 2
    struct.pack_into("<4f", r, 0x01, X, Y, R, D)
    r[0x39] = 1 if (plated or thermal) else 0
    r[0x32] = 1 if thermal else 0
    r[0x16] = layer
    r[0x17] = THT_SHAPES[shape]
    if shape == "round":                       # circle; the 2 points are not used for drawing
        pts = [(X - R, Y), (X + R, Y)]
    elif shape == "rounded":                   # oblong: segment p1-p2 swept by the pad radius
        import math
        # The app ALWAYS uses points at +-R (2:1 oblong): any other length displays on load but
        # is rebuilt to +-R as soon as the pad is edited. So `length` is ignored.
        h = R
        a = math.radians(angle)
        dx, dy = h * math.cos(a), h * math.sin(a)
        pts = [(X - dx, Y - dy), (X + dx, Y + dy)]
    elif shape == "square":
        pts = [(X - R, Y + R), (X + R, Y + R), (X + R, Y - R), (X - R, Y - R)]
    else:                                      # regular octagon, flats on the axes
        a = float(int(R * 0.415 + 0.5))        # app uses 0.415 x R, rounded half-up to 0.1 um (measured)
        pts = [(X - R, Y + a), (X - a, Y + R), (X + a, Y + R), (X + R, Y + a),
               (X + R, Y - a), (X + a, Y - R), (X - a, Y - R), (X - R, Y - a)]
    r += struct.pack("<I", len(pts)) + b"".join(struct.pack("<2f", px, py) for px, py in pts)
    return bytes(r)


ZONE = _b(
    "BAAAAAAAAAAAAAAAAAAAAAC4CwAAAAMAkI3DCQAAAAAAAABIeMMJAACgDwAAAAAAAAAAAQC4CwAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")  # 89 bytes: zone header, no point list


def zone(points, width=0.3, canvas_h=100.0, layer=C2, hatch=False, hatch_width=None,
         cutout=False):
    """Copper zone (filled polygon of any shape), type 4. points = outline corners in UI mm.
      width       outline thickness            u32 at +0x11 (0.1 um units)
      hatch       hatched instead of solid     u8  at +0x32
      hatch_width None -> hatch uses the outline thickness ("outline" mode, +0x33 = 1);
                  a value -> "self-defined" mode (+0x33 = 0) with that thickness
                  self-defined hatch thickness u32 at +0x35 (holds the outline value otherwise)
      cutout      "cutout area" option         u8  at +0x34
    Centre/size fields stay 0 - the outline alone defines the zone. Zones add nothing to the
    per-pad tail list. The "cutout soldermask" option (u8 at +0x4A) is NOT supported yet:
    the app then writes 5 at the point-count field with only 4 points stored (unexplained).
    Verified in the app: shapes of 4 and 6 corners, widths, hatch, both hatch modes, cutout."""
    r = bytearray(ZONE)
    r[0x16] = layer
    w = int(round(_f(width)))
    struct.pack_into("<I", r, 0x11, w)
    r[0x32] = 1 if hatch else 0
    r[0x33] = 1 if hatch_width is None else 0
    r[0x34] = 1 if cutout else 0
    struct.pack_into("<I", r, 0x35, w if hatch_width is None else int(round(_f(hatch_width))))
    r += struct.pack("<I", len(points))
    for x, y in points:
        r += struct.pack("<2f", _f(x), _f(y - canvas_h))
    return bytes(r)


# ----------------------------------------------------------------- app font (Latin)
# Measured from the app's own strokes; unit u = text height / 9, cap height 8u,
# letter gap 2.2u. A L E X are exact copies of the app; P S are lookalikes.
GAP_U = 2.2
GLYPHS = {
    "A": (6.0, [[(0, 0), (3, 8), (6, 0)], [(1.2, 3), (4.8, 3)]]),
    "L": (4.2, [[(0, 8), (0, 0), (4.2, 0)]]),
    "E": (4.2, [[(4.2, 0), (0, 0), (0, 8), (4.2, 8)], [(0, 4), (4.2, 4)]]),
    "X": (6.0, [[(0, 8), (6, 0)], [(0, 0), (6, 8)]]),
    "P": (4.2, [[(0, 0), (0, 8), (3.2, 8), (4.2, 7), (4.2, 5), (3.2, 4), (0, 4)]]),
    "S": (4.2, [[(4.2, 7), (3.2, 8), (1, 8), (0, 7), (0, 5), (1, 4), (3.2, 4),
                 (4.2, 3), (4.2, 1), (3.2, 0), (1, 0), (0, 1)]]),
}


def app_font_strokes(s, x0, y0, height=2.0):
    u = height / 9.0
    out, x = [], x0
    for ch in s:
        w, polys = GLYPHS[ch]
        out += [[(x + px * u, y0 + py * u) for px, py in p] for p in polys]
        x += (w + GAP_U) * u
    return out


def latin_text(s, x, y, height=2.0, canvas_h=100.0):
    return text(s, app_font_strokes(s, x, y, height), x, y, canvas_h)


# ------------------------------------------------------------------------- file I/O
def build(path, objects, canvas_h=100.0):
    """objects: list of records (bytes) or lists of records. Writes the file.
    After the objects come exactly 4*n_pads zero bytes (verified against app-saved files,
    including multi-board files where the next board header follows immediately)."""
    recs = []
    for o in objects:
        recs += o if isinstance(o, list) else [o]
    n_pads = sum(1 for r in recs if r[0] in (2, 8))
    data = HEAD + struct.pack("<I", len(recs)) + b"".join(recs) + bytes(4 * n_pads) + TAIL
    with open(path, "wb") as f:
        f.write(data)
    return data


def walk(data):
    """Yield (offset, type, length) for top-level objects. Handles pads(8), lines(6),
    circles(5), text(7), zones(4), through-hole pads(2).
    Both branches skip the element-name string that follows the label string (empty in
    practice, but a nonzero length must not derail the walk)."""
    n = struct.unpack_from("<I", data, COUNT_OFS)[0]
    o = COUNT_OFS + 4
    for _ in range(n):
        t = data[o]
        if t == 7:
            L = struct.unpack_from("<I", data, o + 0x4D)[0]
            p = o + 0x51 + L
            p += 4 + struct.unpack_from("<I", data, p)[0]     # element name string
            p += 4 + 4 * struct.unpack_from("<I", data, p)[0] # group id list
            m = struct.unpack_from("<I", data, p)[0]
            p += 4
            for _ in range(m):
                q = struct.unpack_from("<I", data, p + 0x4D)[0]
                p += 0x51 + 8 * q
            if data[o + 0x17] == 1: # a component's ID text: component properties follow
                p += 4 + 4 + 1 + 8
                for _ in range(2):
                    p += 4 + struct.unpack_from("<I", data, p)[0]
                p += 1
            ln = p - o
        else:
            s = struct.unpack_from("<I", data, o + 0x51)[0]
            k = struct.unpack_from("<I", data, o + 0x55 + s)[0]
            p = o + 0x59 + s + 4 * k
            if t == 5:
                ln = p - o
            else:
                m = struct.unpack_from("<I", data, p)[0]
                ln = p + 4 + 8 * m - o
        yield o, t, ln
        o += ln


# ---------------------------------------------------------------- footprint helpers
def dual_row(n_pins, pitch, row, pad_w, pad_h, cx=50.0, cy=50.0):
    """SOIC/WSON style: rows vertical, pin 1 top-left, CCW numbering."""
    half = n_pins // 2
    ys = [cy + (half - 1) / 2 * pitch - i * pitch for i in range(half)]
    return ([(cx - row / 2, yy, pad_w, pad_h) for yy in ys] +
            [(cx + row / 2, yy, pad_w, pad_h) for yy in reversed(ys)])


def quad(n_pins, pitch, row, pad_len, pad_wid, cx=50.0, cy=50.0):
    """QFP style: pin 1 top of left side, CCW. row = centre-to-centre of opposite rows."""
    k = n_pins // 4
    off = [((k - 1) / 2 - i) * pitch for i in range(k)]
    C = row / 2
    return ([(cx - C, cy + o, pad_len, pad_wid) for o in off] +
            [(cx - o, cy - C, pad_wid, pad_len) for o in off] +
            [(cx + C, cy - o, pad_len, pad_wid) for o in off] +
            [(cx + o, cy + C, pad_wid, pad_len) for o in off])


# ------------------------------------------------------------------------- grouping
def group(objects, gid):
    """Put objects (records or lists of records) into group `gid` and return the new records.
    A group is only a tag list on each member: after the label string and the element-name
    string comes the u32 group-id count, then the group ids, INNERMOST FIRST. There is no
    separate group record. Nesting is done by grouping already-grouped records again - the
    outer id is appended:
        pins_l = group(left_pads, 1); pins_r = group(right_pads, 2)
        part   = group(pins_l + pins_r + silk, 3)   # pads get [1, 3] / [2, 3], silk gets [3]
    Ids are plain integers chosen by the app (1, 2, 3 ... in creation order).
    Verified against app-saved files: one level, and two levels of nesting."""
    out = []
    for o in objects:
        for r in (o if isinstance(o, list) else [o]):
            if r[0] == 7:
                L = struct.unpack_from("<I", r, 0x4D)[0]
                p = 0x51 + L
            else:
                p = 0x51
            p += 4 + struct.unpack_from("<I", r, p)[0]  # element-name string (usually empty)
            k = struct.unpack_from("<I", r, p)[0]
            refs = list(struct.unpack_from("<%dI" % k, r, p + 4)) + [gid]
            out.append(r[:p] + struct.pack("<%dI" % (len(refs) + 1), len(refs), *refs) + r[p + 4 + 4 * k:])
    return out


# ------------------------------------------------------------------- macro (.LMK) files
# Library component ("macro"): magic, u32 object count, the object records (same layout
# as on a board), 4*n_pads zero bytes, then a 98-byte block (pointers; copied).
# No board header. Geometry is RELATIVE to an origin the app picks itself: the centre
# of the leftmost pad (ties: the topmost). Point lists and circle centres are shifted;
# pad centre fields keep their absolute board values (the app ignores them).
MACRO_TAIL = _b(
    "AAAAHPqeAar4UXacQWMGVPqeAdYtQgCkVLIOTkZAADSWWwbslVsGoKTGCf////8AAAAAAAAAHPqe"
    "Aar4UXacQWMGVPqeAdYtQgCkVLIOTkZAADSWWwbslVsGoKTGCf////8=")  # 98 bytes


def _shift(rec, dx, dy):
    r = bytearray(rec)
    t = r[0]
    if t == 7:        # text: anchor + every stroke point (UNVERIFIED against an app-saved macro)
        x, y = struct.unpack_from("<2f", r, 0x01)
        struct.pack_into("<2f", r, 0x01, x - dx, y - dy)
        L = struct.unpack_from("<I", r, 0x4D)[0]
        p = 0x51 + L
        p += 4 + struct.unpack_from("<I", r, p)[0]    # element name string
        p += 4 + 4 * struct.unpack_from("<I", r, p)[0]
        n = struct.unpack_from("<I", r, p)[0]
        p += 4
        for _ in range(n):
            m = struct.unpack_from("<I", r, p + 0x4D)[0]
            for j in range(m):
                q = p + 0x51 + 8 * j
                x, y = struct.unpack_from("<2f", r, q)
                struct.pack_into("<2f", r, q, x - dx, y - dy)
            p += 0x51 + 8 * m
        return bytes(r)
    if t in (2, 5):   # circle; through-hole pad (app shifts the centre too - verified on DIP-8 macro)
        x, y = struct.unpack_from("<2f", r, 0x01)
        struct.pack_into("<2f", r, 0x01, x - dx, y - dy)
        if t == 5:
            return bytes(r)
    s = struct.unpack_from("<I", r, 0x51)[0]
    k = struct.unpack_from("<I", r, 0x55 + s)[0]
    p = 0x59 + s + 4 * k
    m = struct.unpack_from("<I", r, p)[0]
    for j in range(m):
        x, y = struct.unpack_from("<2f", r, p + 4 + 8 * j)
        struct.pack_into("<2f", r, p + 4 + 8 * j, x - dx, y - dy)
    return bytes(r)


def macro_origin(recs):
    """Stored-unit (x, y) of the leftmost pad centre (topmost on ties), from its corners."""
    best = None
    for r in recs:
        if r[0] not in (2, 8):
            continue
        p = 0x59 + 4 * struct.unpack_from("<I", r, 0x55)[0]
        m = struct.unpack_from("<I", r, p)[0]
        c = struct.unpack_from("<%df" % (2 * m), r, p + 4)
        cx, cy = (min(c[0::2]) + max(c[0::2])) / 2, (min(c[1::2]) + max(c[1::2])) / 2
        key = (round(cx), -round(cy))
        if best is None or key < best[0]:
            best = (key, cx, cy)
    if best is None:                 # no pads: keep coordinates as they are (UNVERIFIED)
        return 0.0, 0.0
    return best[1], best[2]


def build_macro(path, objects):
    """objects: the same records you would pass to build() (board coordinates)."""
    recs = []
    for o in objects:
        recs += o if isinstance(o, list) else [o]
    ox, oy = macro_origin(recs)
    body = b"".join(_shift(r, ox, oy) for r in recs)
    n_pads = sum(1 for r in recs if r[0] in (2, 8))
    data = b"\x06\x33\xaa\xff" + struct.pack("<I", len(recs)) + body + bytes(4 * n_pads) + MACRO_TAIL
    with open(path, "wb") as f:
        f.write(data)
    return data



# =========================================================================================
#  KiCad footprint (.kicad_mod / .pretty) -> Sprint-Layout 6 macro (.LMK) converter
# =========================================================================================
import math, os, sys, argparse


def pad_rot(x, y, w, h, angle_deg, canvas_h=100.0, layer=COPPER):
    """SMD pad rotated by any angle (degrees, CCW). The app draws SMD pads from their corner
    list; for angles that are not multiples of 90 this is UNVERIFIED in the app."""
    r = bytearray(pad(x, y, w, h, canvas_h, layer))
    X, Y = _f(x), _f(y - canvas_h)
    a = math.radians(angle_deg)
    c, s = math.cos(a), math.sin(a)
    pts = []
    for dx, dy in ((-w / 2, h / 2), (w / 2, h / 2), (w / 2, -h / 2), (-w / 2, -h / 2)):
        pts += [X + _f(dx * c - dy * s), Y + _f(dx * s + dy * c)]
    struct.pack_into("<8f", r, 0x5D, *pts)
    return bytes(r)


# ------------------------------------------------------------------ S-expression reader
def sexp_parse(text):
    tokens, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch in "()":
            tokens.append(ch); i += 1
        elif ch.isspace():
            i += 1
        elif ch == '"':
            j, buf = i + 1, []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    j += 1
                buf.append(text[j]); j += 1
            tokens.append(("str", "".join(buf))); i = j + 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in '()"':
                j += 1
            tokens.append(text[i:j]); i = j
    pos = 0

    def read():
        nonlocal pos
        t = tokens[pos]; pos += 1
        if t == "(":
            lst = []
            while tokens[pos] != ")":
                lst.append(read())
            pos += 1
            return lst
        return t[1] if isinstance(t, tuple) else t
    return read()


def kids(node, name):
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def kid(node, name):
    k = kids(node, name)
    return k[0] if k else None


def nums(node, name, count=None):
    k = kid(node, name)
    if k is None:
        return None
    v = [float(t) for t in k[1:] if isinstance(t, str) and _isnum(t)]
    return v if count is None else (v + [0.0] * count)[:count]


def _isnum(t):
    try:
        float(t); return True
    except ValueError:
        return False


def layers_of(node):
    k = kid(node, "layers") or kid(node, "layer")
    return [t for t in k[1:] if isinstance(t, str)] if k else []


# ------------------------------------------------------------------ converter
SILK_LAYERS = {"F.SilkS": S1, "F.Silkscreen": S1, "B.SilkS": S2, "B.Silkscreen": S2,   # S2 = 4, verified
               "Edge.Cuts": OUTLINE}                 # outline = layer 7 (verified)
OUTLINE_W = 0.1                                      # line width for drawn holes / cut-outs


class Converter:
    def __init__(self, cx=50.0, cy=50.0, back_silk=True):
        self.cx, self.cy, self.back_silk = cx, cy, back_silk

    def P(self, x, y):                       # KiCad (Y down) -> Sprint UI (Y up), placed at cx, cy
        return self.cx + x, self.cy - y

    def convert(self, fp):
        self.notes, objs = [], []
        for p in kids(fp, "pad"):
            objs += self.pad(p)
        objs += self.merged_lines(kids(fp, "fp_line"))
        for tag in ("fp_rect", "fp_circle", "fp_arc", "fp_poly"):
            for g in kids(fp, tag):
                objs += self.graphic(tag, g)
        skipped_text = len(kids(fp, "fp_text")) + len(kids(fp, "property"))
        if skipped_text:
            self.notes.append("text/properties not converted (%d)" % skipped_text)
        if not objs:
            self.notes.append("nothing to convert - skipped")
            return None
        if not any(r[0] in (2, 8) for r in objs):
            self.notes.append("no copper pads: macro written unshifted (UNVERIFIED)")
        return objs

    # ---------------------------------------------------------------- pads
    def pad(self, p):
        num, kind, shape = p[1], p[2], p[3]
        at = nums(p, "at")
        x, y = at[0], at[1]
        ang = at[2] if len(at) > 2 else 0.0
        w, h = nums(p, "size", 2)
        lay = layers_of(p)
        X, Y = self.P(x, y)
        tag = "pad %s" % (num or "(unnamed)")
        if kind == "smd" or kind == "connect":
            cu = [l for l in lay if l in ("F.Cu", "B.Cu", "*.Cu")]
            if not cu:
                return []                                     # paste/mask-only aperture
            layer = C2 if cu == ["B.Cu"] else C1
            if shape in ("circle", "oval"):
                self.notes.append("%s: %s SMD pad -> rectangle" % (tag, shape))
            elif shape in ("trapezoid", "custom"):
                self.notes.append("%s: %s SMD pad -> bounding rectangle" % (tag, shape))
            a = ang % 360
            if abs(a % 90) < 1e-6:
                if round(a / 90) % 2:
                    w, h = h, w
                return [pad(X, Y, w, h, layer=layer)]
            self.notes.append("%s: rotated %g deg (non-90 rotation unverified in the app)" % (tag, a))
            return [pad_rot(X, Y, w, h, a, layer=layer)]
        # ---- through-hole
        dk = kid(p, "drill")
        dv = [t for t in (dk[1:] if dk else []) if isinstance(t, str)]
        if dv and dv[0] == "oval":
            dvals = [float(t) for t in dv[1:3] if _isnum(t)]
            drill = min(dvals)
            if kind != "np_thru_hole":
                self.notes.append("%s: plated slot %s -> round hole %.2f mm" % (tag, "x".join("%g" % v for v in dvals), drill))
        else:
            drill = float(dv[0]) if dv and _isnum(dv[0]) else 0.0
        plated = kind == "thru_hole"
        if kind == "np_thru_hole":
            # mounting hole without copper -> outline-layer drawing of the hole (how holes are
            # normally drawn in Sprint; a pad with ring = hole shows a big X in the app)
            if dv and dv[0] == "oval":
                dx_, dy_ = [float(t) for t in dv[1:3] if _isnum(t)]
                return self.slot_outline(X, Y, dx_, dy_, ang)
            return [arc(X, Y, drill / 2, OUTLINE_W, 0, 0, layer=OUTLINE)]
        a = ang % 360
        if shape == "circle" or (shape == "oval" and abs(w - h) < 1e-6):
            return [tht_pad(X, Y, w, drill, plated=plated)]
        if shape in ("rect", "roundrect") and abs(w - h) < 1e-6:
            if abs(a % 90) > 1e-6:
                self.notes.append("%s: square pad rotated %g deg -> unrotated" % (tag, a))
            return [tht_pad(X, Y, w, drill, plated=plated, shape="square")]
        # Oval or non-square rect. Sprint's oblong is ALWAYS 2:1 (the app rebuilds its two
        # points at +-radius as soon as the pad is touched), so pick the biggest Sprint shape
        # that fits inside the KiCad pad: round/square of the short side, or a 2:1 oblong.
        d, L = min(w, h), max(w, h)
        D = min(d, L / 2)                                    # oblong diameter that fits
        area_obl = D * D * (1 + math.pi / 4)
        if shape == "oval":
            area_one, one = math.pi * d * d / 4, "round"
        else:
            area_one, one = d * d, "square"
        if area_one >= area_obl or D < drill + 0.2:
            self.notes.append("%s: %gx%g %s through-hole pad -> %s %g mm" % (tag, w, h, shape, one, d))
            return [tht_pad(X, Y, d, drill, plated=plated, shape=one)]
        self.notes.append("%s: %gx%g %s through-hole pad -> 2:1 oblong %gx%g mm" % (tag, w, h, shape, 2 * D, D))
        # KiCad pad angles are counter-clockwise as seen on screen, same sense as Sprint
        return [tht_pad(X, Y, D, drill, plated=plated, shape="rounded",
                        angle=(0.0 if w >= h else 90.0) + a)]

    # ---------------------------------------------------------------- graphics
    def graphic(self, tag, g):
        lay = (layers_of(g) or [""])[0]
        if lay in ("F.Cu", "B.Cu") and tag == "fp_poly":
            pts = [self.P(*xy) for xy in self.poly_pts(g)]
            return [zone(pts, width=self.width(g), layer=C1 if lay == "F.Cu" else C2)]
        if lay not in SILK_LAYERS:
            return []                                        # fab, courtyard, user layers
        layer = SILK_LAYERS[lay]
        if layer == S2 and not self.back_silk:
            self.notes.append("back silkscreen skipped (--no-back-silk)")
            return []
        w = self.width(g)
        if tag == "fp_line":
            return [line([self.P(*nums(g, "start", 2)), self.P(*nums(g, "end", 2))], w, layer=layer)]
        if tag == "fp_rect":
            (x0, y0), (x1, y1) = self.P(*nums(g, "start", 2)), self.P(*nums(g, "end", 2))
            return rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1), w, layer=layer)
        if tag == "fp_poly":
            pts = [self.P(*xy) for xy in self.poly_pts(g)]
            return [line(pts + pts[:1], w, layer=layer)]
        if tag == "fp_circle":
            cx, cy = self.P(*nums(g, "center", 2)); ex, ey = self.P(*nums(g, "end", 2))
            return [arc(cx, cy, math.hypot(ex - cx, ey - cy), w, 0, 0, layer=layer)]
        if tag == "fp_arc" and kid(g, "mid") is None:
            # KiCad 5 style: (start = centre) (end = arc start point) (angle = sweep, positive
            # = clockwise on screen). Sprint draws counter-clockwise from start to end.
            c = self.P(*nums(g, "start", 2)); p1 = self.P(*nums(g, "end", 2))
            sweep = (nums(g, "angle") or [0.0])[0]
            r = math.hypot(p1[0] - c[0], p1[1] - c[1])
            a1 = math.degrees(math.atan2(p1[1] - c[1], p1[0] - c[0])) % 360
            if abs(abs(sweep) - 360) < 1e-6:
                return [arc(c[0], c[1], r, w, 0, 0, layer=layer)]
            a0, a2 = (a1 - sweep, a1) if sweep > 0 else (a1, a1 - sweep)
            return [arc(c[0], c[1], r, w, a0 % 360, a2 % 360, layer=layer)]
        if tag == "fp_arc":
            s, m, e = (self.P(*nums(g, k, 2)) for k in ("start", "mid", "end"))
            c = circumcentre(s, m, e)
            if c is None:
                return [line([s, e], w, layer=layer)]
            r = math.hypot(s[0] - c[0], s[1] - c[1])
            a = lambda p: math.degrees(math.atan2(p[1] - c[1], p[0] - c[0])) % 360
            a0, am, a1 = a(s), a(m), a(e)
            if (am - a0) % 360 > (a1 - a0) % 360:             # mid not on CCW path s->e
                a0, a1 = a1, a0
            return [arc(c[0], c[1], r, w, a0, a1, layer=layer)]
        return []

    def merged_lines(self, segs):
        """Chain line segments that share end points (same layer and width) into polylines,
        and drop interior points that lie on a straight line. KiCad often draws one edge as
        two pieces meeting in the middle; in Sprint that looks like overlapping lines."""
        groups = {}
        for g in segs:
            lay = (layers_of(g) or [""])[0]
            if lay not in SILK_LAYERS:
                continue
            if SILK_LAYERS[lay] == S2 and not self.back_silk:
                self.notes.append("back silkscreen skipped (--no-back-silk)")
                continue
            key = (SILK_LAYERS[lay], round(self.width(g), 4))
            a = tuple(round(v, 4) for v in nums(g, "start", 2))
            b = tuple(round(v, 4) for v in nums(g, "end", 2))
            if a != b:
                groups.setdefault(key, []).append([a, b])
        out = []
        for (layer, w), pieces in groups.items():
            while pieces:
                chain = pieces.pop(0)
                grown = True
                while grown:
                    grown = False
                    for i, (p, q) in enumerate(pieces):
                        if p == chain[-1]:   chain.append(q)
                        elif q == chain[-1]: chain.append(p)
                        elif q == chain[0]:  chain.insert(0, p)
                        elif p == chain[0]:  chain.insert(0, q)
                        else: continue
                        pieces.pop(i); grown = True; break
                pts = [chain[0]]
                for i in range(1, len(chain) - 1):
                    (x0, y0), (x1, y1), (x2, y2) = pts[-1], chain[i], chain[i + 1]
                    if abs((x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)) > 1e-6:
                        pts.append(chain[i])               # keep real corners only
                pts.append(chain[-1])
                out.append(line([self.P(*p) for p in pts], w, layer=layer))
        return out

    def slot_outline(self, X, Y, sx, sy, ang):
        """Obround cut-out (two half circles joined by straight lines) on the outline layer."""
        r, half = min(sx, sy) / 2, abs(sx - sy) / 2
        base = 0.0 if sx >= sy else 90.0
        t = math.radians(base + ang)
        ux, uy = math.cos(t), math.sin(t)                # slot axis
        nx, ny = -uy, ux                                 # normal
        c1 = (X - ux * half, Y - uy * half); c2 = (X + ux * half, Y + uy * half)
        a = math.degrees(t)
        return [arc(c2[0], c2[1], r, OUTLINE_W, a - 90, a + 90, layer=OUTLINE),
                arc(c1[0], c1[1], r, OUTLINE_W, a + 90, a + 270, layer=OUTLINE),
                line([(c1[0] + nx * r, c1[1] + ny * r), (c2[0] + nx * r, c2[1] + ny * r)], OUTLINE_W, layer=OUTLINE),
                line([(c1[0] - nx * r, c1[1] - ny * r), (c2[0] - nx * r, c2[1] - ny * r)], OUTLINE_W, layer=OUTLINE)]

    @staticmethod
    def width(g):
        st = kid(g, "stroke")
        v = nums(st, "width") if st else nums(g, "width")
        return v[0] if v else 0.15

    @staticmethod
    def poly_pts(g):
        pts = kid(g, "pts")
        return [tuple(float(t) for t in xy[1:3]) for xy in kids(pts, "xy")] if pts else []


def circumcentre(a, b, c):
    ax, ay = a; bx, by = b; cx, cy = c
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return None
    ux = ((ax*ax + ay*ay) * (by - cy) + (bx*bx + by*by) * (cy - ay) + (cx*cx + cy*cy) * (ay - by)) / d
    uy = ((ax*ax + ay*ay) * (cx - bx) + (bx*bx + by*by) * (ax - cx) + (cx*cx + cy*cy) * (bx - ax)) / d
    return ux, uy


def convert_file(path, out_dir, conv, also_board=False):
    with open(path, encoding="utf-8") as f:
        fp = sexp_parse(f.read())
    name = fp[1] if len(fp) > 1 and isinstance(fp[1], str) else os.path.splitext(os.path.basename(path))[0]
    objs = conv.convert(fp)
    safe = "".join(ch if ch not in '<>:"/\\|?*' else "_" for ch in name)
    if objs is None:
        return name, None, conv.notes
    out = os.path.join(out_dir, safe + ".LMK")
    build_macro(out, objs)
    if also_board:
        build(os.path.join(out_dir, safe + ".lay6"), objs)
    return name, out, conv.notes


USAGE_EXAMPLES = """examples:
  python kicad2sprint.py Package_SO.pretty sprint_macros
  python kicad2sprint.py SOIC-8_3.9x4.9mm_P1.27mm.kicad_mod out --board
  python kicad2sprint.py "C:\\KiCad\\footprints\\Package_DIP.pretty" D:\\Sprint\\Macros\\DIP --no-back-silk

output:
  each footprint is reported as ok, skip (nothing to convert) or FAILED with the reason,
  followed by every approximation made (changed pad shapes, text left out, ...).
  A failing footprint does not stop the rest of the library.
"""


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="kicad2sprint.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Convert KiCad footprints (.kicad_mod or a .pretty folder) to "
                    "Sprint-Layout 6 macros (.LMK), one macro per footprint.",
        epilog=USAGE_EXAMPLES)
    ap.add_argument("input", help=".kicad_mod file, or a .pretty folder (every .kicad_mod in it)")
    ap.add_argument("output", help="output folder for the .LMK files (created if missing)")
    ap.add_argument("--board", action="store_true",
                    help="also write a .lay6 board per footprint (100 x 100 mm canvas) for checking")
    ap.add_argument("--no-back-silk", action="store_true",
                    help="leave out back silkscreen (layer 4); included by default")
    if argv is None:
        argv = sys.argv[1:]
    if not argv:                                 # run without arguments: show the guide
        ap.print_help()
        return
    a = ap.parse_args(argv)
    os.makedirs(a.output, exist_ok=True)
    files = ([os.path.join(a.input, f) for f in sorted(os.listdir(a.input)) if f.endswith(".kicad_mod")]
             if os.path.isdir(a.input) else [a.input])
    conv = Converter(back_silk=not a.no_back_silk)
    ok = 0
    for f in files:
        try:
            name, out, notes = convert_file(f, a.output, conv, a.board)
        except Exception as e:                       # keep going through a library
            print("FAILED  %s: %s" % (os.path.basename(f), e)); continue
        if out:
            ok += 1
        print("%-7s %s" % ("ok" if out else "skip", name))
        for n in dict.fromkeys(notes):
            print("        - " + n)
    print("\n%d of %d footprints converted -> %s" % (ok, len(files), a.output))


if __name__ == "__main__":
    main()
