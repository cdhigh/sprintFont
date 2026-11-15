#!/usr/bin/env python3
# -*- coding:utf-8 -*-
# Sprint-Layout PCB 导出为嘉立创 (JLCPCB) SMT 标准 BOM 和 Pick and Place (CPL) 文件
# Author: cdhigh <https://github.com/cdhigh>

import os, re, csv, builtins
from collections import defaultdict
from sprint_struct.sprint_element import LAYER_C1, LAYER_C2
from sprint_struct.sprint_component import SprintComponent
from sprint_struct.sprint_group import SprintGroup

try:
    _ = builtins._
except AttributeError:
    _ = lambda s: s

#自然排序键函数，确保位号按 R1, R2, R10 排序而非 R1, R10, R2
def naturalKey(s):
    return [int(text) if text.isdigit() else text.lower() for text in re.split(r'(\d+)', str(s))]

#保留4位小数，返回干净的数字表示
def r4(value):
    try:
        val = round(float(value), 4)
        return int(val) if val.is_integer() else val
    except:
        return 0

class JlcpcbGenerator:
    #textIo: SprintTextIO对象
    #pcbHeight: PCB板高(mm)，用于Y轴翻转以对齐Gerber坐标
    #mirrorY: 是否翻转Y轴(默认True，Text-IO为原点左上Y向下，Gerber和CPL坐标原点通常为左下Y向上)
    #mode: 'both'(同时生成BOM和CPL), 'bom'(仅生成BOM), 'cpl'(仅生成CPL)
    def __init__(self, textIo, pcbHeight=0, mirrorY=True, mode='both'):
        self.textIo = textIo
        self.pcbHeight = float(pcbHeight or 0)
        self.mirrorY = mirrorY
        self.mode = mode or 'both'
        if self.pcbHeight > 0:
            self.originY = self.pcbHeight
        elif self.textIo.pcbHeight and self.textIo.pcbHeight > 0:
            self.originY = self.textIo.pcbHeight
        elif self.textIo.yMax != float('-inf'):
            self.originY = self.textIo.yMax
        else:
            self.originY = 0

    #计算Y坐标在Gerber坐标系下的值
    def _transformY(self, y):
        if self.mirrorY:
            return r4(self.originY - y)
        return r4(y)

    #收集板上所有的SprintComponent实例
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

    #判断元件是否为参与贴片/导出的有效SMT元件
    @staticmethod
    def isSmtComponent(comp):
        #显式不贴片 (DNP)
        if comp.usePickplace is False:
            return False
        #必须设置封装名称，未设置封装的元件不参与贴片 (与Sprint-Layout行为一致)
        if not comp.package or not comp.package.strip():
            return False
        return True

    #收集板上参与 SMT 贴片的有效元件
    def getComponents(self):
        allComps = self.getAllComponents()
        #若板上存在带有有效LCSC料号的元件，以LCSC料号作为待导出元件的判定准则
        lcscComps = []
        for c in allComps:
            cCol, pkg, lcscPart = self.extractPartInfo(c)
            if lcscPart:
                lcscComps.append(c)

        if lcscComps:
            return lcscComps
        else:
            #整板均未指定LCSC料号时，回退为导出所有带封装且未禁用贴片的元件
            return [c for c in allComps if self.isSmtComponent(c)]

    #提取元件规格和立创料号
    @staticmethod
    def extractPartInfo(comp):
        compName = comp.compName.strip()
        value = comp.valueText.text.strip()
        comment = comp.comment.strip()
        package = comp.package.strip()

        #提取LCSC器件编号 (例如 C25804, C999，至少3位数字，避免误匹配C1/C2等电容位号)
        lcscPart = ''
        m = re.search(r'\b(C\d{3,})\b', comment, re.IGNORECASE)
        if m:
            lcscPart = m.group(1).upper()
        else:
            m = re.search(r'\b(C\d{3,})\b', value, re.IGNORECASE)
            if m:
                lcscPart = m.group(1).upper()

        #提取Comment规格列（优先使用value，其次使用comment中除LCSC料号外的文本，若均无则保持为空字符串）
        commentCol = ''
        if value:
            if lcscPart and (value.upper() == lcscPart):
                commentCol = ''
            elif lcscPart:
                cleaned = re.sub(r'\b' + lcscPart + r'\b', '', value, flags=re.IGNORECASE).strip()
                commentCol = cleaned if cleaned else value
            else:
                commentCol = value
        elif comment:
            if lcscPart and (comment.upper() == lcscPart):
                commentCol = ''
            elif lcscPart:
                cleaned = re.sub(r'\b' + lcscPart + r'\b', '', comment, flags=re.IGNORECASE).strip()
                commentCol = cleaned
            else:
                commentCol = comment

        return commentCol, package, lcscPart

    #构建BOM数据行
    #返回: (headers, rows)
    def buildBomData(self, comps=None):
        if comps is None:
            comps = self.getComponents()

        headers = ['Comment', 'Designator', 'Footprint', 'LCSC Part #']
        groups = defaultdict(list)

        for comp in comps:
            compName = comp.compName.strip()
            commentCol, package, lcscPart = self.extractPartInfo(comp)
            groupKey = (commentCol, package, lcscPart)
            groups[groupKey].append(compName)

        rows = []
        for (commentCol, package, lcscPart), desList in groups.items():
            sortedDes = sorted(desList, key=naturalKey)
            rows.append([commentCol, ', '.join(sortedDes), package, lcscPart])

        #按每行第一个位号的自然顺序排序
        rows.sort(key=lambda r: naturalKey(r[1].split(',')[0]))
        return headers, rows

    #构建CPL坐标数据行
    #返回: (headers, rows)
    def buildCplData(self, comps=None):
        if comps is None:
            comps = self.getComponents()

        #JLCPCB 推荐列顺序: Designator, Mid X, Mid Y, Layer, Rotation
        headers = ['Designator', 'Mid X', 'Mid Y', 'Layer', 'Rotation']
        rows = []

        for comp in comps:
            des = comp.compName.strip()
            #使用与Sprint-Layout原生默认导出完全一致的焊盘中心算法(Center Copper)，以全部铜皮焊盘(PAD/SMDPAD)外接矩形为基准
            cx, cy = comp.centroid(mode='copper')
            midX = r4(cx)
            midY = self._transformY(cy)

            rot = comp.pickRotation if (comp.pickRotation is not None) else 0.0
            rotation = r4(rot % 360)
            layer = 'Bottom' if (comp.layerIdx == LAYER_C2) else 'Top'

            rows.append([des, midX, midY, layer, rotation])

        #按位号自然排序
        rows.sort(key=lambda r: naturalKey(r[0]))
        return headers, rows

    #验证板上元件信息的合法性
    #返回: (errors, warnings)
    def validate(self):
        errors = []
        warnings = []

        allComps = self.getAllComponents()
        smtComps = self.getComponents()

        if not smtComps:
            errors.append(_("No SMT components with package found on the board."))
            return errors, warnings

        #3.1.1 检查待导出元件中是否有禁用贴片或缺少封装的
        disabledPnp = [c.compName.strip() or '?' for c in smtComps if c.usePickplace is False]
        if disabledPnp:
            errors.append(_("Component(s) have LCSC Part # but Pick & Place is disabled: {}").format(', '.join(disabledPnp)))

        missingPkg = [c.compName.strip() or '?' for c in smtComps if not c.package.strip()]
        if missingPkg:
            errors.append(_("Component(s) to be exported have empty Package: {}").format(', '.join(missingPkg)))

        #3.1.2 检查 Designator 不能为空 (针对待导出元件)
        emptyDesComps = [c for c in smtComps if not c.compName.strip()]
        if emptyDesComps:
            errors.append(_("{} SMT component(s) have an empty Designator.").format(len(emptyDesComps)))

        #3.1.3 检查 Designator 不能末尾为问号 (未分配位号，如 R?, C?)
        qmarkComps = [c.compName.strip() for c in smtComps if c.compName.strip().endswith('?')]
        if qmarkComps:
            errors.append(_("Designators ending with '?' (unannotated components): {}").format(', '.join(qmarkComps)))

        #3.1.4 检查 Designator 不能有重复
        desCount = defaultdict(list)
        for c in smtComps:
            name = c.compName.strip()
            if name:
                desCount[name.upper()].append(name)

        duplicates = [names[0] for upper, names in desCount.items() if len(names) > 1]
        if duplicates:
            sortedDups = sorted(duplicates, key=naturalKey)
            errors.append(_("Duplicate designators found: {}").format(', '.join(sortedDups)))

        #3.2 检查相同器件不同料号，防止可能的人工输入错误
        specMap = defaultdict(list) # (commentCol, package) -> list of (compName, lcscPart)
        lcscToSpecs = defaultdict(list) # lcscPart -> list of (partKey, compName)

        for comp in smtComps:
            compName = comp.compName.strip()
            if not compName:
                continue
            commentCol, package, lcscPart = self.extractPartInfo(comp)
            partKey = (commentCol, package)
            specMap[partKey].append((compName, lcscPart))
            if lcscPart:
                lcscToSpecs[lcscPart].append((partKey, compName))

        #检查是否有未导出但规格相同(同Value同Package)的元件漏填了LCSC料号
        exportedLcscSpecs = {partKey: lcsc for partKey, items in specMap.items() for _, lcsc in items if lcsc}
        candidateComps = [c for c in allComps if (c not in smtComps) and c.package.strip()]
        for c in candidateComps:
            cName = c.compName.strip()
            if not cName:
                continue
            cVal, cPkg, cLcsc = self.extractPartInfo(c)
            cKey = (cVal, cPkg)
            if (not cLcsc) and (cKey in exportedLcscSpecs):
                specMap[cKey].append((cName, ''))

        #检查 A & B: 相同规格器件的立创料号一致性
        for (val, pkg), items in specMap.items():
            nonEmptyLcsc = defaultdict(list)
            for des, lcsc in items:
                if lcsc:
                    nonEmptyLcsc[lcsc].append(des)

            if len(nonEmptyLcsc) > 1:
                details = ', '.join([f"{lcsc} ({', '.join(sorted(desList, key=naturalKey))})" for lcsc, desList in nonEmptyLcsc.items()])
                warnings.append(_("Same component '{}' ({}) has different LCSC part numbers: {}").format(val, pkg, details))
            elif len(nonEmptyLcsc) == 1:
                emptyComps = [des for des, lcsc in items if not lcsc]
                if emptyComps:
                    assignedLcsc = list(nonEmptyLcsc.keys())[0]
                    assignedComps = list(nonEmptyLcsc.values())[0]
                    warnings.append(_("Same component '{}' ({}) has inconsistent LCSC numbers: [{}] on {}, but missing on {}").format(
                        val, pkg, assignedLcsc, ', '.join(sorted(assignedComps, key=naturalKey)), ', '.join(sorted(emptyComps, key=naturalKey))))

        #检查 C: 相同立创料号赋给了不同规格的器件
        for lcsc, specList in lcscToSpecs.items():
            specs = set(spec for spec, _ in specList)
            if len(specs) > 1:
                specDesc = []
                for sp in sorted(specs):
                    compsForSp = [des for s, des in specList if s == sp]
                    specDesc.append(f"'{sp[0]}' ({sp[1]}): {', '.join(sorted(compsForSp, key=naturalKey))}")
                warnings.append(_("LCSC part number '{}' is assigned to different components: {}").format(lcsc, ' vs '.join(specDesc)))

        return errors, warnings

    #写入单份CSV文件
    def _writeCsv(self, filePath, headers, rows):
        with open(filePath, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            writer.writerows(rows)

    #导出单独的BOM文件
    def exportBom(self, filePath, ignoreErrors=False):
        if not ignoreErrors:
            errors, warnings = self.validate()
            if errors:
                return '\n'.join(errors)
        comps = self.getComponents()
        if not comps:
            return 'No valid SMT components found on the board'
        try:
            headers, rows = self.buildBomData(comps)
            self._writeCsv(filePath, headers, rows)
            return ''
        except Exception as e:
            return str(e)

    #导出单独的CPL文件
    def exportCpl(self, filePath, ignoreErrors=False):
        if not ignoreErrors:
            errors, warnings = self.validate()
            if errors:
                return '\n'.join(errors)
        comps = self.getComponents()
        if not comps:
            return 'No valid SMT components found on the board'
        try:
            headers, rows = self.buildCplData(comps)
            self._writeCsv(filePath, headers, rows)
            return ''
        except Exception as e:
            return str(e)

    #主导出接口
    #outputFile: 目标文件全路径名
    #返回空字符串表示成功，非空字符串为错误信息
    def generate(self, outputFile, ignoreErrors=False):
        if not ignoreErrors:
            errors, warnings = self.validate()
            if errors:
                return '\n'.join(errors)

        comps = self.getComponents()
        if not comps:
            return 'No valid SMT components found on the board'

        try:
            if self.mode == 'bom':
                headers, rows = self.buildBomData(comps)
                self._writeCsv(outputFile, headers, rows)
            elif self.mode == 'cpl':
                headers, rows = self.buildCplData(comps)
                self._writeCsv(outputFile, headers, rows)
            else:
                #同时生成 BOM 和 CPL 文件
                rootName, ext = os.path.splitext(outputFile)
                lowerRoot = rootName.lower()
                if lowerRoot.endswith('_bom'):
                    base = rootName[:-4]
                elif lowerRoot.endswith('_cpl'):
                    base = rootName[:-4]
                else:
                    base = rootName

                bomFile = f"{base}_BOM.csv"
                cplFile = f"{base}_CPL.csv"

                bomHeaders, bomRows = self.buildBomData(comps)
                self._writeCsv(bomFile, bomHeaders, bomRows)

                cplHeaders, cplRows = self.buildCplData(comps)
                self._writeCsv(cplFile, cplHeaders, cplRows)

            return ''
        except Exception as e:
            return str(e)
