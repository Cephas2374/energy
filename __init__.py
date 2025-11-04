# -*- coding: utf-8 -*-
def classFactory(iface):
    from .smart_downloader import SmartDownloader
    return SmartDownloader(iface)
