#!/usr/bin/env python
#-*- coding:utf-8 -*-
"""
焊盘定义
Author: cdhigh <https://github.com/cdhigh>
"""
import math
from .sprint_element import *
from utils.comm_utils import pointAfterRotated

#Pad的形状
PAD_FORM_ROUND = 1
PAD_FORM_OCTAGON = 2
PAD_FORM_SQUARE = 3
PAD_FORM_RECT_ROUND_H = 4
PAD_FORM_RECT_OCTAGON_H = 5
PAD_FORM_RECT_H = 6
PAD_FORM_RECT_ROUND_V = 7
PAD_FORM_RECT_OCTAGON_V = 8
PAD_FORM_RECT_V = 9

sprintPadFormMap = {
    PAD_FORM_ROUND: 'Round',
    PAD_FORM_OCTAGON: 'Octagon',
    PAD_FORM_SQUARE: 'Square',
    PAD_FORM_RECT_ROUND_H: 'RectRH',
    PAD_FORM_RECT_OCTAGON_H: 'RectOH',
    PAD_FORM_RECT_H: 'RectH',
    PAD_FORM_RECT_ROUND_V: 'RectRV',
    PAD_FORM_RECT_OCTAGON_V: 'RectOV',
    PAD_FORM_RECT_V: 'RectV',
}

#sprint的Pad类
class SprintPad(SprintElement):
    def __init__(self, padType: str='PAD', layerIdx: int=1):
        super().__init__(layerIdx)
        self.padType = padType # 'PAD'/'SMDPAD'
        self.pos = (0, 0)
        self.sizeX = 0
        self.sizeY = 0
        self.drill = 0  #钻孔直径
        self.form = PAD_FORM_ROUND
        self.clearance = None #这里不能修改为0,=0表示十字焊盘,和铺铜直接相连
        self.soldermask = None
        self.rotation = 0
        self.via = None #是否是双面焊盘
        self.thermal = None
        self.thermalTracksWidth = 0
        self.thermalTracksIndividual = None
        self.thermalTracks = 0
        self.padId = None
        self.connectToOtherPads = [] #从此焊盘到特定其他焊盘的网络连线

    @property
    def size(self):
        return max(self.sizeX, self.sizeY)
    @size.setter
    def size(self, value):
        self.sizeX = self.sizeY = value
    
    def isValid(self):
        return (self.sizeX > 0) and (self.sizeY > 0)
        
    def updateSelfBbox(self):
        self.xMin = self.yMin = float('inf')
        self.xMax = self.yMax = float('-inf')
        if self.padType == 'SMDPAD':
            if not self.rotation:
                self.updateBboxX(self.pos[0], self.sizeX / 2)
                self.updateBboxY(self.pos[1], self.sizeY / 2)
            else:
                rad = math.radians(self.rotation)
                halfX = (abs(self.sizeX * math.cos(rad)) + abs(self.sizeY * math.sin(rad))) / 2
                halfY = (abs(self.sizeX * math.sin(rad)) + abs(self.sizeY * math.cos(rad))) / 2
                self.updateBboxX(self.pos[0], halfX)
                self.updateBboxY(self.pos[1], halfY)
        else:
            width = self.size / 2
            self.updateBbox(self.pos[0], self.pos[1], width)

    def __str__(self):
        return self.toStr()

    #优先使用传入参数padId，如果没有传入参数，才使用本身padId
    def toStr(self, padId=None):
        return self.toStrPad(padId) if self.padType == 'PAD' else self.toStrSmdPad(padId)

    #生成通孔焊盘的字符串
    #优先使用传入参数padId，如果没有传入参数，才使用本身padId
    def toStrPad(self, padId=None):
        outStr = ['PAD,LAYER={},POS={}/{},SIZE={},DRILL={},FORM={}'.format(self.layerIdx, self.mm2um01(self.pos[0]), 
            self.mm2um01(self.pos[1]), self.mm2um01(self.size), self.mm2um01(self.drill), self.form)]
        #clearance=0表示十字焊盘与铺铜直连，必须用is not None判断，不能丢掉CLEAR=0
        if self.clearance is not None:
            outStr.append('CLEAR={}'.format(self.mm2um01(self.clearance)))
        if self.soldermask is not None:
            outStr.append('SOLDERMASK={}'.format(self.booleanStr(self.soldermask)))
        if (self.form != PAD_FORM_ROUND) and self.rotation:
            outStr.append('ROTATION={:0.0f}'.format(self.rotation * 100)) #焊盘的旋转单位为0.01度
        if self.via is not None:
            outStr.append('VIA={}'.format(self.booleanStr(self.via)))
        if self.thermal is not None:
            outStr.append('THERMAL={}'.format(self.booleanStr(self.thermal)))
        if self.thermalTracksWidth:
            outStr.append('THERMAL_TRACKS_WIDTH={}'.format(self.mm2um01(self.thermalTracksWidth)))
        if self.thermalTracksIndividual is not None:
            outStr.append('THERMAL_TRACKS_INDIVIDUAL={}'.format(self.booleanStr(self.thermalTracksIndividual)))
        if self.thermalTracks:
            outStr.append('THERMAL_TRACKS={}'.format(self.thermalTracks))
        if padId is not None:
            outStr.append('PAD_ID={}'.format(padId))
        else:
            if self.padId is not None:
                outStr.append('PAD_ID={}'.format(self.padId))
            for conIdx, con in enumerate(self.connectToOtherPads):
                outStr.append('CON{}={}'.format(conIdx, con))
        if self.name:
            outStr.append('NAME=|{}|'.format(self.sanitizeText(self.name)))

        return ','.join(outStr) + ';'

    #生成贴片焊盘的字符串
    #优先使用传入参数padId，如果没有传入参数，才使用本身padId
    def toStrSmdPad(self, padId=None):
        outStr = ['SMDPAD,LAYER={},POS={}/{},SIZE_X={},SIZE_Y={}'.format(self.layerIdx, 
            self.mm2um01(self.pos[0]), self.mm2um01(self.pos[1]), self.mm2um01(self.sizeX), self.mm2um01(self.sizeY))]
        #clearance=0表示十字焊盘与铺铜直连，必须用is not None判断，不能丢掉CLEAR=0
        if self.clearance is not None:
            outStr.append('CLEAR={}'.format(self.mm2um01(self.clearance)))
        if self.soldermask is not None:
            outStr.append('SOLDERMASK={}'.format(self.booleanStr(self.soldermask)))
        if self.rotation:
            outStr.append('ROTATION={:0.0f}'.format(self.rotation * 100))
        if self.thermal is not None:
            outStr.append('THERMAL={}'.format(self.booleanStr(self.thermal)))
        if self.thermalTracksWidth:
            outStr.append('THERMAL_TRACKS_WIDTH={}'.format(self.mm2um01(self.thermalTracksWidth)))
        if self.thermalTracks:
            outStr.append('THERMAL_TRACKS={}'.format(self.thermalTracks))
        if padId is not None:
            outStr.append('PAD_ID={}'.format(padId))
        else:
            if self.padId is not None:
                outStr.append('PAD_ID={}'.format(self.padId))
            for conIdx, con in enumerate(self.connectToOtherPads):
                outStr.append('CON{}={}'.format(conIdx, con))
        if self.name:
            outStr.append('NAME=|{}|'.format(self.sanitizeText(self.name)))

        return ','.join(outStr) + ';'
        
    
    #重载等号运算符，用于导出DSN时将所有相同类型的焊盘归类并给一个名字
    def __eq__(self, other):
        if not isinstance(other, SprintPad):
            return False

        if ((self.layerIdx != other.layerIdx) or (self.padType != other.padType)
            or (self.sizeX != other.sizeX) or (self.sizeY != other.sizeY) or (self.drill != other.drill)
            or (self.form != other.form) or (self.rotation != other.rotation) or (self.clearance != other.clearance)
            or (self.soldermask != other.soldermask) or (self.via != other.via) or (self.thermal != other.thermal)
            or (self.thermalTracksWidth != other.thermalTracksWidth) or (self.thermalTracksIndividual != other.thermalTracksIndividual)
            or (self.thermalTracks != other.thermalTracks)):
            return False
        else:
            return True
    
    #给焊盘起一个名字，用于DSN导出
    def generateDsnName(self):
        rotation = '' #self.rotation if self.rotation else ''
        if self.padType == 'PAD':
            name = 'PAD_{}_{}_{}x{}{}{}'.format(self.layerIdx, sprintPadFormMap.get(self.form, ''), 
                self.mm2um01(self.size), self.mm2um01(self.drill), ('_via' if self.via else ''), rotation)
        else:
            name = 'SMDPAD_{}_{}x{}{}'.format(self.layerIdx, self.mm2um01(self.sizeX), self.mm2um01(self.sizeY), rotation)

        return name

    #复制一个自身，并且将坐标相对某个新原点进行移动，
    #ox/oy: 新的原点坐标
    #优先使用传入参数padId，如果没有传入参数，才使用本身padId
    def cloneToNewOrigin(self, ox: float, oy: float, padId=None):
        ins = SprintPad(self.padType, self.layerIdx)
        ins.pos = (round(self.pos[0] - ox, 4), round(self.pos[1] - oy, 4))
        ins.sizeX = self.sizeX
        ins.sizeY = self.sizeY
        ins.drill = self.drill
        ins.form = self.form
        ins.clearance = self.clearance
        ins.soldermask = self.soldermask
        ins.rotation = self.rotation
        ins.via = self.via
        ins.thermal = self.thermal
        ins.thermalTracksWidth = self.thermalTracksWidth
        ins.thermalTracksIndividual = self.thermalTracksIndividual
        ins.thermalTracks = self.thermalTracks
        ins.padId = padId if padId is not None else self.padId
        ins.connectToOtherPads = self.connectToOtherPads[:]
        ins.name = self.name
        ins.updateSelfBbox()
        return ins

    #移动自身的位置
    def moveByOffset(self, offsetX: float, offsetY: float):
        self.pos = (round(self.pos[0] + offsetX, 4), round(self.pos[1] + offsetY, 4))
        self.updateSelfBbox()

    #绕指定中心旋转自身，angle为顺时针为正的度数，焊盘自身旋转角同步增加
    #注意pointAfterRotated必须用默认的clockwise=0分支：内部坐标Y向下，该分支的旋转矩阵
    #才是屏幕视觉顺时针(与焊盘/文本ROTATION一致)，函数本身的注释按Y向上坐标书写
    def rotateBy(self, angle: float, cx: float, cy: float):
        self.pos = pointAfterRotated(self.pos[0], self.pos[1], cx, cy, angle)
        self.rotation = (self.rotation + angle) % 360
        self.updateSelfBbox()

    #绕竖直线x=cx做水平镜像(左右翻转)，旋转角取反(镜像逆反转方向)，矩形宽高不互换
    def mirrorHorzBy(self, cx: float):
        self.pos = (round(2 * cx - self.pos[0], 4), self.pos[1])
        self.rotation = (360 - self.rotation) % 360
        self.updateSelfBbox()

    #绕水平线y=cy做垂直镜像(上下翻转)，旋转角取反
    def mirrorVertBy(self, cy: float):
        self.pos = (self.pos[0], round(2 * cy - self.pos[1], 4))
        self.rotation = (360 - self.rotation) % 360
        self.updateSelfBbox()
    
    #判断一个点是否在本焊盘的范围内，用最简化的算法，到中心的距离小于最小外围尺寸
    #如果y=None，则x为一个点定义(x,y)
    def enclose(self, x, y: float=None):
        if (y is None):
            x, y = x

        dist = math.dist((x, y), self.pos)
        size = (self.size / 2) if (self.padType == 'PAD') else (min(self.sizeX, self.sizeY) / 2)
        return True if (dist < size) else False

    #计算焊盘的面积
    def area(self):
        padType = self.padType
        padForm = self.form
        if (padType == 'SMDPAD'):
            return self.sizeX * self.sizeY #矩形面积
        elif (padForm in (PAD_FORM_ROUND, PAD_FORM_OCTAGON)):
            return 3.14159 * (self.size / 2) * (self.size / 2) #圆面积
        elif (padForm == PAD_FORM_SQUARE):
            return self.size * self.size #正方形面积
        else: #其他的都当作矩形
            return self.size * self.size * 2
