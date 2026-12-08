#!/usr/bin/env python3
#-*- coding:utf-8 -*-
"""
Sprint-Layout v6 2022及以上版本的插件
Author: cdhigh <https://github.com/cdhigh>
==========================
使用cx_freeze打包
cxfreeze --base-name=Win32GUI --icon=app.ico sprintFont.py
==========================
使用pyinstaller打包
-F: 打包为单文件模式
-D: 打包为文件夹模式
-w: windows执行系统，不弹出cmd命令行
-i: 图标
pyinstaller.exe -F -w -i app.ico sprintFont.py
==========================
使用Nuitka打包，Nuitka打包时目录不能有中文名，打包完成后可以
python -m nuitka --standalone --onefile --windows-disable-console --show-progress --plugin-enable=tk-inter --windows-icon-from-ico=./app.ico  sprintFont.py
python -m nuitka --standalone --windows-disable-console --show-progress --plugin-enable=tk-inter --windows-icon-from-ico=./app.ico sprintFont.py
"""
import os, sys, locale, json, threading, queue, datetime, pickle
import math, gettext, itertools, glob
from functools import partial
from fontTools.ttLib import ttFont, ttCollection
from ui.sprint_font_ui import *
from tkinter import filedialog, simpledialog, Label
from utils.comm_utils import *
from utils.widget_right_click import rightClicker
import sprint_struct.sprint_textio as sprint_textio
from conversion.lceda_to_sprint import LcComponent
from sprint_struct.sprint_export_dsn import PcbRule, SprintExportDsn
from app.config_manager import ConfigManager, DEFAULT_MCP_PORT
from app.font_operations import FontOperations
from app.footprint_svg_handler import FootprintSvgHandler
from app.autorouter_handler import AutorouterHandler
from app.pcb_enhancements import PcbEnhancements
#注意：app.mcp_server不能在此导入(其依赖的http.server导入耗时约0.6s)，
#已改为在MCP后台启动线程中延迟导入，见getMcpServer

__Version__ = "1.13"
__DATE__ = "20261207"
__AUTHOR__ = "cdhigh"

#DEBUG_IN_FILE = r'G:/Downloads/Example1.txt'

#在Windows10及以上系统，用户字体目录为：C:\Users\%USERNAME%\AppData\Local\Microsoft\Windows\Fonts
WIN_DIR = os.getenv('WINDIR')
FONT_DIR = os.path.join(WIN_DIR if WIN_DIR else "c:/windows", "fonts")

if getattr(sys, 'frozen', False): #在cxFreeze打包后
    MODULE_PATH = os.path.dirname(sys.executable)
    #basePath = sys._MEIPASS #for pyinstaller
    #os.environ['TCL_LIBRARY'] = os.path.join(basePath, 'tcl', 'tcl8.6')
    #os.environ['TK_LIBRARY'] = os.path.join(basePath, 'tk', 'tk8.6')
else:
    MODULE_PATH = os.path.dirname(os.path.abspath(__file__))

CFG_FILENAME = "config.json"
I18N_PATH = os.path.join(MODULE_PATH, 'i18n')

#目前支持的语种，语种代码全部为小写
SUPPORTED_LANGUAGES = ('en', 'zh_cn', 'de', 'es', 'pt', 'fr', 'ru', 'tr')

STABAR_INFO_INPUT_FILE = 0
STABAR_INFO_RELEASES = 1
STABAR_INFO_ISSUES = 2
STABAR_INFO_NUM = 3

#Sprint-Layout的插件返回码定义
#0: = 中止/无动作
#1: = 完全替换元素，Sprint-Layout删除选中的项目并将其替换为插件输出文件中的新项目。
#2: = 绝对添加元素，Sprint-Layout从插件输出文件中插入新元素。不会删除任何项目。
#3: = 相对替换元素，Sprint-Layout从插件输出文件中删除标记的元素和新元素“粘”到鼠标上，并且可以由用户放置。
#4: = 相对添加元素，插件输出文件中的新元素“粘”在鼠标上，并且可以由用户放置。不会删除任何项目。
RETURN_CODE_NONE = 0
RETURN_CODE_REPLACE_ALL = 1
RETURN_CODE_INSERT_ALL = 2
RETURN_CODE_REPLACE_STICKY = 3
RETURN_CODE_INSERT_STICKY = 4

URI_RELEASES = 'https://github.com/cdhigh/sprintFontRelease/releases'
URI_ISSUES = 'https://github.com/cdhigh/sprintFontRelease/issues'

class Application(Application_ui):
    def __init__(self, master=None):
        Application_ui.__init__(self, master)
        self.version = __Version__
        
        # 初始化配置管理器
        self.configManager = ConfigManager(self, MODULE_PATH, CFG_FILENAME, I18N_PATH, SUPPORTED_LANGUAGES)
        self.configManager.loadConfig()
        self.configManager.initI18n()
        self.cfg = self.configManager.cfg
        self.language = self.configManager.language
        self.sysLanguge = self.configManager.sysLanguge
        self.backupCount = str_to_int(self.configManager.cfg.get('backupCount', '5'), 5)
        self.historyNum = str_to_int(self.configManager.cfg.get('historyNum', '5'), 5)
        self.history = self.configManager.cfg.get('history', [])
        self.history = list(self.history) if isinstance(self.history, list) else []
        
        self.retranslateUi()
        self.master.title('sprintFont v{}'.format(self.version))

        #width = str_to_int(self.master.geometry().split('x')[0])
        #if (width > 16): #状态栏仅使用一个分栏，占满全部空间
        self.staBar.panelwidth(0, 92) #Label的width的单位为字符个数，右侧留出齿轮入口的位置
        self.txtFontSize = 14
        self.fontTryTime = 0

        #当前版本信息
        self.versionJson = None
        self.lastCheckUpdate = 0 #最后一次检查更新的时间戳
        self.checkUpdateFrequency = 30
        self.skipVersion = ''
        self.easyEdaSite = ''

        #这三行代码是修正python3.7的treeview颜色设置不生效的BUG，其他版本可能不需要
        #fixed_map = lambda op: [elm for elm in style.map("Treeview", query_opt=op) if elm[:2] != ("!disabled", "!selected")]
        #style = Style() #in ttk package
        #style.map("Treeview", foreground=fixed_map("foreground"), background=fixed_map("background"))

        self.treRules.configure(columns=['Item', 'Value'])
        self.treRules.configure(show='') #'headings'
        self.treRules.configure(selectmode='browse') #只允许单行选择
        #self.treRules.tag_configure('gray_row', background='#cccccc')
        #设置反转字体背景的下拉框字体
        popdown = self.master.tk.call("ttk::combobox::PopdownWindow", self.cmbCapLeft)
        self.master.tk.call(f"{popdown}.f.l", "configure", "-font", '{Times New Roman} 14 bold')
        popdown = self.master.tk.call("ttk::combobox::PopdownWindow", self.cmbCapRight)
        self.master.tk.call(f"{popdown}.f.l", "configure", "-font", '{Times New Roman} 14 bold')
        
        self.wirePairTuner = None
        self.wirePairTextIo = None
        self.teardropImage = None
        self.roundedTrackImage = None
        self.singleWirePairImage = None
        self.doubleWirePairImage = None
        self.pcbRule = PcbRule()

        #绑定额外的事件处理函数
        self.bindWidgetEvents()

        #分析Sprint-Layout传入的参数
        self.getSprintApiData()

        #初始化MCP服务器相关的状态和板图数据
        self.mcpExitRequest = None
        self.settingsDialog = None
        self.initMcpBoard()

        self.populateWidgets()
        self.configManager.restoreConfig()

        #初始化MCP服务器状态(不自动启动，由用户在设置对话框中手动启动)
        self.initMcpServer()

        #初始化设置对话框的入口：状态栏右侧齿轮
        self.initSettingsEntries()

        #窗口关闭按钮走统一的安全退出流程(确保MCP服务器等后台资源被关闭)
        self.master.protocol('WM_DELETE_WINDOW', self.onWindowClose)

        #TODO
        if globals().get('DEBUG_IN_FILE') and not self.inFileName:
            self.inFileName = DEBUG_IN_FILE
        
        self.setWidgetsState()
            
        #显示输入文件名或显示单独执行模式字符串
        self.statusBarInfoIdx = 0
        self.updateStatusBar()

        #版本更新检查，启动5s后检查一次更新
        self.master.after(5000, self.periodicCheckUpdate)
        #self.txtMain.focus_set()

    #安全退出程序，确保焦点正确返回给Sprint-Layout
    def safeExit(self, returnCode=RETURN_CODE_NONE):
        #确保MCP服务器和尚未触发的延时启动任务被关闭
        self.shutdownMcpServer()
        self.master.update()
        self.master.quit()
        self.destroy()
        sys.exit(returnCode)

    #点击窗口关闭按钮(如独立模式直接点X)的统一处理
    def onWindowClose(self, event=None):
        self.safeExit(RETURN_CODE_NONE)
    
    #分析Sprint-Layout传入的参数
    def getSprintApiData(self):
        realArgs = sys.argv[1:]
        self.inFileName = realArgs[0] if realArgs else '' #第二个参数为临时文件名
        self.outFileName = ''
        if self.inFileName and not os.path.isfile(self.inFileName):
            self.inFileName = ''

        w = next((a[3:] for a in realArgs if a.startswith('/W:')), '0')
        h = next((a[3:] for a in realArgs if a.startswith('/H:')), '0')
        self.pcbWidth = str_to_int(w) / 10000
        self.pcbHeight = str_to_int(h) / 10000
        self.pcbAll = ('/A' in realArgs) #如果是整板导出，则有此参数

    #初始化时设置各控件使能状态
    def setWidgetsState(self):
        #输出文件名为输入文件名加一个 "_out"
        if self.inFileName:
            inExts = os.path.splitext(self.inFileName)
            self.outFileName = '{}_out{}'.format(inExts[0], inExts[1] if (len(inExts) > 1) else '')
            if not self.pcbAll:
                self.cmdExportDsn.configure(state='disabled')
                self.cmdImportSes.configure(state='disabled')
                self.lblAutoRouterTips.setText(_("Please deselect all items before launching the plugin"))
                self.lblAutoRouterTips.configure(foreground='red')
                #self.cmdRemoveTeardrops.configure(state='disabled')
        else: #单独执行, 禁止一些功能
            self.cmdOk.configure(state='disabled')
            self.cmdOkFootprint.configure(state='disabled')
            self.cmdExport.configure(state='disabled')
            self.cmdOkSvg.configure(state='disabled')
            self.cmdImportSes.configure(state='disabled')
            self.cmdExportDsn.configure(state='disabled')
            self.lblSaveAsAutoRouter.configure(state='disabled')
            self.cmdAddTeardrops.configure(state='disabled')
            self.cmdRemoveTeardrops.configure(state='disabled')
            self.cmdRoundedTrackConvert.configure(state='disabled')
            self.lblSaveAsRoundedTrack.configure(state='disabled')
            self.cmdOpenWirePairTuner.configure(state='disabled')
            self.cmdOkWirePair.configure(state='disabled')
            self.lblSaveAsWirePair.configure(state='disabled')
            self.cmdBulkEditOk.configure(state='disabled')
            self.lblBulkEditSaveAs.configure(state='disabled')
        
    #多页控件的当前页面发生改变，初始化对应页面的控件
    def tabStrip_NotebookTabChanged(self, event):
        TAB_FONT = 0
        TAB_FOOTPRINT = 1
        TAB_EXPORT = 2
        TAB_SVG = 3
        TAB_AUTOROUTER = 4
        TAB_TEARDROP = 5
        TAB_ROUNDEDTRACK = 6
        TAB_WIREPAIR = 7
        TAB_BULKEDIT = 8
        try:
            tabNo = self.getCurrentTabStripTab()
            if tabNo == TAB_FONT:
                self.txtMain.focus_set()
            elif tabNo == TAB_FOOTPRINT:
                self.txtFootprintFile.focus_set()
            elif tabNo == TAB_EXPORT:
                self.txtExportFile.focus_set()
            elif tabNo == TAB_SVG:
                self.txtSvgFile.focus_set()
            elif tabNo == TAB_AUTOROUTER:
                self.txtDsnFile.focus_set()
            elif tabNo == TAB_TEARDROP:
                if not self.teardropImage:
                    from ui.teardrop_image import teardropImageData
                    self.teardropImage = PhotoImage(data=teardropImageData)
                    self.picTeardrops.create_image(0, 0, image=self.teardropImage, anchor=NW)
                self.cmbhPercent.focus_set()
            elif tabNo == TAB_ROUNDEDTRACK:
                if not self.roundedTrackImage:
                    from ui.rounded_track_image import roundedTrackImageData, roundedTrackImageDataCn
                    lang = self.language or self.sysLanguge
                    imgData = roundedTrackImageDataCn if lang.startswith('zh') else roundedTrackImageData
                    self.roundedTrackImage = PhotoImage(data=imgData)
                    self.picRoundedTrack.create_image(0, 0, image=self.roundedTrackImage, anchor=NW)
                self.cmbRoundedTrackType.focus_set()
            elif tabNo == TAB_WIREPAIR:
                self.initWirePair()
                self.cmbWirePairType.focus_set()
            elif tabNo == TAB_BULKEDIT:
                self.cmbBulkEditTarget.focus_set()
        except Exception as e:
            print(str(e))
            #pass

    #获取多页控件的当前页面
    def getCurrentTabStripTab(self):
        try:
            return self.tabStrip.index(self.tabStrip.select())
        except:
            return -1

    #设置多页控件的当前页面, 0-第一个页面
    def setCurrentTabStripTab(self, tabNo: int):
        tabs = self.tabStrip.tabs()
        if 0 <= tabNo < len(tabs):
            self.tabStrip.select(tabs[tabNo])

    #绑定额外的事件处理函数
    def bindWidgetEvents(self):
        #绑定文件文本框的回车事件
        self.txtFootprintFile.bind('<Return>', self.txtFootprintFile_Return)
        self.txtSvgFile.bind('<Return>', self.txtSvgFile_Return)

        #绑定文本控件的右键菜单
        self.txtMain.bind('<Button-3>', rightClicker, add=False)
        self.txtFootprintFile.bind('<Button-3>', rightClicker, add=False)
        self.txtSvgFile.bind('<Button-3>', rightClicker, add=False)

        #绑定状态栏的双击事件
        self.staBar.lbls[0].bind('<Double-Button-1>', self.staBar_Double_Button_1)

        #导入SES时如果按住Shift点击按钮则弹出菜单，提供更多的导入选择
        self.cmdImportSes.bind('<Shift-Button-1>', self.cmdImportSes_Shift_Button_1)
        self.mnuImportSes = Menu(self.master, tearoff=0)
        self.mnuImportSes.add_command(label=_("Import all (remove routed ratsnests)"), command=partial(self.cmdmnuImportSes, trimRatsnestMode='trimRouted', trackOnly=False))
        self.mnuImportSes.add_command(label=_("Import all (remove all ratsnests)"), command=partial(self.cmdmnuImportSes, trimRatsnestMode='trimAll', trackOnly=False))
        self.mnuImportSes.add_command(label=_("Import all (keep all ratsnests)"), command=partial(self.cmdmnuImportSes, trimRatsnestMode='keepAll', trackOnly=False))
        self.mnuImportSes.add_command(label=_("Import auto-routed tracks only"), command=partial(self.cmdmnuImportSes, trimRatsnestMode='trimRouted', trackOnly=True))

    #判断是否需要检查更新，如果需要，另外开一个线程进行后台检查
    #此函数在程序启动后5s才会得到执行
    def periodicCheckUpdate(self):
        if (self.checkUpdateFrequency <= 0):
            return

        #一个月检查一个更新
        now = datetime.datetime.now()
        if ((not self.lastCheckUpdate) or ((now - self.lastCheckUpdate).days >= self.checkUpdateFrequency)):
            self.lastCheckUpdate = now
            try:
                self.thVersionCheck = threading.Thread(target=self.versionCheckThread, daemon=True)
                self.thVersionCheck.start()
            except:
                pass

    #初始化填充界面控件
    def populateWidgets(self):
        self.fontOps = FontOperations(self, MODULE_PATH, FONT_DIR)
        self.footprintSvgHandler = FootprintSvgHandler()
        self.autorouterHandler = AutorouterHandler()
        self.pcbEnhancements = PcbEnhancements(self.pcbWidth, self.pcbHeight)
        
        #获取系统已安装的字体列表
        #启动一个新的线程在后台更新字体列表，避免启动过慢
        self.fontNameMap = {}
        try:
            self.fontNameQueue = queue.Queue(5)
            #daemon=True 可以让子线程在主线程退出后自动销毁
            self.fontThread = threading.Thread(target=self.fontOps.generateFontFileNameMap, args=(self.fontNameQueue,), daemon=True)
            self.fontThread.start()
            #启动after方法，每隔500ms确认一次是否已经获取到字体列表
            self.master.after(500, self.populateFontCombox)
        except Exception as e: #如果启动线程失败，就直接在这里更新
            print('create thread failed: {}'.format(str(e)))
            self.populateFontCombox(self.fontOps.generateFontFileNameMap())
            
        #字体板层
        self.cmbLayerList = [_("C1 (Front copper)"), _("S1 (Front silkscreen)"), _("C2 (Back copper)"), 
            _("S2 (Back silkscreen)"), _("I1 (Inner copper1)"), _("I2 (Inner copper2)"), _("U (Edge.cuts)"), ]
        self.cmbLayer.configure(values=self.cmbLayerList)
        self.cmbLayer.current(1) #默认为顶层丝印层

        #字体字高
        self.cmbFontHeightList = [1.0, 2.0, 3.0, 4.0]
        self.cmbFontHeight.configure(values=self.cmbFontHeightList)
        self.cmbFontHeight.current(1) #字高默认2mm
        
        #字间距
        self.cmbWordSpacingList = [-0.5, -0.2, 0, 0.2, 0.5, 0.8, 1.0]
        self.cmbWordSpacing.configure(values=self.cmbWordSpacingList)
        self.cmbWordSpacing.current(2)
        
        #字体行间距
        self.cmbLineSpacingList = [-0.5, -0.2, 0, 0.2, 0.5, 1.0, 2.0]
        self.cmbLineSpacing.configure(values=self.cmbLineSpacingList)
        self.cmbLineSpacing.current(2)
        
        #字体平滑程度
        self.cmbSmoothList = [_("Super fine (super slow)"), _("Fine (slow)"), _("Normal"), _("Rough"), _("Super Rough"), ]
        self.cmbSmooth.configure(values=self.cmbSmoothList)
        self.cmbSmooth.current(2)
        self.cmbSvgSmooth.configure(values=self.cmbSmoothList)
        self.cmbSvgSmooth.current(2)

        #字体反转背景
        self.cmbPaddingList = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
        self.cmbPadding.configure(values=self.cmbPaddingList)
        self.cmbPadding.current(0)
        self.cmbPadding.configure(state='disabled')
        self.cmbCapLeftList = ['  [', '  \\', '  /', '  (', '  <', '  >']
        self.cmbCapLeft.configure(values=self.cmbCapLeftList)
        self.cmbCapLeft.current(0)
        self.cmbCapLeft.configure(state='disabled')
        self.cmbCapRightList = ['  ]', '  \\', '  /', '  )', '  <', '  >']
        self.cmbCapRight.configure(values=self.cmbCapRightList)
        self.cmbCapRight.current(0)
        self.cmbCapRight.configure(state='disabled')

        #导出板层设置
        self.cmbExportLayerList = [_("All layers"), _("C1 (Front copper)"), _("S1 (Front silkscreen)"), _("C2 (Back copper)"), 
            _("S2 (Back silkscreen)"), _("I1 (Inner copper1)"), _("I2 (Inner copper2)"), _("U (Edge.cuts)"), ]
        self.cmbExportLayer.configure(values=self.cmbExportLayerList)
        self.cmbExportLayer.current(0)
        self.lblExportFormat.setText(_('Format'))
        self.supportedExportFormats = {_("Kicad PCB File"): "*.kicad_pcb", _("EasyEDA JSON File"): "*.json",
            _("OpenSCAD File"): "*.scad", _("Layered OpenSCAD File"): "*.scad", 
            _("SVG File"): "*.svg", _("DXF File"): "*.dxf",
            _("JLCPCB SMT Files (BOM+CPL)"): "*.csv",
            _("Interactive HTML BOM"): "*.html",}
        self.cmbExportFormatList = list(self.supportedExportFormats.keys())
        self.cmbExportFormat.config(values=self.cmbExportFormatList)
        self.cmbExportFormat.current(0)

        #SVG/QRCODE选择
        self.cmbSvgQrcodeList = [_("SVG"), _("Qrcode")]
        self.cmbSvgQrcode.configure(values=self.cmbSvgQrcodeList)
        self.cmbSvgQrcode.current(0)

        #SVG生成方法
        self.cmbSvgModeList = [_("Track"), _("Polygon")]
        self.cmbSvgMode.configure(values=self.cmbSvgModeList)
        self.cmbSvgMode.current(0)

        #SVG图像高度
        self.cmbSvgHeightList = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 20.0, 30.0, 40.0, 50.0]
        self.cmbSvgHeight.configure(values=self.cmbSvgHeightList)
        self.cmbSvgHeight.current(9) #SVG图像高度默认10mm

        #SVG板层
        self.cmbSvgLayerList = self.cmbLayerList[:]
        self.cmbSvgLayer.configure(values=self.cmbSvgLayerList)
        self.cmbSvgLayer.current(1)

        #泪滴的比例
        self.cmbhPercentList = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
        self.cmbhPercent.configure(values=self.cmbhPercentList)
        self.cmbhPercent.current(4) #水平比例默认50%
        self.cmbvPercentList = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
        self.cmbvPercent.configure(values=self.cmbvPercentList)
        self.cmbvPercent.current(8) #垂直比例默认90%
        self.cmbTeardropSegsList = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        self.cmbTeardropSegs.configure(values=self.cmbTeardropSegsList)
        self.cmbTeardropSegs.current(9) #默认10个线段
        self.cmbTeardropPadTypeList = [_("PTH pad"), _("SMD pad"), _("PTH/SMD")]
        self.cmbTeardropPadType.configure(values=self.cmbTeardropPadTypeList)
        self.cmbTeardropPadType.current(0)

        #弧形走线
        self.cmbRoundedTrackTypeList = [_("Tangent"), _("Three-point"), _("Bezier")]
        self.cmbRoundedTrackType.configure(values=self.cmbRoundedTrackTypeList)
        self.cmbRoundedTrackType.current(0)
        self.cmbRoundedTrackBigDistanceList = [0.5, 1, 2, 3, 4, 5, 6, 7, 8, 9]
        self.cmbRoundedTrackBigDistance.configure(values=self.cmbRoundedTrackBigDistanceList)
        self.cmbRoundedTrackBigDistance.current(2) #默认2mm
        self.cmbRoundedTrackSmallDistanceList = [0.3, 0.5, 1, 2, 3, 4, 5, 6, 7, 8, 9]
        self.cmbRoundedTrackSmallDistance.configure(values=self.cmbRoundedTrackSmallDistanceList)
        self.cmbRoundedTrackSmallDistance.current(0) #默认0.3mm
        self.cmbRoundedTrackSegsList = [3, 4, 5, 6, 7, 8, 9, 10, 20]
        self.cmbRoundedTrackSegs.configure(values=self.cmbRoundedTrackSegsList)
        self.cmbRoundedTrackSegs.current(7) #默认10个线段

        #导线对长度调整
        self.cmbWirePairTypeList = [_("Single-sided"), _("Double-sided")]
        self.cmbWirePairType.configure(values=self.cmbWirePairTypeList)
        self.cmbWirePairType.current(0)

        #批量修改
        self.cmbBulkEditTargetList = [_("Text"), _("Track"), _("Pad"), _("SMD pad")]
        self.cmbBulkEditTarget.configure(values=self.cmbBulkEditTargetList)
        self.cmbBulkEditTarget.current(0)
        self.cmbBulkTextLayerIf.configure(values=self.cmbLayerList)
        self.cmbBulkTextLayerThen.configure(values=self.cmbLayerList)
        self.cmbBulkTextLayerIf.current(0)
        self.cmbBulkTextLayerThen.current(0)
        self.cmbBulkEditIfOpList = ["==", ">=", "<=", ">", "<", "!="]
        self.cmbBulkTextHeightIfOp.configure(values=self.cmbBulkEditIfOpList)
        self.cmbBulkTextHeightIfOp.current(0)
        self.cmbBulkTextThicknessList = [_("Thin"), _("Normal"), _("Bold")]
        self.cmbBulkTextThicknessIf.configure(values=self.cmbBulkTextThicknessList)
        self.cmbBulkTextThicknessThen.configure(values=self.cmbBulkTextThicknessList)
        self.cmbBulkTextThicknessIf.current(1)
        self.cmbBulkTextThicknessThen.current(1)
        self.cmbBulkTextStyleList = [_("Narrow"), _("Normal"), _("Wide")]
        self.cmbBulkTextStyleIf.configure(values=self.cmbBulkTextStyleList)
        self.cmbBulkTextStyleThen.configure(values=self.cmbBulkTextStyleList)
        self.cmbBulkTextStyleIf.current(1)
        self.cmbBulkTextStyleThen.current(1)
        self.cmbBulkTrackLayerIf.configure(values=self.cmbLayerList)
        self.cmbBulkTrackLayerThen.configure(values=self.cmbLayerList)
        self.cmbBulkTrackLayerIf.current(0)
        self.cmbBulkTrackLayerThen.current(0)
        self.cmbBulkTrackWidthIfOp.configure(values=self.cmbBulkEditIfOpList)
        self.cmbBulkTrackWidthIfOp.current(0)
        self.cmbBulkPadLayerIf.configure(values=self.cmbLayerList)
        self.cmbBulkPadLayerThen.configure(values=self.cmbLayerList)
        self.cmbBulkPadLayerIf.current(0)
        self.cmbBulkPadLayerThen.current(0)
        self.cmbBulkPadSizeIfOp.configure(values=self.cmbBulkEditIfOpList)
        self.cmbBulkPadSizeIfOp.current(0)
        self.cmbBulkPadDrillIfOp.configure(values=self.cmbBulkEditIfOpList)
        self.cmbBulkPadDrillIfOp.current(0)
        self.cmbBulkPadFormIfList = [_("Round"), _("Octagon"), _("Square"),
            _("Round, horizontal"), _("Octagon, horizontal"), _("Rectangle, horizontal"),
            _("Round, vertical"), _("Octagon, vertical"), _("Rectangle, vertical")]
        self.cmbBulkPadFormIf.configure(values=self.cmbBulkPadFormIfList)
        self.cmbBulkPadFormThen.configure(values=self.cmbBulkPadFormIfList)
        self.cmbBulkPadFormIf.current(0)
        self.cmbBulkPadFormThen.current(0)
        self.cmbBulkSmdPadLayerIf.configure(values=self.cmbLayerList)
        self.cmbBulkSmdPadLayerThen.configure(values=self.cmbLayerList)
        self.cmbBulkSmdPadLayerIf.current(0)
        self.cmbBulkSmdPadLayerThen.current(0)
        self.cmbBulkSmdPadSizeXIfOp.configure(values=self.cmbBulkEditIfOpList)
        self.cmbBulkSmdPadSizeYIfOp.configure(values=self.cmbBulkEditIfOpList)
        self.cmbBulkSmdPadSizeXIfOp.current(0)
        self.cmbBulkSmdPadSizeYIfOp.current(0)

        # 记录批量修改面板的基础坐标
        self.bulkEditPlaceInfo = self.frmBulkEditText.place_info()
        self.frmBulkEditTrack.place_forget()
        self.frmBulkEditPad.place_forget()
        self.frmBulkEditSmdPad.place_forget()
        
    #更新字体列表组合框 - 委托给FontOperations
    def populateFontCombox(self, fontMap=None):
        completed = self.fontOps.populateFontCombox(fontMap, self.fontNameQueue)
        if not completed and self.fontTryTime < 10:  # 字体还没准备好
            self.fontTryTime += 1
            self.master.after(500, self.populateFontCombox)  # 延时500ms再试, 最多5s
    
    #保存当前配置数据 - 委托给ConfigManager
    def saveConfig(self):
        # 如果检查到版本更新，则第二天再检查一次
        if self.versionJson:
            self.lastCheckUpdate = datetime.datetime.now() - datetime.timedelta(days=29)
        self.configManager.saveConfig(self.lastCheckUpdate)

    #================= MCP服务器相关 =================
    #初始化MCP服务器的配置变量(端口，由设置对话框读写)
    #注意：板图解析和mcp_server模块的导入都是重量级操作，全部延后到用户手动启动时进行
    #(见startMcpServer/ensureMcpBoardLoaded)，避免拖慢程序启动
    def initMcpBoard(self):
        self.mcpPortVar = StringVar(value=str(DEFAULT_MCP_PORT))
        self.mcpBoardLoaded = False
        self.mcpParseFailed = False #输入板图解析失败时为True，禁止replace整板回写(避免用残缺板图覆盖原板)
        self.mcpInitialElements = []
        self.mcpInitialWidth = self.pcbWidth
        self.mcpInitialHeight = self.pcbHeight
        self.mcpTextIo = sprint_textio.SprintTextIO(self.pcbWidth, self.pcbHeight)
        self.mcpStatusWindow = None #MCP运行状态窗口(模态)，显示期间服务器处于运行状态

    #初始化MCP服务器状态(服务器由设置对话框中手动启动，平时不运行)
    def initMcpServer(self):
        self.mcpServer = None #延迟创建(导入http.server等约0.6s，必须避开启动路径)，见getMcpServer
        self.mcpServerLock = threading.Lock()
        #启动事件轮询，处理MCP线程的回写请求
        self.master.after(500, self.pollMcpEvents)

    #获取MCP服务器实例(首次调用时才导入mcp_server模块并创建实例)
    def getMcpServer(self):
        with self.mcpServerLock:
            if self.mcpServer is None:
                from app.mcp_server import SprintMcpServer
                self.mcpServer = SprintMcpServer(self.mcpTextIo, serverVersion=self.version,
                    pcbRule=self.pcbRule, onApplyRequest=self.requestApplyMcpBoard,
                    pcbAll=self.pcbAll, hasInputFile=bool(self.inFileName))
            return self.mcpServer

    #解析输入临时文件为MCP共享板图并记录初始元素快照(可能耗时，在用户手动启动MCP时同步调用)
    def ensureMcpBoardLoaded(self):
        if self.mcpBoardLoaded:
            return
        server = self.getMcpServer()
        textIo = None
        parseError = ''
        if self.inFileName:
            try:
                if os.path.isfile(self.inFileName) and (os.path.getsize(self.inFileName) > 0):
                    from sprint_struct.sprint_textio_parser import SprintTextIoParser
                    parser = SprintTextIoParser(self.pcbWidth, self.pcbHeight)
                    textIo = parser.parse(self.inFileName)
            except Exception as e:
                parseError = str(e)
                print('MCP parse input file failed: {}'.format(parseError))
        if textIo is None:
            textIo = sprint_textio.SprintTextIO(self.pcbWidth, self.pcbHeight)
        #记录初始元素的序列化文本与板尺寸，用于判断是否发生修改及增量计算
        self.mcpInitialElements = [str(elem) for elem in textIo.elements]
        self.mcpInitialWidth = textIo.pcbWidth
        self.mcpInitialHeight = textIo.pcbHeight
        self.mcpTextIo = textIo
        with server.boardLock:
            server.textIo = textIo
            server.mutationCount = 0
            server.undoStack = []
        self.mcpBoardLoaded = True
        #解析失败时原板内容未知，必须禁止replace整板回写(否则会用残缺板图覆盖Sprint-Layout中的原板，造成数据丢失)
        self.mcpParseFailed = bool(parseError)
        server.replaceDisabled = self.mcpParseFailed
        if parseError:
            showwarning(_('info'), _('Failed to parse input file:\n{}\n\n'
                'Only newly added elements can be transferred back to Sprint-Layout.').format(parseError))

    #确保MCP服务器被关闭(程序退出时调用)
    def shutdownMcpServer(self):
        if self.mcpServer is not None:
            try:
                self.mcpServer.stop()
            except Exception:
                pass

    #启动MCP服务器(设置对话框中的手动操作)：加载板图、启动服务器、打开状态窗口
    #成功返回True并保存端口配置
    def startMcpServer(self):
        server = self.getMcpServer()
        port = str_to_int(self.mcpPortVar.get(), DEFAULT_MCP_PORT)
        if not (1024 <= port <= 65535):
            port = DEFAULT_MCP_PORT
            self.mcpPortVar.set(str(port))
        #已在运行则直接打开状态窗口
        if server.isRunning():
            self.openMcpStatusWindow()
            self.saveConfig()
            return True
        self.ensureMcpBoardLoaded()
        ok, msg = server.start(port)
        if not ok:
            showwarning(_('info'), msg)
            return False
        self.saveConfig()
        self.openMcpStatusWindow()
        return True

    #打开MCP运行状态窗口(模态，已打开则置前)
    def openMcpStatusWindow(self, event=None):
        from app.mcp_status_window import McpStatusWindow
        dlg = self.mcpStatusWindow
        if (dlg is not None) and bool(dlg.winfo_exists()):
            dlg.lift()
            return
        self.mcpStatusWindow = McpStatusWindow(self)

    #================= 设置对话框相关 =================
    #初始化设置对话框的入口：状态栏最右侧的齿轮图标
    def initSettingsEntries(self):
        self.staBarGear = Label(self.staBar, text='⚙', width=2, relief=GROOVE,
            anchor=CENTER, font=('Segoe UI Symbol', 12), cursor='hand2')
        self.staBarGear.pack(side=RIGHT, before=self.staBar.lbls[-1])
        Tooltip(self.staBarGear, _('Settings'))
        self.staBarGear.bind('<Button-1>', self.openSettingsDialog)

    #打开设置对话框(已打开则聚焦置前)
    def openSettingsDialog(self, event=None):
        from app.settings_dialog import SettingsDialog
        dlg = self.settingsDialog
        if (dlg is not None) and bool(dlg.winfo_exists()):
            dlg.top.lift()
            dlg.top.focus_force()
            return
        self.settingsDialog = SettingsDialog(self)

    #MCP线程请求将板图回写到Sprint-Layout(在MCP线程中调用，只记录请求，由主线程轮询执行)
    def requestApplyMcpBoard(self, mode='auto'):
        self.mcpExitRequest = mode or 'auto'

    #主线程事件轮询：处理MCP线程的回写请求
    def pollMcpEvents(self):
        try:
            mode = self.mcpExitRequest
            if mode is not None:
                self.mcpExitRequest = None
                self.applyMcpBoard(mode) #正常时safeExit内部sys.exit不会返回；若因警告提前返回(如无新增元素)，必须继续轮询等待重试
        except Exception as e:
            print('pollMcpEvents: {}'.format(str(e)))
        self.master.after(500, self.pollMcpEvents)

    #检查当前MCP板图相对启动时是否发生过任何实质性修改
    def isBoardModified(self):
        if (not self.mcpBoardLoaded) or (self.mcpServer is None):
            return False
        with self.mcpServer.boardLock:
            return self.mcpServer.isBoardModified(self.mcpInitialElements, self.mcpInitialWidth, self.mcpInitialHeight)

    #将MCP板图回写到Sprint-Layout并退出插件
    #mode: replace=整板替换(仅整板启动时有效) / insert_new=仅插入新增元素 / auto=自动选择
    def applyMcpBoard(self, mode='auto'):
        if not self.inFileName:
            showwarning(_('info'), _('MCP board can only be applied when launched from Sprint-Layout'))
            return

        #MCP线程可能正在修改板图，加锁后取数据
        with self.mcpServer.boardLock:
            textIo = self.mcpServer.textIo
            isModified = self.mcpServer.isBoardModified(self.mcpInitialElements, self.mcpInitialWidth, self.mcpInitialHeight)
            payload = ''

            if isModified:
                #如果选择auto模式：检查是否属于纯新增图元(原图元完全未动且板尺寸未变)
                #若是纯新增图元，自动降级为insert_new，安全追加，原板完全不重写；只有修改了原有图元才走replace
                if mode == 'auto':
                    if self.mcpServer.isPureAddition(self.mcpInitialElements, self.mcpInitialWidth, self.mcpInitialHeight):
                        mode = 'insert_new'
                    else:
                        mode = 'replace' if self.pcbAll else 'insert_new'

                #原板解析失败时禁止replace整板回写，强制退化为insert_new，避免残缺板图覆盖原板
                if (mode == 'replace') and self.mcpParseFailed:
                    mode = 'insert_new'

                if mode == 'replace':
                    payload = str(textIo)
                else:
                    #insert_new模式下只输出新增的图元，严禁输出原板图元(避免原板图元重复插入)
                    newElems = self.mcpServer.getNewElementsSince(self.mcpInitialElements)
                    payload = '\n'.join([str(elem) for elem in newElems])

        #如果板图未做任何实质性修改，不执行任何替换或写回，直接以RETURN_CODE_NONE(0)安全退出，Sprint-Layout原板保持100%原样
        if not isModified:
            self.safeExit(RETURN_CODE_NONE)
            return

        if not payload.strip():
            showwarning(_('info'), _('No elements to transfer to Sprint-Layout'))
            return

        self.saveOutputFile(payload)
        self.safeExit(RETURN_CODE_REPLACE_ALL if (mode == 'replace') else RETURN_CODE_INSERT_ALL)

    def cmbFont_ComboboxSelected(self, event=None):
        self.txtMain.configure(font=Font(family=self.cmbFont.text(), size=self.txtFontSize))
        
    #选择一个封装文件
    def cmdFootprintFile_Cmd(self, event=None):
        ret = filedialog.askopenfilename(filetypes=[(_("Kicad footprint"), "*.kicad_mod"), 
            (_("easyEDA footprint"), "*.json"), (_("All files"), "*.*")])
        if ret:
            self.txtFootprintFile.setText(ret)

    #选择一个导出文件
    def cmdChooseExportFile_Cmd(self, event=None):
        allExt = dict.fromkeys(self.supportedExportFormats.values()) #去重
        currFmt = self.cmbExportFormat.text()
        currExt = self.supportedExportFormats.get(currFmt, "*.*")
        initialDir = getattr(self, 'lastExportDir', None) or os.path.expanduser('~/Desktop')
        if not os.path.isdir(initialDir):
            initialDir = os.path.expanduser('~')
        ret = filedialog.asksaveasfilename(initialdir=initialDir, filetypes=[
            (currFmt, currExt),
            (_("All supported files"), ";".join(allExt)),
            (_("All files"), "*.*")
        ])
        if ret:
            rootName, ext = os.path.splitext(ret)
            if ext:
                ext = "*" + ext.lower()
                if (ext != currExt) and (ext in allExt): #自动根据后缀名选择下拉框对应格式
                    realFmt = next((k for k, v in self.supportedExportFormats.items() if v == ext),
                        self.cmbExportFormatList[0])
                    self.cmbExportFormat.current(self.cmbExportFormatList.index(realFmt))
            else: #自动添加后缀名
                ret += self.supportedExportFormats.get(self.cmbExportFormat.text(), "").replace("*", "")

            self.lastExportDir = os.path.dirname(os.path.abspath(ret))
            self.txtExportFile.setText(ret)

    #选择一个SVG文件
    def cmdSvgFile_Cmd(self, event=None):
        ret = filedialog.askopenfilename(filetypes=[(_("SVG files"),"*.svg"), (_("All files"), "*.*")])
        if ret:
            self.txtSvgFile.setText(ret)

    #选择一个DSN文件
    def cmdDsnFile_Cmd(self, event=None):
        retFile = filedialog.asksaveasfilename(filetypes=[(_("Specctra DSN files"), '*.dsn'), (_("All files"), '*.*')])
        if retFile:
            if not retFile.lower().endswith('.dsn'):
                retFile = retFile + '.dsn'
            self.txtDsnFile.setText(retFile)
            self.txtSesFile.setText(os.path.splitext(retFile)[0] + '.ses')

    #选择一个SES文件
    def cmdSesFile_Cmd(self, event=None):
        retFile = filedialog.askopenfilename(filetypes=[(_("Specctra session files"),"*.ses"), (_("All files"), "*.*")])
        if retFile:
            self.txtSesFile.setText(retFile)
    
    #取消退出
    def cmdCancel_Cmd(self, event=None):
        self.safeExit(RETURN_CODE_NONE)

    def cmdCancelFootprint_Cmd(self, event=None):
        self.cmdCancel_Cmd(event)

    def cmdCancelExport_Cmd(self, event=None):
        self.cmdCancel_Cmd(event)

    def cmdCancelSvg_Cmd(self, event=None):
        self.cmdCancel_Cmd(event)

    def cmdCancelAutoRouter_Cmd(self, event=None):
        self.cmdCancel_Cmd(event)

    def cmdCancelTeardrops_Cmd(self, event=None):
        self.cmdCancel_Cmd(event)

    def cmdRoundedTrackCancel_Cmd(self, event=None):
        self.cmdCancel_Cmd(event)

    def cmdCancelWirePair_Cmd(self, event=None):
        self.cmdCancel_Cmd(event)

    def cmdCancelBulkEdit_Cmd(self, event=None):
        self.cmdCancel_Cmd(event)

    #点击翻转字体背景
    def chkInvertedBackground_Cmd(self, event=None):
        if self.chkInvertedBackground.value():
            self.cmbPadding.configure(state='normal')
            self.cmbCapLeft.configure(state='readonly')
            self.cmbCapRight.configure(state='readonly')
        else:
            self.cmbPadding.configure(state='disabled')
            self.cmbCapLeft.configure(state='disabled')
            self.cmbCapRight.configure(state='disabled')

    #保存字体结果为单独一个文本文件
    def lblSaveAs_Button_1(self, event):
        self.cmdOk_Cmd(saveas=True)
        
    #转换封装结果保存为单独一个文本文件
    def lblSaveAsFootprint_Button_1(self, event):
        self.cmdOkFootprint_Cmd(saveas=True)
        
    #开始转换文本为多边形
    #saveas: 是否保存到其他文件
    def cmdOk_Cmd(self, event=None, saveas=False):
        txt = self.txtMain.get('1.0', END).strip()
        if not txt:
            showwarning(_('info'), _('Text is empty'))
            return

        fontName = self.cmbFont.text()
        layerIdx = self.cmbLayer.current() + 1 #Sprint-Layout的板层定义从1开始
        smooth = self.cmbSmooth.current()
        fontHeight = str_to_float(self.cmbFontHeight.text())
        wordSpacing = str_to_float(self.cmbWordSpacing.text())
        lineSpacing = str_to_float(self.cmbLineSpacing.text())
        invert = self.chkInvertedBackground.value()
        padding = str_to_float(self.cmbPadding.text())
        capLeft = self.cmbCapLeft.text().strip()
        capRight = self.cmbCapRight.text().strip()
        
        textIo = self.fontOps.generatePolygons(txt, self.fontNameMap, fontName, layerIdx, fontHeight,
            wordSpacing, lineSpacing, smooth, invert, padding, capLeft, capRight,
            self.pcbWidth, self.pcbHeight)

        if not textIo:
            showwarning(_('info'), _('Failed to generate text'))
        elif isinstance(textIo, str): #出错，返回的是错误提示文本
            showwarning(_('info'), textIo)
        elif saveas:
            self.addHistoryText(txt)
            self.saveConfig()
            self.saveTextFile(str(textIo))
        else: #写输出文件
            self.addHistoryText(txt)
            self.saveConfig()
            self.saveOutputFile(str(textIo))
            self.safeExit(RETURN_CODE_INSERT_STICKY)

    #在封装文件文本框中回车，根据情况自动执行响应的命令
    #因为可以在文本框中输入easyEDA的元件编码然后回车, 所以需要一个快捷方式比较好
    def txtFootprintFile_Return(self, event=None):
        if (str(self.cmdOkFootprint['state']) == 'disabled') or (not self.txtFootprintFile.text().strip()):
            return

        self.cmdOkFootprint_Cmd()

    #点击了将封装文件转换为Sprint-Layout的按钮
    #saveas: 是否需要保存到其他文件
    def cmdOkFootprint_Cmd(self, event=None, saveas=False):
        self.saveConfig()
        fileName = self.txtFootprintFile.text().strip()
        #TODO, for test
        #fileName = self.footprintSvgHandler.autoAddKicadPath(fileName)

        if (not self.verifyFileName(fileName, LcComponent.isLcedaComponent)):
            return
        
        importText = self.chkImportFootprintText.value()
        errStr, retStr = self.footprintSvgHandler.generateFootprint(fileName, 
            importText, self.easyEdaSite, self.sysLanguge)
        if errStr:
            showwarning(_('info'), errStr)
        elif not retStr:
            if LcComponent.isLcedaComponent(fileName):
                showwarning(_('info'), _('Failed to parse content\nMaybe Id error or Internet disconnected?'))
            else:
                showwarning(_('info'), _('Failed to parse file content'))
        elif saveas:
            self.saveTextFile(retStr)
        else:
            self.saveOutputFile(retStr)
            self.safeExit(RETURN_CODE_INSERT_STICKY)

    #点击了导出按钮
    def cmdExport_Cmd(self, event=None):
        from conversion.sprint_to_kicad import KicadGenerator
        from conversion.sprint_to_lceda import LcedaGenerator
        from conversion.sprint_to_openscad import OpenSCADGenerator
        from conversion.sprint_to_svg import SVGGenerator
        from conversion.sprint_to_dxf import DXFGenerator
        from conversion.sprint_to_jlcpcb import JlcpcbGenerator
        from conversion.sprint_to_ibom import IbomGenerator

        self.saveConfig()
        outFileName = self.txtExportFile.text().strip()
        outFmt = self.supportedExportFormats.get(self.cmbExportFormat.text(), "")
        if not outFileName:
            showwarning(_('info'), _('Input is empty'))
            return
        elif not outFmt:
            showwarning(_('info'), _('Cannot detect export type. Please add a file extension'))
            return

        #如果输入的是相对路径/纯文件名，补全为默认保存目录(上次导出目录或桌面)
        if not os.path.isabs(outFileName):
            saveDir = getattr(self, 'lastExportDir', None)
            if not saveDir or not os.path.isdir(saveDir):
                if self.inFileName and os.path.isfile(self.inFileName):
                    candidateDir = os.path.dirname(os.path.abspath(self.inFileName))
                    if 'temp' not in candidateDir.lower():
                        saveDir = candidateDir
            if not saveDir or not os.path.isdir(saveDir):
                saveDir = os.path.expanduser('~/Desktop')
                if not os.path.isdir(saveDir):
                    saveDir = os.path.expanduser('~')
            outFileName = os.path.normpath(os.path.join(saveDir, outFileName))
            self.txtExportFile.setText(outFileName)

        self.lastExportDir = os.path.dirname(os.path.abspath(outFileName))

        textIo = self.createTextIoFromInFile()
        if not textIo:
            return False

        layer = self.cmbExportLayer.current()
        if outFmt == '*.kicad_pcb':
            generator = KicadGenerator(textIo)
        elif outFmt == '*.json':
            generator = LcedaGenerator(textIo)
        elif outFmt == '*.scad':
            layered = self.cmbExportFormat.text() == _("Layered OpenSCAD File")
            generator = OpenSCADGenerator(textIo, layers=layer, layered=layered)
        elif outFmt == '*.svg':
            generator = SVGGenerator(textIo, layers=layer)
        elif outFmt == '*.dxf':
            generator = DXFGenerator(textIo, layers=layer)
        elif outFmt == '*.csv':
            #导出JLCPCB SMT文件时，如果Sprint-Layout中处于部分选中状态，提示用户
            if not self.pcbAll:
                compCount = len([e for e in getattr(textIo, 'elements', []) if isinstance(e, SprintComponent)])
                msg = _("Only {} selected component(s) will be exported.\nDeselect all first to export the whole board.\n\nContinue?").format(compCount)
                if not askyesno(_("warning"), msg):
                    return

            exportMode = 'both'
            generator = JlcpcbGenerator(textIo, pcbHeight=self.pcbHeight, mode=exportMode)
            errors, warnings = generator.validate()
            if errors:
                showwarning(_('info'), _("Cannot export JLCPCB SMT files due to errors:\n\n") + "\n".join(errors))
                return
            if warnings:
                msg = _("Found possible input mistakes:\n\n") + "\n\n".join(warnings) + _("\n\nDo you want to continue exporting?")
                if not askyesno(_("warning"), msg):
                    return
        elif outFmt == '*.html':
            #导出交互式HTML焊接助手时，如果Sprint-Layout处于部分选中状态，提示用户确认
            if not self.pcbAll:
                compCount = len([e for e in getattr(textIo, 'elements', []) if isinstance(e, SprintComponent)])
                msg = _("Only {} selected component(s) will be exported.\nDeselect all first to export the whole board.\n\nContinue?").format(compCount)
                if not askyesno(_("warning"), msg):
                    return
            boardTitle = os.path.splitext(os.path.basename(outFileName))[0]
            generator = IbomGenerator(textIo, pcbWidth=self.pcbWidth, pcbHeight=self.pcbHeight, title=boardTitle)
        else:
            showwarning(_('info'), _('Cannot detect export type. Please add a file extension'))
            return

        #检查目标文件是否已存在，提示覆盖警告
        targetFiles = [outFileName]
        if outFmt == '*.csv':
            rootName, ext = os.path.splitext(outFileName)
            lowerRoot = rootName.lower()
            if lowerRoot.endswith('_bom') or lowerRoot.endswith('_cpl'):
                base = rootName[:-4]
            else:
                base = rootName
            targetFiles = [f"{base}_BOM.csv", f"{base}_CPL.csv"]

        existingFiles = [f for f in targetFiles if os.path.isfile(f)]
        if existingFiles:
            msg = _("The following file(s) already exist:\n\n{}\n\nDo you want to overwrite?").format("\n".join(existingFiles))
            if not askyesno(_("warning"), msg):
                return

        try:
            errStr = generator.generate(outFileName)
        except Exception as e:
            errStr = str(e)

        if errStr:
            showwarning(_('info'), _('Failed to save file.\n{}').format(errStr))
        else:
            savedMsg = "\n".join(targetFiles) if (outFmt == '*.csv') else outFileName
            if outFmt == '*.html':
                if askyesno(_("info"), _("Export file successfully:\n\n{}\n\nOpen in browser now?").format(savedMsg)):
                    try:
                        import webbrowser
                        from pathlib import Path
                        webbrowser.open_new_tab(Path(os.path.abspath(outFileName)).as_uri())
                    except Exception:
                        pass
            else:
                showinfo(_("info"), _("Export file successfully:\n\n{}").format(savedMsg))
    
    #转换SVG结果保存为单独一个文本文件
    def lblSaveAsSvg_Button_1(self, event):
        self.cmdOkSvg_Cmd(saveas=True)
        
    #在SVG文件文本框中回车，根据情况自动执行响应的命令
    def txtSvgFile_Return(self, event=None):
        if (str(self.cmdOkSvg['state']) == 'disabled') or (not self.txtSvgFile.text().strip()):
            return

        self.cmdOkSvg_Cmd()

    #点击了将SVG文件转换为Sprint-Layout的按钮
    #saveas: 是保存到sprint-layout的输出文件还是另存为
    def cmdOkSvg_Cmd(self, event=None, saveas=False):
        self.saveConfig()
        fileName = self.txtSvgFile.text().strip()
        isQrcode = self.cmbSvgQrcode.current()
        if not fileName:
            showwarning(_('info'), _('Input is empty'))
            return

        #如果是SVG模式，校验文件，否则直接使用文本(文本过长时qrcode库会抛DataOverflowError，必须捕获提示)
        if isQrcode:
            try:
                fileName = self.footprintSvgHandler.textToQrcodeStr(fileName)
            except Exception as e:
                showwarning(_('info'), f'{type(e)}\n{str(e)}')
                return
        elif not self.verifyFileName(fileName):
            return
        elif not fileName.lower().endswith('.svg'):
            showwarning(_('info'), _('The file format is not supported'))
            return
        
        #生成二维码
        layerIdx = self.cmbSvgLayer.current() + 1
        svgHeight = str_to_float(self.cmbSvgHeight.text(), 1.0)
        svgSmooth = self.cmbSvgSmooth.current()
        svgMode = self.cmbSvgMode.current()

        try:
            retStr = self.footprintSvgHandler.generateFromSvg(fileName, layerIdx, svgHeight, 
                svgSmooth, svgMode, isQrcode)
        except Exception as e:
            showwarning(_('info'), f'{type(e)}\n{str(e)}')
            return
        
        if not retStr:
            showwarning(_('info'), _('Convert svg image failed'))
        elif saveas:
            self.saveTextFile(retStr)
        else:
            self.saveOutputFile(retStr)
            self.safeExit(RETURN_CODE_INSERT_STICKY)
        
    #校验文件是否存在或是否合法，不合法则做出提示
    #fileName: 文件名
    #extraVeriFunc: 额外的校验函数，接受一个字符串参数
    def verifyFileName(self, fileName: str, extraVeriFunc=None):
        if not fileName:
            showwarning(_('info'), _('Input is empty'))
            return False

        if os.path.isfile(fileName):
            return True

        if (extraVeriFunc and extraVeriFunc(fileName)):
            return True

        showwarning(_('info'), _("File does not exist\n{}").format(fileName))
        return False

    #备份输入文件
    def backupInputFile(self, newTxtStr):
        if self.backupCount <= 0:
            return

        if not self.inFileName or not os.path.isfile(self.inFileName):
            return
            
        try:
            with open(self.inFileName, 'r', encoding='utf-8', errors='ignore') as f:
                origTxt = f.read()
        except:
            return
        
        if origTxt == newTxtStr:
            return
            
        backupDir = self.configManager.appDataDir
        if not backupDir:
            return
            
        try:
            if not os.path.exists(backupDir):
                os.makedirs(backupDir)

            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            backupFile = os.path.join(backupDir, f"backup_{timestamp}.txt")

            with open(backupFile, 'w', encoding='utf-8') as f:
                f.write(origTxt)
        except:
            pass

        try:
            backups = glob.glob(os.path.join(backupDir, "backup_*.txt"))
            backups.sort(key=os.path.getmtime)
            if len(backups) > self.backupCount:
                for oldFile in backups[:-self.backupCount]:
                    try:
                        os.remove(oldFile)
                    except:
                        pass
        except:
            pass

    #将字符串写到输出文件
    def saveOutputFile(self, txt):
        outStr = str(txt)
        self.backupInputFile(outStr)
        try:
            with open(self.outFileName, 'w', encoding='utf-8') as f:
                f.write(outStr)
        except:
            pass

    #将字符串保存到文本文件
    def saveTextFile(self, txt: str):
        if not txt:
            return

        retFile = filedialog.asksaveasfilename(title=_("Save to a text file"), filetypes=[(_('Text files'), '*.txt'), (_("All files"), '*.*')])
        if retFile:
            if ('.' not in retFile): #自动添加后缀
                retFile += '.txt'
            try:
                with open(retFile, 'w', encoding='utf-8') as f:
                    f.write(txt)
            except Exception as e:
                showwarning(_('info'), _('Failed to save file.\n{}').format(str(e)))
    
    #根据情况确定状态栏的双击响应方式
    def staBar_Double_Button_1(self, event=None):
        import webbrowser
        if self.versionJson:
            from utils.version_check import openNewVersionDialog
            ret = openNewVersionDialog(self.master, self.version, self.versionJson)
            if (ret == 'skip'):
                self.skipVersion = self.versionJson.get('lastest', '')

            self.saveConfig()
            self.versionJson = {} #只允许点击一次，双击后清空版本字典
            self.statusBarInfoIdx = 0 #恢复正常的显示
            self.displayInputFileOrStandalone()
        elif (self.statusBarInfoIdx == STABAR_INFO_RELEASES):
            webbrowser.open_new_tab(URI_RELEASES)
        elif (self.statusBarInfoIdx == STABAR_INFO_ISSUES):
            webbrowser.open_new_tab(URI_ISSUES)

    #联网检查更新线程
    def versionCheckThread(self, arg=None):
        #print('versionCheckThread')
        from utils.version_check import checkUpdate
        self.versionJson = checkUpdate(self.version, self.skipVersion)
        #为了简单，直接在子线程里面设置状态栏显示，因为状态栏目前仅在启动时设置一次，所以应该不会有资源冲突
        if self.versionJson:
            try:
                self.staBar.text(_('  New version found, double-click to show details'))
            except:
                pass

    #将自动布线参数更新到界面控件
    def updateRuleView(self):
        treRules = self.treRules
        treRules.delete(*treRules.get_children())
        treRules.heading('Item', text=_("Item"))
        treRules.heading('Value', text=_("Value"))
        #treRules.column('Item', width=150)
        treRules.insert('', 'end', values=[_("Track width"), str(self.pcbRule.trackWidth)])
        treRules.insert('', 'end', values=[_("Via diameter"), str(self.pcbRule.viaDiameter)])
        treRules.insert('', 'end', values=[_("Via drill"), str(self.pcbRule.viaDrill)])
        treRules.insert('', 'end', values=[_("Clearance"), str(self.pcbRule.clearance)])
        treRules.insert('', 'end', values=[_("Smd-Smd Clearance"), str(self.pcbRule.smdSmdClearance)])
        
    #双击自动布线参数，弹出对话框修改
    def treRules_Double_Button_1(self, event):
        sel = self.treRules.selection()
        if not sel:
            return

        item = self.treRules.item(sel[0])
        if (not item) or (not item.get('values')) or (len(item.get('values')) < 2):
            return

        record = item.get('values')
        itemName = record[0]
        msg = _("\nPlease enter a new value for the parameter '{}'\nThe unit is mm\n").format(itemName)

        ret = simpledialog.askfloat(_("Edit parameter"), msg, initialvalue=str_to_float(record[1]))
        if ret and ret >= 0.01:
            if itemName == _("Track width"):
                self.pcbRule.trackWidth = ret
            elif itemName == _("Via diameter"):
                self.pcbRule.viaDiameter = ret
            elif itemName == _("Via drill"):
                self.pcbRule.viaDrill = ret
            elif itemName == _("Clearance"):
                self.pcbRule.clearance = ret
            elif itemName == _("Smd-Smd Clearance"):
                self.pcbRule.smdSmdClearance = ret
        elif ret is not None: #输入了过小的值时明确提示，而不是静默忽略
            showwarning(_('info'), _('Value must be no less than 0.01'))

        self.updateRuleView()
        self.saveConfig()
        
    #输出自动布线的DSN文件
    def cmdExportDsn_Cmd(self, event=None):
        dsnFile = self.txtDsnFile.text().strip()
        if not dsnFile:
            showwarning(_('info'), _('DSN file is empty'))
            self.txtDsnFile.focus_set()
        else:            
            self.exportDsn(dsnFile)

    #导出布线到DSN文件 - 委托给AutorouterHandler
    def exportDsn(self, dsnFile):
        self.saveConfig()
        textIo = self.createTextIoFromInFile()
        return self.autorouterHandler.exportDsn(dsnFile, textIo, self.pcbRule)

    #导入自动布线的SES文件
    def cmdImportSes_Cmd(self, event=None):
        self.cmdmnuImportSes(trimRatsnestMode='trimRouted', trackOnly=False)

    #按住Shift点击导入按钮
    def cmdImportSes_Shift_Button_1(self, event=None):
        try:         
            x = self.master.winfo_pointerx() # - self.master.winfo_vrootx()
            y = self.master.winfo_pointery() # - self.master.winfo_vrooty()
            self.mnuImportSes.tk_popup(x, y + 10, 0)
        finally:
            self.mnuImportSes.grab_release()

    #菜单项“导入SES”的点击响应函数
    def cmdmnuImportSes(self, trimRatsnestMode: str='trimRouted', trackOnly: bool=False):
        self.saveConfig()
        sesFile = self.txtSesFile.text().strip()
        dsnPickleFile = os.path.splitext(sesFile)[0] + '.pickle'
        
        if ((not self.verifyFileName(sesFile)) or (not self.verifyFileName(dsnPickleFile))):
            return
        
        ret = self.autorouterHandler.importSes(sesFile, dsnPickleFile, trimRatsnestMode, trackOnly)
        if ret:
            self.saveOutputFile(ret)
            self.safeExit(RETURN_CODE_INSERT_STICKY if trackOnly else RETURN_CODE_REPLACE_ALL)

    #将自动布线结果另存为
    def lblSaveAsAutoRouter_Button_1(self, event=None):
        if str(self.lblSaveAsAutoRouter.cget('state')) == 'disabled':
            return
        self.saveConfig()
        sesFile = self.txtSesFile.text().strip()
        dsnPickleFile = os.path.splitext(sesFile)[0] + '.pickle'
        
        if ((not self.verifyFileName(sesFile)) or (not self.verifyFileName(dsnPickleFile))):
            return
        
        if not sesFile.lower().endswith('.ses'):
            showwarning(_("info"), _("The file format is not supported"))
            return

        ret = self.autorouterHandler.generateTextIoFromSes(sesFile, dsnPickleFile, 
            trimRatsnestMode='trimRouted', trackOnly=False)
        if not ret:
            return
        elif isinstance(ret, str):
            showwarning(_("info"), ret)
            return
        else:
            self.saveTextFile(str(ret))

    #根据当前执行模式，显示输入文件或独立执行模式字符串
    def displayInputFileOrStandalone(self):
        if self.inFileName:
            selMsg = _("whole board") if self.pcbAll else _("partial")
            msg = _("  In [{}] : {}").format(selMsg, self.inFileName)
        else:
            msg = _("  Standalone mode")
        self.staBar.text(msg)

    #每10s更新一次下部状态栏的显示
    def updateStatusBar(self):
        if self.versionJson: #检测到新版本后,外部代码设置状态栏显示,这里不再更新
            self.master.after(10000, self.updateStatusBar)
            return

        if (self.statusBarInfoIdx == STABAR_INFO_INPUT_FILE):
            self.displayInputFileOrStandalone()
        elif (self.statusBarInfoIdx == STABAR_INFO_RELEASES):
            self.staBar.text(_("  Releases: ") + "https://github.com/cdhigh/sprintFontRelease/releases")
        else:
            self.staBar.text(_("  Report bugs: ") + "https://github.com/cdhigh/sprintFontRelease/issues")

        self.statusBarInfoIdx = (self.statusBarInfoIdx + 1) % STABAR_INFO_NUM

        self.master.after(10000, self.updateStatusBar)

    #添加泪滴焦盘按钮事件 - 委托给PcbEnhancements
    def cmdAddTeardrops_Cmd(self, event=None):
        self.saveConfig()
        textIo = self.createTextIoFromInFile()
        hPercent = str_to_int(self.cmbhPercent.text())
        vPercent = str_to_int(self.cmbvPercent.text())
        segs = str_to_int(self.cmbTeardropSegs.text())
        padType = self.cmbTeardropPadType.current()
        
        result = self.pcbEnhancements.addTeardrops(textIo, hPercent, vPercent, segs, padType)
        if result:
            self.saveOutputFile(result)
            self.safeExit(RETURN_CODE_INSERT_ALL)

    #删除泪滴焦盘按钮事件 - 委托给PcbEnhancements
    def cmdRemoveTeardrops_Cmd(self, event=None):
        self.saveConfig()
        textIo = self.createTextIoFromInFile()
        padType = self.cmbTeardropPadType.current()
        
        result = self.pcbEnhancements.removeTeardrops(textIo, padType)
        if result:
            self.saveOutputFile(result)
            self.safeExit(RETURN_CODE_REPLACE_ALL)

    #从输入文件创建一个TextIo
    def createTextIoFromInFile(self):
        from sprint_struct.sprint_textio_parser import SprintTextIoParser

        inFileSize = 0
        try:
            inFileSize = os.path.getsize(self.inFileName)
        except Exception as e:
            showwarning(_("info"), str(e))
            return None

        if (inFileSize <= 0):
            showwarning(_("info"), _("No components on the board"))
            return None

        parser = SprintTextIoParser(self.pcbWidth, self.pcbHeight)
        try:
            textIo = parser.parse(self.inFileName)
        except Exception as e:
            showwarning(_("info"), _("Error parsing input file:\n{}").format(str(e)))
            return None

        if not textIo:
            showwarning(_("info"), _("Failed to parse input file"))
        
        return textIo

    #转换走线为弧形走线
    def cmdRoundedTrackConvert_Cmd(self, event=None):
        textIo = self.convertRounedTrack()
        if textIo:
            self.saveOutputFile(str(textIo))
            self.safeExit(RETURN_CODE_REPLACE_ALL)

    #将弧形走线的转换结果保存为文本文件
    def lblSaveAsRoundedTrack_Button_1(self, event=None):
        if str(self.lblSaveAsRoundedTrack.cget('state')) == 'disabled':
            return

        textIo = self.convertRounedTrack()
        if textIo:
            self.saveTextFile(str(textIo))

    #转换弧形走线 - 委托给PcbEnhancements
    def convertRounedTrack(self):
        self.saveConfig()
        textIo = self.createTextIoFromInFile()
        bigDistance = str_to_float(self.cmbRoundedTrackBigDistance.text())
        smallDistance = str_to_float(self.cmbRoundedTrackSmallDistance.text())
        segs = str_to_int(self.cmbRoundedTrackSegs.text())
        rtType = {0: 'tangent', 1: '3Points', 2: 'bezier'}.get(self.cmbRoundedTrackType.current(), 'tangent')
        if textIo and self.chkMergeConnectedTracks.value():
            textIo.mergeConnectedTracks()
        return self.pcbEnhancements.convertRoundedTrack(textIo, rtType, bigDistance, smallDistance, segs)

    #导线对调整长度，确认
    def cmdOkWirePair_Cmd(self, event=None):
        if self.wirePairTextIo:
            self.saveConfig()
            self.saveOutputFile(str(self.wirePairTextIo))
            self.safeExit(RETURN_CODE_REPLACE_ALL)
        else:
            showinfo(_("info"), _("Please click the Adjust button first to match the trace length"))

    #导线对调整长度，另存为
    def lblSaveAsWirePair_Button_1(self, event):
        if str(self.lblSaveAsWirePair.cget('state')) == 'disabled':
            return

        if self.wirePairTextIo:
            self.saveConfig()
            self.saveTextFile(str(self.wirePairTextIo))
        else:
            showinfo(_("info"), _("Please click the Adjust button first to match the trace length"))
            
    #在一个新窗口打开导线对长度调整器
    def cmdOpenWirePairTuner_Cmd(self, event=None):
        from sprint_struct.wire_pair_tuner import WirePairTuner
        self.saveConfig()
        self.wirePairTextIo = self.createTextIoFromInFile()
        if not self.wirePairTextIo:
            return

        tracks = self.wirePairTextIo.getTracks()
        params = {
            'type': self.cmbWirePairType.current(),
            'aMin': str_to_float(self.txtWirePairAmin.text()) or 0.1,
            'aMax': str_to_float(self.txtWirePairAmax.text()) or 1,
            'spacing': str_to_float(self.txtWirePairSpacing.text()) or 0.6,
            'skew': str_to_float(self.txtWirePairSkew.text()),
        }
        if len(tracks) > 1:
            self.wirePairTuner = WirePairTuner(self, self.wirePairTextIo, params)
        else:
            self.wirePairTextIo = None
            showinfo(_("info"), _("At least two traces must be selected"))

    #切换导线对调整的类型
    def cmbWirePairType_ComboboxSelected(self, event):
        self.initWirePair()

    #初始化导线对调整器
    def initWirePair(self):
        if not self.singleWirePairImage or not self.doubleWirePairImage:
            from ui.wire_pair_image import singleWirePairImageData, doubleWirePairImageData
            self.singleWirePairImage = PhotoImage(data=singleWirePairImageData)
            self.doubleWirePairImage = PhotoImage(data=doubleWirePairImageData)

        image = self.singleWirePairImage if self.cmbWirePairType.current() == 0 else self.doubleWirePairImage
        self.picWirePair.delete('all')
        self.picWirePair.create_image(0, 0, image=image, anchor=NW)

    #批量修改选择一个目标
    def cmbBulkEditTarget_ComboboxSelected(self, event=None):
        index = self.cmbBulkEditTarget.current()
        if index == 0: #Text
            self.frmBulkEditTrack.place_forget()
            self.frmBulkEditPad.place_forget()
            self.frmBulkEditSmdPad.place_forget()
            self.frmBulkEditText.place(**self.bulkEditPlaceInfo)
        elif index == 1: #track
            self.frmBulkEditText.place_forget()
            self.frmBulkEditPad.place_forget()
            self.frmBulkEditSmdPad.place_forget()
            self.frmBulkEditTrack.place(**self.bulkEditPlaceInfo)
        elif index == 2: #pad
            self.frmBulkEditText.place_forget()
            self.frmBulkEditTrack.place_forget()
            self.frmBulkEditSmdPad.place_forget()
            self.frmBulkEditPad.place(**self.bulkEditPlaceInfo)
        else: #smd pad
            self.frmBulkEditText.place_forget()
            self.frmBulkEditTrack.place_forget()
            self.frmBulkEditPad.place_forget()
            self.frmBulkEditSmdPad.place(**self.bulkEditPlaceInfo)

    #将界面元素打包为一个批量修改的词典
    def getBulkEditConfig(self):
        targetName = {0: 'Text', 1: 'Track', 2: 'Pad', 3: 'SmdPad'}.get(
            self.cmbBulkEditTarget.current(), 'Text')
        
        cfg = {
            'targetName': targetName,
            'applyToAll': self.chkBulkEditApplyToAll.value(),
            'If': {},
            'Then': {}
        }
        
        if targetName == 'Text':
            cfg['If'] = {
                'Layer': (self.chkBulkTextLayerIf.value(), self.cmbBulkTextLayerIf.current() + 1),
                'Thickness': (self.chkBulkTextThicknessIf.value(), self.cmbBulkTextThicknessIf.current()),
                'Style': (self.chkBulkTextStyleIf.value(), self.cmbBulkTextStyleIf.current()),
                'Height': (self.chkBulkTextHeightIf.value(), self.cmbBulkTextHeightIfOp.text(), str_to_float(self.txtBulkTextHeightIfValue.text(), 1.3)),
                'Rotation': (self.chkBulkTextRotationIf.value(), str_to_float(self.txtBulkTextRotationIf.text()))
            }
            cfg['Then'] = {
                'Layer': (self.chkBulkTextLayerThen.value(), self.cmbBulkTextLayerThen.current() + 1),
                'Thickness': (self.chkBulkTextThicknessThen.value(), self.cmbBulkTextThicknessThen.current()),
                'Style': (self.chkBulkTextStyleThen.value(), self.cmbBulkTextStyleThen.current()),
                'Height': (self.chkBulkTextHeightThen.value(), str_to_float(self.txtBulkTextHeightThen.text(), 1.3)),
                'Rotation': (self.chkBulkTextRotationThen.value(), str_to_float(self.txtBulkTextRotationThen.text()))
            }
        elif targetName == 'Track':
            cfg['If'] = {
                'Layer': (self.chkBulkTrackLayerIf.value(), self.cmbBulkTrackLayerIf.current() + 1),
                'Width': (self.chkBulkTrackWidthIf.value(), self.cmbBulkTrackWidthIfOp.text(), str_to_float(self.txtBulkTrackWidthIfValue.text()))
            }
            cfg['Then'] = {
                'Layer': (self.chkBulkTrackLayerThen.value(), self.cmbBulkTrackLayerThen.current() + 1),
                'Width': (self.chkBulkTrackWidthThen.value(), str_to_float(self.txtBulkTrackWidthThen.text()))
            }
        elif targetName == 'Pad':
            cfg['If'] = {
                'Layer': (self.chkBulkPadLayerIf.value(), self.cmbBulkPadLayerIf.current() + 1),
                'Size': (self.chkBulkPadSizeIf.value(), self.cmbBulkPadSizeIfOp.text(), str_to_float(self.txtBulkPadSizeIfValue.text())),
                'Drill': (self.chkBulkPadDrillIf.value(), self.cmbBulkPadDrillIfOp.text(), str_to_float(self.txtBulkPadDrillIfValue.text())),
                'Form': (self.chkBulkPadFormIf.value(), self.cmbBulkPadFormIf.current() + 1),
                'Rotation': (self.chkBulkPadRotationIf.value(), str_to_float(self.txtBulkPadRotationIf.text()))
            }
            cfg['Then'] = {
                'Layer': (self.chkBulkPadLayerThen.value(), self.cmbBulkPadLayerThen.current() + 1),
                'Size': (self.chkBulkPadSizeThen.value(), str_to_float(self.txtBulkPadSizeThen.text())),
                'Drill': (self.chkBulkPadDrillThen.value(), str_to_float(self.txtBulkPadDrillThen.text())),
                'Form': (self.chkBulkPadFormThen.value(), self.cmbBulkPadFormThen.current() + 1),
                'Rotation': (self.chkBulkPadRotationThen.value(), str_to_float(self.txtBulkPadRotationThen.text()))
            }
        elif targetName == 'SmdPad':
            cfg['If'] = {
                'Layer': (self.chkBulkSmdPadLayerIf.value(), self.cmbBulkSmdPadLayerIf.current() + 1),
                'SizeX': (self.chkBulkSmdPadSizeXIf.value(), self.cmbBulkSmdPadSizeXIfOp.text(), str_to_float(self.txtBulkSmdPadSizeXIfValue.text())),
                'SizeY': (self.chkBulkSmdPadSizeYIf.value(), self.cmbBulkSmdPadSizeYIfOp.text(), str_to_float(self.txtBulkSmdPadSizeYIfValue.text())),
                'Rotation': (self.chkBulkSmdPadRotationIf.value(), str_to_float(self.txtBulkSmdPadRotationIf.text()))
            }
            cfg['Then'] = {
                'Layer': (self.chkBulkSmdPadLayerThen.value(), self.cmbBulkSmdPadLayerThen.current() + 1),
                'SizeX': (self.chkBulkSmdPadSizeXThen.value(), str_to_float(self.txtBulkSmdPadSizeXThen.text())),
                'SizeY': (self.chkBulkSmdPadSizeYThen.value(), str_to_float(self.txtBulkSmdPadSizeYThen.text())),
                'Rotation': (self.chkBulkSmdPadRotationThen.value(), str_to_float(self.txtBulkSmdPadRotationThen.text()))
            }
            
        return cfg

    #调用下层批量修改接口, 返回字符串
    def bulkEdit(self):
        textIo = self.createTextIoFromInFile()
        cfg = self.getBulkEditConfig()

        #至少需要一个If和一个Then
        if not [item for item in cfg['Then'].values() if item[0]]:
            showwarning(_('info'), _('At least one override (Then) entry must be enabled.'))
            return ''
        elif not cfg['applyToAll']:
            if not [item for item in cfg['If'].values() if item[0]]:
                showwarning(_('info'), _('Enable at least one search condition (If).'))
                return ''

        outStr, cnt = self.pcbEnhancements.doBulkEdit(textIo, cfg)
        if cnt == 0:
            showwarning(_('info'), _('No elements were modified.'))
            return ''
        else:
            showinfo(_('info'), _('Found and successfully modified {} element(s).').format(cnt))
            return outStr

    #应用批量修改按钮事件
    def cmdBulkEditOk_Cmd(self, event=None):
        self.saveConfig()
        outStr = self.bulkEdit()
        if outStr:
            self.saveOutputFile(outStr)
            self.safeExit(RETURN_CODE_REPLACE_ALL)

    #将批量修改结果保存为文本文件按钮事件
    def lblBulkEditSaveAs_Button_1(self, event=None):
        self.saveConfig()
        outStr = self.bulkEdit()
        if outStr:
            self.saveTextFile(outStr)

    #是否批量修改为所有target, 是否忽略条件选择
    def chkBulkEditApplyToAll_Cmd(self, event=None):
        state = "disabled" if self.chkBulkEditApplyToAll.value() else "normal"
        self.chkBulkTextLayerIf.setValue(0)
        self.chkBulkTextHeightIf.setValue(0)
        self.chkBulkTextThicknessIf.setValue(0)
        self.chkBulkTextStyleIf.setValue(0)
        self.chkBulkTextRotationIf.setValue(0)
        self.chkBulkTextLayerIf.config(state=state)
        self.chkBulkTextHeightIf.config(state=state)
        self.chkBulkTextThicknessIf.config(state=state)
        self.chkBulkTextStyleIf.config(state=state)
        self.chkBulkTextRotationIf.config(state=state)
        self.cmbBulkTextLayerIf.config(state=state)
        self.cmbBulkTextHeightIfOp.config(state=state)
        self.txtBulkTextHeightIfValue.config(state=state)
        self.cmbBulkTextThicknessIf.config(state=state)
        self.cmbBulkTextStyleIf.config(state=state)
        self.txtBulkTextRotationIf.config(state=state)

        self.chkBulkTrackLayerIf.setValue(0)
        self.chkBulkTrackWidthIf.setValue(0)
        self.chkBulkTrackLayerIf.config(state=state)
        self.cmbBulkTrackLayerIf.config(state=state)
        self.chkBulkTrackWidthIf.config(state=state)
        self.cmbBulkTrackWidthIfOp.config(state=state)
        self.txtBulkTrackWidthIfValue.config(state=state)

        self.chkBulkPadLayerIf.setValue(0)
        self.chkBulkPadSizeIf.setValue(0)
        self.chkBulkPadDrillIf.setValue(0)
        self.chkBulkPadFormIf.setValue(0)
        self.chkBulkPadRotationIf.setValue(0)
        self.chkBulkPadLayerIf.config(state=state)
        self.cmbBulkPadLayerIf.config(state=state)
        self.chkBulkPadSizeIf.config(state=state)
        self.cmbBulkPadSizeIfOp.config(state=state)
        self.txtBulkPadSizeIfValue.config(state=state)
        self.chkBulkPadDrillIf.config(state=state)
        self.cmbBulkPadDrillIfOp.config(state=state)
        self.txtBulkPadDrillIfValue.config(state=state)
        self.chkBulkPadFormIf.config(state=state)
        self.cmbBulkPadFormIf.config(state=state)
        self.chkBulkPadRotationIf.config(state=state)
        self.txtBulkPadRotationIf.config(state=state)

        self.chkBulkSmdPadLayerIf.setValue(0)
        self.chkBulkSmdPadSizeXIf.setValue(0)
        self.chkBulkSmdPadSizeYIf.setValue(0)
        self.chkBulkSmdPadRotationIf.setValue(0)
        self.chkBulkSmdPadLayerIf.config(state=state)
        self.cmbBulkSmdPadLayerIf.config(state=state)
        self.chkBulkSmdPadSizeXIf.config(state=state)
        self.cmbBulkSmdPadSizeXIfOp.config(state=state)
        self.txtBulkSmdPadSizeXIfValue.config(state=state)
        self.chkBulkSmdPadSizeYIf.config(state=state)
        self.cmbBulkSmdPadSizeYIfOp.config(state=state)
        self.txtBulkSmdPadSizeYIfValue.config(state=state)
        self.chkBulkSmdPadRotationIf.config(state=state)
        self.txtBulkSmdPadRotationIf.config(state=state)

    #显示一些特殊符号
    def cmdSymbol_Cmd(self, event=None):
        top = Toplevel(self.master)
        top.overrideredirect(True)
        top.attributes('-topmost', True)
        
        x = self.master.winfo_pointerx()
        y = self.master.winfo_pointery()
        top.geometry(f"+{x}+{y}")
        
        symbols = [
            '©', '®', '™', '°', '±', '×',
            '÷', 'µ', 'Ω', 'α', 'β', 'π',
            'Ø', '⌀', '⚠', '⚡', '⏚', '⏛',
            '⏘', '⊕', '⊖', '⎓', '⏦', '⏢',
            '←', '↑', '→', '↓', '↔', '↕',
            '≈', '≠', '≤', '≥', '∞', '∆',
            '∑', '√', '‰', '§', '¶', '†',
            '▲', '▼', '▶', '◀', '△', '▽',
            '●', '◯', '◼', '◻', '✓', '✗',
            '℃', '℉', '♻', '★', '☆', '♥'
        ]
        
        def insert_symbol(sym):
            self.txtMain.insert(END, sym)
            top.destroy()
            
        for i, sym in enumerate(symbols):
            r, c = divmod(i, 6)
            btn = Button(top, text=sym, width=3, takefocus=0, command=lambda s=sym: insert_symbol(s))
            btn.grid(row=r, column=c, padx=1, pady=1)
            
        def on_focusout(e):
            if e.widget == top:
                top.destroy()
                
        top.bind('<FocusOut>', on_focusout)
        top.focus_set()

    #添加一个文本到历史记录
    def addHistoryText(self, txt):
        if self.historyNum <= 0:
            self.history = []
            return

        if txt in self.history:
            self.history.remove(txt)
        self.history.insert(0, txt)
        self.history = self.history[:self.historyNum]

    #显示一个历史输入的列表
    def cmdLastText_Cmd(self, event=None):
        if (self.historyNum <= 0) or (not self.history): #无历史记录时直接返回，避免弹出空菜单
            return
            
        menu = Menu(self.master, tearoff=0)
        
        def insert_history(txt):
            # 将对应的字符串插入txtMain，清空旧内容
            self.txtMain.delete('1.0', END)
            self.txtMain.insert('1.0', txt)
            #self.addHistoryText(txt)
            #self.saveConfig()
            
        for txt in self.history:
            disp = txt.replace('\n', ' ')
            if len(disp) > 30:
                disp = disp[:27] + '...'
            menu.add_command(label=disp, command=lambda t=txt: insert_history(t))
            
        x = self.master.winfo_pointerx()
        y = self.master.winfo_pointery()
        menu.post(x, y)

if __name__ == "__main__":
    top = Tk()
    Application(top).mainloop()
