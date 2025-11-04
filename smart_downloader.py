# -*- coding: utf-8 -*-
import os
from qgis.PyQt.QtCore import QCoreApplication, QSettings, QTranslator, QLocale
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction
from qgis.utils import iface as qgis_iface

from .smart_downloader_dialog import SmartDownloaderDialog

class SmartDownloader:
    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.action = None
        self.dlg = None
        self.translator = None
        self._init_locale()

    def _init_locale(self):
        locale = QLocale.system().name()
        locale_path = os.path.join(self.plugin_dir, 'i18n', f'SmartDownloader_{locale}.qm')
        if os.path.exists(locale_path):
            self.translator = QTranslator()
            self.translator.load(locale_path)
            QCoreApplication.installTranslator(self.translator)

    def initGui(self):
        self.action = QAction(QIcon(os.path.join(self.plugin_dir, 'resources', 'icon.png')), 'Smart Downloader', self.iface.mainWindow())
        self.action.triggered.connect(self.run)
        self.iface.addPluginToMenu('Smart Downloader', self.action)
        self.iface.addToolBarIcon(self.action)

    def unload(self):
        if self.action:
            self.iface.removeToolBarIcon(self.action)
            self.iface.removePluginMenu('Smart Downloader', self.action)

    def run(self):
        if not self.dlg:
            self.dlg = SmartDownloaderDialog(self.iface)
        self.dlg.show()
        self.dlg.raise_()
        self.dlg.activateWindow()
