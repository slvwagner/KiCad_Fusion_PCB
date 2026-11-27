"""Supported KiCad drawing primitives as native Electronics XML, without rasterization.

Coordinates and layers are supplied by the caller. Unsupported primitives fail
instead of disappearing. This module does not choose design rules or net names.
"""
import math
import xml.etree.ElementTree as ET
from ..ir.sexpr import child, children, value


#: Stroke for a KiCad outline circle drawn with width 0 (KiCad's default line, 6 mil):
#: in Fusion a circle of width 0 is a solid disc.
OUTLINE_CIRCLE_WIDTH_MM = 0.1524

def number(v):
    v = float(v)
    if not math.isfinite(v):
        raise ValueError('Nonfinite geometry')
    # Native Electronics readers parse decimal lengths, not scientific notation.
    # A residual such as 5.8e-17 must never become a 5.8 mm coordinate.
    result = format(v, '.9f').rstrip('0').rstrip('.')
    return '0' if result in ('', '-0') else result


def element(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})


def xy(node, key):
    return tuple(map(float, child(node, key)[1:3]))


def wire(parent, a, b, width, layer, **attrs):
    return element(parent, 'wire', x1=number(a[0]), y1=number(a[1]),
                   x2=number(b[0]), y2=number(b[1]), width=number(width), layer=layer, **attrs)


def width(node, default=.1524):
    stroke = child(node, 'stroke')
    return float(value(stroke, 'width', default)) if stroke else float(value(node, 'width', default))


def text(parent, content, at, size, layer, angle=0, align='center', mirror=False, ratio=None):
    n = element(parent, 'text', x=number(at[0]), y=number(at[1]), size=number(size),
                layer=layer, rot=('MR' if mirror else 'R')+number(angle%360), align=align, font='vector')
    if ratio is not None:
        n.set('ratio', str(ratio))
    n.text = str(content)
    return n


def text_align(node):
    """Fusion text alignment for a KiCad text's ``justify`` (left/right, top/bottom)."""
    effects = child(node, 'effects'); just = child(effects, 'justify') if effects is not None else None
    words = [str(w) for w in just[1:]] if just is not None else []
    horizontal = 'left' if 'left' in words else 'right' if 'right' in words else 'center'
    vertical = 'top' if 'top' in words else 'bottom' if 'bottom' in words else 'center'
    return 'center' if (horizontal, vertical) == ('center', 'center') else vertical+'-'+horizontal


#: Fusion's vector font takes the stroke as a whole percentage of the text size, at most this.
MAX_TEXT_RATIO = 31


def text_ratio(node):
    """Fusion stroke ratio (percent of size) for a KiCad text's font ``thickness``; ``None``
    when the text states none (Fusion's own default then applies, as KiCad's does)."""
    effects = child(node, 'effects')
    font = child(effects, 'font') if effects is not None else None
    thickness = child(font, 'thickness') if font is not None else None
    if thickness is None:
        return None
    return max(0, min(MAX_TEXT_RATIO, round(100 * float(thickness[1]) / font_size(node))))


def hidden(node):
    effects = child(node, 'effects')
    return 'hide' in node or (effects is not None and
        ('hide' in effects or value(effects, 'hide') == 'yes')) or value(node, 'hide') == 'yes'


def font_size(node):
    effects = child(node, 'effects')
    font = child(effects, 'font') if effects else None
    return float(child(font, 'size')[1]) if font and child(font, 'size') else 1.27


#: Board graphics write ``(fill yes|no|solid|none)``; symbol graphics ``(fill (type ...))``.
_FILLED_TOKENS = ('yes', 'solid')
_UNFILLED_TOKENS = ('no', 'none')


def is_filled(node):
    """Whether a KiCad graphic is filled.

    Board form ``(fill yes)`` / ``(fill solid)`` is filled, ``no`` / ``none`` is not; an unknown
    token is refused rather than guessed. Symbol form ``(fill (type ...))``: ``solid`` and
    ``outline`` are filled; ``background`` (a pale body tint) and ``none`` are drawn as outline,
    because a Fusion polygon is always solid."""
    fill = child(node, 'fill')
    if fill is None or len(fill) < 2:
        return False
    if isinstance(fill[1], list):
        return value(fill, 'type') in ('solid', 'outline')
    token = str(fill[1])
    if token in _FILLED_TOKENS:
        return True
    if token in _UNFILLED_TOKENS:
        return False
    raise ValueError('Unknown KiCad fill %r on %s' % (token, node[0]))


def graphic(parent, node, transform, layer):
    kind = str(node[0]).removeprefix('fp_').removeprefix('gr_')
    w = width(node)
    if kind in ('line', 'polyline', 'wire'):
        pts = [xy(node, 'start'), xy(node, 'end')] if kind == 'line' else [tuple(map(float,p[1:3])) for p in children(child(node,'pts'),'xy')]
        for a,b in zip(pts,pts[1:]):
            wire(parent,transform(a),transform(b),w,layer)
    elif kind in ('rectangle','rect','poly'):
        if kind == 'poly':
            pts=[tuple(map(float,p[1:3])) for p in children(child(node,'pts'),'xy')]
        else:
            (x,y),(u,v)=xy(node,'start'),xy(node,'end');pts=[(x,y),(u,y),(u,v),(x,v)]
        # KiCad's symbol fill 'background' is a pale body tint, not copper-like solid: in Fusion a
        # polygon is always solid, so only 'solid'/'outline' fills become polygons; 'background'
        # and 'none' are drawn as the outline.
        filled=is_filled(node)
        if filled:
            poly=element(parent,'polygon',width=number(w),layer=layer)
            for p in pts:
                x,y=transform(p);element(poly,'vertex',x=number(x),y=number(y))
        else:
            for a,b in zip(pts,pts[1:]+pts[:1]):wire(parent,transform(a),transform(b),w,layer)
    elif kind=='circle':
        center=xy(node,'center')
        r=float(value(node,'radius')) if child(node,'radius') else math.dist(center,xy(node,'end'))
        x,y=transform(center)
        filled=is_filled(node)
        # A Fusion circle of width 0 is a solid disc. A filled KiCad circle covers its stroke
        # too (outer edge r + w/2); an outline circle keeps a visible stroke.
        if filled:
            element(parent,'circle',x=number(x),y=number(y),radius=number(r+w/2),width='0',layer=layer)
        else:
            element(parent,'circle',x=number(x),y=number(y),radius=number(r),width=number(w or OUTLINE_CIRCLE_WIDTH_MM),layer=layer)
    elif kind=='arc':
        from ..roundtrip.merge import sweep
        a,m,b=[transform(xy(node,key)) for key in ('start','mid','end')]
        wire(parent,a,b,w,layer,curve=number(sweep(a,m,b)))
    elif kind in ('text','property'):
        if hidden(node):return
        content=node[2] if kind=='property' or str(node[0])=='fp_text' else node[1]
        at=child(node,'at');a=float(at[3]) if len(at)>3 else 0
        origin=transform(tuple(map(float,at[1:3])))
        # Derive text orientation from the supplied coordinate transform.
        p=tuple(map(float,at[1:3]));direction=transform((p[0]+math.cos(math.radians(a)),p[1]-math.sin(math.radians(a))))
        ang=math.degrees(math.atan2(direction[1]-origin[1],direction[0]-origin[0]))
        effects=child(node,'effects');just=child(effects,'justify') if effects is not None else None
        # a mirrored (bottom side) text stays mirrored: Fusion writes it as rot="MR<angle>"
        text(parent,content,origin,font_size(node),layer,ang,align=text_align(node),
             mirror=just is not None and 'mirror' in just,ratio=text_ratio(node))
    else:
        raise ValueError('Unsupported native drawing primitive: '+str(node[0]))
