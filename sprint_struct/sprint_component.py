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
    #算法直接逆向提取自 Sprint-Layout 6.0 官方主程序 layout60.exe 中的元件中心计算函数 0x63bd2c：
    #1. 取元件旋转角度 rot (优先取 pickRotation，无则由焊盘 rotation 换算)；
    #2. 计算 rem = round(rot) % 90 (Delphi 运行时 _llmod 对 90 度取模)；
    #3. 若 rem == 0 (0°, 90°, 180°, 270°)，直接计算图元轴对齐包围盒 (AABB) 中心；
    #4. 若 rem != 0，先将图元绕原点 (0, 0) 旋转 -rem 度消除非 90° 倾斜；
    #   计算旋转后图元的外接矩形中心 (midX, midY)；
    #   再将中心点绕原点 (0, 0) 正向旋转 +rem 度恢复，与 Sprint-Layout 贴片数据导出 100% 保持 1:1 吻合。
    def centroid(self, mode='copper'):
        from utils.comm_utils import pointAfterRotated
        from .sprint_pad import PAD_FORM_SQUARE, PAD_FORM_OCTAGON, SprintPad

        rot = getattr(self, 'pickRotation', None)
        if rot is None:
            for p in self.getPads():
                r = getattr(p, 'rotation', 0) or 0
                if r:
                    rot = (360 - r) % 360
                    break
        rot = float(rot or 0)
        rem = round(rot) % 90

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

        if not elems:
            return (0.0, 0.0)

        boxes = []
        for e in elems:
            if isinstance(e, SprintPad):
                rx, ry = (e.pos[0], e.pos[1]) if rem == 0 else pointAfterRotated(e.pos[0], e.pos[1], 0.0, 0.0, -rem)
                cur_rot = (getattr(e, 'rotation', 0) or 0) - rem
                if e.padType == 'SMDPAD':
                    rad = math.radians(cur_rot)
                    hw = (abs(e.sizeX * math.cos(rad)) + abs(e.sizeY * math.sin(rad))) / 2.0
                    hh = (abs(e.sizeX * math.sin(rad)) + abs(e.sizeY * math.cos(rad))) / 2.0
                else:
                    if e.form in (PAD_FORM_SQUARE, PAD_FORM_OCTAGON):
                        rad = math.radians(cur_rot)
                        hw = hh = (e.size / 2.0) * (abs(math.cos(rad)) + abs(math.sin(rad)))
                    else:
                        hw = hh = e.size / 2.0
                boxes.append((rx - hw, ry - hh, rx + hw, ry + hh))
            elif hasattr(e, 'points') and e.points:
                hw = getattr(e, 'width', 0) / 2.0
                for pt in e.points:
                    rx, ry = (pt[0], pt[1]) if rem == 0 else pointAfterRotated(pt[0], pt[1], 0.0, 0.0, -rem)
                    boxes.append((rx - hw, ry - hw, rx + hw, ry + hw))
            elif hasattr(e, 'center'):
                rx, ry = (e.center[0], e.center[1]) if rem == 0 else pointAfterRotated(e.center[0], e.center[1], 0.0, 0.0, -rem)
                r = getattr(e, 'radius', 0) + getattr(e, 'width', 0) / 2.0
                boxes.append((rx - r, ry - r, rx + r, ry + r))

        xmin = min(b[0] for b in boxes)
        ymin = min(b[1] for b in boxes)
        xmax = max(b[2] for b in boxes)
        ymax = max(b[3] for b in boxes)
        midX = (xmin + xmax) / 2.0
        midY = (ymin + ymax) / 2.0
        
        if rem == 0:
            return midX, midY
        return pointAfterRotated(midX, midY, 0.0, 0.0, rem)
        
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
