#!/usr/bin/env python3
# -*- coding:utf-8 -*-
# 交互式 HTML 焊接助手 (Interactive HTML BOM) 导出功能单元测试
import os, sys, re, json, tempfile, shutil, unittest
import builtins

testDir = os.path.dirname(__file__)
appDir = os.path.abspath(os.path.join(testDir, '..'))
if appDir not in sys.path:
    sys.path.insert(0, appDir)

builtins.__dict__['_'] = lambda x: x

from sprint_struct.sprint_element import LAYER_C1, LAYER_C2, LAYER_S1, LAYER_S2, LAYER_U
from sprint_struct.sprint_textio import SprintTextIO
from sprint_struct.sprint_component import SprintComponent
from sprint_struct.sprint_group import SprintGroup
from sprint_struct.sprint_pad import SprintPad, PAD_FORM_ROUND, PAD_FORM_SQUARE, PAD_FORM_OCTAGON
from sprint_struct.sprint_track import SprintTrack
from sprint_struct.sprint_circle import SprintCircle
from sprint_struct.sprint_polygon import SprintPolygon
from sprint_struct.sprint_text import SprintText
from conversion.sprint_to_ibom import IbomGenerator, naturalKey, safeJsonDumps


class TestIbomExport(unittest.TestCase):
    # 初始化临时输出目录
    def setUp(self):
        self.tmpDir = tempfile.mkdtemp(prefix='sprintfont_ibom_test_')

    # 清理临时输出目录
    def tearDown(self):
        shutil.rmtree(self.tmpDir, ignore_errors=True)

    # 构造带正反面 SMD、THT、DNP、板框、覆铜、禁布区与特殊字符的测试板图
    def _buildSampleBoard(self):
        textIo = SprintTextIO(60.0, 40.0)

        # 板框 (U 层)
        edge = SprintTrack(layerIdx=LAYER_U, width=0.2)
        for pt in [(0, 0), (60, 0), (60, 40), (0, 40), (0, 0)]:
            edge.addPoint(*pt)
        textIo.add(edge)

        # 正面 GND 覆铜与禁布区 (cutout 应被过滤)
        zone = SprintPolygon(layerIdx=LAYER_C1, width=0.2)
        for pt in [(2, 2), (58, 2), (58, 38), (2, 38)]:
            zone.addPoint(*pt)
        textIo.add(zone)

        cutout = SprintPolygon(layerIdx=LAYER_C1, width=0.1)
        cutout.cutout = True
        for pt in [(5, 5), (10, 5), (10, 10), (5, 10)]:
            cutout.addPoint(*pt)
        textIo.add(cutout)

        # 顶层贴片电阻 R1 (10k, 0805, C17414)
        r1 = SprintComponent()
        r1.idText.text = 'R1'
        r1.idText.layerIdx = LAYER_S1
        r1.valueText.text = '10k'
        r1.package = '0805'
        r1.comment = 'C17414'
        p1 = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p1.pos = (10.0, 12.0)
        p1.sizeX, p1.sizeY = 1.0, 1.2
        p1.padId = 1
        p2 = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p2.pos = (12.0, 12.0)
        p2.sizeX, p2.sizeY = 1.0, 1.2
        p2.padId = 2
        r1.addAll([p1, p2])
        textIo.add(r1)

        # 顶层贴片电阻 R10 (与 R1 同规格，测试自然排序 R1 < R2 < R10)
        r10 = SprintComponent()
        r10.idText.text = 'R10'
        r10.idText.layerIdx = LAYER_S1
        r10.valueText.text = '10k'
        r10.package = '0805'
        r10.comment = 'C17414'
        p10a = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p10a.pos = (20.0, 12.0)
        p10a.sizeX, p10a.sizeY = 1.0, 1.2
        p10b = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        p10b.pos = (22.0, 12.0)
        p10b.sizeX, p10b.sizeY = 1.0, 1.2
        r10.addAll([p10a, p10b])
        textIo.add(r10)

        # 底层贴片电容 C2 (100nF, 0603, 放入 Group 中测试递归收集)
        c2 = SprintComponent()
        c2.idText.text = 'C2'
        c2.idText.layerIdx = LAYER_S2
        c2.valueText.text = '100nF C14663'
        c2.package = '0603'
        pc1 = SprintPad(padType='SMDPAD', layerIdx=LAYER_C2)
        pc1.pos = (30.0, 20.0)
        pc1.sizeX, pc1.sizeY = 0.8, 0.8
        pc2 = SprintPad(padType='SMDPAD', layerIdx=LAYER_C2)
        pc2.pos = (31.6, 20.0)
        pc2.sizeX, pc2.sizeY = 0.8, 0.8
        c2.addAll([pc1, pc2])
        grp = SprintGroup()
        grp.add(c2)
        textIo.add(grp)

        # 通孔排针 J1 (Pin 1 为方形焊盘，无 LCSC 料号，手工焊接也必须保留)
        j1 = SprintComponent()
        j1.idText.text = 'J1'
        j1.idText.layerIdx = LAYER_S1
        j1.valueText.text = 'HDR-1x3'
        j1.package = 'PinHeader_1x03_P2.54mm'
        for idx, px in enumerate([10.0, 12.54, 15.08]):
            jp = SprintPad(padType='PAD', layerIdx=LAYER_C1)
            jp.pos = (px, 30.0)
            jp.size = 1.7
            jp.drill = 1.0
            jp.via = True
            jp.form = PAD_FORM_SQUARE if idx == 0 else PAD_FORM_ROUND
            j1.add(jp)
        textIo.add(j1)

        # DNP 元件 + 含 XSS/script 闭合字符的注释测试
        dnp = SprintComponent()
        dnp.idText.text = 'R2'
        dnp.idText.layerIdx = LAYER_S1
        dnp.valueText.text = '0R'
        dnp.package = '0805'
        dnp.comment = '</script><script>alert(1)</script>'
        dnp.usePickplace = False
        dp1 = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
        dp1.pos = (45.0, 12.0)
        dp1.sizeX, dp1.sizeY = 1.0, 1.2
        dnp.add(dp1)
        textIo.add(dnp)

        # 圆弧丝印
        arc = SprintCircle(layerIdx=LAYER_S1)
        arc.center = (10.0, 30.0)
        arc.radius = 2.0
        arc.width = 0.15
        arc.start = 0
        arc.stop = 90
        textIo.add(arc)

        # 自由丝印文本
        txt = SprintText(layerIdx=LAYER_S1)
        txt.pos = (5.0, 5.0)
        txt.height = 1.5
        txt.text = 'Rev 1.0'
        textIo.add(txt)

        return textIo

    # 从生成的 HTML 中解析 BOARD_DATA JSON 载荷
    def _extractBoardData(self, htmlStr):
        m = re.search(r'const BOARD_DATA = (\{.*?\});\n', htmlStr, re.DOTALL)
        self.assertIsNotNone(m, 'BOARD_DATA JSON payload not found in generated HTML')
        return json.loads(m.group(1))

    # 测试：naturalKey 自然排序
    def testNaturalKey(self):
        self.assertEqual(sorted(['R10', 'R2', 'R1', 'C2', 'C1'], key=naturalKey), ['C1', 'C2', 'R1', 'R2', 'R10'])

    # 测试：JSON 安全转义防止 </script> 闭合注入
    def testSafeJsonDumpsEscapesScriptClose(self):
        dumped = safeJsonDumps({'note': '</script><script>x</script>'})
        self.assertNotIn('</script>', dumped)
        self.assertEqual(json.loads(dumped)['note'], '</script><script>x</script>')

    # 测试：完整板图导出、元件属性提取、正反面识别、Pin1 识别与文件写出
    def testGenerateFullHtml(self):
        textIo = self._buildSampleBoard()
        outFile = os.path.join(self.tmpDir, 'sample_board.html')
        gen = IbomGenerator(textIo, pcbWidth=60.0, pcbHeight=40.0, title='DemoBoard')
        err = gen.generate(outFile)
        self.assertEqual(err, '')
        self.assertTrue(os.path.isfile(outFile))

        with open(outFile, 'r', encoding='utf-8') as f:
            htmlStr = f.read()

        # 不应包含未替换的占位符，也不应出现注入的裸 </script>
        self.assertNotIn('__PAGE_TITLE__', htmlStr)
        self.assertNotIn('__BOARD_DATA_JSON__', htmlStr)
        self.assertEqual(htmlStr.count('</script>'), 1)

        data = self._extractBoardData(htmlStr)
        self.assertEqual(data['title'], 'DemoBoard')
        self.assertEqual(data['boardW'], 60)
        self.assertEqual(data['boardH'], 40)

        # 确认 5 个元件全部提取并自然排序：C2, J1, R1, R2, R10
        refs = [c['ref'] for c in data['components']]
        self.assertEqual(refs, ['C2', 'J1', 'R1', 'R2', 'R10'])

        byRef = {c['ref']: c for c in data['components']}

        # 检查顶层 SMD R1
        self.assertEqual(byRef['R1']['side'], 'F')
        self.assertEqual(byRef['R1']['mount'], 'SMD')
        self.assertEqual(byRef['R1']['val'], '10k')
        self.assertEqual(byRef['R1']['lcsc'], 'C17414')
        self.assertEqual(byRef['R1']['pin1'], [10, 12])
        self.assertFalse(byRef['R1']['dnp'])

        # 检查底层 Group 内的 SMD C2 (且 val 清理了 LCSC 料号)
        self.assertEqual(byRef['C2']['side'], 'B')
        self.assertEqual(byRef['C2']['mount'], 'SMD')
        self.assertEqual(byRef['C2']['val'], '100nF')
        self.assertEqual(byRef['C2']['lcsc'], 'C14663')

        # 检查通孔排针 J1 (方形 1 脚识别为 Pin 1，且钻孔已渲染)
        self.assertEqual(byRef['J1']['side'], 'F')
        self.assertEqual(byRef['J1']['mount'], 'THT')
        self.assertEqual(byRef['J1']['pin1'], [10, 30])
        self.assertIn('<circle', data['layers']['drills'])

        # 检查 DNP 元件标记
        self.assertTrue(byRef['R2']['dnp'])

        # 检查禁布区 cutout 未进入 C1 铜皮多边形（C1 只有 1 个普通覆铜 polygon）
        self.assertEqual(data['layers']['c1'].count('<polygon'), 1)
        # 检查板框 U 层和圆弧 S1 层
        self.assertIn('<polyline', data['layers']['u'])
        self.assertIn('<path d="M', data['layers']['s1'])
        self.assertIn('Rev 1.0', data['layers']['t1'])

    # 测试：空板导出不崩溃且生成合法 HTML
    def testEmptyBoardDoesNotCrash(self):
        textIo = SprintTextIO(50.0, 30.0)
        gen = IbomGenerator(textIo, pcbWidth=50.0, pcbHeight=30.0, title='Empty')
        htmlStr = gen.generateHtml()
        data = self._extractBoardData(htmlStr)
        self.assertEqual(data['components'], [])
        self.assertEqual(data['boardW'], 50)
        self.assertEqual(data['boardH'], 30)

    # 测试：重复位号与空元件壳容错，不产生 NaN/Infinity 非法 JSON
    def testEmptyComponentAndDuplicates(self):
        textIo = SprintTextIO(40.0, 40.0)
        # 空壳元件（无子图元）应被跳过而不产生 Infinity
        emptyComp = SprintComponent()
        emptyComp.idText.text = 'U_EMPTY'
        textIo.add(emptyComp)

        # 两个重复位号 R1 均应保留且坐标各自独立
        for xPos in (5.0, 15.0):
            comp = SprintComponent()
            comp.idText.text = 'R1'
            comp.valueText.text = '4.7k'
            comp.package = '0603'
            pad = SprintPad(padType='SMDPAD', layerIdx=LAYER_C1)
            pad.pos = (xPos, 10.0)
            pad.sizeX, pad.sizeY = 0.8, 0.8
            comp.add(pad)
            textIo.add(comp)

        gen = IbomGenerator(textIo)
        htmlStr = gen.generateHtml()
        data = self._extractBoardData(htmlStr)
        self.assertEqual(len(data['components']), 2)
        self.assertEqual([c['cx'] for c in data['components']], [5, 15])


if __name__ == '__main__':
    unittest.main()
