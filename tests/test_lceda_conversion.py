#!/usr/bin/env python3
# -*- coding:utf-8 -*-
# 立创EDA格式转换单元测试（重点测试圆与圆弧的导出与往返）

import os
import sys
import json
import tempfile
import unittest

# 添加根目录到模块搜索路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import builtins
if not hasattr(builtins, '_'):
    builtins._ = lambda x: x

from sprint_struct.sprint_element import LAYER_C1, LAYER_S1
from sprint_struct.sprint_circle import SprintCircle
from sprint_struct.sprint_component import SprintComponent
from sprint_struct.sprint_textio import SprintTextIO
from conversion.sprint_to_lceda import LcedaGenerator
from conversion.lceda_to_sprint import LcComponent

class TestLcedaConversion(unittest.TestCase):
    #测试整圆导出为 CIRCLE 图元
    def testCircleExport(self):
        tio = SprintTextIO()

        # 默认 start=0, stop=0 整圆
        c1 = SprintCircle(LAYER_C1)
        c1.center = (10.0, 15.0)
        c1.radius = 5.0
        c1.width = 0.2
        tio.add(c1)

        # start == stop 非零整圆
        c2 = SprintCircle(LAYER_C1)
        c2.center = (20.0, 15.0)
        c2.radius = 4.0
        c2.width = 0.2
        c2.start = 90.0
        c2.stop = 90.0
        tio.add(c2)

        # 跨度 360 度整圆
        c3 = SprintCircle(LAYER_C1)
        c3.center = (30.0, 15.0)
        c3.radius = 3.0
        c3.width = 0.2
        c3.start = 0.0
        c3.stop = 360.0
        tio.add(c3)

        # 实心填充圆
        c4 = SprintCircle(LAYER_C1)
        c4.center = (40.0, 15.0)
        c4.radius = 2.0
        c4.width = 0.2
        c4.fill = True
        c4.start = 0.0
        c4.stop = 180.0
        tio.add(c4)

        tmpFile = tempfile.mktemp(suffix='.json')
        try:
            gen = LcedaGenerator(tio)
            gen.generate(tmpFile)
            with open(tmpFile, 'r', encoding='utf-8') as f:
                data = json.load(f)
            shapes = data.get('shape', [])
            self.assertEqual(len(shapes), 4)
            for s in shapes:
                self.assertTrue(s.startswith('CIRCLE~'), f"Expected CIRCLE primitive, got: {s}")
        finally:
            if os.path.exists(tmpFile):
                os.remove(tmpFile)

    #测试圆弧导出为 ARC 图元及与 lceda_to_sprint 的往返对称性
    def testArcExportAndRoundtrip(self):
        tio = SprintTextIO()

        arcConfigs = [
            (0.0, 90.0),    # 第1象限小圆弧
            (90.0, 270.0),  # 180度半圆
            (45.0, 315.0),  # 270度大圆弧 (>180度)
            (300.0, 60.0),  # 跨越0度小圆弧 (120度)
            (60.0, 300.0),  # 跨越0度大圆弧 (240度)
        ]

        for startDeg, stopDeg in arcConfigs:
            arc = SprintCircle(LAYER_S1)
            arc.center = (25.0, 30.0)
            arc.radius = 8.0
            arc.width = 0.25
            arc.start = startDeg
            arc.stop = stopDeg
            tio.add(arc)

        tmpFile = tempfile.mktemp(suffix='.json')
        try:
            gen = LcedaGenerator(tio)
            gen.generate(tmpFile)
            with open(tmpFile, 'r', encoding='utf-8') as f:
                data = json.load(f)
            shapes = data.get('shape', [])
            self.assertEqual(len(shapes), len(arcConfigs))

            for idx, shapeStr in enumerate(shapes):
                self.assertTrue(shapeStr.startswith('ARC~'), f"Expected ARC primitive, got: {shapeStr}")

                # 使用导入侧 LcComponent 解析并验证几何恢复
                p = LcComponent()
                comp = SprintComponent()
                p.handleArc(shapeStr.split('~')[1:], comp)
                self.assertEqual(len(comp.elements), 1)
                rec = comp.elements[0]

                origStart, origStop = arcConfigs[idx]
                normOrigStart = origStart % 360
                normOrigStop = origStop % 360
                normRecStart = rec.start % 360
                normRecStop = rec.stop % 360

                self.assertAlmostEqual(normOrigStart, normRecStart, delta=0.5)
                self.assertAlmostEqual(normOrigStop, normRecStop, delta=0.5)
                self.assertAlmostEqual(rec.radius, 8.0, delta=0.05)
                self.assertAlmostEqual(rec.width, 0.25, delta=0.05)
        finally:
            if os.path.exists(tmpFile):
                os.remove(tmpFile)

    #测试组件内部圆弧导出
    def testComponentWithArc(self):
        tio = SprintTextIO()
        comp = SprintComponent()
        comp.idText.text = 'U1'
        comp.package = 'SOP-8'

        arc = SprintCircle(LAYER_S1)
        arc.center = (10.0, 10.0)
        arc.radius = 3.0
        arc.width = 0.15
        arc.start = 45.0
        arc.stop = 135.0
        comp.add(arc)
        tio.add(comp)

        tmpFile = tempfile.mktemp(suffix='.json')
        try:
            gen = LcedaGenerator(tio)
            gen.generate(tmpFile)
            with open(tmpFile, 'r', encoding='utf-8') as f:
                data = json.load(f)
            shapes = data.get('shape', [])
            self.assertEqual(len(shapes), 1)
            libStr = shapes[0]
            self.assertTrue(libStr.startswith('LIB~'))
            self.assertIn('ARC~', libStr)
        finally:
            if os.path.exists(tmpFile):
                os.remove(tmpFile)

    #测试负旋转角度归一化到 [0, 360) 范围
    def testNegativeRotationNormalization(self):
        p = LcComponent()
        p.importText = True
        comp = SprintComponent()

        # PAD: rotation = -90 (data[10]), 应归一化为 90度而非 450度
        padData = ['RECT', '100', '100', '50', '30', '1', '', '1', '0', '', '-90']
        p.handlePad(padData, comp)
        self.assertEqual(len(comp.elements), 1)
        pad = comp.elements[0]
        self.assertEqual(pad.rotation, 90)

        # TEXT: rotation = -90 (data[4]), 应归一化为 90度而非 450度
        textData = ['TEXT', '100', '100', '50', '-90', '0', '3', '', '40', 'TEST']
        p.handleText(textData, comp)
        self.assertEqual(len(comp.elements), 2)
        text = comp.elements[1]
        self.assertEqual(text.rotation, 90)

    #测试微小半径圆弧(如C1538774的1脚标记)正常解析，不产生下溢异常或(0,0)伪图元
    def testTinyArcPin1Circle(self):
        p = LcComponent()
        comp = SprintComponent()
        # 对应 C1538774 line 48: ARC~1.1811~3~~M 3988.5377 3015.6747 A 0.5906 0.5906 0 1 0 3988.5477 3015.6747~~rep2~0
        arcData = ['1.1811', '3', '', 'M 3988.5377 3015.6747 A 0.5906 0.5906 0 1 0 3988.5477 3015.6747', '', 'rep2', '0']
        p.handleArc(arcData, comp)
        self.assertEqual(len(comp.elements), 1)
        arc = comp.elements[0]
        self.assertTrue(arc.isValid())
        self.assertAlmostEqual(arc.radius, 0.5906 / 3.937, delta=0.01)
        self.assertAlmostEqual(arc.center[0], 3988.54 / 3.937, delta=0.5)
        self.assertAlmostEqual(arc.center[1], 3015.67 / 3.937, delta=0.5)

    #测试立创封装原点归一化到(0, 0)，避免导入Sprint后卡在画布右下角
    def testComponentOriginNormalization(self):
        p = LcComponent()
        p.fpHead = {'x': 4000.0, 'y': 3000.0, 'c_para': {'package': 'QFN-40', 'pre': 'U'}}
        p.packageName = 'QFN-40'
        p.prefix = 'U'
        # 4个对称分布在(4000, 3000)周围的PAD
        p.fpShape = [
            'PAD~RECT~3990~3000~10~5~1~~1~0~3985 2997.5 3995 2997.5 3995 3002.5 3985 3002.5~0~gge1~0~~Y~0~0~0.2~3990,3000',
            'PAD~RECT~4010~3000~10~5~1~~2~0~4005 2997.5 4015 2997.5 4015 3002.5 4005 3002.5~0~gge2~0~~Y~0~0~0.2~4010,3000',
            'PAD~RECT~4000~2990~5~10~1~~3~0~3997.5 2985 4002.5 2985 4002.5 2995 3997.5 2995~0~gge3~0~~Y~0~0~0.2~4000,2990',
            'PAD~RECT~4000~3010~5~10~1~~4~0~3997.5 3005 4002.5 3005 4002.5 3015 3997.5 3015~0~gge4~0~~Y~0~0~0.2~4000,3010',
        ]
        textIo = p.createSprintTextIo(False)
        self.assertIsNotNone(textIo)
        self.assertEqual(len(textIo.elements), 1)
        comp = textIo.elements[0]
        # 归一化后，原点(4000, 3000)平移到了(0, 0)
        # 验证元件几何中心位于 (0, 0) 附近
        self.assertAlmostEqual((comp.xMin + comp.xMax) / 2.0, 0.0, delta=0.01)
        self.assertAlmostEqual((comp.yMin + comp.yMax) / 2.0, 0.0, delta=0.01)
        # 包围盒跨度应在物理尺寸内(约5-6mm)，而非1000mm
        self.assertLess(comp.xMax - comp.xMin, 10.0)
        self.assertLess(comp.yMax - comp.yMin, 10.0)

        # 测试当fpHead缺失时，回退到焊盘几何中心
        p2 = LcComponent()
        p2.fpHead = None
        p2.fpShape = p.fpShape
        textIo2 = p2.createSprintTextIo(False)
        comp2 = textIo2.elements[0]
        self.assertAlmostEqual((comp2.xMin + comp2.xMax) / 2.0, 0.0, delta=0.01)
        self.assertAlmostEqual((comp2.yMin + comp2.yMax) / 2.0, 0.0, delta=0.01)

if __name__ == '__main__':
    unittest.main()
