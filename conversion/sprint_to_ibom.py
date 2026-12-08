#!/usr/bin/env python3
# -*- coding:utf-8 -*-
# Sprint-Layout PCB 导出为交互式 HTML 手工焊接助手 (Interactive HTML BOM)
# 生成零外部依赖的单文件离线 HTML，支持正反面切换/镜像/旋转、缩放平移、按值分组BOM、
# 单颗/整组双向高亮、焊接进度本地持久化、Pin 1 极性提示与键盘快捷键。
# Author: cdhigh <https://github.com/cdhigh>

import os, re, json, math, hashlib, datetime
from xml.sax.saxutils import escape
from sprint_struct.sprint_element import (
    LAYER_C1, LAYER_S1, LAYER_C2, LAYER_S2, LAYER_I1, LAYER_I2, LAYER_U
)
from sprint_struct.sprint_pad import (
    SprintPad, PAD_FORM_OCTAGON, PAD_FORM_SQUARE,
    PAD_FORM_RECT_ROUND_H, PAD_FORM_RECT_OCTAGON_H, PAD_FORM_RECT_H,
    PAD_FORM_RECT_ROUND_V, PAD_FORM_RECT_OCTAGON_V, PAD_FORM_RECT_V,
)
from sprint_struct.sprint_track import SprintTrack
from sprint_struct.sprint_circle import SprintCircle
from sprint_struct.sprint_polygon import SprintPolygon
from sprint_struct.sprint_text import SprintText
from sprint_struct.sprint_component import SprintComponent
from sprint_struct.sprint_group import SprintGroup


# 保留小数位并防护 None/NaN/Infinity
def r4(value):
    try:
        v = float(value)
        if not math.isfinite(v):
            return 0
        v = round(v, 4)
        return int(v) if v.is_integer() else v
    except Exception:
        return 0


# 保留1位小数，用于角度等轻量属性
def r1(value):
    try:
        v = float(value)
        if not math.isfinite(v):
            return 0
        v = round(v, 1)
        return int(v) if v.is_integer() else v
    except Exception:
        return 0


# 自然排序键，确保位号按 R1, R2, R10 排序
def naturalKey(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', str(s))]


# 安全嵌入 <script> 标签的 JSON 序列化，防止 </script> 闭合攻击
def safeJsonDumps(obj):
    raw = json.dumps(obj, ensure_ascii=False, separators=(',', ':'))
    return raw.replace('</', '<\\/').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')


# 交互式 HTML 焊接助手生成器
class IbomGenerator:
    # 初始化生成器
    # textIo: SprintTextIO 实例
    # pcbWidth/pcbHeight: PCB 板尺寸 (mm)，为 0 时自动回退 textIo 尺寸或图元外框
    # title: 页面显示的板图标题
    def __init__(self, textIo, pcbWidth=0, pcbHeight=0, title=''):
        self.textIo = textIo
        self.pcbWidth = float(pcbWidth or getattr(textIo, 'pcbWidth', 0) or 0)
        self.pcbHeight = float(pcbHeight or getattr(textIo, 'pcbHeight', 0) or 0)
        self.title = title or ''

        # 各类分层 SVG 片段容器
        self.copperShapes = {LAYER_C1: [], LAYER_C2: [], LAYER_I1: [], LAYER_I2: []}
        self.padShapes = {LAYER_C1: [], LAYER_C2: [], LAYER_I1: [], LAYER_I2: []}
        self.silkShapes = {LAYER_S1: [], LAYER_S2: []}
        self.silkTexts = {LAYER_S1: [], LAYER_S2: []}
        self.edgeShapes = []
        self.drillShapes = []

        # 图元全局包围盒 (mm, Text-IO 坐标: 原点左上、X右Y下)
        self.minX = float('inf')
        self.minY = float('inf')
        self.maxX = float('-inf')
        self.maxY = float('-inf')

        # 板框层 (U层) 单独包围盒，用于绘制基板底色
        self.edgeMinX = float('inf')
        self.edgeMinY = float('inf')
        self.edgeMaxX = float('-inf')
        self.edgeMaxY = float('-inf')

    # 更新全局包围盒
    # edgeHalfW/edgeHalfH: 板框层中心线半宽(默认0，保证基板尺寸与板框中心线一致，不被线宽撑大)
    def _updateBounds(self, cx, cy, halfW, halfH, isEdge=False, edgeHalfW=0, edgeHalfH=0):
        if not (math.isfinite(cx) and math.isfinite(cy) and math.isfinite(halfW) and math.isfinite(halfH)):
            return
        self.minX = min(self.minX, cx - halfW)
        self.minY = min(self.minY, cy - halfH)
        self.maxX = max(self.maxX, cx + halfW)
        self.maxY = max(self.maxY, cy + halfH)
        if isEdge:
            self.edgeMinX = min(self.edgeMinX, cx - edgeHalfW)
            self.edgeMinY = min(self.edgeMinY, cy - edgeHalfH)
            self.edgeMaxX = max(self.edgeMaxX, cx + edgeHalfW)
            self.edgeMaxY = max(self.edgeMaxY, cy + edgeHalfH)

    # 生成单个焊盘的 SVG 元素字符串及其边界半径 (halfW, halfH)
    def _buildPadSvg(self, pad):
        cx, cy = r4(pad.pos[0]), r4(pad.pos[1])
        size = r4(pad.size)
        radius = r4(size / 2.0)
        rot = pad.rotation or 0
        halfW, halfH = radius, radius

        if pad.padType == 'SMDPAD':
            w, h = r4(pad.sizeX), r4(pad.sizeY)
            halfW, halfH = w / 2.0, h / 2.0
            rx = r4(min(w, h) * 0.08)
            shape = f'<rect x="{r4(cx - w / 2.0)}" y="{r4(cy - h / 2.0)}" width="{w}" height="{h}" rx="{rx}"'
            if rot:
                shape += f' transform="rotate({r1(rot)} {cx} {cy})"'
            shape += '/>'
        elif pad.form == PAD_FORM_OCTAGON:
            rOuter = r4(radius / math.cos(math.pi / 8.0))
            halfW = halfH = rOuter
            pts = []
            for i in range(8):
                ang = math.radians(22.5 + 45 * i + rot)
                pts.append(f'{r4(cx + rOuter * math.cos(ang))},{r4(cy + rOuter * math.sin(ang))}')
            shape = f'<polygon points="{" ".join(pts)}"/>'
        elif pad.form == PAD_FORM_SQUARE:
            shape = f'<rect x="{r4(cx - size / 2.0)}" y="{r4(cy - size / 2.0)}" width="{size}" height="{size}"'
            if rot:
                shape += f' transform="rotate({r1(rot)} {cx} {cy})"'
            shape += '/>'
        elif pad.form in (PAD_FORM_RECT_ROUND_H, PAD_FORM_RECT_OCTAGON_H, PAD_FORM_RECT_H):
            w, h = r4(size * 2.0), size
            halfW, halfH = w / 2.0, h / 2.0
            rxAttr = f' rx="{radius}"' if pad.form == PAD_FORM_RECT_ROUND_H else ''
            shape = f'<rect x="{r4(cx - w / 2.0)}" y="{r4(cy - h / 2.0)}" width="{w}" height="{h}"{rxAttr}'
            if rot:
                shape += f' transform="rotate({r1(rot)} {cx} {cy})"'
            shape += '/>'
        elif pad.form in (PAD_FORM_RECT_ROUND_V, PAD_FORM_RECT_OCTAGON_V, PAD_FORM_RECT_V):
            w, h = size, r4(size * 2.0)
            halfW, halfH = w / 2.0, h / 2.0
            rxAttr = f' rx="{radius}"' if pad.form == PAD_FORM_RECT_ROUND_V else ''
            shape = f'<rect x="{r4(cx - w / 2.0)}" y="{r4(cy - h / 2.0)}" width="{w}" height="{h}"{rxAttr}'
            if rot:
                shape += f' transform="rotate({r1(rot)} {cx} {cy})"'
            shape += '/>'
        else:
            shape = f'<circle cx="{cx}" cy="{cy}" r="{radius}"/>'

        if rot:
            diag = math.hypot(halfW, halfH)
            return shape, cx, cy, diag, diag
        return shape, cx, cy, halfW, halfH

    # 收集全板几何图元到分层 SVG 列表
    def _collectBoardShapes(self):
        allLayers = list(range(1, 8))

        # 1. 覆铜多边形 (过滤禁布区 cutout 与单独阻焊开窗)
        for zone in self.textIo.getPolygons(allLayers):
            if zone.cutout or zone.soldermaskCutout:
                continue
            pts = self._cleanPolygon(zone.points)
            if len(pts) < 3:
                continue
            isEdge = (zone.layerIdx == LAYER_U)
            for px, py in pts:
                self._updateBounds(px, py, 0, 0, isEdge=isEdge)
            ptsStr = ' '.join(f'{r4(p[0])},{r4(p[1])}' for p in pts)
            if isEdge:
                w = r4(max(zone.width or 0.15, 0.1))
                self.edgeShapes.append(f'<polygon points="{ptsStr}" fill="none" stroke-width="{w}"/>')
            elif zone.layerIdx in self.copperShapes:
                self.copperShapes[zone.layerIdx].append(f'<polygon points="{ptsStr}" stroke="none"/>')
            elif zone.layerIdx in self.silkShapes:
                self.silkShapes[zone.layerIdx].append(f'<polygon points="{ptsStr}" stroke="none"/>')

        # 2. 导线与丝印/板框线段
        for track in self.textIo.getTracks(allLayers):
            pts = track.points
            if len(pts) < 2:
                continue
            w = r4(max(track.width or 0.1, 0.05))
            halfW = w / 2.0
            isEdge = (track.layerIdx == LAYER_U)
            for px, py in pts:
                self._updateBounds(px, py, halfW, halfW, isEdge=isEdge)
            ptsStr = ' '.join(f'{r4(p[0])},{r4(p[1])}' for p in pts)
            shape = f'<polyline points="{ptsStr}" fill="none" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/>'
            if isEdge:
                self.edgeShapes.append(shape)
            elif track.layerIdx in self.copperShapes:
                self.copperShapes[track.layerIdx].append(shape)
            elif track.layerIdx in self.silkShapes:
                self.silkShapes[track.layerIdx].append(shape)

        # 3. 圆与圆弧 (严格遵守 Sprint 圆弧逆时针约定，SVG Y向下对应 sweep-flag=0)
        for circle in self.textIo.getCircles(allLayers):
            cx, cy = r4(circle.center[0]), r4(circle.center[1])
            radius = float(circle.radius or 0)
            if radius <= 0:
                continue
            w = r4(max(circle.width or 0.1, 0.05))
            rOuter = r4(radius + w / 2.0)
            rInner = r4(max(radius - w / 2.0, 0.001))
            isEdge = (circle.layerIdx == LAYER_U)
            self._updateBounds(cx, cy, rOuter, rOuter, isEdge=isEdge, edgeHalfW=radius, edgeHalfH=radius)

            if circle.fill:
                shape = f'<circle cx="{cx}" cy="{cy}" r="{rOuter}" stroke="none"/>'
            elif circle.start == circle.stop:
                shape = f'<circle cx="{cx}" cy="{cy}" r="{r4(radius)}" fill="none" stroke-width="{w}"/>'
            else:
                startRad = math.radians(circle.start)
                stopRad = math.radians(circle.stop)
                x1Out = r4(cx + rOuter * math.cos(startRad))
                y1Out = r4(cy - rOuter * math.sin(startRad))
                x2Out = r4(cx + rOuter * math.cos(stopRad))
                y2Out = r4(cy - rOuter * math.sin(stopRad))
                x1In = r4(cx + rInner * math.cos(stopRad))
                y1In = r4(cy - rInner * math.sin(stopRad))
                x2In = r4(cx + rInner * math.cos(startRad))
                y2In = r4(cy - rInner * math.sin(startRad))
                angleDiff = (circle.stop - circle.start) % 360
                if angleDiff == 0 and circle.start != circle.stop:
                    angleDiff = 360
                largeArc = 1 if angleDiff > 180 else 0
                shape = (
                    f'<path d="M {x1Out} {y1Out} '
                    f'A {rOuter} {rOuter} 0 {largeArc} 0 {x2Out} {y2Out} '
                    f'L {x1In} {y1In} '
                    f'A {rInner} {rInner} 0 {largeArc} 1 {x2In} {y2In} Z" stroke="none"/>'
                )

            if isEdge:
                self.edgeShapes.append(shape)
            elif circle.layerIdx in self.copperShapes:
                self.copperShapes[circle.layerIdx].append(shape)
            elif circle.layerIdx in self.silkShapes:
                self.silkShapes[circle.layerIdx].append(shape)

        # 4. 焊盘与钻孔
        for pad in self.textIo.getPads(layerIdx=(LAYER_C1, LAYER_C2, LAYER_I1, LAYER_I2)):
            shape, cx, cy, halfW, halfH = self._buildPadSvg(pad)
            self._updateBounds(cx, cy, halfW, halfH)

            targetLayers = []
            if pad.via:
                targetLayers.extend([LAYER_C1, LAYER_C2])
                if pad.layerIdx in self.padShapes and pad.layerIdx not in targetLayers:
                    targetLayers.append(pad.layerIdx)
            elif pad.layerIdx in self.padShapes:
                targetLayers.append(pad.layerIdx)

            for lyr in targetLayers:
                self.padShapes[lyr].append(shape)

            if pad.drill and pad.drill > 0:
                self.drillShapes.append(f'<circle cx="{cx}" cy="{cy}" r="{r4(pad.drill / 2.0)}"/>')

        # 5. 原始丝印文本 (仅渲染可见文本)
        for text in self.textIo.getTexts((LAYER_S1, LAYER_S2)):
            if (not text.text) or (text.visible is False):
                continue
            cx, cy = r4(text.pos[0]), r4(text.pos[1])
            fontSize = max(r4(text.height or 1.0), 0.2)
            estWidth = fontSize * 0.65 * len(text.text)
            self._updateBounds(cx + estWidth / 2.0, cy - fontSize / 2.0, estWidth / 2.0, fontSize / 2.0)

            transforms = []
            if text.rotation:
                transforms.append(f'rotate({r1(text.rotation)} {cx} {cy})')
            if text.mirrorH:
                transforms.append(f'translate({r4(2 * cx)} 0) scale(-1 1)')
            if text.mirrorV:
                transforms.append(f'translate(0 {r4(2 * cy)}) scale(1 -1)')
            tfAttr = f' transform="{" ".join(transforms)}"' if transforms else ''
            shape = (
                f'<text x="{cx}" y="{cy}" font-size="{fontSize}" '
                f'font-family="sans-serif" stroke="none"{tfAttr}>{escape(text.text)}</text>'
            )
            if text.layerIdx in self.silkTexts:
                self.silkTexts[text.layerIdx].append(shape)

    # 清理多边形邻近重复点
    def _cleanPolygon(self, points):
        if not points:
            return []
        epsSq = 0.001 * 0.001
        merged = [points[0]]
        for p in points[1:]:
            if (p[0] - merged[-1][0]) ** 2 + (p[1] - merged[-1][1]) ** 2 > epsSq:
                merged.append(p)
        if len(merged) > 1:
            if (merged[0][0] - merged[-1][0]) ** 2 + (merged[0][1] - merged[-1][1]) ** 2 < epsSq:
                merged.pop()
        return merged if len(merged) >= 3 else []

    # 递归收集板上全部 SprintComponent
    def getAllComponents(self):
        comps = []
        def _collect(container):
            for elem in getattr(container, 'elements', []):
                if isinstance(elem, SprintComponent):
                    comps.append(elem)
                elif isinstance(elem, SprintGroup):
                    _collect(elem)
        _collect(self.textIo)
        return comps

    # 判断元件所在板面 ('F' 正面 / 'B' 背面)
    @staticmethod
    def detectComponentSide(comp):
        pads = comp.getPads()
        # 1. 有贴片焊盘时，直接以贴片焊盘铜层为准
        for p in pads:
            if p.padType == 'SMDPAD':
                return 'B' if p.layerIdx == LAYER_C2 else 'F'

        # 2. 插件元件：优先参考位号文本丝印层
        if comp.idText and comp.idText.text.strip():
            if comp.idText.layerIdx == LAYER_S2:
                return 'B'
            if comp.idText.layerIdx == LAYER_S1:
                return 'F'

        # 3. 统计元件内丝印图元分布
        s1Count = 0
        s2Count = 0
        for elem in comp.baseDrawElements(forCompare=True):
            lyr = getattr(elem, 'layerIdx', None)
            if lyr == LAYER_S1:
                s1Count += 1
            elif lyr == LAYER_S2:
                s2Count += 1
        if s2Count > s1Count:
            return 'B'
        if s1Count > 0:
            return 'F'

        # 4. 单面通孔焊盘(无丝印)：焊盘在正面铜则元件本体通常在背面
        singleLayers = {p.layerIdx for p in pads if not p.via}
        if singleLayers == {LAYER_C1}:
            return 'B'
        return 'F'

    # 提取元件的值、封装、LCSC料号与备注
    @staticmethod
    def extractComponentMeta(comp):
        ref = (comp.compName or '').strip()
        valText = (comp.valueText.text or '').strip() if comp.valueText else ''
        comment = (comp.comment or '').strip()
        pkg = (comp.package or '').strip()

        lcsc = ''
        m = re.search(r'\b(C\d{3,})\b', comment, re.IGNORECASE)
        if m:
            lcsc = m.group(1).upper()
        else:
            m = re.search(r'\b(C\d{3,})\b', valText, re.IGNORECASE)
            if m:
                lcsc = m.group(1).upper()

        val = ''
        if valText:
            if lcsc and valText.upper() == lcsc:
                val = ''
            elif lcsc:
                cleaned = re.sub(r'\b' + lcsc + r'\b', '', valText, flags=re.IGNORECASE).strip(' ,;-_/')
                val = cleaned if cleaned else valText
            else:
                val = valText
        elif comment:
            if lcsc and comment.upper() == lcsc:
                val = ''
            elif lcsc:
                cleaned = re.sub(r'\b' + lcsc + r'\b', '', comment, flags=re.IGNORECASE).strip(' ,;-_/')
                val = cleaned
            else:
                val = comment

        return ref, val, pkg, lcsc, comment

    # 计算元件有效有限包围盒 [xMin, yMin, xMax, yMax]
    def _calcComponentBbox(self, comp):
        comp.updateSelfBbox()
        xMin, yMin = float('inf'), float('inf')
        xMax, yMax = float('-inf'), float('-inf')

        # 仅统计元件本体图元(焊盘+丝印+外形)，不包含可能拉得很远的独立位号文字
        for elem in comp.baseDrawElements(forCompare=True):
            elem.updateSelfBbox()
            vals = (elem.xMin, elem.yMin, elem.xMax, elem.yMax)
            if all(math.isfinite(v) for v in vals):
                xMin = min(xMin, elem.xMin)
                yMin = min(yMin, elem.yMin)
                xMax = max(xMax, elem.xMax)
                yMax = max(yMax, elem.yMax)

        if all(math.isfinite(v) for v in (xMin, yMin, xMax, yMax)):
            # 保证最小可见外框，避免极小元件难以点击
            if xMax - xMin < 0.4:
                mid = (xMin + xMax) / 2.0
                xMin, xMax = mid - 0.2, mid + 0.2
            if yMax - yMin < 0.4:
                mid = (yMin + yMax) / 2.0
                yMin, yMax = mid - 0.2, mid + 0.2
            return [r4(xMin), r4(yMin), r4(xMax), r4(yMax)]
        return None

    # 识别多引脚元件的第1脚坐标 (仅在焊盘数>=2时标记，辅助防焊反)
    @staticmethod
    def _findPin1Pos(pads):
        if len(pads) < 2:
            return None
        # 优先取 padId == 1 的焊盘
        for p in pads:
            if p.padId == 1:
                return [r4(p.pos[0]), r4(p.pos[1])]
        # 其次若仅有一个方形/八角形焊盘(经典1脚特征)
        specialPads = [p for p in pads if p.padType == 'PAD' and p.form in (PAD_FORM_SQUARE, PAD_FORM_OCTAGON)]
        if len(specialPads) == 1:
            return [r4(specialPads[0].pos[0]), r4(specialPads[0].pos[1])]
        return None

    # 提取全部焊接元件结构化数据与高亮焊盘SVG
    def extractComponents(self):
        allComps = self.getAllComponents()
        selected = []
        fallback = []

        for comp in allComps:
            ref, val, pkg, lcsc, comment = self.extractComponentMeta(comp)
            pads = comp.getPads()
            if ref or val or pkg:
                selected.append((comp, ref, val, pkg, lcsc, comment, pads))
            elif pads:
                fallback.append((comp, ref, val, pkg, lcsc, comment, pads))

        # 若整板元件均未填写位号/值/封装，则兜底保留带焊盘的元件
        if not selected and fallback:
            selected = fallback

        compDataList = []
        for idx, (comp, ref, val, pkg, lcsc, comment, pads) in enumerate(selected):
            bbox = self._calcComponentBbox(comp)
            if not bbox:
                continue

            cx, cy = comp.centroid(mode='copper')
            if not (math.isfinite(cx) and math.isfinite(cy)):
                cx = (bbox[0] + bbox[2]) / 2.0
                cy = (bbox[1] + bbox[3]) / 2.0

            side = self.detectComponentSide(comp)
            mount = 'THT' if comp.getMountingType() == 'through_hole' else 'SMD'
            dnp = (comp.usePickplace is False)
            dispRef = ref if ref else f'#{idx + 1}'

            padSvgList = []
            for p in pads:
                shape, px, py, hw, hh = self._buildPadSvg(p)
                padSvgList.append(shape)

            pin1 = self._findPin1Pos(pads)

            compDataList.append({
                'id': idx,
                'ref': dispRef,
                'val': val,
                'pkg': pkg,
                'lcsc': lcsc,
                'comment': comment,
                'side': side,
                'mount': mount,
                'dnp': dnp,
                'cx': r4(cx),
                'cy': r4(cy),
                'bbox': bbox,
                'pin1': pin1,
                'padCount': len(pads),
                'padsSvg': ''.join(padSvgList),
            })

        # 按位号自然排序并重排 id，保证输出确定性
        compDataList.sort(key=lambda c: (naturalKey(c['ref']), c['cx'], c['cy']))
        for newIdx, item in enumerate(compDataList):
            item['id'] = newIdx

        return compDataList

    # 计算板子内容指纹，用于隔离不同项目的浏览器 localStorage 焊接进度
    def _computeBoardHash(self, compList, viewBox):
        sigParts = [f'{viewBox[0]},{viewBox[1]},{viewBox[2]},{viewBox[3]}']
        for c in compList:
            sigParts.append(f"{c['ref']}|{c['val']}|{c['pkg']}|{c['side']}|{c['cx']},{c['cy']}")
        digest = hashlib.sha1('\n'.join(sigParts).encode('utf-8')).hexdigest()
        return digest[:12]

    # 生成完整单文件 HTML 字符串
    def generateHtml(self):
        # 每次生成前重置内部状态，支持重复调用
        self.copperShapes = {LAYER_C1: [], LAYER_C2: [], LAYER_I1: [], LAYER_I2: []}
        self.padShapes = {LAYER_C1: [], LAYER_C2: [], LAYER_I1: [], LAYER_I2: []}
        self.silkShapes = {LAYER_S1: [], LAYER_S2: []}
        self.silkTexts = {LAYER_S1: [], LAYER_S2: []}
        self.edgeShapes = []
        self.drillShapes = []
        self.minX = self.minY = float('inf')
        self.maxX = self.maxY = float('-inf')
        self.edgeMinX = self.edgeMinY = float('inf')
        self.edgeMaxX = self.edgeMaxY = float('-inf')

        self._collectBoardShapes()
        compList = self.extractComponents()

        # 计算视图包围盒与基板矩形
        margin = 4.0
        if math.isfinite(self.minX) and math.isfinite(self.maxX):
            vx = r4(self.minX - margin)
            vy = r4(self.minY - margin)
            vw = r4(max(self.maxX - self.minX + margin * 2.0, 10.0))
            vh = r4(max(self.maxY - self.minY + margin * 2.0, 10.0))
        else:
            bw = self.pcbWidth if self.pcbWidth > 0 else 100.0
            bh = self.pcbHeight if self.pcbHeight > 0 else 80.0
            vx, vy, vw, vh = -margin, -margin, r4(bw + margin * 2.0), r4(bh + margin * 2.0)

        # 基板底板矩形：优先取 U 层边界，否则取全图元边界
        if math.isfinite(self.edgeMinX) and math.isfinite(self.edgeMaxX):
            subX, subY = r4(self.edgeMinX), r4(self.edgeMinY)
            subW = r4(max(self.edgeMaxX - self.edgeMinX, 1.0))
            subH = r4(max(self.edgeMaxY - self.edgeMinY, 1.0))
        elif math.isfinite(self.minX) and math.isfinite(self.maxX):
            subX, subY = r4(self.minX), r4(self.minY)
            subW = r4(max(self.maxX - self.minX, 1.0))
            subH = r4(max(self.maxY - self.minY, 1.0))
        else:
            subX, subY = 0, 0
            subW = r4(self.pcbWidth or 100.0)
            subH = r4(self.pcbHeight or 80.0)

        boardW = r1(subW)
        boardH = r1(subH)
        viewBox = [vx, vy, vw, vh]
        boardHash = self._computeBoardHash(compList, viewBox)
        genTime = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')

        boardPayload = {
            'title': self.title or 'Sprint-Layout PCB',
            'hash': boardHash,
            'genTime': genTime,
            'boardW': boardW,
            'boardH': boardH,
            'viewBox': viewBox,
            'substrate': [subX, subY, subW, subH],
            'layers': {
                'c1': ''.join(self.copperShapes[LAYER_C1]),
                'c2': ''.join(self.copperShapes[LAYER_C2]),
                'i1': ''.join(self.copperShapes[LAYER_I1]),
                'i2': ''.join(self.copperShapes[LAYER_I2]),
                'p1': ''.join(self.padShapes[LAYER_C1]),
                'p2': ''.join(self.padShapes[LAYER_C2]),
                's1': ''.join(self.silkShapes[LAYER_S1]),
                's2': ''.join(self.silkShapes[LAYER_S2]),
                't1': ''.join(self.silkTexts[LAYER_S1]),
                't2': ''.join(self.silkTexts[LAYER_S2]),
                'u': ''.join(self.edgeShapes),
                'drills': ''.join(self.drillShapes),
            },
            'components': compList,
        }

        pageTitle = escape(f"{boardPayload['title']} - Interactive BOM")
        dataJson = safeJsonDumps(boardPayload)
        return _IBOM_HTML_TEMPLATE.replace('__PAGE_TITLE__', pageTitle).replace('__BOARD_DATA_JSON__', dataJson)

    # 主导出接口：写出单文件 HTML，成功返回空字符串，失败返回错误信息
    def generate(self, outputFile):
        try:
            if not self.title and outputFile:
                self.title = os.path.splitext(os.path.basename(outputFile))[0]
            htmlStr = self.generateHtml()
            with open(outputFile, 'w', encoding='utf-8') as f:
                f.write(htmlStr)
            return ''
        except Exception as e:
            return str(e)


# 单文件离线交互式 HTML 焊接助手模板 (纯原生 HTML/CSS/JS，零外部依赖)
_IBOM_HTML_TEMPLATE = r'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>__PAGE_TITLE__</title>
<style>
:root {
  --bg: #12161c;
  --panel: #191f28;
  --panel-alt: #202834;
  --border: #2c3646;
  --text: #e6edf3;
  --text-dim: #8b98a9;
  --accent: #3b82f6;
  --accent-soft: rgba(59, 130, 246, 0.22);
  --hl-stroke: #ff9f1c;
  --hl-fill: rgba(255, 159, 28, 0.28);
  --hl-pad: #ff595e;
  --done-bg: rgba(34, 197, 94, 0.20);
  --done-stroke: #22c55e;
  --done-row: rgba(34, 197, 94, 0.11);
  --pin1: #00f5d4;
  --pcb-bg: #0c1015;
  --pcb-sub: #143624;
  --pcb-edge: #facc15;
  --c1-color: rgba(217, 119, 6, 0.58);
  --c2-color: rgba(56, 189, 248, 0.52);
  --pad-f: #eab308;
  --pad-b: #60a5fa;
  --pad-dim: rgba(148, 163, 184, 0.22);
  --silk-f: #e2e8f0;
  --silk-b: #cbd5e1;
  --drill: #0c1015;
  --chip-bg: #263142;
  --chip-hover: #334155;
  --danger: #ef4444;
  --dnp: #94a3b8;
}
body.light {
  --bg: #f1f5f9;
  --panel: #ffffff;
  --panel-alt: #f8fafc;
  --border: #cbd5e1;
  --text: #0f172a;
  --text-dim: #64748b;
  --accent: #2563eb;
  --accent-soft: rgba(37, 99, 235, 0.15);
  --hl-stroke: #ea580c;
  --hl-fill: rgba(234, 88, 12, 0.22);
  --hl-pad: #dc2626;
  --done-bg: rgba(22, 163, 74, 0.18);
  --done-stroke: #16a34a;
  --done-row: rgba(22, 163, 74, 0.10);
  --pin1: #0284c7;
  --pcb-bg: #e2e8f0;
  --pcb-sub: #1f5c3a;
  --pcb-edge: #f59e0b;
  --c1-color: rgba(217, 119, 6, 0.65);
  --c2-color: rgba(14, 165, 233, 0.58);
  --pad-f: #facc15;
  --pad-b: #38bdf8;
  --pad-dim: rgba(148, 163, 184, 0.25);
  --silk-f: #f8fafc;
  --silk-b: #e2e8f0;
  --drill: #e2e8f0;
  --chip-bg: #e2e8f0;
  --chip-hover: #cbd5e1;
}
* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; width: 100%; height: 100%;
  background: var(--bg); color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", Roboto, sans-serif;
  font-size: 13px; overflow: hidden; user-select: none;
}
.app { display: flex; flex-direction: column; height: 100vh; width: 100vw; }

/* Top toolbar */
.topbar {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  padding: 7px 12px; background: var(--panel); border-bottom: 1px solid var(--border);
  z-index: 20; min-height: 46px;
}
.brand { display: flex; align-items: baseline; gap: 8px; margin-right: 4px; }
.brand-title { font-weight: 700; font-size: 14px; color: var(--text); max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.brand-meta { font-size: 11px; color: var(--text-dim); white-space: nowrap; }

.progress-wrap { display: flex; align-items: center; gap: 8px; min-width: 150px; }
.progress-bar { width: 92px; height: 8px; background: var(--panel-alt); border: 1px solid var(--border); border-radius: 999px; overflow: hidden; }
.progress-fill { height: 100%; width: 0%; background: linear-gradient(90deg, #16a34a, #22c55e); transition: width 0.2s ease; }
.progress-text { font-size: 12px; font-weight: 600; color: var(--text); white-space: nowrap; font-variant-numeric: tabular-nums; }

.spacer { flex: 1; }

.btn-group { display: inline-flex; border: 1px solid var(--border); border-radius: 6px; overflow: hidden; background: var(--panel-alt); }
.btn {
  appearance: none; border: none; background: transparent; color: var(--text);
  padding: 5px 9px; font-size: 12px; cursor: pointer; display: inline-flex; align-items: center; gap: 4px;
  transition: background 0.12s, color 0.12s; white-space: nowrap;
}
.btn:hover { background: var(--chip-hover); }
.btn.active { background: var(--accent); color: #fff; font-weight: 600; }
.btn-solo { border: 1px solid var(--border); border-radius: 6px; background: var(--panel-alt); }
.btn-danger:hover { background: var(--danger); color: #fff; }
.btn-group .btn + .btn { border-left: 1px solid var(--border); }

/* Layer dropdown menu */
.dropdown { position: relative; }
.dropdown-menu {
  position: absolute; right: 0; top: calc(100% + 6px); min-width: 210px;
  background: var(--panel); border: 1px solid var(--border); border-radius: 8px;
  padding: 8px; box-shadow: 0 10px 30px rgba(0,0,0,0.45); display: none; z-index: 60;
}
.dropdown.open .dropdown-menu { display: block; }
.menu-item {
  display: flex; align-items: center; gap: 8px; padding: 5px 6px; border-radius: 4px; cursor: pointer; font-size: 12px;
}
.menu-item:hover { background: var(--panel-alt); }
.menu-item input { margin: 0; cursor: pointer; }
.menu-sep { height: 1px; background: var(--border); margin: 6px 0; }

/* Main layout */
.main { display: flex; flex: 1; min-height: 0; position: relative; }
.bom-pane {
  width: 440px; min-width: 260px; max-width: 72vw; display: flex; flex-direction: column;
  background: var(--panel); border-right: 1px solid var(--border);
}
.resizer {
  width: 5px; cursor: col-resize; background: transparent; transition: background 0.15s;
  flex-shrink: 0; z-index: 10;
}
.resizer:hover, .resizer.dragging { background: var(--accent); }
.canvas-pane { flex: 1; display: flex; flex-direction: column; min-width: 0; background: var(--pcb-bg); position: relative; }

.main.layout-bom .canvas-pane, .main.layout-bom .resizer { display: none; }
.main.layout-bom .bom-pane { width: 100% !important; max-width: none; border-right: none; }
.main.layout-pcb .bom-pane, .main.layout-pcb .resizer { display: none; }

/* BOM toolbar */
.bom-controls { padding: 8px 10px; border-bottom: 1px solid var(--border); display: flex; flex-direction: column; gap: 7px; background: var(--panel-alt); }
.search-row { display: flex; gap: 6px; align-items: center; }
.search-box { position: relative; flex: 1; }
.search-box input {
  width: 100%; padding: 6px 26px 6px 9px; border-radius: 6px; border: 1px solid var(--border);
  background: var(--panel); color: var(--text); font-size: 12px; outline: none;
}
.search-box input:focus { border-color: var(--accent); }
.search-clear {
  position: absolute; right: 5px; top: 50%; transform: translateY(-50%);
  border: none; background: transparent; color: var(--text-dim); cursor: pointer; font-size: 14px; padding: 0 4px; display: none;
}
.search-clear.show { display: block; }

.filter-row { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.pill {
  border: 1px solid var(--border); background: var(--panel); color: var(--text-dim);
  border-radius: 999px; padding: 2px 9px; font-size: 11px; cursor: pointer;
}
.pill:hover { color: var(--text); border-color: var(--text-dim); }
.pill.active { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
.toggle-label { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; color: var(--text-dim); cursor: pointer; margin-left: auto; }
.toggle-label input { margin: 0; }

/* BOM table */
.bom-table-wrap { flex: 1; overflow: auto; scroll-padding-top: 34px; }
table.bom-table { width: 100%; border-collapse: collapse; table-layout: fixed; }
table.bom-table thead { position: sticky; top: 0; z-index: 5; background: var(--panel-alt); }
table.bom-table th {
  text-align: left; padding: 7px 6px; font-size: 11px; font-weight: 600; color: var(--text-dim);
  border-bottom: 1px solid var(--border); cursor: pointer; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
table.bom-table th:hover { color: var(--text); }
table.bom-table th.sort-asc::after { content: " ▲"; font-size: 9px; }
table.bom-table th.sort-desc::after { content: " ▼"; font-size: 9px; }
table.bom-table td {
  padding: 6px; border-bottom: 1px solid var(--border); vertical-align: top;
  font-size: 12px; word-break: break-word; line-height: 1.4;
}
table.bom-table tbody tr { cursor: pointer; transition: background 0.1s; }
table.bom-table tbody tr:hover { background: var(--panel-alt); }
table.bom-table tbody tr.selected { background: var(--accent-soft); outline: 1px solid var(--accent); outline-offset: -1px; }
table.bom-table tbody tr.all-done { background: var(--done-row); }
table.bom-table tbody tr.all-done.selected { background: rgba(34, 197, 94, 0.26); }
table.bom-table tbody tr.is-dnp { opacity: 0.62; }

.col-chk { width: 34px; text-align: center; }
.col-ref { width: 34%; }
.col-val { width: 25%; }
.col-pkg { width: 23%; }
.col-qty { width: 46px; text-align: center; font-variant-numeric: tabular-nums; }
.col-side { width: 36px; text-align: center; }

.ref-chips { display: flex; flex-wrap: wrap; gap: 3px; }
.ref-chip {
  display: inline-block; padding: 1px 5px; border-radius: 4px; font-size: 11px;
  background: var(--chip-bg); color: var(--text); border: 1px solid transparent;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
}
.ref-chip:hover { background: var(--chip-hover); border-color: var(--accent); }
.ref-chip.active-one { background: var(--hl-stroke); color: #111; font-weight: 700; }
.ref-chip.done { background: var(--done-bg); color: var(--done-stroke); text-decoration: line-through; border-color: rgba(34,197,94,0.35); }
.badge-side {
  display: inline-block; padding: 1px 5px; border-radius: 4px; font-size: 10px; font-weight: 700;
}
.badge-F { background: rgba(234, 179, 8, 0.22); color: #f59e0b; }
.badge-B { background: rgba(56, 189, 248, 0.22); color: #38bdf8; }
.badge-FB { background: rgba(168, 85, 247, 0.22); color: #c084fc; }
.badge-dnp { display: inline-block; padding: 0 4px; border-radius: 3px; font-size: 10px; background: var(--dnp); color: #0f172a; font-weight: 700; margin-left: 4px; }
.lcsc-tag { display: block; font-size: 10px; color: var(--text-dim); margin-top: 2px; font-family: ui-monospace, Consolas, monospace; }
.empty-hint { padding: 32px 16px; text-align: center; color: var(--text-dim); }

/* PCB canvas area */
.viewports { flex: 1; display: flex; min-height: 0; position: relative; }
.viewport { flex: 1; position: relative; overflow: hidden; cursor: grab; min-width: 0; }
.viewport.panning { cursor: grabbing; }
.viewport + .viewport { border-left: 2px solid var(--border); }
.viewport-label {
  position: absolute; top: 10px; left: 12px; z-index: 8; pointer-events: none;
  padding: 3px 9px; border-radius: 999px; font-size: 11px; font-weight: 700;
  background: rgba(15, 23, 42, 0.78); color: #f8fafc; border: 1px solid rgba(255,255,255,0.16);
}
.viewport svg { width: 100%; height: 100%; display: block; }

/* Bottom status bar */
.statusbar {
  height: 28px; padding: 0 12px; display: flex; align-items: center; gap: 14px;
  background: var(--panel); border-top: 1px solid var(--border); font-size: 12px; color: var(--text-dim);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.status-hl { color: var(--text); font-weight: 600; }

/* SVG layer styles */
.pcb-substrate { fill: var(--pcb-sub); stroke: none; }
.layer-u { stroke: var(--pcb-edge); fill: none; }
.layer-c1 { fill: var(--c1-color); stroke: var(--c1-color); }
.layer-c2 { fill: var(--c2-color); stroke: var(--c2-color); }
.layer-i1, .layer-i2 { fill: rgba(148, 163, 184, 0.25); stroke: rgba(148, 163, 184, 0.25); }
.layer-p1 { fill: var(--pad-f); stroke: none; }
.layer-p2 { fill: var(--pad-b); stroke: none; }
.layer-s1 { fill: var(--silk-f); stroke: var(--silk-f); }
.layer-s2 { fill: var(--silk-b); stroke: var(--silk-b); }
.layer-t1 { fill: var(--silk-f); }
.layer-t2 { fill: var(--silk-b); }
.layer-drills { fill: var(--drill); stroke: none; }

/* Dim inactive side layers */
.dim-layer { opacity: 0.14; }
.hide-layer { display: none; }

/* Component interactive overlays */
.comp-hit { fill: transparent; stroke: transparent; cursor: pointer; }
.comp-hit:hover { fill: rgba(255, 255, 255, 0.08); stroke: rgba(255, 255, 255, 0.45); stroke-width: 0.15; }
.comp-done-box { fill: var(--done-bg); stroke: var(--done-stroke); stroke-width: 0.18; pointer-events: none; }
.comp-hl-box { fill: var(--hl-fill); stroke: var(--hl-stroke); stroke-width: 0.26; pointer-events: none; }
.comp-hl-pads { fill: var(--hl-pad); stroke: #fff; stroke-width: 0.06; pointer-events: none; }
.comp-pin1 { fill: var(--pin1); stroke: #0f172a; stroke-width: 0.08; pointer-events: none; }
.comp-ref-label {
  fill: #ffffff; stroke: rgba(0, 0, 0, 0.85); stroke-width: 0.18; paint-order: stroke;
  font-family: ui-monospace, Consolas, sans-serif; font-weight: 700; text-anchor: middle; dominant-baseline: central;
  pointer-events: none;
}
.comp-ref-label.is-hl { fill: #fef08a; }
.comp-ref-label.is-done { fill: #86efac; }

@keyframes pulseRing {
  0% { stroke-opacity: 1; }
  50% { stroke-opacity: 0.35; }
  100% { stroke-opacity: 1; }
}
.pulse { animation: pulseRing 1.1s ease-in-out infinite; }

/* Help modal */
.modal-backdrop {
  position: fixed; inset: 0; background: rgba(0,0,0,0.55); display: none; align-items: center; justify-content: center; z-index: 100;
}
.modal-backdrop.open { display: flex; }
.modal {
  background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
  padding: 16px 20px; max-width: 440px; width: 92vw; box-shadow: 0 20px 50px rgba(0,0,0,0.5);
}
.modal h3 { margin: 0 0 12px 0; font-size: 15px; }
.shortcut-list { display: grid; grid-template-columns: auto 1fr; gap: 7px 14px; font-size: 12px; }
.kbd {
  display: inline-block; padding: 2px 6px; border-radius: 4px; background: var(--panel-alt);
  border: 1px solid var(--border); font-family: ui-monospace, Consolas, monospace; font-size: 11px; text-align: center;
}
.modal-footer { margin-top: 14px; display: flex; justify-content: flex-end; }
</style>
</head>
<body>
<div class="app">
  <header class="topbar">
    <div class="brand">
      <span class="brand-title" id="boardTitle"></span>
      <span class="brand-meta" id="boardMeta"></span>
    </div>
    <div class="progress-wrap" id="progressWrap">
      <div class="progress-bar"><div class="progress-fill" id="progressFill"></div></div>
      <span class="progress-text" id="progressText">0 / 0 (0%)</span>
    </div>
    <div class="spacer"></div>

    <div class="btn-group" id="sideGroup">
      <button class="btn" data-side="F" title="Front (F)">F</button>
      <button class="btn" data-side="FB" title="Front & Back (D)">FB</button>
      <button class="btn" data-side="B" title="Back (B)">B</button>
    </div>

    <div class="btn-group" id="layoutGroup">
      <button class="btn" data-layout="bom" id="btnLayoutBom">BOM</button>
      <button class="btn" data-layout="split" id="btnLayoutSplit">Split</button>
      <button class="btn" data-layout="pcb" id="btnLayoutPcb">PCB</button>
    </div>

    <div class="btn-group">
      <button class="btn" id="btnRotCCW" title="[">↺</button>
      <button class="btn" id="btnRotCW" title="]">↻</button>
      <button class="btn" id="btnResetView" title="R">⌖</button>
    </div>

    <div class="dropdown" id="layerDropdown">
      <button class="btn btn-solo" id="btnLayers">Layers ▾</button>
      <div class="dropdown-menu" id="layerMenu">
        <label class="menu-item"><input type="checkbox" id="optCopper" checked><span>Copper tracks & zones</span></label>
        <label class="menu-item"><input type="checkbox" id="optPads" checked><span>Pads & drills</span></label>
        <label class="menu-item"><input type="checkbox" id="optSilk" checked><span>Silkscreen graphics</span></label>
        <label class="menu-item"><input type="checkbox" id="optOrigText" checked><span>Original silkscreen text</span></label>
        <label class="menu-item"><input type="checkbox" id="optOpposite"><span>Show opposite side (dimmed)</span></label>
        <label class="menu-item"><input type="checkbox" id="optRefOverlay" checked><span>Enhanced ref labels</span></label>
        <label class="menu-item"><input type="checkbox" id="optPin1" checked><span>Pin 1 indicator</span></label>
        <label class="menu-item"><input type="checkbox" id="optDoneOverlay" checked><span>Highlight soldered parts</span></label>
        <div class="menu-sep"></div>
        <label class="menu-item"><input type="checkbox" id="optFlipBack" checked><span>Mirror back view (flip PCB)</span></label>
        <label class="menu-item"><input type="checkbox" id="optAutoPan" checked><span>Auto pan on select</span></label>
        <div class="menu-sep"></div>
        <button class="btn btn-solo btn-danger" style="width:100%;justify-content:center;" id="btnResetProgress">Reset Progress</button>
      </div>
    </div>

    <button class="btn btn-solo" id="btnTheme" title="Theme">☀</button>
    <button class="btn btn-solo" id="btnHelp" title="Shortcuts">?</button>
  </header>

  <div class="main" id="mainContainer">
    <aside class="bom-pane" id="bomPane">
      <div class="bom-controls">
        <div class="search-row">
          <div class="search-box">
            <input type="text" id="searchInput" placeholder="Filter by Ref, Value, Footprint or LCSC (press /)" autocomplete="off" spellcheck="false" />
            <button class="search-clear" id="searchClear">&times;</button>
          </div>
          <button class="btn btn-solo" id="btnGroupMode">Grouped</button>
        </div>
        <div class="filter-row" id="filterPills">
          <button class="pill active" data-filter="all">All</button>
          <button class="pill" data-filter="todo">Remaining</button>
          <button class="pill" data-filter="done">Soldered</button>
          <button class="pill" data-filter="F">Top</button>
          <button class="pill" data-filter="B">Bottom</button>
          <label class="toggle-label" title="Show Do Not Populate components (Pick &amp; Place disabled)"><input type="checkbox" id="chkShowDnp" checked><span>DNP</span></label>
        </div>
      </div>
      <div class="bom-table-wrap" id="bomTableWrap">
        <table class="bom-table">
          <thead>
            <tr>
              <th class="col-chk"><input type="checkbox" id="chkAllVisible" title="Toggle visible"></th>
              <th class="col-ref" data-sort="ref">Ref</th>
              <th class="col-val" data-sort="val">Value</th>
              <th class="col-pkg" data-sort="pkg">Footprint</th>
              <th class="col-qty" data-sort="qty">Qty</th>
              <th class="col-side" data-sort="side">Side</th>
            </tr>
          </thead>
          <tbody id="bomBody"></tbody>
        </table>
        <div class="empty-hint" id="emptyHint" style="display:none;"></div>
      </div>
    </aside>

    <div class="resizer" id="resizer"></div>

    <section class="canvas-pane">
      <div class="viewports" id="viewports"></div>
      <footer class="statusbar">
        <span id="statusInfo">Click a BOM row to highlight group; click a ref chip or board part to inspect.</span>
        <span class="spacer"></span>
        <span id="statusTips">Wheel: zoom · Drag: pan · Right-click / Shift+click part: toggle soldered</span>
      </footer>
    </section>
  </div>
</div>

<div class="modal-backdrop" id="helpModal">
  <div class="modal">
    <h3>Keyboard Shortcuts & Tips</h3>
    <div class="shortcut-list" id="shortcutList">
      <span class="kbd">↑ / ↓</span><span>Select previous / next BOM row</span>
      <span class="kbd">Space</span><span>Toggle soldered state for selected row</span>
      <span class="kbd">F / B / D</span><span>Switch Front / Back / Dual view</span>
      <span class="kbd">[ / ]</span><span>Rotate board 90° CCW / CW</span>
      <span class="kbd">R</span><span>Reset zoom & fit board to viewport</span>
      <span class="kbd">/</span><span>Focus search filter</span>
      <span class="kbd">Esc</span><span>Clear search or selection</span>
      <span class="kbd">Shift+Click / Right-click</span><span>Toggle single component soldered state directly</span>
      <span class="kbd">Double-click canvas</span><span>Fit board to viewport</span>
    </div>
    <div class="modal-footer">
      <button class="btn btn-solo active" id="btnCloseHelp">Close</button>
    </div>
  </div>
</div>

<script>
const BOARD_DATA = __BOARD_DATA_JSON__;

const TEXT = {
  groupOn: 'Grouped',
  groupOff: 'Individual',
  frontLabel: 'Top (Front)',
  backLabel: 'Bottom (Back)',
  backMirrored: 'Bottom (Mirrored)',
  emptyBoard: 'No components found on this board.',
  emptyFilter: 'No matching components.',
  statusReady: 'Click a BOM row to highlight group; click a ref chip or board part to inspect.',
  soldered: 'Soldered',
  todo: 'Remaining',
  topSide: 'Top',
  botSide: 'Bottom',
  confirmReset: 'Reset all soldered progress for this board?'
};

const STORAGE_KEY = 'sprintfont_ibom_' + BOARD_DATA.hash;

const state = {
  theme: 'dark',
  sideMode: 'F',       // 'F', 'FB', 'B'
  layout: 'split',     // 'bom', 'split', 'pcb'
  rotation: 0,         // 0, 90, 180, 270
  grouped: true,
  filter: 'all',       // 'all', 'todo', 'done', 'F', 'B'
  showDnp: true,
  search: '',
  sortCol: 'ref',
  sortDir: 1,
  soldered: new Set(),
  selectedRowKey: null,
  selectedCompIds: new Set(),
  focusedCompId: null,
  opts: {
    copper: true,
    pads: true,
    silk: true,
    origText: true,
    opposite: false,
    refOverlay: true,
    pin1: true,
    doneOverlay: true,
    flipBack: true,
    autoPan: true
  }
};

const compById = new Map();
BOARD_DATA.components.forEach(c => compById.set(c.id, c));

let currentRows = [];
let viewportControllers = [];

function t(key) {
  return TEXT[key] || key;
}

function naturalCompare(a, b) {
  const pa = String(a || '').split(/(\d+)/);
  const pb = String(b || '').split(/(\d+)/);
  const len = Math.max(pa.length, pb.length);
  for (let i = 0; i < len; i++) {
    const sa = pa[i] || '';
    const sb = pb[i] || '';
    if (sa === sb) continue;
    const na = /^\d+$/.test(sa);
    const nb = /^\d+$/.test(sb);
    if (na && nb) return parseInt(sa, 10) - parseInt(sb, 10);
    return sa.toLowerCase() < sb.toLowerCase() ? -1 : 1;
  }
  return 0;
}

function getCompStorageId(c) {
  return `${c.ref}@${c.cx},${c.cy},${c.side}`;
}

function loadSavedState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    const saved = JSON.parse(raw);
    if (Array.isArray(saved.soldered)) {
      const byUid = new Map();
      BOARD_DATA.components.forEach(c => byUid.set(getCompStorageId(c), c.id));
      saved.soldered.forEach(key => {
        if (byUid.has(key)) {
          state.soldered.add(byUid.get(key));
        } else {
          const found = BOARD_DATA.components.find(c => c.ref === key);
          if (found) state.soldered.add(found.id);
        }
      });
    }
    if (saved.theme === 'light' || saved.theme === 'dark') state.theme = saved.theme;
    if (saved.opts && typeof saved.opts === 'object') {
      Object.assign(state.opts, saved.opts);
    }
  } catch (e) {}
}

function saveState() {
  try {
    const doneKeys = [];
    state.soldered.forEach(id => {
      const c = compById.get(id);
      if (c) doneKeys.push(getCompStorageId(c));
    });
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      soldered: doneKeys,
      theme: state.theme,
      opts: state.opts
    }));
  } catch (e) {}
}

function applyTheme() {
  document.body.classList.toggle('light', state.theme === 'light');
  document.getElementById('btnTheme').textContent = state.theme === 'light' ? '☾' : '☀';
}

function updateProgress() {
  const activeComps = BOARD_DATA.components.filter(c => !c.dnp);
  const total = activeComps.length;
  let done = 0;
  activeComps.forEach(c => { if (state.soldered.has(c.id)) done++; });
  const pct = total > 0 ? Math.round((done * 100) / total) : 0;
  document.getElementById('progressFill').style.width = pct + '%';
  document.getElementById('progressText').textContent = `${done} / ${total} (${pct}%)`;
}

// Build currently visible BOM rows
function buildRows() {
  const q = state.search.trim().toLowerCase();
  const filtered = BOARD_DATA.components.filter(c => {
    if (!state.showDnp && c.dnp) return false;
    if (state.filter === 'F' && c.side !== 'F') return false;
    if (state.filter === 'B' && c.side !== 'B') return false;
    if (state.filter === 'todo' && state.soldered.has(c.id)) return false;
    if (state.filter === 'done' && !state.soldered.has(c.id)) return false;
    if (q) {
      const hay = `${c.ref} ${c.val} ${c.pkg} ${c.lcsc} ${c.comment}`.toLowerCase();
      const tokens = q.split(/\s+/);
      for (let i = 0; i < tokens.length; i++) {
        if (hay.indexOf(tokens[i]) === -1) return false;
      }
    }
    return true;
  });

  const rows = [];
  if (state.grouped) {
    const map = new Map();
    filtered.forEach(c => {
      const key = `${c.val}\u0001${c.pkg}\u0001${c.lcsc}\u0001${c.dnp ? '1' : '0'}`;
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(c);
    });
    map.forEach((comps, key) => {
      comps.sort((a, b) => naturalCompare(a.ref, b.ref));
      const sides = new Set(comps.map(c => c.side));
      const sideLabel = sides.size > 1 ? 'FB' : comps[0].side;
      rows.push({
        key: 'G:' + key,
        comps: comps,
        firstRef: comps[0].ref,
        val: comps[0].val,
        pkg: comps[0].pkg,
        lcsc: comps[0].lcsc,
        qty: comps.length,
        side: sideLabel,
        dnp: comps[0].dnp
      });
    });
  } else {
    filtered.forEach(c => {
      rows.push({
        key: 'S:' + c.id,
        comps: [c],
        firstRef: c.ref,
        val: c.val,
        pkg: c.pkg,
        lcsc: c.lcsc,
        qty: 1,
        side: c.side,
        dnp: c.dnp
      });
    });
  }

  rows.sort((a, b) => {
    let cmp = 0;
    if (state.sortCol === 'ref') cmp = naturalCompare(a.firstRef, b.firstRef);
    else if (state.sortCol === 'val') cmp = naturalCompare(a.val, b.val);
    else if (state.sortCol === 'pkg') cmp = naturalCompare(a.pkg, b.pkg);
    else if (state.sortCol === 'qty') cmp = a.qty - b.qty;
    else if (state.sortCol === 'side') cmp = a.side.localeCompare(b.side);
    if (cmp === 0) cmp = naturalCompare(a.firstRef, b.firstRef);
    return cmp * state.sortDir;
  });

  currentRows = rows;
  return rows;
}

function renderBomTable() {
  const rows = buildRows();
  const tbody = document.getElementById('bomBody');
  const emptyHint = document.getElementById('emptyHint');
  tbody.innerHTML = '';

  // Update sort indicator on table headers
  document.querySelectorAll('table.bom-table th[data-sort]').forEach(th => {
    th.classList.remove('sort-asc', 'sort-desc');
    if (th.getAttribute('data-sort') === state.sortCol) {
      th.classList.add(state.sortDir > 0 ? 'sort-asc' : 'sort-desc');
    }
  });

  if (rows.length === 0) {
    emptyHint.style.display = 'block';
    emptyHint.textContent = BOARD_DATA.components.length === 0 ? t('emptyBoard') : t('emptyFilter');
    document.getElementById('chkAllVisible').checked = false;
    document.getElementById('chkAllVisible').indeterminate = false;
    return;
  }
  emptyHint.style.display = 'none';

  let visibleTotal = 0, visibleDone = 0;
  const frag = document.createDocumentFragment();

  rows.forEach(row => {
    const doneCnt = row.comps.filter(c => state.soldered.has(c.id)).length;
    visibleTotal += row.comps.length;
    visibleDone += doneCnt;

    const tr = document.createElement('tr');
    tr.dataset.rowKey = row.key;
    if (row.key === state.selectedRowKey) tr.classList.add('selected');
    if (doneCnt === row.comps.length && row.comps.length > 0) tr.classList.add('all-done');
    if (row.dnp) tr.classList.add('is-dnp');

    // Checkbox column
    const tdChk = document.createElement('td');
    tdChk.className = 'col-chk';
    const chk = document.createElement('input');
    chk.type = 'checkbox';
    chk.checked = (doneCnt === row.comps.length);
    chk.indeterminate = (doneCnt > 0 && doneCnt < row.comps.length);
    chk.addEventListener('click', ev => {
      ev.stopPropagation();
      const markDone = (doneCnt < row.comps.length);
      row.comps.forEach(c => {
        if (markDone) state.soldered.add(c.id);
        else state.soldered.delete(c.id);
      });
      saveState();
      updateProgress();
      renderBomTable();
      refreshBoardOverlays();
    });
    tdChk.appendChild(chk);
    tr.appendChild(tdChk);

    // Ref chips column
    const tdRef = document.createElement('td');
    tdRef.className = 'col-ref';
    const chipWrap = document.createElement('div');
    chipWrap.className = 'ref-chips';
    row.comps.forEach(c => {
      const chip = document.createElement('span');
      chip.className = 'ref-chip';
      if (state.soldered.has(c.id)) chip.classList.add('done');
      if (state.focusedCompId === c.id) chip.classList.add('active-one');
      chip.textContent = c.ref;
      chip.title = `${c.ref}${c.val ? ' · ' + c.val : ''}${c.pkg ? ' · ' + c.pkg : ''}`;
      chip.addEventListener('click', ev => {
        ev.stopPropagation();
        if (ev.shiftKey) {
          toggleSingleSoldered(c.id);
        } else {
          selectSingleComponent(c.id, row.key, true);
        }
      });
      chip.addEventListener('dblclick', ev => {
        ev.stopPropagation();
        toggleSingleSoldered(c.id);
      });
      chip.addEventListener('contextmenu', ev => {
        ev.preventDefault();
        ev.stopPropagation();
        toggleSingleSoldered(c.id);
      });
      chipWrap.appendChild(chip);
    });
    tdRef.appendChild(chipWrap);
    tr.appendChild(tdRef);

    // Value + LCSC part number
    const tdVal = document.createElement('td');
    tdVal.className = 'col-val';
    tdVal.textContent = row.val || '—';
    if (row.dnp) {
      const badge = document.createElement('span');
      badge.className = 'badge-dnp';
      badge.textContent = 'DNP';
      tdVal.appendChild(badge);
    }
    if (row.lcsc) {
      const lEl = document.createElement('span');
      lEl.className = 'lcsc-tag';
      lEl.textContent = row.lcsc;
      tdVal.appendChild(lEl);
    }
    tr.appendChild(tdVal);

    // Footprint
    const tdPkg = document.createElement('td');
    tdPkg.className = 'col-pkg';
    tdPkg.textContent = row.pkg || '—';
    tr.appendChild(tdPkg);

    // Quantity
    const tdQty = document.createElement('td');
    tdQty.className = 'col-qty';
    tdQty.textContent = (doneCnt > 0 && doneCnt < row.qty) ? `${doneCnt}/${row.qty}` : String(row.qty);
    tr.appendChild(tdQty);

    // Board side
    const tdSide = document.createElement('td');
    tdSide.className = 'col-side';
    const sb = document.createElement('span');
    sb.className = 'badge-side badge-' + row.side;
    sb.textContent = row.side;
    tdSide.appendChild(sb);
    tr.appendChild(tdSide);

    tr.addEventListener('click', () => selectRow(row, true));
    tr.addEventListener('dblclick', () => selectRow(row, true, true));
    frag.appendChild(tr);
  });

  tbody.appendChild(frag);

  const chkAll = document.getElementById('chkAllVisible');
  chkAll.checked = (visibleTotal > 0 && visibleDone === visibleTotal);
  chkAll.indeterminate = (visibleDone > 0 && visibleDone < visibleTotal);
}

function toggleSingleSoldered(compId) {
  if (state.soldered.has(compId)) state.soldered.delete(compId);
  else state.soldered.add(compId);
  saveState();
  updateProgress();
  renderBomTable();
  refreshBoardOverlays();
  updateStatusForComp(compById.get(compId));
}

function selectRow(row, shouldPan, zoomToFit) {
  state.selectedRowKey = row.key;
  state.selectedCompIds = new Set(row.comps.map(c => c.id));
  state.focusedCompId = row.comps.length === 1 ? row.comps[0].id : null;

  // Auto-switch side if the selected group is entirely on the opposite side in single-side view
  if (state.sideMode !== 'FB' && row.side !== 'FB' && row.side !== state.sideMode) {
    setSideMode(row.side);
  }

  renderBomTable();
  refreshBoardOverlays();
  if (row.comps.length === 1) {
    updateStatusForComp(row.comps[0]);
  } else {
    const doneCnt = row.comps.filter(c => state.soldered.has(c.id)).length;
    document.getElementById('statusInfo').innerHTML =
      `<span class="status-hl">${escapeHtml(row.val || row.firstRef)}</span>` +
      (row.pkg ? ` · ${escapeHtml(row.pkg)}` : '') +
      (row.lcsc ? ` · ${escapeHtml(row.lcsc)}` : '') +
      ` · ${doneCnt}/${row.qty} ${t('soldered')}`;
  }

  if (shouldPan && (state.opts.autoPan || zoomToFit)) {
    panToComponents(row.comps, !!zoomToFit);
  }
}

// Scroll target BOM row (and active ref chip) into view while accounting for sticky table header
function scrollRowIntoView(tr, focusChip) {
  if (!tr) return;
  const wrap = document.getElementById('bomTableWrap');
  if (!wrap) return;
  const thead = wrap.querySelector('thead');
  const headerH = thead ? thead.getBoundingClientRect().height : 0;
  const wrapRect = wrap.getBoundingClientRect();
  const visibleTop = wrapRect.top + headerH + 2;
  const visibleBottom = wrapRect.bottom - 2;
  const visibleH = Math.max(visibleBottom - visibleTop, 20);
  const trRect = tr.getBoundingClientRect();

  if (trRect.height > visibleH && focusChip) {
    const chipRect = focusChip.getBoundingClientRect();
    if (chipRect.top < visibleTop) {
      wrap.scrollTop -= (visibleTop - chipRect.top);
    } else if (chipRect.bottom > visibleBottom) {
      wrap.scrollTop += (chipRect.bottom - visibleBottom);
    }
    return;
  }

  if (trRect.top < visibleTop) {
    wrap.scrollTop -= (visibleTop - trRect.top);
  } else if (trRect.bottom > visibleBottom) {
    const delta = trRect.bottom - visibleBottom;
    // Keep row top below the sticky header if the row is tall
    const maxDelta = Math.max(0, trRect.top - visibleTop);
    wrap.scrollTop += Math.min(delta, maxDelta);
  }
}

function selectSingleComponent(compId, rowKey, shouldPan) {
  const c = compById.get(compId);
  if (!c) return;
  if (!rowKey) {
    const match = currentRows.find(r => r.comps.some(x => x.id === compId));
    rowKey = match ? match.key : null;
  }
  state.selectedRowKey = rowKey;
  state.selectedCompIds = new Set([compId]);
  state.focusedCompId = compId;

  if (state.sideMode !== 'FB' && c.side !== state.sideMode) {
    setSideMode(c.side);
  }

  renderBomTable();
  refreshBoardOverlays();
  updateStatusForComp(c);

  if (rowKey) {
    const tr = document.querySelector(`tr[data-row-key="${CSS.escape(rowKey)}"]`);
    const activeChip = tr ? tr.querySelector('.ref-chip.active-one') : null;
    scrollRowIntoView(tr, activeChip);
  }
  if (shouldPan && state.opts.autoPan) {
    panToComponents([c], false);
  }
}

function updateStatusForComp(c) {
  if (!c) {
    document.getElementById('statusInfo').textContent = t('statusReady');
    return;
  }
  const doneTxt = state.soldered.has(c.id) ? t('soldered') : t('todo');
  const sideTxt = c.side === 'F' ? t('topSide') : t('botSide');
  const parts = [
    `<span class="status-hl">${escapeHtml(c.ref)}</span>`,
    c.val ? escapeHtml(c.val) : null,
    c.pkg ? escapeHtml(c.pkg) : null,
    `${sideTxt} (${c.mount})`,
    c.lcsc ? escapeHtml(c.lcsc) : null,
    doneTxt
  ].filter(Boolean);
  document.getElementById('statusInfo').innerHTML = parts.join(' &nbsp;|&nbsp; ');
}

function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, ch => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[ch]));
}

// ---------- PCB SVG viewport rendering & interaction ----------

function buildPcbSvgMarkup(viewSide) {
  const [vx, vy, vw, vh] = BOARD_DATA.viewBox;
  const [sx, sy, sw, sh] = BOARD_DATA.substrate;
  const L = BOARD_DATA.layers;
  const isBack = (viewSide === 'B');

  // Render opposite side (dimmed) first, then active side, drills, and interactive overlays
  const backOrder = isBack ? [
    `<g class="layer-c1 dim-layer" data-ltype="copper" data-opposite="1">${L.c1}</g>`,
    `<g class="layer-p1 dim-layer" data-ltype="pads" data-opposite="1">${L.p1}</g>`,
    `<g class="layer-s1 dim-layer" data-ltype="silk" data-opposite="1">${L.s1}</g>`,
    `<g class="layer-c2" data-ltype="copper">${L.c2}</g>`,
    `<g class="layer-p2" data-ltype="pads">${L.p2}</g>`,
    `<g class="layer-s2" data-ltype="silk">${L.s2}</g>`,
    `<g class="layer-t2" data-ltype="text">${L.t2}</g>`
  ] : [
    `<g class="layer-c2 dim-layer" data-ltype="copper" data-opposite="1">${L.c2}</g>`,
    `<g class="layer-p2 dim-layer" data-ltype="pads" data-opposite="1">${L.p2}</g>`,
    `<g class="layer-s2 dim-layer" data-ltype="silk" data-opposite="1">${L.s2}</g>`,
    `<g class="layer-c1" data-ltype="copper">${L.c1}</g>`,
    `<g class="layer-p1" data-ltype="pads">${L.p1}</g>`,
    `<g class="layer-s1" data-ltype="silk">${L.s1}</g>`,
    `<g class="layer-t1" data-ltype="text">${L.t1}</g>`
  ];

  // Component hit areas (active side only to prevent accidental back-side clicks)
  const hitRects = [];
  BOARD_DATA.components.forEach(c => {
    if (c.side !== viewSide) return;
    const [x1, y1, x2, y2] = c.bbox;
    const pad = 0.25;
    hitRects.push(
      `<rect class="comp-hit" data-cid="${c.id}" x="${(x1 - pad).toFixed(3)}" y="${(y1 - pad).toFixed(3)}" ` +
      `width="${(x2 - x1 + pad * 2).toFixed(3)}" height="${(y2 - y1 + pad * 2).toFixed(3)}" rx="0.2"/>`
    );
  });

  return (
    `<svg xmlns="http://www.w3.org/2000/svg" data-view-side="${viewSide}">` +
      `<g class="panzoom-root">` +
        `<g class="board-orient">` +
          `<rect class="pcb-substrate" x="${sx}" y="${sy}" width="${sw}" height="${sh}" rx="0.6"/>` +
          `<g class="layer-i1 dim-layer" data-ltype="copper" data-opposite="1">${L.i1}</g>` +
          `<g class="layer-i2 dim-layer" data-ltype="copper" data-opposite="1">${L.i2}</g>` +
          backOrder.join('') +
          `<g class="layer-drills" data-ltype="pads">${L.drills}</g>` +
          `<g class="layer-u">${L.u}</g>` +
          `<g class="overlay-done"></g>` +
          `<g class="overlay-hl"></g>` +
          `<g class="overlay-refs"></g>` +
          `<g class="overlay-hits">${hitRects.join('')}</g>` +
        `</g>` +
      `</g>` +
    `</svg>`
  );
}

class ViewportController {
  constructor(container, viewSide) {
    this.container = container;
    this.viewSide = viewSide;
    this.scale = 1;
    this.tx = 0;
    this.ty = 0;
    this.isPanning = false;
    this.moved = false;
    this.startX = 0;
    this.startY = 0;
    this.build();
  }

  build() {
    this.container.innerHTML =
      `<div class="viewport-label"></div>` + buildPcbSvgMarkup(this.viewSide);
    this.labelEl = this.container.querySelector('.viewport-label');
    this.svg = this.container.querySelector('svg');
    this.panzoomRoot = this.svg.querySelector('.panzoom-root');
    this.orientGroup = this.svg.querySelector('.board-orient');
    this.doneGroup = this.svg.querySelector('.overlay-done');
    this.hlGroup = this.svg.querySelector('.overlay-hl');
    this.refGroup = this.svg.querySelector('.overlay-refs');
    this.updateLabel();
    this.applyLayerVisibility();
    this.applyOrientation();
    this.bindEvents();
    this.fitToViewport();
    this.renderOverlays();
  }

  applyLayerVisibility() {
    this.svg.querySelectorAll('g[data-ltype]').forEach(g => {
      const ltype = g.getAttribute('data-ltype');
      const isOpp = g.getAttribute('data-opposite') === '1';
      let visible = true;
      if (isOpp && !state.opts.opposite) visible = false;
      else if (ltype === 'copper') visible = state.opts.copper;
      else if (ltype === 'pads') visible = state.opts.pads;
      else if (ltype === 'silk') visible = state.opts.silk;
      else if (ltype === 'text') visible = state.opts.origText;
      g.classList.toggle('hide-layer', !visible);
    });
  }

  updateLabel() {
    if (this.viewSide === 'F') {
      this.labelEl.textContent = t('frontLabel');
    } else {
      this.labelEl.textContent = state.opts.flipBack ? t('backMirrored') : t('backLabel');
    }
  }

  getBoardCenter() {
    const [vx, vy, vw, vh] = BOARD_DATA.viewBox;
    return [vx + vw / 2, vy + vh / 2];
  }

  isMirrored() {
    return this.viewSide === 'B' && state.opts.flipBack;
  }

  // Map board coordinates (bx, by) into rotated/mirrored orientGroup coordinates
  boardToOriented(bx, by) {
    const [cx, cy] = this.getBoardCenter();
    let dx = bx - cx;
    let dy = by - cy;
    if (this.isMirrored()) dx = -dx;
    const rad = (state.rotation * Math.PI) / 180;
    const rx = dx * Math.cos(rad) - dy * Math.sin(rad);
    const ry = dx * Math.sin(rad) + dy * Math.cos(rad);
    return [cx + rx, cy + ry];
  }

  applyOrientation() {
    const [cx, cy] = this.getBoardCenter();
    const parts = [];
    if (state.rotation) {
      parts.push(`rotate(${state.rotation} ${cx} ${cy})`);
    }
    if (this.isMirrored()) {
      parts.push(`translate(${2 * cx} 0) scale(-1 1)`);
    }
    this.orientGroup.setAttribute('transform', parts.join(' '));
  }

  applyTransform() {
    this.panzoomRoot.setAttribute('transform', `translate(${this.tx} ${this.ty}) scale(${this.scale})`);
  }

  fitToViewport() {
    const rect = this.container.getBoundingClientRect();
    if (rect.width <= 10 || rect.height <= 10) return;
    const [vx, vy, vw, vh] = BOARD_DATA.viewBox;
    const swap = (state.rotation % 180) !== 0;
    const effW = swap ? vh : vw;
    const effH = swap ? vw : vh;
    const pad = 24;
    const s = Math.min((rect.width - pad * 2) / effW, (rect.height - pad * 2) / effH);
    this.scale = Math.max(s, 0.2);
    const [cx, cy] = this.getBoardCenter();
    this.tx = rect.width / 2 - cx * this.scale;
    this.ty = rect.height / 2 - cy * this.scale;
    this.applyTransform();
  }

  panToBbox(xMin, yMin, xMax, yMax, zoomToFit) {
    const rect = this.container.getBoundingClientRect();
    if (rect.width <= 10 || rect.height <= 10) return;
    const corners = [
      this.boardToOriented(xMin, yMin),
      this.boardToOriented(xMax, yMin),
      this.boardToOriented(xMin, yMax),
      this.boardToOriented(xMax, yMax)
    ];
    const oxMin = Math.min(...corners.map(p => p[0]));
    const oxMax = Math.max(...corners.map(p => p[0]));
    const oyMin = Math.min(...corners.map(p => p[1]));
    const oyMax = Math.max(...corners.map(p => p[1]));
    const ocx = (oxMin + oxMax) / 2;
    const ocy = (oyMin + oyMax) / 2;

    if (zoomToFit) {
      const bw = Math.max(oxMax - oxMin + 8, 10);
      const bh = Math.max(oyMax - oyMin + 8, 10);
      const targetScale = Math.min(rect.width * 0.6 / bw, rect.height * 0.6 / bh);
      this.scale = Math.min(Math.max(targetScale, 1), 60);
    } else {
      // Skip panning if the target is already within the safe viewport margin
      const sx = ocx * this.scale + this.tx;
      const sy = ocy * this.scale + this.ty;
      const m = 60;
      if (sx >= m && sx <= rect.width - m && sy >= m && sy <= rect.height - m) {
        return;
      }
    }
    this.tx = rect.width / 2 - ocx * this.scale;
    this.ty = rect.height / 2 - ocy * this.scale;
    this.applyTransform();
  }

  renderOverlays() {
    const doneHtml = [];
    const hlHtml = [];
    const refHtml = [];
    const mirrored = this.isMirrored();
    const invRot = -state.rotation;

    BOARD_DATA.components.forEach(c => {
      if (c.side !== this.viewSide) return;
      const [x1, y1, x2, y2] = c.bbox;
      const w = x2 - x1;
      const h = y2 - y1;
      const isDone = state.soldered.has(c.id);
      const isSel = state.selectedCompIds.has(c.id);
      const isFocus = (state.focusedCompId === c.id);

      // 1. Soldered green overlay
      if (isDone && state.opts.doneOverlay) {
        doneHtml.push(
          `<rect class="comp-done-box" x="${(x1 - 0.15).toFixed(3)}" y="${(y1 - 0.15).toFixed(3)}" ` +
          `width="${(w + 0.3).toFixed(3)}" height="${(h + 0.3).toFixed(3)}" rx="0.25"/>`
        );
      }

      // 2. Highlight selected component bbox, pads, and Pin 1 indicator
      if (isSel) {
        const pad = 0.35;
        hlHtml.push(
          `<rect class="comp-hl-box${isFocus ? ' pulse' : ''}" x="${(x1 - pad).toFixed(3)}" y="${(y1 - pad).toFixed(3)}" ` +
          `width="${(w + pad * 2).toFixed(3)}" height="${(h + pad * 2).toFixed(3)}" rx="0.35"/>`
        );
        if (c.padsSvg) {
          hlHtml.push(`<g class="comp-hl-pads">${c.padsSvg}</g>`);
        }
        if (state.opts.pin1 && c.pin1) {
          const r = Math.min(Math.max(Math.min(w, h) * 0.12, 0.22), 0.55);
          hlHtml.push(`<circle class="comp-pin1" cx="${c.pin1[0]}" cy="${c.pin1[1]}" r="${r.toFixed(3)}"/>`);
        }
      }

      // 3. Enhanced ref label (kept upright and unmirrored for readability)
      if (state.opts.refOverlay || isSel) {
        const baseSize = Math.min(Math.max(Math.min(w, h) * 0.42, 0.75), 2.4);
        const fontSize = isSel ? Math.max(baseSize, 1.3) : baseSize;
        const tf = [];
        tf.push(`translate(${c.cx} ${c.cy})`);
        if (mirrored) tf.push('scale(-1 1)');
        if (invRot) tf.push(`rotate(${invRot})`);
        const cls = 'comp-ref-label' + (isSel ? ' is-hl' : (isDone ? ' is-done' : ''));
        refHtml.push(
          `<text class="${cls}" font-size="${fontSize.toFixed(2)}" transform="${tf.join(' ')}">${escapeHtml(c.ref)}</text>`
        );
      }
    });

    this.doneGroup.innerHTML = doneHtml.join('');
    this.hlGroup.innerHTML = hlHtml.join('');
    this.refGroup.innerHTML = refHtml.join('');
  }

  bindEvents() {
    this.container.addEventListener('wheel', ev => {
      ev.preventDefault();
      const rect = this.container.getBoundingClientRect();
      const mx = ev.clientX - rect.left;
      const my = ev.clientY - rect.top;
      const factor = ev.deltaY < 0 ? 1.18 : 1 / 1.18;
      const newScale = Math.min(Math.max(this.scale * factor, 0.2), 120);
      const ratio = newScale / this.scale;
      this.tx = mx - (mx - this.tx) * ratio;
      this.ty = my - (my - this.ty) * ratio;
      this.scale = newScale;
      this.applyTransform();
    }, { passive: false });

    this.container.addEventListener('mousedown', ev => {
      if (ev.button !== 0 && ev.button !== 1) return;
      this.isPanning = true;
      this.moved = false;
      this.startX = ev.clientX;
      this.startY = ev.clientY;
      this.origTx = this.tx;
      this.origTy = this.ty;
      this.container.classList.add('panning');
    });

    this._onWindowMove = ev => {
      if (!this.isPanning) return;
      const dx = ev.clientX - this.startX;
      const dy = ev.clientY - this.startY;
      if (Math.abs(dx) > 3 || Math.abs(dy) > 3) this.moved = true;
      this.tx = this.origTx + dx;
      this.ty = this.origTy + dy;
      this.applyTransform();
    };

    this._onWindowUp = () => {
      if (!this.isPanning) return;
      this.isPanning = false;
      this.container.classList.remove('panning');
    };

    window.addEventListener('mousemove', this._onWindowMove);
    window.addEventListener('mouseup', this._onWindowUp);

    // Hover, click, and context-menu handlers on component hit areas
    this.svg.addEventListener('mouseover', ev => {
      const hit = ev.target.closest('.comp-hit');
      if (hit) {
        const c = compById.get(parseInt(hit.dataset.cid, 10));
        if (c) updateStatusForComp(c);
      }
    });

    this.svg.addEventListener('click', ev => {
      if (this.moved) return;
      const hit = ev.target.closest('.comp-hit');
      if (hit) {
        const cid = parseInt(hit.dataset.cid, 10);
        if (ev.shiftKey) toggleSingleSoldered(cid);
        else selectSingleComponent(cid, null, false);
      }
    });

    this.svg.addEventListener('contextmenu', ev => {
      const hit = ev.target.closest('.comp-hit');
      if (hit) {
        ev.preventDefault();
        const cid = parseInt(hit.dataset.cid, 10);
        toggleSingleSoldered(cid);
      }
    });

    this.svg.addEventListener('dblclick', ev => {
      if (!ev.target.closest('.comp-hit')) {
        this.fitToViewport();
      }
    });
  }

  destroy() {
    if (this._onWindowMove) window.removeEventListener('mousemove', this._onWindowMove);
    if (this._onWindowUp) window.removeEventListener('mouseup', this._onWindowUp);
  }
}

function rebuildViewports() {
  viewportControllers.forEach(vp => vp.destroy());
  const wrap = document.getElementById('viewports');
  wrap.innerHTML = '';
  viewportControllers = [];
  const sides = state.sideMode === 'FB' ? ['F', 'B'] : [state.sideMode];
  sides.forEach(side => {
    const div = document.createElement('div');
    div.className = 'viewport';
    wrap.appendChild(div);
    viewportControllers.push(new ViewportController(div, side));
  });
  document.querySelectorAll('#sideGroup .btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.side === state.sideMode);
  });
}

function updateViewportLabels() {
  viewportControllers.forEach(vp => vp.updateLabel());
}

function refreshBoardOverlays() {
  viewportControllers.forEach(vp => vp.renderOverlays());
}

function panToComponents(comps, zoomToFit) {
  if (!comps || comps.length === 0) return;
  viewportControllers.forEach(vp => {
    const matching = comps.filter(c => c.side === vp.viewSide);
    if (matching.length === 0) return;
    const xMin = Math.min(...matching.map(c => c.bbox[0]));
    const yMin = Math.min(...matching.map(c => c.bbox[1]));
    const xMax = Math.max(...matching.map(c => c.bbox[2]));
    const yMax = Math.max(...matching.map(c => c.bbox[3]));
    vp.panToBbox(xMin, yMin, xMax, yMax, zoomToFit);
  });
}

function setSideMode(mode) {
  state.sideMode = mode;
  rebuildViewports();
}

function setLayout(layout) {
  state.layout = layout;
  const main = document.getElementById('mainContainer');
  main.classList.remove('layout-bom', 'layout-pcb');
  if (layout === 'bom') main.classList.add('layout-bom');
  else if (layout === 'pcb') main.classList.add('layout-pcb');
  document.querySelectorAll('#layoutGroup .btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.layout === layout);
  });
  setTimeout(() => viewportControllers.forEach(vp => vp.fitToViewport()), 30);
}

function syncOptionCheckboxes() {
  document.getElementById('optCopper').checked = state.opts.copper;
  document.getElementById('optPads').checked = state.opts.pads;
  document.getElementById('optSilk').checked = state.opts.silk;
  document.getElementById('optOrigText').checked = state.opts.origText;
  document.getElementById('optOpposite').checked = state.opts.opposite;
  document.getElementById('optRefOverlay').checked = state.opts.refOverlay;
  document.getElementById('optPin1').checked = state.opts.pin1;
  document.getElementById('optDoneOverlay').checked = state.opts.doneOverlay;
  document.getElementById('optFlipBack').checked = state.opts.flipBack;
  document.getElementById('optAutoPan').checked = state.opts.autoPan;
}

function bindUI() {
  // Top toolbar buttons
  document.querySelectorAll('#sideGroup .btn').forEach(btn => {
    btn.addEventListener('click', () => setSideMode(btn.dataset.side));
  });
  document.querySelectorAll('#layoutGroup .btn').forEach(btn => {
    btn.addEventListener('click', () => setLayout(btn.dataset.layout));
  });
  document.getElementById('btnRotCCW').addEventListener('click', () => {
    state.rotation = (state.rotation + 270) % 360;
    viewportControllers.forEach(vp => { vp.applyOrientation(); vp.renderOverlays(); vp.fitToViewport(); });
  });
  document.getElementById('btnRotCW').addEventListener('click', () => {
    state.rotation = (state.rotation + 90) % 360;
    viewportControllers.forEach(vp => { vp.applyOrientation(); vp.renderOverlays(); vp.fitToViewport(); });
  });
  document.getElementById('btnResetView').addEventListener('click', () => {
    viewportControllers.forEach(vp => vp.fitToViewport());
  });
  document.getElementById('btnTheme').addEventListener('click', () => {
    state.theme = state.theme === 'dark' ? 'light' : 'dark';
    applyTheme();
    saveState();
  });

  // Layer options dropdown
  const dd = document.getElementById('layerDropdown');
  document.getElementById('btnLayers').addEventListener('click', ev => {
    ev.stopPropagation();
    dd.classList.toggle('open');
  });
  document.addEventListener('click', ev => {
    if (!dd.contains(ev.target)) dd.classList.remove('open');
  });

  const optBindings = [
    ['optCopper', 'copper', 'layers'],
    ['optPads', 'pads', 'layers'],
    ['optSilk', 'silk', 'layers'],
    ['optOrigText', 'origText', 'layers'],
    ['optOpposite', 'opposite', 'layers'],
    ['optRefOverlay', 'refOverlay', 'overlays'],
    ['optPin1', 'pin1', 'overlays'],
    ['optDoneOverlay', 'doneOverlay', 'overlays'],
    ['optFlipBack', 'flipBack', 'orient'],
    ['optAutoPan', 'autoPan', 'none']
  ];
  optBindings.forEach(([elId, key, action]) => {
    document.getElementById(elId).addEventListener('change', ev => {
      state.opts[key] = ev.target.checked;
      saveState();
      if (action === 'layers') {
        viewportControllers.forEach(vp => vp.applyLayerVisibility());
      } else if (action === 'orient') {
        viewportControllers.forEach(vp => {
          vp.updateLabel();
          vp.applyOrientation();
          vp.renderOverlays();
        });
      } else if (action === 'overlays') {
        refreshBoardOverlays();
      }
    });
  });

  document.getElementById('btnResetProgress').addEventListener('click', () => {
    if (confirm(t('confirmReset'))) {
      state.soldered.clear();
      saveState();
      updateProgress();
      renderBomTable();
      refreshBoardOverlays();
    }
  });

  // Help modal
  const modal = document.getElementById('helpModal');
  document.getElementById('btnHelp').addEventListener('click', () => modal.classList.add('open'));
  document.getElementById('btnCloseHelp').addEventListener('click', () => modal.classList.remove('open'));
  modal.addEventListener('click', ev => { if (ev.target === modal) modal.classList.remove('open'); });

  // Search and filter controls
  const searchInput = document.getElementById('searchInput');
  const searchClear = document.getElementById('searchClear');
  searchInput.addEventListener('input', () => {
    state.search = searchInput.value;
    searchClear.classList.toggle('show', !!state.search);
    renderBomTable();
  });
  searchClear.addEventListener('click', () => {
    state.search = '';
    searchInput.value = '';
    searchClear.classList.remove('show');
    renderBomTable();
    searchInput.focus();
  });

  document.getElementById('btnGroupMode').addEventListener('click', () => {
    state.grouped = !state.grouped;
    document.getElementById('btnGroupMode').textContent = state.grouped ? t('groupOn') : t('groupOff');
    renderBomTable();
  });

  document.querySelectorAll('#filterPills .pill').forEach(pill => {
    pill.addEventListener('click', () => {
      state.filter = pill.dataset.filter;
      document.querySelectorAll('#filterPills .pill').forEach(p => p.classList.toggle('active', p === pill));
      renderBomTable();
    });
  });

  document.getElementById('chkShowDnp').addEventListener('change', ev => {
    state.showDnp = ev.target.checked;
    renderBomTable();
  });

  // Table header sorting
  document.querySelectorAll('table.bom-table th[data-sort]').forEach(th => {
    th.addEventListener('click', () => {
      const col = th.getAttribute('data-sort');
      if (state.sortCol === col) state.sortDir = -state.sortDir;
      else { state.sortCol = col; state.sortDir = 1; }
      renderBomTable();
    });
  });

  // Toggle all currently visible rows
  document.getElementById('chkAllVisible').addEventListener('click', ev => {
    const checked = ev.target.checked;
    currentRows.forEach(r => {
      r.comps.forEach(c => {
        if (checked) state.soldered.add(c.id);
        else state.soldered.delete(c.id);
      });
    });
    saveState();
    updateProgress();
    renderBomTable();
    refreshBoardOverlays();
  });

  // Resizable split pane divider
  const resizer = document.getElementById('resizer');
  const bomPane = document.getElementById('bomPane');
  let resizing = false;
  resizer.addEventListener('mousedown', () => { resizing = true; resizer.classList.add('dragging'); });
  window.addEventListener('mousemove', ev => {
    if (!resizing) return;
    const w = Math.min(Math.max(ev.clientX, 260), window.innerWidth - 240);
    bomPane.style.width = w + 'px';
  });
  window.addEventListener('mouseup', () => {
    if (!resizing) return;
    resizing = false;
    resizer.classList.remove('dragging');
    viewportControllers.forEach(vp => vp.fitToViewport());
  });

  window.addEventListener('resize', () => {
    viewportControllers.forEach(vp => vp.fitToViewport());
  });

  // Global keyboard shortcuts
  document.addEventListener('keydown', ev => {
    const activeTag = document.activeElement ? document.activeElement.tagName : '';
    if (activeTag === 'INPUT' || activeTag === 'TEXTAREA') {
      if (ev.key === 'Escape') {
        searchInput.blur();
        if (state.search) {
          state.search = '';
          searchInput.value = '';
          searchClear.classList.remove('show');
          renderBomTable();
        }
      }
      return;
    }

    if (ev.key === '/') {
      ev.preventDefault();
      searchInput.focus();
    } else if (ev.key === 'Escape') {
      modal.classList.remove('open');
      state.selectedRowKey = null;
      state.selectedCompIds.clear();
      state.focusedCompId = null;
      renderBomTable();
      refreshBoardOverlays();
      updateStatusForComp(null);
    } else if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      if (currentRows.length === 0) return;
      ev.preventDefault();
      const idx = currentRows.findIndex(r => r.key === state.selectedRowKey);
      let nextIdx = idx === -1 ? 0 : idx + (ev.key === 'ArrowDown' ? 1 : -1);
      nextIdx = Math.max(0, Math.min(currentRows.length - 1, nextIdx));
      const row = currentRows[nextIdx];
      selectRow(row, true, false);
      const tr = document.querySelector(`tr[data-row-key="${CSS.escape(row.key)}"]`);
      scrollRowIntoView(tr, null);
    } else if (ev.key === ' ') {
      if (!state.selectedRowKey) return;
      ev.preventDefault();
      const row = currentRows.find(r => r.key === state.selectedRowKey);
      if (!row) return;
      const doneCnt = row.comps.filter(c => state.soldered.has(c.id)).length;
      const markDone = doneCnt < row.comps.length;
      row.comps.forEach(c => {
        if (markDone) state.soldered.add(c.id);
        else state.soldered.delete(c.id);
      });
      saveState();
      updateProgress();
      renderBomTable();
      refreshBoardOverlays();
    } else if (ev.key === 'f' || ev.key === 'F') {
      setSideMode('F');
    } else if (ev.key === 'b' || ev.key === 'B') {
      setSideMode('B');
    } else if (ev.key === 'd' || ev.key === 'D') {
      setSideMode('FB');
    } else if (ev.key === 'r' || ev.key === 'R') {
      viewportControllers.forEach(vp => vp.fitToViewport());
    } else if (ev.key === '[') {
      document.getElementById('btnRotCCW').click();
    } else if (ev.key === ']') {
      document.getElementById('btnRotCW').click();
    } else if (ev.key === '?') {
      modal.classList.toggle('open');
    }
  });
}

// Entry point
(function init() {
  loadSavedState();
  document.getElementById('boardTitle').textContent = BOARD_DATA.title;
  document.getElementById('boardMeta').textContent =
    `${BOARD_DATA.boardW} × ${BOARD_DATA.boardH} mm · ${BOARD_DATA.components.length} pcs`;

  // Default to back side if only back-side components exist; otherwise front side
  const hasF = BOARD_DATA.components.some(c => c.side === 'F');
  const hasB = BOARD_DATA.components.some(c => c.side === 'B');
  if (!hasF && hasB) state.sideMode = 'B';

  syncOptionCheckboxes();
  applyTheme();
  bindUI();
  updateProgress();
  renderBomTable();
  setLayout('split');
  rebuildViewports();
})();
</script>
</body>
</html>
'''
