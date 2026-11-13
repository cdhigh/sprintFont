#!/usr/bin/env python
#-*- coding:utf-8 -*-
"""
文本定义
Author: cdhigh <https://github.com/cdhigh>
"""
from .sprint_element import *
from utils.comm_utils import pointAfterRotated

#里面的长度单位都是mm
class SprintText(SprintElement):
    def __init__(self, layerIdx: int=1):
        super().__init__(layerIdx)
        self.pos = (0, 0)
        self.text = ''
        self.height = 0
        self.clearance = 0
        self.cutout = None
        self.soldermask = None
        self.style = None
        self.thickness = None
        self.rotation = 0
        self.mirrorH = None
        self.mirrorV = None
        self.visible = True  #仅用于component的ID_TEXT和VALUE_TEXT

    #多边形是否合法，至少要求为两个点
    def isValid(self):
        return (self.height > 0)

    #文本比较特殊，很难确定其确切的外框，所以使用中心点
    def updateSelfBbox(self):
        self.xMin = self.yMin = float('inf')
        self.xMax = self.yMax = float('-inf')
        if not self.text or not self.height:
            return
        #Sprint-Layout标准字体单字符宽度约0.7*height，从pos起点开始延伸
        charWidth = self.height * {0: 0.5, 1: 0.7, 2: 0.9}.get(self.style, 0.7)
        textLen = len(self.text) * charWidth
        textHeight = self.height
        x, y = self.pos
        rot = self.rotation % 360
        if rot == 0:
            x0, x1 = x, x + textLen
            y0, y1 = y, y + textHeight
        elif rot == 90:
            x0, x1 = x - textHeight, x
            y0, y1 = y, y + textLen
        elif rot == 180:
            x0, x1 = x - textLen, x
            y0, y1 = y - textHeight, y
        elif rot == 270:
            x0, x1 = x, x + textHeight
            y0, y1 = y - textLen, y
        else:
            import math
            rad = math.radians(rot)
            pts = [(0, 0), (textLen, 0), (textLen, textHeight), (0, textHeight)]
            rotPts = [(x + px * math.cos(rad) - py * math.sin(rad),
                       y + px * math.sin(rad) + py * math.cos(rad)) for px, py in pts]
            x0 = min(p[0] for p in rotPts)
            x1 = max(p[0] for p in rotPts)
            y0 = min(p[1] for p in rotPts)
            y1 = max(p[1] for p in rotPts)
        self.xMin = min(x0, x1)
        self.xMax = max(x0, x1)
        self.yMin = min(y0, y1)
        self.yMax = max(y0, y1)
        
    def __str__(self):
        self.text = self.sanitizeText(self.text)

        outStr = ['TEXT,LAYER={},POS={}/{},HEIGHT={}'.format(
            self.layerIdx, self.mm2um01(self.pos[0]), self.mm2um01(self.pos[1]), self.mm2um01(self.height))]
        if self.clearance:
            outStr.append('CLEAR={}'.format(self.mm2um01(self.clearance)))
        if self.cutout is not None:
            outStr.append('CUTOUT={}'.format(self.booleanStr(self.cutout)))
        if self.soldermask is not None:
            outStr.append('SOLDERMASK={}'.format(self.booleanStr(self.soldermask)))
        if self.style is not None:
            outStr.append('STYLE={}'.format(self.style))
        if self.thickness is not None:
            outStr.append('THICKNESS={}'.format(self.thickness))
        if self.rotation:
            outStr.append('ROTATION={:0.0f}'.format(self.rotation * 1000))
        if self.mirrorH is not None:
            outStr.append('MIRROR_HORZ={}'.format(self.booleanStr(self.mirrorH)))
        if self.mirrorV is not None:
            outStr.append('MIRROR_VERT={}'.format(self.booleanStr(self.mirrorV)))
        outStr.append('TEXT=|{}|'.format(self.sanitizeText(self.text)))
        if self.name:
            outStr.append('NAME=|{}|'.format(self.sanitizeText(self.name)))

        return ','.join(outStr) + ';'

    #输出为组件的ID_TEXT/VALUE_TEXT字符串
    #prefix: ID_TEXT/VALUE_TEXT
    #fallBackPos: 如果自身没有被设置过位置，则使用传入的参数
    def toComponentText(self, prefix, fallBackPos=(0,0)):
        self.text = self.sanitizeText(self.text)

        pos = self.pos
        if pos is None or pos == (0, 0):
            pos = fallBackPos or (0,0)

        visible = 'true' if (self.visible and self.text) else 'false'
        outStr = ['{},VISIBLE={},LAYER={},POS={}/{},HEIGHT={}'.format(prefix, 
            visible, self.layerIdx, self.mm2um01(pos[0]), self.mm2um01(pos[1]), 
            self.mm2um01(self.height))]
        if self.thickness not in (1, None):
            outStr.append('THICKNESS={}'.format(self.thickness))
        if self.style not in (1, None):
            outStr.append('STYLE={}'.format(self.style))
        if self.layerIdx in (LAYER_C2, LAYER_S2):
            outStr.append('MIRROR_HORZ=true')
        outStr.append('TEXT=|{}|'.format(self.text))
        if self.name:
            outStr.append('NAME=|{}|'.format(self.sanitizeText(self.name)))

        return ','.join(outStr) + ';'


    #重载等号运算符，判断两个是否相等
    def __eq__(self, other):
        if not isinstance(other, SprintText):
            return False

        if ((self.layerIdx != other.layerIdx) or (self.pos != other.pos) or (self.text != other.text)
            or (self.height != other.height) or (self.rotation != other.rotation) or (self.mirrorH != other.mirrorH)
            or (self.mirrorV != other.mirrorV)):
            return False
        else:
            return True

    #复制一个自身，并且将坐标相对某个新原点进行移动，
    #ox/oy: 新的原点坐标
    def cloneToNewOrigin(self, ox: float, oy: float):
        ins = SprintText(self.layerIdx)
        ins.pos = (round(self.pos[0] - ox, 4), round(self.pos[1] - oy, 4))
        ins.text = self.text
        ins.height = self.height
        ins.clearance = self.clearance
        ins.cutout = self.cutout
        ins.soldermask = self.soldermask
        ins.style = self.style
        ins.thickness = self.thickness
        ins.rotation = self.rotation
        ins.mirrorH = self.mirrorH
        ins.mirrorV = self.mirrorV
        ins.name = self.name
        ins.visible = self.visible
        ins.updateSelfBbox()
        return ins

    #移动自身的位置
    def moveByOffset(self, offsetX: float, offsetY: float):
        self.pos = (round(self.pos[0] + offsetX, 4), round(self.pos[1] + offsetY, 4))
        self.updateSelfBbox()

    #绕指定中心旋转自身，angle为顺时针为正的度数，文本自身旋转角同步增加
    #注意pointAfterRotated必须用默认的clockwise=0分支：内部坐标Y向下，该分支的旋转矩阵
    #才是屏幕视觉顺时针(与焊盘/文本ROTATION一致)，函数本身的注释按Y向上坐标书写
    def rotateBy(self, angle: float, cx: float, cy: float):
        self.pos = pointAfterRotated(self.pos[0], self.pos[1], cx, cy, angle)
        self.rotation = (self.rotation + angle) % 360
        self.updateSelfBbox()

    #绕竖直线x=cx做水平镜像(左右翻转)，旋转角取反，字形镜像标志取反(None视为未镜像)
    def mirrorHorzBy(self, cx: float):
        self.pos = (round(2 * cx - self.pos[0], 4), self.pos[1])
        self.rotation = (360 - self.rotation) % 360
        self.mirrorH = (not self.mirrorH) if self.mirrorH is not None else True
        self.updateSelfBbox()

    #绕水平线y=cy做垂直镜像(上下翻转)，旋转角取反，字形镜像标志取反(None视为未镜像)
    def mirrorVertBy(self, cy: float):
        self.pos = (self.pos[0], round(2 * cy - self.pos[1], 4))
        self.rotation = (360 - self.rotation) % 360
        self.mirrorV = (not self.mirrorV) if self.mirrorV is not None else True
        self.updateSelfBbox()
