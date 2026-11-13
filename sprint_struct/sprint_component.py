#!/usr/bin/env python
#-*- coding:utf-8 -*-
"""
表示一个元件
Author: cdhigh <https://github.com/cdhigh>
"""
import math
from operator import itemgetter
from .sprint_element import *
from .sprint_pad import SprintPad
from .sprint_text import SprintText

class SprintComponent(SprintElement):
    def __init__(self):
        super().__init__(self)
        self.pos = (0, 0) #用于导出DSN使用，默认使用第一个焊盘的坐标，如果没有焊盘，使用第一个元素的坐标
        self.idText = SprintText()
        self.valueText = SprintText()
        self.comment = '' #元件注释
        self.package = '' #封装名字
        self.usePickplace = None #如果为None，则根据是否存在封装名字来自动确定
        self.pickRotation = None #仅适用于贴片机的旋转，不是真实元件的旋转，单位为度
        self.elements = [] #各种绘图元素，都是SprintElement的子类

    @property
    def compName(self):
        return self.idText.text

    #元件的板层需要计算获取
    @property
    def layerIdx(self):
        padLayer = LAYER_C1
        hasVia = False
        for pad in self.getPads():
            padLayer = pad.layerIdx
            if pad.padType == 'SMDPAD':
                return pad.layerIdx #如果有贴片焊盘，则贴片焊盘的板层就是贴片元件的板层
            elif pad.via:
                hasVia = True

        #插件元件需要区分对待
        if hasVia: #双面焊盘就使用名字的丝印板层对应的铜层
            return LAYER_C1 if (self.idText.layerIdx == LAYER_S1) else LAYER_C2
        else: #如果是单面插件焊盘，则使用焊盘所在层对面的板层做为元件面
            return LAYER_C2 if (padLayer == LAYER_S1) else LAYER_C1

    #返回此元件的安装类型, 是SMD还是通孔, 返回"through_hole"/"smd"
    def getMountingType(self):
        for pad in self.getPads(): #有任何一个单面或双面插件焊盘就是插件元件
            if pad.via or (pad.padType == 'PAD'):
                return 'through_hole'
        return 'smd'
        
    def isValid(self):
        return (len(self.elements) > 0)

    #转换为字符串TextIO
    def __str__(self):
        return self.toStr(forCompare=False)

    #转换为字符串
    #forCompare: 是否用于比较两个元件是否相等，忽略焊盘ID和连接/名字等信息
    def toStr(self, forCompare=False):
        if not self.isValid():
            return ''

        outStr = []

        #先生成元件的描述头
        self.comment = self.sanitizeText(self.comment)
        self.package = self.sanitizeText(self.package)

        compHeadStrList = ['BEGIN_COMPONENT',]
        if self.comment:
            compHeadStrList.append('COMMENT=|{}|'.format(self.comment))
        if self.package:
            usePickplace = self.usePickplace
            if usePickplace is None:
                usePickplace = 'true'
            compHeadStrList.append('USE_PICKPLACE={},PACKAGE=|{}|'.format(usePickplace, self.package))
            if self.pickRotation:
                compHeadStrList.append('ROTATION={:0.0f}'.format(self.pickRotation))
        compHead = ','.join(compHeadStrList) + ';'

        outStr.append(compHead)

        if forCompare: #用于比较两个元件是否是同一种,忽略焊盘ID和连接/名字等信息
            padId = 1
            for obj in self.baseDrawElements(forCompare=True):
                if isinstance(obj, SprintPad):
                    outStr.append(obj.toStr(padId=padId))
                    padId += 1
                else:
                    outStr.append(str(obj))
        else: #正常输出
            #ID_TEXT/VALUE_TEXT
            #如果没有预定义名字和值的位置，则将名字和值放在元件上方
            namePos = (self.xMin + (self.xMax - self.xMin) / 2 - 1, self.yMin - 2)
            valuePos = (namePos[0], namePos[1] + 1)
            outStr.append(self.idText.toComponentText('ID_TEXT', namePos))
            outStr.append(self.valueText.toComponentText('VALUE_TEXT', valuePos))

            #逐个添加里面的绘图元素
            outStr.extend([str(obj) for obj in self.elements])

        outStr.append('END_COMPONENT;')
        return '\n'.join([s for s in outStr if s])

    #统一的添加绘图元素接口
    def add(self, elem: SprintElement):
        if elem:
            elem.updateSelfBbox()
            self.updateBbox(elem)
            self.elements.append(elem)
            self.updatePos()
            
    #添加列表中所有元素
    def addAll(self, elemList: list):
        for elem in elemList:
            self.add(elem)

    #删除某一个对象，成功返回True
    #注意必须按身份(is)找到索引后del删除，list.remove按==匹配，会误删同规格的焊盘/导线
    def remove(self, obj):
        from .sprint_group import SprintGroup
        for idx, elem in enumerate(self.elements):
            if elem is obj:
                del self.elements[idx]
                self.updateSelfBbox()
                return True
                
        for elem in self.elements:
            if isinstance(elem, (SprintComponent, SprintGroup)):
                if elem.remove(obj):
                    self.updateSelfBbox()
                    return True
                    
        return False

    #根据绘图元素，更新元件自己的外框
    def updateBbox(self, elem):
        self.xMin = min(elem.xMin, self.xMin)
        self.xMax = max(elem.xMax, self.xMax)
        self.yMin = min(elem.yMin, self.yMin)
        self.yMax = max(elem.yMax, self.yMax)

    #更新元件所占的外框
    def updateSelfBbox(self):
        self.xMin = self.yMin = float('inf')
        self.xMax = self.yMax = float('-inf')
        for elem in self.elements:
            elem.updateSelfBbox()
            self.updateBbox(elem)

    #确定元件图元的实际旋转角(pointAfterRotated顺时针语义,单位度)
    #优先取焊盘自身的ROTATION(Text-IO图元语义,顺时针为正,与pointAfterRotated一致,实测最可靠)；
    #无焊盘旋转信息时回退到pickRotation换算：BEGIN_COMPONENT的ROTATION为贴片机语义(顶面元件逆时针为正)，
    #图元变换角 = 360 - pickRotation (如ROTATION=345 → 图元顺时针15度)
    def figRotation(self):
        for p in self.getPads():
            rot = getattr(p, 'rotation', 0) or 0
            if rot:
                return rot % 360
        rot = getattr(self, 'pickRotation', 0) or 0
        if rot:
            return (360 - rot) % 360
        return 0

    #返回此元件的几何中心 (x, y)
    #mode: 'copper'(默认) 与Sprint-Layout原生默认行为(Center Copper)完全一致，
    #      以全部铜皮焊盘(PAD和SMDPAD)的外接矩形中心为准；无焊盘时自动回退为全图元；
    #      'all' 取全部图元外接矩形中心(Center Copper+Silk)；
    #      'silk' 仅取丝印图元外接矩形中心(Center Silkscreen，无丝印时回退为全图元)
    #当元件存在旋转时，先将图元逆向旋转回未旋转局部姿态(0度)计算固有中心，
    #再正向旋转恢复世界坐标，彻底消除旋转导致的AABB轴对齐投影漂移，与Sprint-Layout贴片中心对齐
    #旋转角语义(实测验证)：BEGIN_COMPONENT的ROTATION=345为贴片机语义(顶面逆时针为正,345逆=顺15度)；
    #焊盘ROTATION=1500(0.01度)为Text-IO图元语义(顺时针为正,与pointAfterRotated一致)，两者描述同一姿态：
    #图元实际变换角 = 360 - pickRotation(顶面)。焊盘rotation是图元姿态的最可靠来源
    def centroid(self, mode='copper'):
        figAngle = self.figRotation()
        if figAngle:
            from utils.comm_utils import pointAfterRotated
            from .sprint_pad import PAD_FORM_SQUARE, PAD_FORM_OCTAGON

            if mode == 'copper':
                elems = self.getPads()
                if not elems:
                    elems = self.elements
            elif mode == 'silk':
                elems = [e for e in self.elements if getattr(e, 'layerIdx', None) in (LAYER_S1, LAYER_S2)]
                if not elems:
                    elems = self.elements
            else:
                elems = self.elements

            if elems:
                anchor = None
                for e in elems:
                    if isinstance(e, SprintPad):
                        anchor = e.pos
                        break
                if anchor is None:
                    first = elems[0]
                    if hasattr(first, 'points') and first.points:
                        anchor = first.points[0]
                    elif hasattr(first, 'center'):
                        anchor = first.center

                if anchor is not None:
                    uMin, uMax = float('inf'), float('-inf')
                    vMin, vMax = float('inf'), float('-inf')

                    for e in elems:
                        if isinstance(e, SprintPad):
                            ux, uy = pointAfterRotated(e.pos[0], e.pos[1], anchor[0], anchor[1], -figAngle)
                            #焊盘在逆旋后局部姿态下的自身朝向偏差(焊盘rotation与元件图元角之差)
                            delta = ((getattr(e, 'rotation', 0) or 0) - figAngle) % 360
                            if e.padType == 'SMDPAD':
                                if delta:
                                    hw = (abs(e.sizeX * math.cos(math.radians(delta))) + abs(e.sizeY * math.sin(math.radians(delta)))) / 2
                                    hh = (abs(e.sizeX * math.sin(math.radians(delta))) + abs(e.sizeY * math.cos(math.radians(delta)))) / 2
                                else:
                                    hw, hh = e.sizeX / 2, e.sizeY / 2
                            else:
                                #通孔焊盘外框与updateSelfBbox保持一致(圆/方/长圆统一按外接方框)
                                #方/八角焊盘存在90度旋转对称，仅当元件姿态角与焊盘自身rotation不一致时才需旋转外框修正
                                if delta and (e.form in (PAD_FORM_SQUARE, PAD_FORM_OCTAGON)):
                                    hw = hh = e.size / 2 * (abs(math.cos(math.radians(delta))) + abs(math.sin(math.radians(delta))))
                                else:
                                    hw = hh = e.size / 2
                            uMin = min(uMin, ux - hw)
                            uMax = max(uMax, ux + hw)
                            vMin = min(vMin, uy - hh)
                            vMax = max(vMax, uy + hh)
                        elif hasattr(e, 'points') and e.points:
                            halfW = getattr(e, 'width', 0) / 2
                            for pt in e.points:
                                ux, uy = pointAfterRotated(pt[0], pt[1], anchor[0], anchor[1], -figAngle)
                                uMin = min(uMin, ux - halfW)
                                uMax = max(uMax, ux + halfW)
                                vMin = min(vMin, uy - halfW)
                                vMax = max(vMax, uy + halfW)
                        elif hasattr(e, 'center'):
                            halfW = getattr(e, 'width', 0) / 2
                            r = getattr(e, 'radius', 0) + halfW
                            ux, uy = pointAfterRotated(e.center[0], e.center[1], anchor[0], anchor[1], -figAngle)
                            uMin = min(uMin, ux - r)
                            uMax = max(uMax, ux + r)
                            vMin = min(vMin, uy - r)
                            vMax = max(vMax, uy + r)

                    if (uMin != float('inf')) and (uMax != float('-inf')) and (vMin != float('inf')) and (vMax != float('-inf')):
                        localCx = (uMin + uMax) / 2
                        localCy = (vMin + vMax) / 2
                        return pointAfterRotated(localCx, localCy, anchor[0], anchor[1], figAngle)

        #未旋转 (figAngle == 0) 或无法逆旋时，执行常规外接矩形中心计算
        if mode == 'copper':
            pads = self.getPads()
            if pads:
                for p in pads:
                    if (p.xMin == float('inf')) or (p.xMax == float('-inf')):
                        p.updateSelfBbox()
                padXMin = min(p.xMin for p in pads)
                padXMax = max(p.xMax for p in pads)
                padYMin = min(p.yMin for p in pads)
                padYMax = max(p.yMax for p in pads)
                if (padXMin != float('inf')) and (padXMax != float('-inf')):
                    return (padXMin + padXMax) / 2, (padYMin + padYMax) / 2
        elif mode == 'silk':
            silkElems = [e for e in self.elements if getattr(e, 'layerIdx', None) in (LAYER_S1, LAYER_S2)]
            if silkElems:
                for e in silkElems:
                    if (e.xMin == float('inf')) or (e.xMax == float('-inf')):
                        e.updateSelfBbox()
                silkXMin = min(e.xMin for e in silkElems)
                silkXMax = max(e.xMax for e in silkElems)
                silkYMin = min(e.yMin for e in silkElems)
                silkYMax = max(e.yMax for e in silkElems)
                if (silkXMin != float('inf')) and (silkXMax != float('-inf')):
                    return (silkXMin + silkXMax) / 2, (silkYMin + silkYMax) / 2
        self.updateSelfBbox()
        return (self.xMin + self.xMax) / 2, (self.yMin + self.yMax) / 2
        
    #获取特定板层的所有元素，返回一个列表
    def getAllElementsInLayer(self, layerIdx: int):
        elems = []
        if self.idText.layerIdx == layerIdx:
            elems.append(self.idText)
        if self.valueText.layerIdx == layerIdx:
            elems.append(self.valueText)
        elems.extend([e for e in self.elements if e.layerIdx == layerIdx])
        return elems
    
    #获取所有的下层基本绘图元素，返回一个列表
    #forCompare: 用于比较两个元件是否是同一种,忽略名字/值信息
    def baseDrawElements(self, forCompare=False):
        from .sprint_group import SprintGroup
        elems = [] if forCompare else [self.idText, self.valueText]
        for elem in self.elements:
            if isinstance(elem, SprintGroup):
                elems.extend(elem.baseDrawElements())
            else:
                elems.append(elem)
        return elems

    #返回此元件的所有焊盘
    def getPads(self):
        return [elem for elem in self.baseDrawElements() if isinstance(elem, SprintPad)]

    #刷新元件的定位点，以最左边的焊盘中心为元件定位点
    def updatePos(self):
        padsSize = sorted([pad.pos for pad in self.getPads()], key=itemgetter(0))
        if padsSize:
            self.pos = padsSize[0]
        else:
            self.pos = (self.elements[0].xMin, self.elements[0].yMin)

    #复制一个自身，
    #x/y: 新的原点
    #如果不提供原点，则将内部的坐标都相对自己的定位点做为新原点进行移动
    def cloneToOrigin(self, x: float=None, y: float=None):
        if x is None or y is None:
            x, y = self.pos

        self.updateSelfBbox()
        ins = SprintComponent()
        ins.idText = self.idText.cloneToNewOrigin(x, y)
        ins.valueText = self.valueText.cloneToNewOrigin(x, y)
        ins.comment = self.comment
        ins.package = self.package
        ins.usePickplace = self.usePickplace
        ins.pickRotation = self.pickRotation
        ins.name = self.name
        self.updatePos()
            
        padId = 1
        for elem in self.elements:
            #元件内的焊盘重新编号，从1开始
            if isinstance(elem, SprintPad):
                ins.elements.append(elem.cloneToNewOrigin(x, y, padId))
                padId += 1
            else:
                ins.elements.append(elem.cloneToNewOrigin(x, y))
        ins.updateSelfBbox()
        return ins

    #移动自身的位置
    def moveByOffset(self, offsetX: float, offsetY: float):
        for elem in self.elements:
            elem.moveByOffset(offsetX, offsetY)
        #显式指定过坐标的位号/值标签跟随移动，(0,0)表示未指定(序列化时自动放置在元件上方)
        if (self.idText is not None) and (self.idText.pos != (0, 0)):
            self.idText.moveByOffset(offsetX, offsetY)
        if (self.valueText is not None) and (self.valueText.pos != (0, 0)):
            self.valueText.moveByOffset(offsetX, offsetY)
        self.updateSelfBbox()
        if self.elements:
            self.updatePos()

    #绕指定中心旋转元件，angle为顺时针为正的度数，递归应用到全部子元素
    #位号/值标签的旋转角与镜像标志不参与序列化(toComponentText)，只跟随变换显式坐标
    def rotateBy(self, angle: float, cx: float, cy: float):
        for elem in self.elements:
            elem.rotateBy(angle, cx, cy)
        if (self.idText is not None) and (self.idText.pos != (0, 0)):
            self.idText.rotateBy(angle, cx, cy)
        if (self.valueText is not None) and (self.valueText.pos != (0, 0)):
            self.valueText.rotateBy(angle, cx, cy)
        self.updateSelfBbox()
        if self.elements:
            self.updatePos()

    #绕竖直线x=cx做水平镜像(左右翻转)，递归应用到全部子元素
    def mirrorHorzBy(self, cx: float):
        for elem in self.elements:
            elem.mirrorHorzBy(cx)
        if (self.idText is not None) and (self.idText.pos != (0, 0)):
            self.idText.mirrorHorzBy(cx)
        if (self.valueText is not None) and (self.valueText.pos != (0, 0)):
            self.valueText.mirrorHorzBy(cx)
        self.updateSelfBbox()
        if self.elements:
            self.updatePos()

    #绕水平线y=cy做垂直镜像(上下翻转)，递归应用到全部子元素
    def mirrorVertBy(self, cy: float):
        for elem in self.elements:
            elem.mirrorVertBy(cy)
        if (self.idText is not None) and (self.idText.pos != (0, 0)):
            self.idText.mirrorVertBy(cy)
        if (self.valueText is not None) and (self.valueText.pos != (0, 0)):
            self.valueText.mirrorVertBy(cy)
        self.updateSelfBbox()
        if self.elements:
            self.updatePos()
