#!/usr/bin/env python3
# -*- coding:utf-8 -*-
# JLCPCB SMT 导出功能测试：焊盘中心计算、BOM与CPL列格式、封装过滤、信息合法性校验
import os, sys, tempfile, shutil, unittest, csv
import builtins

testDir = os.path.dirname(__file__)
appDir = os.path.abspath(os.path.join(testDir, '..'))
if appDir not in sys.path:
    sys.path.insert(0, appDir)

builtins.__dict__['_'] = lambda x: x

from sprint_struct.sprint_element import LAYER_C1, LAYER_C2, LAYER_S1
from sprint_struct.sprint_textio import SprintTextIO
from sprint_struct.sprint_component import SprintComponent
from sprint_struct.sprint_pad import SprintPad
from sprint_struct.sprint_circle import SprintCircle
from conversion.sprint_to_jlcpcb import JlcpcbGenerator, naturalKey

class TestJlcpcbExport(unittest.TestCase):
    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix='sprintfont_jlcpcb_test_')

    def tearDown(self):
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    #测试：naturalKey自然排序
    def testNaturalKey(self):
        items = ['R10', 'R1', 'R2', 'R20', 'R3', 'C1', 'C10', 'C2']
        sortedItems = sorted(items, key=naturalKey)
        self.assertEqual(sortedItems, ['C1', 'C2', 'C10', 'R1', 'R2', 'R3', 'R10', 'R20'])

    #测试：centroid(mode='copper')为默认模式，与Sprint-Layout原生Center Copper完全一致；mode='all'为Center Copper+Silk
    def testCentroidCopperVsAll(self):
        comp = SprintComponent()
        comp.idText.text = 'R1'
        comp.package = '0805'

        #放置两个关于X=10对称的SMD焊盘：X=8与X=12，宽度2
        pad1 = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        pad1.pos = (8.0, 20.0)
        pad1.sizeX, pad1.sizeY = 2.0, 1.0
        comp.add(pad1)

        pad2 = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        pad2.pos = (12.0, 20.0)
        pad2.sizeX, pad2.sizeY = 2.0, 1.0
        comp.add(pad2)

        #添加一个极不对称的1脚丝印圆点：位于 X=2.0 (偏左 8mm)
        pin1Dot = SprintCircle(layerIdx=LAYER_S1)
        pin1Dot.center = (2.0, 20.0)
        pin1Dot.radius = 0.5
        comp.add(pin1Dot)

        #默认模式为 'copper'，严格以焊盘外框为准，中心精确保持在 X=10.0, Y=20.0，不被非对称丝印拉偏
        centerDefault = comp.centroid()
        centerCopper = comp.centroid(mode='copper')
        self.assertEqual(centerDefault, centerCopper)
        self.assertAlmostEqual(centerDefault[0], 10.0, places=3)
        self.assertAlmostEqual(centerDefault[1], 20.0, places=3)

        #mode='all' 则将丝印圆点计入，中心会被拉偏
        centerAll = comp.centroid(mode='all')
        self.assertNotEqual(centerAll[0], 10.0)

    #测试：EASYEDA导入的C27438排母(Pin 1为1.5748mm方焊盘，Pin 2~8为1.7mm圆焊盘)，
    #sprintFont导出的CPL坐标必须与Sprint-Layout原生导出的(28.3543, 75.1065)完全1:1吻合
    def testCentroidC27438ExactMatch(self):
        from sprint_struct.sprint_track import SprintTrack
        textIo = SprintTextIO(100.0, 100.0)
        comp = SprintComponent()
        comp.idText.text = 'H1'
        comp.comment = 'C27438'
        comp.package = 'HDR-TH_8P-P2.54-V-F'

        #丝印外框 (TRACK)
        body = SprintTrack(layerIdx=LAYER_S1, width=0.254)
        body.addPoint(17.9229, 23.6936)
        body.addPoint(38.7230, 23.6936)
        body.addPoint(38.7230, 26.0936)
        body.addPoint(17.9229, 26.0936)
        body.addPoint(17.9229, 23.6936)
        comp.add(body)

        #丝印定位线
        pin1Line = SprintTrack(layerIdx=LAYER_S1, width=0.254)
        pin1Line.addPoint(20.7029, 23.7505)
        pin1Line.addPoint(20.7029, 26.0365)
        comp.add(pin1Line)

        #Pin 1: 方焊盘，size=1.5748mm (62mil)
        pad1 = SprintPad(padType='PAD', layerIdx=LAYER_C1)
        pad1.pos = (19.4329, 24.8935)
        pad1.size = 1.5748
        pad1.drill = 1.1
        pad1.form = 3 # PAD_FORM_SQUARE
        pad1.via = True
        comp.add(pad1)

        #Pin 2~8: 圆焊盘，size=1.7000mm (67mil)
        for px in [21.9729, 24.5129, 27.0529, 29.5930, 32.1330, 34.6730, 37.2130]:
            pad = SprintPad(padType='PAD', layerIdx=LAYER_C1)
            pad.pos = (px, 24.8935)
            pad.size = 1.7
            pad.drill = 1.1
            pad.form = 1 # PAD_FORM_ROUND
            pad.via = True
            comp.add(pad)

        textIo.add(comp)

        #验证：默认centroid(mode='copper')取焊盘包围盒中心
        #padXMin = 19.4329 - 1.5748/2 = 18.6455
        #padXMax = 37.2130 + 1.7/2 = 38.0630
        #cx = (18.6455 + 38.0630) / 2 = 28.35425
        #cy = 24.8935
        cx, cy = comp.centroid()
        self.assertAlmostEqual(cx, 28.35425, places=4)
        self.assertAlmostEqual(cy, 24.8935, places=4)

        #验证 CPL 导出与 Sprint-Layout 实际导出完全一致：Mid X = 28.3543, Mid Y = 75.1065
        gen = JlcpcbGenerator(textIo, pcbHeight=100.0, mirrorY=True)
        headers, rows = gen.buildCplData()
        self.assertEqual(len(rows), 1)
        des, midX, midY, layer, rot = rows[0]
        self.assertEqual(des, 'H1')
        self.assertEqual(midX, 28.3543)
        self.assertEqual(midY, 75.1065)

    #测试：C27438排母在Sprint-Layout中旋转345度后，sprintFont导出的CPL坐标必须与Sprint-Layout原生导出的(29.4548, 76.4563)完全1:1精确一致
    def testCentroidC27438RealBoard345(self):
        #回归测试：真实345°板图(用户2026-11-13实验，与backup_20261113_124055.txt一致)。
        #图元为Sprint-Layout旋转后的世界坐标，每个焊盘带ROTATION=1500(图元语义顺时针15°)，
        #BEGIN_COMPONENT带ROTATION=345(贴片机语义)。
        #sprintFont输出 = 焊盘AABB刚体旋转值 (34.7032, 21.0916) Text-IO。
        #注：Sprint-Layout对该板(插入后用旋转操作转345°、未在属性框确认)导出(34.5348, 21.0038)，
        #其十字未随旋转重算、相对本体漂移0.19mm，属SL旋转操作特性而非sprintFont偏差；
        #用户在属性框修改/确认Rotation后SL即重算为刚体值(0/45/90实测已1:1验证)。
        from sprint_struct.sprint_track import SprintTrack
        textIo = SprintTextIO(100.0, 100.0)
        comp = SprintComponent()
        comp.idText.text = 'H1'
        comp.comment = 'C27438'
        comp.package = 'HDR-TH_8P-P2.54-V-F'
        comp.pickRotation = 345

        pin1Line = SprintTrack(layerIdx=LAYER_S1, width=0.254)
        pin1Line.addPoint(27.6084, 18.0072)
        pin1Line.addPoint(27.0167, 20.2153)
        comp.add(pin1Line)

        body = SprintTrack(layerIdx=LAYER_S1, width=0.254)
        body.addPoint(24.9379, 17.2328)
        body.addPoint(45.0292, 22.6162)
        body.addPoint(44.4080, 24.9344)
        body.addPoint(24.3167, 19.5510)
        body.addPoint(24.9379, 17.2328)
        comp.add(body)

        for px, py in [(43.2601, 23.3844), (40.8067, 22.7270), (38.3532, 22.0696), (35.8998, 21.4122),
                       (33.4462, 20.7548), (30.9928, 20.0974), (28.5393, 19.4400)]:
            pad = SprintPad(padType='PAD', layerIdx=LAYER_C1)
            pad.pos = (px, py)
            pad.size = 1.7
            pad.drill = 1.1
            pad.form = 1
            pad.via = True
            pad.rotation = 15
            comp.add(pad)

        pad1 = SprintPad(padType='PAD', layerIdx=LAYER_C1)
        pad1.pos = (26.0858, 18.7826)
        pad1.size = 1.5748
        pad1.drill = 1.1
        pad1.form = 3
        pad1.via = True
        pad1.rotation = 15
        comp.add(pad1)

        textIo.add(comp)

        #实测来自345.txt: 用户导入C27438后点旋转1次(345°)，SL原生导出CPL坐标为 (34.5348, 78.9962)
        #通过逆向layout60.exe 0x63bd2c确认SL实际算法：
        #rem = Round(pickRotation) % 90，焊盘绕原点逆旋rem求AABB中心后再正旋rem。
        #sprintFont严格对齐SL 0x63bd2c逻辑，输出坐标与SL 1:1一致。
        self.assertEqual(comp.figRotation(), 15)
        cx, cy = comp.centroid(mode='copper')
        self.assertAlmostEqual(cx, 34.5348, places=3)
        self.assertAlmostEqual(cy, 21.0037, places=3)

        gen = JlcpcbGenerator(textIo, pcbHeight=100.0, mirrorY=True)
        headers, rows = gen.buildCplData()
        self.assertEqual(len(rows), 1)
        des, midX, midY, layer, rot = rows[0]
        self.assertEqual(des, 'H1')
        self.assertEqual(midX, 34.5348)
        self.assertAlmostEqual(midY, 78.9962, places=3)
        self.assertEqual(rot, 345.0)

    #测试：C27438在0°/45°/90°/345°姿态下，sprintFont对齐SL 0x63bd2c算法
    #与Sprint-Layout原生导出1:1吻合(四组实测数据回归)。
    def testCentroidC27438AllAnglesMatchSprintLayout(self):
        from sprint_struct.sprint_track import SprintTrack
        from utils.comm_utils import pointAfterRotated

        #未旋转封装原始图元(EasyEDA导入坐标平移到板上,平移量=(6.35, -3.81),即(5,-3)x1.27网格)
        dx0, dy0 = 6.35, -3.81

        def buildComp():
            comp = SprintComponent()
            comp.idText.text = 'H1'
            comp.package = 'HDR-TH_8P-P2.54-V-F'
            body = SprintTrack(layerIdx=LAYER_S1, width=0.254)
            for px, py in [(17.9229, 23.6936), (38.7230, 23.6936), (38.7230, 26.0936),
                           (17.9229, 26.0936), (17.9229, 23.6936)]:
                body.addPoint(px + dx0, py + dy0)
            comp.add(body)
            pin1Line = SprintTrack(layerIdx=LAYER_S1, width=0.254)
            pin1Line.addPoint(20.7029 + dx0, 23.7505 + dy0)
            pin1Line.addPoint(20.7029 + dx0, 26.0365 + dy0)
            comp.add(pin1Line)
            pad1 = SprintPad(padType='PAD', layerIdx=LAYER_C1)
            pad1.pos = (19.4329 + dx0, 24.8935 + dy0)
            pad1.size = 1.5748
            pad1.drill = 1.1
            pad1.form = 3
            pad1.via = True
            comp.add(pad1)
            for px in [21.9729, 24.5129, 27.0529, 29.5930, 32.1330, 34.6730, 37.2130]:
                pad = SprintPad(padType='PAD', layerIdx=LAYER_C1)
                pad.pos = (px + dx0, 24.8935 + dy0)
                pad.size = 1.7
                pad.drill = 1.1
                pad.form = 1
                pad.via = True
                comp.add(pad)
            return comp

        #Sprint-Layout 6.0实测(CPL坐标):
        slExpected = {
            0: (34.7043, 78.9165),
            45: (34.6950, 78.9386),
            90: (34.6729, 78.9478),
            345: (34.5348, 78.9962)
        }

        for rotation, expected in slExpected.items():
            comp = buildComp()
            figAngle = (360 - rotation) % 360 #贴片语义→图元语义
            if figAngle:
                #SL改Rotation时图元绕"全图元外框中心"(mode='all' centroid)旋转(由三组实测十字反解确认)
                ccx, ccy = comp.centroid(mode='all')
                comp.rotateBy(figAngle, ccx, ccy)
            comp.pickRotation = rotation
            for p in comp.getPads():
                p.rotation = figAngle #SL导出Text-IO时焊盘带图元语义ROTATION

            cx, cy = comp.centroid(mode='copper')
            self.assertAlmostEqual(round(cx, 4), expected[0], places=3,
                                   msg='rotation=%d MidX' % rotation)
            self.assertAlmostEqual(round(100.0 - cy, 4), expected[1], places=3,
                                   msg='rotation=%d MidY' % rotation)

    #测试：SMD器件 C52989064 (TDSON-8非对称SMD焊盘)在旋转15°时，sprintFont导出的CPL坐标与Sprint-Layout原生导出的(32.0767, 74.9088)完全吻合
    def testCentroidC52989064SmdRotated15(self):
        textIo = SprintTextIO(100.0, 100.0)
        comp = SprintComponent()
        comp.idText.text = 'U1'
        comp.comment = 'C52989064'
        comp.package = 'TDSON-8_L5.9-W5.2-P1.27-BL-1'
        comp.pickRotation = 15

        #来自 test.lay6 实测数据 (旋转15°后):
        padsData = [
            (31.8712, 24.2758, 4.4099, 4.5499, 345.0),
            (34.6300, 27.2116, 0.5000, 0.9000, 345.0),
            (33.4032, 27.5404, 0.5000, 0.9000, 345.0),
            (32.1765, 27.8691, 0.5000, 0.9000, 345.0),
            (30.9498, 28.1977, 0.5000, 0.9000, 345.0),
        ]
        for px, py, sx, sy, rot in padsData:
            p = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
            p.pos = (px, py)
            p.sizeX, p.sizeY = sx, sy
            p.rotation = rot
            comp.add(p)

        textIo.add(comp)
        cx, cy = comp.centroid(mode='copper')
        self.assertAlmostEqual(cx, 32.0767, places=3)
        self.assertAlmostEqual(100.0 - cy, 74.9088, places=3)

        gen = JlcpcbGenerator(textIo, pcbHeight=100.0, mirrorY=True)
        headers, rows = gen.buildCplData()
        self.assertEqual(len(rows), 1)
        des, midX, midY, layer, rot = rows[0]
        self.assertEqual(des, 'U1')
        self.assertAlmostEqual(midX, 32.0767, places=3)
        self.assertAlmostEqual(midY, 74.9088, places=3)
        self.assertEqual(rot, 15.0)

    #测试：继电器等器件在 mode='copper'、mode='all' 与 mode='silk' 模式下的中心点差异
    def testCentroidRelayModes(self):
        from sprint_struct.sprint_track import SprintTrack

        comp = SprintComponent()
        comp.idText.text = 'K1'
        comp.package = 'RELAY-TH_G6B'

        #继电器本体丝印外框：20mm x 10mm 矩形，中心在 (50.0, 80.0)
        cx, cy = 50.0, 80.0
        halfL, halfW = 10.0, 5.0
        body = SprintTrack(layerIdx=LAYER_S1, width=0.15)
        body.addPoint(cx - halfL, cy - halfW)
        body.addPoint(cx + halfL, cy - halfW)
        body.addPoint(cx + halfL, cy + halfW)
        body.addPoint(cx - halfL, cy + halfW)
        body.addPoint(cx - halfL, cy - halfW)
        comp.add(body)

        #添加4个非对称通孔引脚：偏向左侧 (X在 44~48 之间)
        pinOffsets = [(-6.0, -2.0), (-6.0, 2.0), (-2.0, -2.0), (-2.0, 2.0)]
        for ox, oy in pinOffsets:
            p = SprintPad(padType='PAD', layerIdx=LAYER_C1)
            p.pos = (cx + ox, cy + oy)
            p.size = 1.6
            p.drill = 1.0
            comp.add(p)

        #mode='copper' 以引脚外框为准：X范围 [50-6-0.8, 50-2+0.8] = [43.2, 48.8] -> 中心 46.0
        cCopper = comp.centroid(mode='copper')
        self.assertAlmostEqual(cCopper[0], 46.0, places=3)
        self.assertAlmostEqual(cCopper[1], 80.0, places=3)

        #mode='silk' 仅以丝印外框为准：中心为 50.0, 80.0
        cSilk = comp.centroid(mode='silk')
        self.assertAlmostEqual(cSilk[0], 50.0, places=3)
        self.assertAlmostEqual(cSilk[1], 80.0, places=3)

        #mode='all' 综合丝印与焊盘：X范围 [43.2, 60.075] -> 中心约 51.6
        cAll = comp.centroid(mode='all')
        self.assertNotEqual(cAll[0], 46.0)

    #测试：SprintTrack/Circle/Polygon外框必须为半线宽(width/2)，避免C27438等器件中心产生W/4偏移
    def testTrackBboxHalfWidth(self):
        from sprint_struct.sprint_track import SprintTrack
        from sprint_struct.sprint_circle import SprintCircle
        from sprint_struct.sprint_polygon import SprintPolygon

        #线宽0.1256mm的导线，外框扩展量严格为 halfWidth = 0.0628mm
        track = SprintTrack(layerIdx=LAYER_S1, width=0.1256)
        track.addPoint(10.0, 20.0)
        track.addPoint(10.0, 30.0)
        track.updateSelfBbox()
        self.assertAlmostEqual(track.xMin, 10.0 - 0.0628, places=4)
        self.assertAlmostEqual(track.xMax, 10.0 + 0.0628, places=4)

        #半径5mm，线宽0.2mm的圆弧，外框扩展量严格为 radius + width/2 = 5.1mm
        circle = SprintCircle(layerIdx=LAYER_S1)
        circle.center = (10.0, 20.0)
        circle.radius = 5.0
        circle.width = 0.2
        circle.updateSelfBbox()
        self.assertAlmostEqual(circle.xMin, 4.9, places=4)
        self.assertAlmostEqual(circle.xMax, 15.1, places=4)

        #一侧为丝印线(x=32.0, w=0.1256)，另一侧为焊盘(x=34.0, size=1.6)的复合器件，
        #在 mode='all' 下：xMin=31.9372, xMax=34.8 -> center=33.3686 (消除0.0314mm偏差)
        comp = SprintComponent()
        comp.idText.text = 'J1'
        comp.package = 'HDR-TH_8P'
        comp.add(track)
        pad = SprintPad(padType='PAD', layerIdx=LAYER_C1)
        pad.pos = (34.0, 25.0)
        pad.size = 1.6
        comp.add(pad)
        cxAll, _ = comp.centroid(mode='all')
        self.assertAlmostEqual(cxAll, ( (10.0 - 0.0628) + (34.0 + 0.8) ) / 2, places=4)

    #测试：BOM数据分组、4列标准格式（无Quantity列）、LCSC料号自动提取
    def testBomGroupingAndLcscExtraction(self):
        textIo = SprintTextIO(100.0, 80.0)

        #创建3个同型号阻容：R10, R1, R2，comment包含LCSC编号
        for des in ('R10', 'R1', 'R2'):
            c = SprintComponent()
            c.idText.text = des
            c.valueText.text = '10k'
            c.package = '0603'
            c.comment = 'C25804'
            p = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
            p.pos = (10, 10)
            p.sizeX, p.sizeY = 1.0, 1.0
            c.add(p)
            textIo.add(c)

        #创建另一个器件：comment中含有型号和LCSC号
        d1 = SprintComponent()
        d1.idText.text = 'D1'
        d1.valueText.text = ''
        d1.comment = '1N4148 C12345'
        d1.package = 'SOD-123'
        p = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p.pos = (20, 20)
        p.sizeX, p.sizeY = 1.0, 1.0
        d1.add(p)
        textIo.add(d1)

        #创建value为空且comment仅为LCSC料号的器件：第一列Comment应保持为空字符串，CSV行以逗号起始
        u2 = SprintComponent()
        u2.idText.text = 'U2'
        u2.valueText.text = ''
        u2.comment = 'C99999'
        u2.package = 'SOIC-8'
        p2 = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p2.pos = (30, 30)
        u2.add(p2)
        textIo.add(u2)

        gen = JlcpcbGenerator(textIo, pcbHeight=80.0)
        headers, rows = gen.buildBomData()

        #嘉立创规范标准4列: Comment, Designator, Footprint, LCSC Part # (无Quantity列)
        self.assertEqual(headers, ['Comment', 'Designator', 'Footprint', 'LCSC Part #'])
        self.assertEqual(len(rows), 3)

        #检查第一组：1N4148
        rD1 = next(r for r in rows if 'D1' in r[1])
        self.assertEqual(rD1[0], '1N4148')
        self.assertEqual(rD1[1], 'D1')
        self.assertEqual(rD1[2], 'SOD-123')
        self.assertEqual(rD1[3], 'C12345')

        #检查第二组：10k，位号自然排序为 R1, R2, R10
        rR = next(r for r in rows if 'R1' in r[1])
        self.assertEqual(rR[0], '10k')
        self.assertEqual(rR[1], 'R1, R2, R10')
        self.assertEqual(rR[2], '0603')
        self.assertEqual(rR[3], 'C25804')

        #检查第三组：value为空，Comment列为空字符串
        rU2 = next(r for r in rows if 'U2' in r[1])
        self.assertEqual(rU2[0], '')
        self.assertEqual(rU2[1], 'U2')
        self.assertEqual(rU2[2], 'SOIC-8')
        self.assertEqual(rU2[3], 'C99999')

    #测试：CPL列顺序按嘉立创推荐 (Designator, Mid X, Mid Y, Layer, Rotation)
    def testCplCoordinatesAndOrder(self):
        pcbH = 100.0
        textIo = SprintTextIO(100.0, pcbH)

        #顶层器件：Text-IO下 Y=20.0，翻转后 Gerber/CPL 坐标应为 100 - 20 = 80.0
        c1 = SprintComponent()
        c1.idText.text = 'U1'
        c1.package = 'SOIC-8'
        c1.pickRotation = 90.0
        p1 = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p1.pos = (30.0, 20.0)
        p1.sizeX, p1.sizeY = 1.0, 1.0
        c1.add(p1)
        textIo.add(c1)

        #底层器件：LAYER_C2，Layer应为 Bottom
        c2 = SprintComponent()
        c2.idText.text = 'R5'
        c2.package = '0805'
        p2 = SprintPad(padType='SMDPAD', layerIdx=LAYER_C2)
        p2.pos = (40.0, 30.0)
        p2.sizeX, p2.sizeY = 1.0, 1.0
        c2.add(p2)
        textIo.add(c2)

        gen = JlcpcbGenerator(textIo, pcbHeight=pcbH, mirrorY=True)
        headers, rows = gen.buildCplData()

        #嘉立创推荐列顺序: Designator, Mid X, Mid Y, Layer, Rotation
        self.assertEqual(headers, ['Designator', 'Mid X', 'Mid Y', 'Layer', 'Rotation'])
        self.assertEqual(len(rows), 2)

        rU1 = next(r for r in rows if r[0] == 'U1')
        self.assertEqual(rU1[0], 'U1')
        self.assertEqual(rU1[1], 30.0)
        self.assertEqual(rU1[2], 80.0) # 100 - 20
        self.assertEqual(rU1[3], 'Top') # Layer在前
        self.assertEqual(rU1[4], 90.0)  # Rotation在后

        rR5 = next(r for r in rows if r[0] == 'R5')
        self.assertEqual(rR5[0], 'R5')
        self.assertEqual(rR5[1], 40.0)
        self.assertEqual(rR5[2], 70.0) # 100 - 30
        self.assertEqual(rR5[3], 'Bottom')
        self.assertEqual(rR5[4], 0.0)

    #测试：未设置package的元件以及明确标记为不贴片(usePickplace=False)的元件必须被排除
    def testPackageAndPickplaceFiltering(self):
        textIo = SprintTextIO(100.0, 100.0)

        #有效SMT元件：设置了package
        c1 = SprintComponent()
        c1.idText.text = 'R1'
        c1.package = '0805'
        p1 = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p1.pos = (10, 10)
        c1.add(p1)
        textIo.add(c1)

        #未设置package的元件 (例如宏图元、螺丝孔等) -> 必须被CPL和BOM排除
        c2 = SprintComponent()
        c2.idText.text = 'H1'
        c2.package = ''
        p2 = SprintPad(padType='PAD', layerIdx=LAYER_C1)
        p2.pos = (20, 20)
        c2.add(p2)
        textIo.add(c2)

        #显式设置为不贴片的元件 (usePickplace = False) -> 必须被CPL和BOM排除
        c3 = SprintComponent()
        c3.idText.text = 'R2'
        c3.package = '0805'
        c3.usePickplace = False
        p3 = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p3.pos = (30, 30)
        c3.add(p3)
        textIo.add(c3)

        gen = JlcpcbGenerator(textIo, pcbHeight=100.0)
        self.assertEqual(len(gen.getComponents()), 1)
        self.assertEqual(gen.getComponents()[0].compName, 'R1')

        _, cplRows = gen.buildCplData()
        self.assertEqual(len(cplRows), 1)
        self.assertEqual(cplRows[0][0], 'R1')

        _, bomRows = gen.buildBomData()
        self.assertEqual(len(bomRows), 1)
        self.assertEqual(bomRows[0][1], 'R1')

    #测试：信息合法性校验致命错误 (Designator为空、重复、末尾问号)
    def testValidationErrors(self):
        # 1. Designator 为空
        textIo1 = SprintTextIO(50, 50)
        cEmpty = SprintComponent()
        cEmpty.idText.text = ''
        cEmpty.package = '0805'
        p = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p.pos = (10, 10)
        cEmpty.add(p)
        textIo1.add(cEmpty)

        gen1 = JlcpcbGenerator(textIo1, pcbHeight=50)
        errors, _ = gen1.validate()
        self.assertTrue(any('empty Designator' in e for e in errors))

        # 2. Designator 末尾为问号
        textIo2 = SprintTextIO(50, 50)
        cQ = SprintComponent()
        cQ.idText.text = 'R?'
        cQ.package = '0805'
        cQ.add(p)
        textIo2.add(cQ)

        gen2 = JlcpcbGenerator(textIo2, pcbHeight=50)
        errors, _ = gen2.validate()
        self.assertTrue(any('R?' in e for e in errors))

        # 3. Designator 重复
        textIo3 = SprintTextIO(50, 50)
        for _ in range(2):
            cDup = SprintComponent()
            cDup.idText.text = 'R1'
            cDup.package = '0805'
            cDup.add(p)
            textIo3.add(cDup)

        gen3 = JlcpcbGenerator(textIo3, pcbHeight=50)
        errors, _ = gen3.validate()
        self.assertTrue(any('Duplicate designators' in e for e in errors))

    #测试：信息合法性校验潜在输入错误警告 (同器件不同料号、漏填料号、同料号不同器件)
    def testValidationWarnings(self):
        # 1. 相同规格器件存在不同立创料号 (10k 0805: C25804 vs C17414)
        textIo = SprintTextIO(50, 50)
        p = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p.pos = (10, 10)

        r1 = SprintComponent()
        r1.idText.text = 'R1'
        r1.valueText.text = '10k'
        r1.package = '0805'
        r1.comment = 'C25804'
        r1.add(p)
        textIo.add(r1)

        r2 = SprintComponent()
        r2.idText.text = 'R2'
        r2.valueText.text = '10k'
        r2.package = '0805'
        r2.comment = 'C17414'
        r2.add(p)
        textIo.add(r2)

        gen = JlcpcbGenerator(textIo, pcbHeight=50)
        errors, warnings = gen.validate()
        self.assertEqual(len(errors), 0)
        self.assertTrue(any('different LCSC part numbers' in w for w in warnings))

        # 2. 相同规格器件部分填写了料号，部分漏填 (R1填了C25804，R3未填)
        textIo2 = SprintTextIO(50, 50)
        textIo2.add(r1)
        r3 = SprintComponent()
        r3.idText.text = 'R3'
        r3.valueText.text = '10k'
        r3.package = '0805'
        r3.comment = ''
        r3.add(p)
        textIo2.add(r3)

        gen2 = JlcpcbGenerator(textIo2, pcbHeight=50)
        errors2, warnings2 = gen2.validate()
        self.assertEqual(len(errors2), 0)
        self.assertTrue(any('inconsistent LCSC numbers' in w for w in warnings2))

        # 3. 相同立创料号赋给了不同规格器件 (C25804 既赋给 10k 0805，又赋给 100k 0805)
        textIo3 = SprintTextIO(50, 50)
        textIo3.add(r1)
        r4 = SprintComponent()
        r4.idText.text = 'R4'
        r4.valueText.text = '100k'
        r4.package = '0805'
        r4.comment = 'C25804'
        r4.add(p)
        textIo3.add(r4)

        gen3 = JlcpcbGenerator(textIo3, pcbHeight=50)
        errors3, warnings3 = gen3.validate()
        self.assertEqual(len(errors3), 0)
        self.assertTrue(any('assigned to different components' in w for w in warnings3))

    #测试：一键生成 BOM 和 CPL 文件
    def testGenerateBothFiles(self):
        textIo = SprintTextIO(50.0, 50.0)
        c = SprintComponent()
        c.idText.text = 'R1'
        c.valueText.text = '100R'
        c.package = '0805'
        p = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p.pos = (15.0, 20.0)
        p.sizeX, p.sizeY = 1.0, 1.0
        c.add(p)
        textIo.add(c)

        outBase = os.path.join(self.tmpDir, 'test_board.csv')
        gen = JlcpcbGenerator(textIo, pcbHeight=50.0, mode='both')
        err = gen.generate(outBase)
        self.assertEqual(err, '')

        bomPath = os.path.join(self.tmpDir, 'test_board_BOM.csv')
        cplPath = os.path.join(self.tmpDir, 'test_board_CPL.csv')
        self.assertTrue(os.path.isfile(bomPath))
        self.assertTrue(os.path.isfile(cplPath))

        #检查BOM内容 (4列标准格式)
        with open(bomPath, 'r', encoding='utf-8-sig') as f:
            reader = list(csv.reader(f))
            self.assertEqual(reader[0], ['Comment', 'Designator', 'Footprint', 'LCSC Part #'])
            self.assertEqual(reader[1], ['100R', 'R1', '0805', ''])

        #检查CPL内容 (Designator, Mid X, Mid Y, Layer, Rotation)
        with open(cplPath, 'r', encoding='utf-8-sig') as f:
            reader = list(csv.reader(f))
            self.assertEqual(reader[0], ['Designator', 'Mid X', 'Mid Y', 'Layer', 'Rotation'])
            self.assertEqual(reader[1], ['R1', '15', '30', 'Top', '0'])

    #测试：立创LCSC料号必须为C后跟至少3位数字(如C999)，避免误识别C1/C2等电容位号，支持首尾空格裁剪
    def testLcscExtractionMin3Digits(self):
        c = SprintComponent()
        c.idText.text = 'C1'
        c.package = '0805'

        # C1/C2/C99 应被忽略，不能当作LCSC料号
        c.comment = 'C1'
        _, _, lcsc = JlcpcbGenerator.extractPartInfo(c)
        self.assertEqual(lcsc, '')

        c.comment = 'C12'
        _, _, lcsc = JlcpcbGenerator.extractPartInfo(c)
        self.assertEqual(lcsc, '')

        c.comment = 'C99'
        _, _, lcsc = JlcpcbGenerator.extractPartInfo(c)
        self.assertEqual(lcsc, '')

        # C999 / C25804 / 带首尾空格与小写 均应正常提取
        c.comment = 'C999'
        _, _, lcsc = JlcpcbGenerator.extractPartInfo(c)
        self.assertEqual(lcsc, 'C999')

        c.comment = '  c25804  '
        _, _, lcsc = JlcpcbGenerator.extractPartInfo(c)
        self.assertEqual(lcsc, 'C25804')

        # 包含其他文本如 "10k C25804" 也能正确识别
        c.comment = '10k C25804'
        commentCol, _, lcsc = JlcpcbGenerator.extractPartInfo(c)
        self.assertEqual(lcsc, 'C25804')
        self.assertEqual(commentCol, '10k')

    #测试：存在LCSC料号时以此分离待导出元件，非导出元件(即使有贴片标记或空封装)被静默忽略；
    #待导出元件必须开启贴片(usePickplace != False)，否则校验抛致命错误
    def testLcscSeparationAndPickplaceValidation(self):
        textIo = SprintTextIO(100.0, 100.0)
        p = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p.pos = (10, 10)

        # 1. 待导出元件：有LCSC料号且贴片开启
        r1 = SprintComponent()
        r1.idText.text = 'R1'
        r1.valueText.text = '10k'
        r1.package = '0805'
        r1.comment = 'C25804'
        r1.add(p)
        textIo.add(r1)

        # 2. 非导出元件：插插件/接插件，无LCSC料号，但Sprint库默认开启了贴片(usePickplace=True)
        j1 = SprintComponent()
        j1.idText.text = 'J1'
        j1.package = 'HDR-1x4'
        j1.comment = ''
        j1.usePickplace = True
        j1.add(p)
        textIo.add(j1)

        # 3. 非导出元件：Logo/板框宏，无LCSC料号，package为空但usePickplace=True (不能报空封装错误)
        logo = SprintComponent()
        logo.idText.text = 'LOGO1'
        logo.package = ''
        logo.usePickplace = True
        logo.add(p)
        textIo.add(logo)

        gen = JlcpcbGenerator(textIo, pcbHeight=100.0)
        # 仅R1作为待导出元件
        comps = gen.getComponents()
        self.assertEqual(len(comps), 1)
        self.assertEqual(comps[0].compName, 'R1')

        # 校验不应报告LOGO1空封装或J1无料号的错误
        errors, _ = gen.validate()
        self.assertEqual(len(errors), 0)

        # 4. 若待导出元件被禁用了贴片 (usePickplace=False)，校验必须报错
        r1.usePickplace = False
        errors2, _ = gen.validate()
        self.assertTrue(any('Pick & Place is disabled' in e for e in errors2))

        # 5. 若待导出元件封装为空，校验必须报错
        r1.usePickplace = True
        r1.package = ''
        errors3, _ = gen.validate()
        self.assertTrue(any('empty Package' in e for e in errors3))

if __name__ == '__main__':
    unittest.main()
