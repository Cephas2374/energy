# -*- coding: utf-8 -*-
import json
import os
import tempfile
from qgis.PyQt import QtCore, QtWidgets, uic
from qgis.PyQt.QtCore import Qt, QUrl, QTimer
from qgis.PyQt.QtWidgets import QMessageBox, QListWidgetItem
from qgis.PyQt.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from qgis.core import QgsProject, QgsVectorLayer, QgsRasterLayer
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QComboBox, QTableWidgetItem
import json
import weakref
from qgis.PyQt.QtNetwork import QNetworkReply
from qgis.PyQt.QtWidgets import QTableWidgetItem, QComboBox
from qgis.core import QgsFillSymbol
from qgis.core import QgsRendererCategory
from qgis.core import QgsCategorizedSymbolRenderer

UI_PATH = os.path.join(os.path.dirname(__file__), "forms", "smart_downloader_dialog.ui")

# ----------------------------- API CLIENT -----------------------------
class ApiClient(QtCore.QObject):
    """Network layer using QNetworkAccessManager."""

    loginFinished = QtCore.pyqtSignal(object, object)
    searchCommunityFinished = QtCore.pyqtSignal(object, object)
    gemarkungenFinished = QtCore.pyqtSignal(object, object)
    datasetsAvailableFinished = QtCore.pyqtSignal(object, object)
    downloadFinished = QtCore.pyqtSignal(object, object)

    def __init__(self, base_url: str, token: str = None, parent=None):
        super().__init__(parent)
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.nam = QNetworkAccessManager(self)

    def _auth_req(self, url: str):
        req = QNetworkRequest(QUrl(url))
        req.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
        if self.token:
            req.setRawHeader(b"Authorization", f"Bearer {self.token}".encode("utf-8"))
        return req

    # ------------------ LOGIN ------------------
    def login(self, user: str, password: str):
        url = self.base_url + "/api/token/"
        req = QNetworkRequest(QUrl(url))
        req.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")

        payload = {"password": password}
        if "@" in user:
            payload["email"] = user
        else:
            payload["username"] = user

        data = json.dumps(payload).encode("utf-8")
        reply = self.nam.post(req, data)
        reply.finished.connect(lambda: self._handle_login(reply))

    def _handle_login(self, reply: QNetworkReply):
        if reply.error() != QNetworkReply.NoError:
            self.loginFinished.emit(None, reply.errorString())
            reply.deleteLater()
            return
        try:
            data = json.loads(bytes(reply.readAll()).decode("utf-8"))
        except Exception as e:
            self.loginFinished.emit(None, str(e))
            reply.deleteLater()
            return

        token = data.get("access")
        if token:
            self.token = token
            self.loginFinished.emit({"token": token}, None)
        else:
            self.loginFinished.emit(None, "No access token returned")
        reply.deleteLater()

    # ------------------ COMMUNITIES ------------------
    def search_community(self, q: str):
        enc = QtCore.QUrl.toPercentEncoding(q).data().decode()
        url = self.base_url + f"/geospatial/communities/?search={enc}"
        req = self._auth_req(url)
        reply = self.nam.get(req)
        reply.finished.connect(lambda: self._generic_handler(reply, self.searchCommunityFinished))

    # ------------------ GEMARKUNGEN ------------------
    def gemarkungen(self, community_key: str):
        # Adjust this path if your backend differs
        url = self.base_url + f"/geospatial/communities/{community_key}/gemarkungen/"
        req = self._auth_req(url)
        reply = self.nam.get(req)
        reply.finished.connect(lambda: self._generic_handler(reply, self.gemarkungenFinished))

    # ------------------ DATASETS ------------------
    def datasets_available(self, community_key: str):
        # For now: Buildings + Land Parcels available
        datasets = {"datasets": ["buildings", "land-parcels"]}
        QtCore.QTimer.singleShot(0, lambda: self.datasetsAvailableFinished.emit(datasets, None))

    def request_download(self, community_key: str, datasets: list, gemarkung_id: str | None):
        files = []
        for ds in datasets:
            if ds == "buildings":
                url = f"{self.base_url}/geospatial/communities/{community_key}/buildings/"
            elif ds == "land-parcels":
                url = f"{self.base_url}/geospatial/communities/{community_key}/land-parcels/"
            else:
                continue

            if gemarkung_id:  # optional server-side filter, if supported
                sep = "&" if "?" in url else "?"
                url = f"{url}{sep}gemarkung_id={QtCore.QUrl.toPercentEncoding(gemarkung_id).data().decode()}"

            files.append({"type": "vector", "format": "geojson", "url": url, "name": ds})
        QtCore.QTimer.singleShot(0, lambda: self.downloadFinished.emit({"files": files}, None))

    # ------------------ GENERIC ------------------
    def _generic_handler(self, reply: QNetworkReply, signal):
        if reply.error() != QNetworkReply.NoError:
            signal.emit(None, reply.errorString())
            reply.deleteLater()
            return
        try:
            data = json.loads(bytes(reply.readAll()).decode("utf-8"))
        except Exception as e:
            signal.emit(None, str(e))
            reply.deleteLater()
            return
        signal.emit(data, None)
        reply.deleteLater()


# ----------------------------- DIALOG -----------------------------
class SmartDownloaderDialog(QtWidgets.QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        uic.loadUi(UI_PATH, self)

        self.iface = iface
        self.settings = QtCore.QSettings("steg", "SmartDownloader")

        # Base URL
        self.base_url = "https://backend.gisworld-tech.com"
        self.api = ApiClient(self.base_url, self.settings.value("auth/token", type=str))

        # ------------------ Configuration tab ------------------
        self.btnSignIn.clicked.connect(self._on_sign_in)

        # (1) Open Sign Up Page -> required link
        signup_url = "https://gisworld-tech.com/register-login"
        self.btnSignUp.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(signup_url)))

        # (2) Skip (already signed in) -> behaves like post-login (go to Filter tab)
        if hasattr(self, "btnSkip"):
            self.btnSkip.clicked.connect(lambda: self.tabWidget.setCurrentIndex(1))

        self.api.loginFinished.connect(self._after_login)

        # ------------------ Filter tab ------------------
        self._init_autocomplete()

        self.btnFetchDatasets.clicked.connect(self._on_fetch_datasets)
        self.api.searchCommunityFinished.connect(self._populate_suggestions)
        self.api.gemarkungenFinished.connect(self._populate_gemarkungen)
        self.api.datasetsAvailableFinished.connect(self._show_available_datasets)

        # ------------------ Upload tab ------------------
        self.btnUpload.clicked.connect(self._on_upload)
        self.api.downloadFinished.connect(self._handle_download_result)

        # Land Parcels checkbox robust binding (works if UI had old name)
        self.chkLandParcels = getattr(self, "chkLandParcels", None)
        if self.chkLandParcels is None:
            # fallback to any old 'CO2' checkbox and rename it
            self.chkLandParcels = getattr(self, "chkCO2", None)
            if self.chkLandParcels:
                self.chkLandParcels.setText("Land Parcels")

        # Simple state
        self.selectedCommunity = None  # store latest selected community dict

        # Debounce timers
        self.timerName = QTimer(self)
        self.timerName.setInterval(250)
        self.timerName.setSingleShot(True)
        self.timerName.timeout.connect(self._search_community_by_name)

        self.timerId = QTimer(self)
        self.timerId.setInterval(250)
        self.timerId.setSingleShot(True)
        self.timerId.timeout.connect(self._search_community_by_id)

        # Wire typing → debounced search
        self.editGemeindeName.textEdited.connect(lambda _: self.timerName.start())
        self.editGemeindeId.textEdited.connect(lambda _: self.timerId.start())

        # (3) Populate both lists; clicking either fills the form
        self.listNameSuggestions.itemClicked.connect(self._choose_community_from_list)
        if hasattr(self, "listIdSuggestions"):
            self.listIdSuggestions.itemClicked.connect(self._choose_community_from_list)

    # ------------------ Config handlers ------------------
    def _on_sign_in(self):
        user = self.editEmail.text().strip()
        pw = self.editPassword.text()
        if not user or not pw:
            QMessageBox.warning(self, "Missing info", "Username/Email and password required")
            return
        self.api.login(user, pw)

    def _after_login(self, data, error):
        if error:
            QMessageBox.critical(self, "Login failed", error)
            return
        token = data.get("token")
        if token:
            self.settings.setValue("auth/token", token)
            self.api.token = token
            QMessageBox.information(self, "Success", "Logged in successfully")
            self.tabWidget.setCurrentIndex(1)

    # ------------------ Filter helpers ------------------
    def _init_autocomplete(self):
        self.listNameSuggestions.clear()
        if hasattr(self, "listIdSuggestions"):
            self.listIdSuggestions.clear()
        if hasattr(self, "comboGemarkung"):
            self.comboGemarkung.clear()
            self.comboGemarkung.addItem("(optional) All Gemarkungen", "")
        self.editGemeindeId.clear()

    def _search_community_by_name(self):
        q = self.editGemeindeName.text().strip()
        if len(q) >= 2:
            self.api.search_community(q)

    def _search_community_by_id(self):
        q = self.editGemeindeId.text().strip()
        if len(q) >= 1:
            self.api.search_community(q)

    def _extract_key(self, item: dict):
        """Prefer official community key (AGS); fallback to other keys."""
        return item.get("key") or item.get("ags") or item.get("official_key") or item.get("gml_id") or item.get("id")

    def _populate_suggestions(self, data, error):
        if error:
            QMessageBox.critical(self, "Search error", error)
            return

        self.listNameSuggestions.clear()
        if hasattr(self, "listIdSuggestions"):
            self.listIdSuggestions.clear()

        for item in data or []:
            name = item.get("name", "")
            key_val = self._extract_key(item)
            key_str = "" if key_val is None else str(key_val)

            # Name suggestions
            it_name = QListWidgetItem(f"{name} ({key_str})")
            it_name.setData(Qt.UserRole, item)
            self.listNameSuggestions.addItem(it_name)

            # (3) ID suggestions
            if hasattr(self, "listIdSuggestions"):
                it_id = QListWidgetItem(f"{key_str} - {name}")
                it_id.setData(Qt.UserRole, item)
                self.listIdSuggestions.addItem(it_id)

    def _choose_community_from_list(self, item: QListWidgetItem):
        data = item.data(Qt.UserRole) or {}
        self.selectedCommunity = data

        self.editGemeindeName.setText(str(data.get("name", "")))
        key_val = self._extract_key(data)
        self.editGemeindeId.setText("" if key_val is None else str(key_val))

        # (4) fetch Gemarkungen for this community
        if key_val:
            self.api.gemarkungen(str(key_val))

    def _populate_gemarkungen(self, data, error):
        if not hasattr(self, "comboGemarkung"):
            return
        self.comboGemarkung.blockSignals(True)
        self.comboGemarkung.clear()
        self.comboGemarkung.addItem("(optional) All Gemarkungen", "")
        if error:
            # Leave only the default item; inform once
            self.comboGemarkung.blockSignals(False)
            return

        # Expected payload example: [{"id": "0811101", "name": "Stuttgart-Mitte"}, ...]
        for g in data or []:
            self.comboGemarkung.addItem(str(g.get("name", g.get("id", ""))), str(g.get("id", "")))
        self.comboGemarkung.blockSignals(False)

    def _on_fetch_datasets(self):
        key_str = self.editGemeindeId.text().strip()
        if not key_str:
            QMessageBox.warning(self, "Missing selection", "Choose a community first")
            return
        self.api.datasets_available(key_str)

    def _show_available_datasets(self, data, error):
        if error:
            QMessageBox.critical(self, "Datasets error", error)
            return
        available = set((data or {}).get("datasets", []))
        self.chkBuildings.setEnabled("buildings" in available)
        if self.chkLandParcels:
            self.chkLandParcels.setEnabled("land-parcels" in available)
        # Keep Energy/Pipes disabled for now if present
        if hasattr(self, "chkEnergy"):
            self.chkEnergy.setEnabled(False)
        if hasattr(self, "chkPipes"):
            self.chkPipes.setEnabled(False)
        self.tabWidget.setCurrentIndex(2)

    # ------------------ Upload ------------------
    def _on_upload(self):
        community_key = self.editGemeindeId.text().strip()
        gemarkung_id = self.comboGemarkung.currentData() if hasattr(self, "comboGemarkung") else ""

        chosen = []
        if self.chkBuildings.isEnabled() and self.chkBuildings.isChecked():
            chosen.append("buildings")
        if self.chkLandParcels and self.chkLandParcels.isEnabled() and self.chkLandParcels.isChecked():
            chosen.append("land-parcels")

        if not chosen:
            QMessageBox.information(self, "Nothing selected", "Select at least one dataset")
            return

        self.api.request_download(community_key, chosen, gemarkung_id or None)

    def _handle_download_result(self, data, error):
        if error:
            QMessageBox.critical(self, "Download error", error)
            return

        files = (data or {}).get("files", [])
        if not files:
            QMessageBox.warning(self, "No files", "API returned no files")
            return

        tmpdir = tempfile.mkdtemp(prefix="smartdl_")
        added = 0

        for idx, f in enumerate(files):
            url = f.get("url")
            ftype = f.get("type", "vector")
            layer_name = f.get("name", f"layer_{idx}")

            content = self._download_binary(url)
            if content is None:
                continue

            filename = f"{layer_name}_{idx}.geojson"
            local_path = os.path.join(tmpdir, filename)

            try:
                text = content.decode("utf-8")
                json.loads(text)  # ensure valid JSON
                with open(local_path, "w", encoding="utf-8") as fp:
                    fp.write(text)
            except Exception as e:
                QMessageBox.warning(self, "Invalid response", f"Could not parse JSON: {e}")
                continue

            if ftype == "vector":
                vlyr = QgsVectorLayer(local_path, layer_name, "ogr")
                if vlyr.isValid():
                    QgsProject.instance().addMapLayer(vlyr)
                    added += 1

                    # 🎨 Automatically apply color field symbology
                    if layer_name.lower() == "buildings":
                        self._apply_energy_symbology(vlyr)

            elif ftype == "raster":
                rlyr = QgsRasterLayer(local_path, layer_name)
                if rlyr.isValid():
                    QgsProject.instance().addMapLayer(rlyr)
                    added += 1

        QMessageBox.information(self, "Done", f"Added {added} layer(s) to the project.")

    from qgis.core import (
        QgsFillSymbol,
        QgsRendererCategory,
        QgsCategorizedSymbolRenderer
    )

    def _apply_energy_symbology(self, qlayer):
        """
        Apply per-building color symbology using the backend color fields
        from the GISWorld backend API.

        We also assign human-friendly class labels (A, B, C, ..., K)
        to legend categories, instead of showing raw hex codes.

        Color → Class mapping (energy demand specific classes):
            "#008000" → A   (<= 25)
            "#66b032" → B   (26–50)
            "#ffff00" → C   (51–75)
            "#ffcc00" → D   (76–100)
            "#ff9900" → E   (101–125)
            "#ffcc33" → F   (126–150)
            "#ff6600" → G   (151–175)
            "#ff0000" → H   (176–200)
            "#990000" → I   (201–225)
            "#660000" → J   (226–250)
            "#330000" → K   (> 250)
        """

        from qgis.PyQt.QtWidgets import QMessageBox
        from qgis.core import QgsFillSymbol, QgsRendererCategory, QgsCategorizedSymbolRenderer

        # 🔑 Map backend hex color to human-readable class label
        color_to_class = {
            "#808080": "A",  # <= 25
            "#66b032": "B",  # 26–50
            "#ffff00": "C",  # 51–75
            "#ffcc00": "D",  # 76–100
            "#ff9900": "E",  # 101–125
            "#ffcc33": "F",  # 126–150
            "#ff6600": "G",  # 151–175
            "#ff0000": "H",  # 176–200
            "#990000": "I",  # 201–225
            "#660000": "J",  # 226–250
            "#330000": "K",  # > 250
        }

        # 1️⃣ Detect which field we should use for symbology
        candidate_fields = [
            "begin_energy_demand_specific_color",
            "end_energy_demand_specific_color",
        ]

        available_fields = [f.name() for f in qlayer.fields()]
        color_field = next((f for f in candidate_fields if f in available_fields), None)

        if color_field is None:
            QMessageBox.warning(
                None,
                "Symbology",
                f"No color field found in layer.\nAvailable fields: {available_fields}"
            )
            return

        # 2️⃣ Extract unique valid colors from that field
        unique_colors = []
        for feat in qlayer.getFeatures():
            val = feat[color_field]
            if not val:
                continue

            # normalize to '#rrggbb'
            hexcolor = str(val).strip()
            if not hexcolor:
                continue
            if not hexcolor.startswith("#"):
                hexcolor = "#" + hexcolor

            # accept 7-char (#rrggbb) or 9-char (#rrggbbaa)
            if len(hexcolor) not in (7, 9):
                continue

            # keep order stable but avoid duplicates
            if hexcolor not in unique_colors:
                unique_colors.append(hexcolor)

        if not unique_colors:
            QMessageBox.warning(
                None,
                "Symbology",
                f"Field '{color_field}' exists but has no valid color values."
            )
            return

        # 3️⃣ Build QgsRendererCategory list
        categories = []
        for hexcolor in unique_colors:
            # create polygon fill symbol for this bucket
            sym = QgsFillSymbol.createSimple({
                "color": hexcolor,
                "outline_color": "#000000",
                "outline_width": "0.1",
            })

            # Legend label: class letter if known, otherwise fallback to the hex
            legend_label = color_to_class.get(hexcolor.lower(),  # match lowercase keys
                                              color_to_class.get(hexcolor.upper(),
                                                                 hexcolor))

            # QgsRendererCategory(match_value, symbol, label)
            cat = QgsRendererCategory(hexcolor, sym, legend_label)
            categories.append(cat)

        # 4️⃣ Apply categorized renderer on that color field
        renderer = QgsCategorizedSymbolRenderer(color_field, categories)
        qlayer.setRenderer(renderer)
        qlayer.triggerRepaint()

        # (optional) small info popup for debugging
        # QMessageBox.information(
        #     None,
        #     "Symbology applied",
        #     f"Layer styled with '{color_field}' ({len(unique_colors)} unique colors)."
        # )

    # ------------------ Networking helper ------------------
    def _download_binary(self, url: str):
        req = QNetworkRequest(QUrl(url))
        if self.api.token:
            req.setRawHeader(b"Authorization", f"Bearer {self.api.token}".encode("utf-8"))

        loop = QtCore.QEventLoop()
        reply = self.api.nam.get(req)
        reply.finished.connect(loop.quit)
        loop.exec_()

        if reply.error() != QNetworkReply.NoError:
            QMessageBox.critical(self, "Network error", reply.errorString())
            reply.deleteLater()
            return None

        raw = bytes(reply.readAll()).decode("utf-8")
        reply.deleteLater()

        try:
            data = json.loads(raw)

            # If backend returned a list of objects with "geom": {...}
            if isinstance(data, list):
                features = []
                for obj in data:
                    geom = obj.pop("geom", None)
                    if geom:
                        features.append({
                            "type": "Feature",
                            "geometry": geom,
                            "properties": obj
                        })
                geojson = {"type": "FeatureCollection", "features": features}
                return json.dumps(geojson).encode("utf-8")
            else:
                # Already a dict (hopefully valid GeoJSON)
                return raw.encode("utf-8")

        except Exception as e:
            QMessageBox.critical(self, "Parse error", str(e))
            return None


# ===================== ADVANCED EDITING EXTENSION (CLEANED FINAL) =====================
# This block assumes SmartDownloaderDialog, ApiClient, QtCore, QtWidgets, etc. already exist.

#--------
# ApiClient: stable helpers for PUT / GET with callback into the active dialog
# --------------------------------------------------------------------------------------

def _api_update_building_SAFE(self, building_key: str, changes: dict,
                              community_id: str, field_type: str = "basic"):
    """
    Safe override of PUT:
    PUT /geospatial/buildings-energy/{building_key}/?community_id=...&field_type=basic
    Calls dlg._adv_on_update_finished(...) directly instead of emitting a Qt signal.
    """
    base = f"{self.base_url}/geospatial/buildings-energy/{building_key}/"
    url = QtCore.QUrl(base)
    q = QtCore.QUrlQuery()
    if community_id:
        q.addQueryItem("community_id", str(community_id))
    if field_type:
        q.addQueryItem("field_type", field_type)
    url.setQuery(q)

    req = self._auth_req(url.toString())
    payload = json.dumps(changes).encode("utf-8")
    reply = self.nam.put(req, payload)

    dlg_ref = getattr(self, "_adv_last_dialog_ref", None)

    def _handle_put_reply():
        dlg = dlg_ref() if dlg_ref else None

        if reply.error() != QNetworkReply.NoError:
            if dlg is not None:
                dlg._adv_on_update_finished(None, reply.errorString())
            reply.deleteLater()
            return

        try:
            resp_payload = json.loads(bytes(reply.readAll()).decode("utf-8") or "{}")
        except Exception as e:
            if dlg is not None:
                dlg._adv_on_update_finished(None, str(e))
            reply.deleteLater()
            return

        if dlg is not None:
            dlg._adv_on_update_finished(resp_payload, None)

        reply.deleteLater()

    reply.finished.connect(_handle_put_reply)


def _api_get_building_energy_details_SAFE(self, building_key: str, community_id: str,
                                          field_type: str = "basic"):
    """
    Safe override of GET:
    GET /geospatial/buildings-energy/{building_key}/?community_id=...&field_type=advance&_ts=...
    Calls dlg._adv_on_remote_loaded(...) directly instead of emitting a Qt signal.
    """
    ts = str(int(QtCore.QDateTime.currentMSecsSinceEpoch()))

    base = f"{self.base_url}/geospatial/buildings-energy/{building_key}/"
    url = QtCore.QUrl(base)
    q = QtCore.QUrlQuery()
    q.addQueryItem("community_id", str(community_id))
    q.addQueryItem("field_type", field_type)
    q.addQueryItem("_ts", ts)
    url.setQuery(q)

    req = self._auth_req(url.toString())
    reply = self.nam.get(req)

    dlg_ref = getattr(self, "_adv_last_dialog_ref", None)

    def _handle_reply():
        dlg = dlg_ref() if dlg_ref else None

        if reply.error() != QNetworkReply.NoError:
            if dlg is not None:
                dlg._adv_on_remote_loaded(None, reply.errorString())
            reply.deleteLater()
            return

        try:
            payload = json.loads(bytes(reply.readAll()).decode("utf-8"))
        except Exception as e:
            if dlg is not None:
                dlg._adv_on_remote_loaded(None, str(e))
            reply.deleteLater()
            return

        if dlg is not None:
            dlg._adv_on_remote_loaded(payload, None)

        reply.deleteLater()

    reply.finished.connect(_handle_reply)


# Monkey-patch ApiClient with safe methods
ApiClient.update_building = _api_update_building_SAFE
ApiClient.get_building_energy_details = _api_get_building_energy_details_SAFE


# --------------------------------------------------------------------------------------
# Advanced Editing helpers mixed into SmartDownloaderDialog
# --------------------------------------------------------------------------------------

class _AdvancedEditingMixin(object):
    """
    Mixin: responsible for
    - tracking active layer / selection
    - requesting advanced attributes for selected building
    - rendering editable table (text cells + combo boxes)
    - committing edits via PUT
    - syncing local layer after PUT
    """

    # ---------- core setup ----------

    def _adv_setup_fixed_SAFE(self):
        """
        Initialize Advanced Editing safely (no fragile dynamic Qt signal gymnastics).
        """
        if not all(hasattr(self, n) for n in ("tableAttributes", "pushCommit", "pushCancel")):
            return

        # internal state
        self._adv_layer = None
        self._adv_fid = None
        self._adv_id_field = None
        self._adv_original_attrs = {}
        self._adv_remote_payload = {}
        self._adv_row_to_field = []
        self._adv_pending_identifiers = {}
        self._adv_pending_changes = None
        self._adv_tmp_highlight = None

        # table look & feel
        self._adv_init_table()

        # wire iface.activeLayerChanged
        try:
            # ensure we don't create duplicate connections
            self.iface.activeLayerChanged.disconnect(self._adv_on_active_layer_changed)
        except Exception:
            pass
        try:
            self.iface.activeLayerChanged.connect(self._adv_on_active_layer_changed)
        except Exception:
            pass

        # start with current active layer
        self._adv_on_active_layer_changed(self.iface.activeLayer())

        # buttons
        try:
            self.pushCommit.clicked.disconnect()
        except Exception:
            pass
        try:
            self.pushCommit.clicked.connect(self._adv_on_commit_clicked)
        except Exception:
            pass

        try:
            self.pushCancel.clicked.disconnect()
        except Exception:
            pass
        try:
            self.pushCancel.clicked.connect(self._adv_on_cancel_clicked)
        except Exception:
            pass

    def _adv_init_table(self):
        t = self.tableAttributes
        t.setColumnCount(2)
        t.setHorizontalHeaderLabels(["Attribute", "Value"])
        t.horizontalHeader().setStretchLastSection(True)
        t.verticalHeader().setVisible(False)
        t.setAlternatingRowColors(True)
        t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        t.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        t.setEditTriggers(
            QtWidgets.QAbstractItemView.DoubleClicked
            | QtWidgets.QAbstractItemView.SelectedClicked
            | QtWidgets.QAbstractItemView.EditKeyPressed
        )

    def _adv_clear(self):
        self.tableAttributes.setRowCount(0)
        self._adv_fid = None
        self._adv_id_field = None
        self._adv_original_attrs.clear()
        self._adv_remote_payload = {}
        self._adv_row_to_field = []
        self._adv_pending_identifiers = {}
        self._adv_pending_changes = None

    # ---------- layer / selection handling ----------

    def _adv_on_active_layer_changed(self, layer):
        from qgis.core import QgsVectorLayer

        # disconnect old layer selectionChanged
        if getattr(self, "_adv_layer", None) and isinstance(self._adv_layer, QgsVectorLayer):
            try:
                self._adv_layer.selectionChanged.disconnect(self._adv_on_selection_changed)
            except Exception:
                pass

        # set new layer if vector
        self._adv_layer = layer if isinstance(layer, QgsVectorLayer) else None
        self._adv_clear()

        if not self._adv_layer:
            return

        # connect new layer
        try:
            self._adv_layer.selectionChanged.connect(self._adv_on_selection_changed)
        except Exception:
            pass

        # if already selected, load immediately
        if self._adv_layer.selectedFeatureCount() > 0:
            self._adv_load_selected()

    def _adv_on_selection_changed(self, *args, **kwargs):
        self._adv_load_selected()

    # ---------- remote attribute loading ----------

    def _adv_load_selected_v2_SAFE(self):
        """
        Specialized for your schema:
          - building_key = gml_id
          - community_id = community_id
        Registers this dialog in ApiClient so callbacks return here.
        """
        self._adv_clear()

        lyr = getattr(self, "_adv_layer", None)
        if not lyr:
            return

        sel = lyr.selectedFeatures()
        if not sel:
            return

        f = sel[0]
        self._adv_fid = f.id()

        fields = lyr.fields()
        field_names = [fields[i].name() for i in range(fields.count())]

        def get_attr(name):
            return f[name] if name in field_names else None

        # building_key -> gml_id
        building_key = get_attr("gml_id")
        if not building_key:
            QtWidgets.QMessageBox.warning(
                self,
                "Advanced Editing",
                "Selected feature has no gml_id field; cannot request advanced attributes.",
            )
            return

        # community_id
        community_id = get_attr("community_id")
        if not community_id:
            community_id = self.editGemeindeId.text().strip() if hasattr(self, "editGemeindeId") else ""
        if not community_id:
            QtWidgets.QMessageBox.warning(
                self,
                "Advanced Editing",
                "Selected feature has no community_id; cannot request advanced attributes.",
            )
            return

        # remember which field is our identifier for local sync after PUT
        self._adv_id_field = "gml_id"

        # cache original layer attrs
        self._adv_original_attrs = {nm: f[nm] for nm in field_names}

        # store identifiers for PUT
        self._adv_pending_identifiers = {
            "building_key": str(building_key),
            "community_id": str(community_id),
        }

        # register this dialog as callback target for GET
        if not hasattr(self.api, "_adv_last_dialog_ref"):
            self.api._adv_last_dialog_ref = None
        self.api._adv_last_dialog_ref = weakref.ref(self)

        # trigger GET (field_type=basic)
        if not hasattr(self.api, "get_building_energy_details"):
            QtWidgets.QMessageBox.warning(
                self,
                "Advanced Editing",
                "API client not available for GET.",
            )
            return

        self.api.get_building_energy_details(
            building_key=str(building_key),
            community_id=str(community_id),
            field_type="basic",
        )

    # alias for the public name expected elsewhere
    _adv_load_selected = _adv_load_selected_v2_SAFE

    def _adv_on_remote_loaded(self, data, error):
        """
        Handles the GET response for field_type=basic and fills tableAttributes.
        """
        if error:
            QtWidgets.QMessageBox.critical(
                self,
                "Advanced Editing",
                f"Failed to fetch attributes: {error}",
            )
            return

        if not isinstance(data, dict):
            QtWidgets.QMessageBox.warning(
                self,
                "Advanced Editing",
                "Unexpected payload format from server.",
            )
            return

        self._adv_build_table_from_remote(data)

    def _adv_build_table_from_remote(self, data_dict: dict):
        """
        FINAL rendering logic for Advanced Editing tab.

        Goals:
        - Show sections ("General Information", "Before renovation", etc.).
        - For each field:
            • Attribute column: field_info["label"]
            • Value column:
                - QComboBox if categorical, with all human-readable options.
                - SpinBox / DoubleSpinBox if numeric with min/max.
                - Otherwise editable text.
        - The *visible* value should match what the web UI shows.
          -> Prefer field_info["display"] over raw field_info["value"].
        - Combo boxes should be pre-selected using visible label match first.
        """

        import re

        from qgis.PyQt import QtGui  # <-- add this line
        from qgis.PyQt.QtWidgets import (
            QTableWidgetItem,
            QComboBox,
            QSpinBox,
            QDoubleSpinBox,
        )
        from qgis.PyQt.QtCore import Qt

        self._adv_remote_payload = data_dict or {}

        # --- helpers ---------------------------------------------------------

        def _extract_choice_list(field_info: dict):
            """
            Return list of (code, label) pairs for dropdowns.

            Supports formats like:
            - field_info["options"] = ["A", "B", "C"]
            - field_info["options"] = [{"value":"A","label":"Text A"}, ...]
            - field_info["choices"] = {"A": "Text A", "B": "Text B"}
            - field_info["choices"] = [{"code":"A","label":"Text A"}, ...]
            - field_info["enum"] = [...]
            - field_info["domain"] = {"values":[...]}
            """

            if not isinstance(field_info, dict):
                return []

            # 1. find any candidate container of allowed values
            possible_keys = [
                "choices", "enum", "options", "option_list",
                "allowed_values", "values", "domain_values", "domain"
            ]

            raw = None
            for k in possible_keys:
                if k in field_info:
                    raw = field_info[k]
                    break

            # unwrap {"values":[ ... ]}
            if isinstance(raw, dict) and "values" in raw and isinstance(raw["values"], (list, tuple)):
                raw = raw["values"]

            # Case A: dict form {"A":"Text A","B":"Text B"}
            if isinstance(raw, dict):
                return [(str(code), str(lbl)) for code, lbl in raw.items()]

            # Case B: list of strings: ["A","B","C"]
            if isinstance(raw, (list, tuple)) and all(not isinstance(x, dict) for x in raw):
                out_list = []
                for entry in raw:
                    out_list.append((str(entry), str(entry)))
                return out_list

            # Case C: list of dicts
            if isinstance(raw, (list, tuple)):
                out_list = []
                for entry in raw:
                    if not isinstance(entry, dict):
                        continue

                    # Try a bunch of common keys for code/id and label/display
                    code = (
                            entry.get("code")
                            or entry.get("value")
                            or entry.get("id")
                            or entry.get("key")
                            or entry.get("name")
                    )
                    label = (
                            entry.get("label")
                            or entry.get("text")
                            or entry.get("name")
                            or entry.get("display")
                            or entry.get("value")
                    )

                    # Fallbacks
                    if code is None and label is None:
                        continue
                    if label is None:
                        label = code
                    if code is None:
                        code = label

                    out_list.append((str(code), str(label)))
                return out_list

            # Unknown structure
            return []

        def _looks_like_field_dict(d: dict):
            # Heuristic to detect leaf field objects.
            if not isinstance(d, dict):
                return False
            if "label" not in d:
                return False
            if (
                    "value" in d or "display" in d or
                    "choices" in d or "enum" in d or
                    "min" in d or "max" in d
            ):
                return True
            return False

        def _collect_fields_recursive(obj, out_list):
            """
            out_list += (field_key, field_info_dict) pairs.
            Recursively descend any dict/list to catch nested groups
            like 'Before renovation', 'After renovation', 'heating', etc.
            """
            if isinstance(obj, dict):
                for k, v in obj.items():
                    if isinstance(v, dict) and _looks_like_field_dict(v):
                        out_list.append((k, v))
                    else:
                        _collect_fields_recursive(v, out_list)
            elif isinstance(obj, list):
                for entry in obj:
                    if isinstance(entry, dict):
                        fk = (
                                entry.get("key")
                                or entry.get("name")
                                or entry.get("field")
                                or entry.get("id")
                                or entry.get("code")
                        )
                        if fk and _looks_like_field_dict(entry):
                            out_list.append((fk, entry))
                        else:
                            _collect_fields_recursive(entry, out_list)

        def _extract_section(section_key, section_def):
            """
            Returns:
                section_label (str),
                fields_list = [(field_key, field_info_dict), ...]
            """
            if not isinstance(section_def, dict):
                return None, []

            section_label = section_def.get("label", section_key)

            tmp_fields = []
            _collect_fields_recursive(section_def, tmp_fields)

            # Preserve first occurrence of each field_key
            seen = set()
            ordered = []
            for fk, finfo in tmp_fields:
                if (section_label, fk) in seen:
                    continue
                seen.add((section_label, fk))
                ordered.append((fk, finfo))

            return section_label, ordered

        # --- flatten entire payload into a row description -------------------

        rows_desc = []
        row_meta = []

        for section_key, section_def in data_dict.items():
            sec_label, sec_fields = _extract_section(section_key, section_def)
            if not sec_fields:
                continue

            # Section header row
            rows_desc.append({
                "row_kind": "header",
                "section_label": sec_label,
            })
            row_meta.append({
                "field_key": None,
                "editor_type": "header",
            })

            # Each field row
            for fk, finfo in sec_fields:
                # visible value should mimic the web → prefer "display" if present
                shown_value = finfo.get("display", finfo.get("value", ""))

                rows_desc.append({
                    "row_kind": "field",
                    "field_key": fk,
                    "field_label": finfo.get("label", fk),
                    "shown_value": shown_value,
                    "raw_value": finfo.get("value", shown_value),
                    "finfo": finfo,
                })
                row_meta.append({
                    "field_key": fk,
                    "editor_type": None,
                })

        # --- build the QTableWidget -----------------------------------------

        t = self.tableAttributes
        t.setRowCount(len(rows_desc))
        t.setColumnCount(2)
        t.setHorizontalHeaderLabels(["Attribute", "Value"])
        t.horizontalHeader().setStretchLastSection(True)
        t.verticalHeader().setVisible(False)
        t.setAlternatingRowColors(True)

        for r_idx, rd in enumerate(rows_desc):
            kind = rd["row_kind"]

            if kind == "header":
                header_item = QTableWidgetItem(str(rd["section_label"]))
                header_item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                f = header_item.font()
                f.setBold(True)
                header_item.setFont(f)

                filler_item = QTableWidgetItem("")
                filler_item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)

                bg = QtGui.QBrush(QtGui.QColor(200, 225, 245))
                header_item.setBackground(bg)
                filler_item.setBackground(bg)

                t.setItem(r_idx, 0, header_item)
                t.setItem(r_idx, 1, filler_item)

                row_meta[r_idx]["editor_type"] = "header"
                continue

            # field row
            fk = rd["field_key"]
            field_label = rd["field_label"]
            shown_value = rd["shown_value"]  # what the web shows
            raw_value = rd["raw_value"]  # internal value/code
            finfo = rd["finfo"]

            # left column label
            lbl_item = QTableWidgetItem(str(field_label))
            lbl_item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
            t.setItem(r_idx, 0, lbl_item)

            # 1. try dropdown
            choice_list = _extract_choice_list(finfo)  # [(code,label), ...]
            if choice_list:
                combo = QComboBox()
                for code, lab in choice_list:
                    combo.addItem(lab, code)

                # preselect: try to match what user SEES first (shown_value),
                # then fall back to raw_value (code).
                want_candidates = [
                    "" if shown_value is None else str(shown_value),
                    "" if raw_value is None else str(raw_value),
                ]

                for want in want_candidates:
                    match_idx = -1
                    for i in range(combo.count()):
                        if str(combo.itemText(i)) == want:
                            match_idx = i
                            break
                    if match_idx < 0:
                        for i in range(combo.count()):
                            if str(combo.itemData(i)) == want:
                                match_idx = i
                                break
                    if match_idx >= 0:
                        combo.setCurrentIndex(match_idx)
                        break

                t.setCellWidget(r_idx, 1, combo)
                row_meta[r_idx]["editor_type"] = "combo"
                continue

            # 2. numeric stepper?
            has_minmax = ("min" in finfo and "max" in finfo)
            if has_minmax:
                vmin = finfo.get("min", 0)
                vmax = finfo.get("max", 100)
                step = finfo.get("step", 1)

                # Shown value might be "2,5". QSpinBox can't take "2,5".
                # We need to parse numeric from raw_value, not shown_value.
                # raw_value should be numeric-like.
                def _is_int_like(x):
                    try:
                        xi = int(x)
                        xf = float(x)
                        return xf == xi
                    except Exception:
                        return False

                cur_numeric = raw_value
                int_mode = _is_int_like(vmin) and _is_int_like(vmax) and _is_int_like(step) and _is_int_like(
                    cur_numeric)

                if int_mode:
                    spin = QSpinBox()
                    spin.setMinimum(int(vmin))
                    spin.setMaximum(int(vmax))
                    spin.setSingleStep(int(step))
                    try:
                        spin.setValue(int(cur_numeric))
                    except Exception:
                        pass
                    t.setCellWidget(r_idx, 1, spin)
                    row_meta[r_idx]["editor_type"] = "spin"
                else:
                    dspin = QDoubleSpinBox()
                    dspin.setDecimals(3)
                    try:
                        dspin.setMinimum(float(vmin))
                        dspin.setMaximum(float(vmax))
                        dspin.setSingleStep(float(step))
                    except Exception:
                        dspin.setMinimum(-1e9)
                        dspin.setMaximum(1e9)
                        dspin.setSingleStep(0.1)
                    try:
                        dspin.setValue(float(cur_numeric))
                    except Exception:
                        pass
                    t.setCellWidget(r_idx, 1, dspin)
                    row_meta[r_idx]["editor_type"] = "double_spin"

                continue

            # 3. fallback editable text, but use shown_value (localized / pretty)
            txt_item = QTableWidgetItem("" if shown_value is None else str(shown_value))
            txt_item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsEditable)
            t.setItem(r_idx, 1, txt_item)
            row_meta[r_idx]["editor_type"] = "text"

        # save metadata for commit()
        self._adv_row_to_field = row_meta

    def _adv_collect_current_values(self):
        """
        Read the current UI (tableAttributes) and construct
        an updated payload compatible with the backend PUT.

        Output structure mirrors self._adv_remote_payload, but with
        "fields" -> field_key -> "value" replaced by what the user chose.
        """

        from qgis.PyQt.QtWidgets import QComboBox, QSpinBox, QDoubleSpinBox, QTableWidgetItem
        from qgis.PyQt.QtCore import Qt

        tbl = self.tableAttributes  # table widget from the UI (.ui shows name="tableAttributes")
        src_payload = getattr(self, "_adv_remote_payload", {})

        # Start by copying the structure we got from GET
        out_payload = {}
        for section_key, section_obj in src_payload.items():
            new_section = {
                "label": section_obj.get("label"),
                "fields": {}
            }
            for field_key, field_info in section_obj.get("fields", {}).items():
                # shallow copy so we keep label/type/etc.
                new_section["fields"][field_key] = dict(field_info)
            out_payload[section_key] = new_section

        # Iterate over each row of the table to pull user-edited values
        for row in range(tbl.rowCount()):
            # Try to retrieve (section_key, field_key) metadata.
            meta = None

            # First check column 0 (attribute label cell)
            cell0 = tbl.item(row, 0)
            if isinstance(cell0, QTableWidgetItem):
                meta = cell0.data(Qt.UserRole)

            # If not stored in col0, check col1 (value cell)
            if meta is None:
                w = tbl.cellWidget(row, 1)
                if w is not None:
                    meta = w.property("adv_meta")
                else:
                    cell1 = tbl.item(row, 1)
                    if isinstance(cell1, QTableWidgetItem):
                        meta = cell1.data(Qt.UserRole)

            # If no metadata, it's probably a section header row -> skip
            if not meta:
                continue

            section_key, field_key = meta

            # Now extract the edited value from column 1
            editor = tbl.cellWidget(row, 1)

            if editor is not None:
                # Dropdown (enum / select)
                if isinstance(editor, QComboBox):
                    idx = editor.currentIndex()
                    # IMPORTANT: send the CODE, not the label (text)
                    val_to_send = editor.itemData(idx)
                # Integer numeric
                elif isinstance(editor, QSpinBox):
                    val_to_send = editor.value()
                # Float numeric
                elif isinstance(editor, QDoubleSpinBox):
                    val_to_send = editor.value()
                else:
                    # unexpected widget type
                    val_to_send = None
            else:
                # Plain text cell
                cell1 = tbl.item(row, 1)
                if isinstance(cell1, QTableWidgetItem):
                    val_to_send = cell1.text()
                else:
                    val_to_send = None

            # Put this value back into the copied structure
            try:
                out_payload[section_key]["fields"][field_key]["value"] = val_to_send
            except KeyError:
                # If something didn't line up, just skip gracefully
                pass

        return out_payload

    # ---------- commit / cancel ----------

    def _adv_on_commit_clicked_remote_SAFE(self):
        """
        Commit current advanced form values to backend via PUT.
        Uses building_key/community_id cached in _adv_pending_identifiers.
        """
        if not hasattr(self, "_adv_pending_identifiers"):
            QtWidgets.QMessageBox.warning(
                self,
                "Advanced Editing",
                "No building context cached. Select a building first.",
            )
            return

        building_key = self._adv_pending_identifiers.get("building_key")
        community_id = self._adv_pending_identifiers.get("community_id")
        if not building_key or not community_id:
            QtWidgets.QMessageBox.warning(
                self,
                "Advanced Editing",
                "Missing building_key or community_id for PUT.",
            )
            return

        if not getattr(self, "api", None) or not hasattr(self.api, "update_building"):
            QtWidgets.QMessageBox.warning(
                self,
                "Advanced Editing",
                "API client not available for PUT.",
            )
            return

        # collect edits
        new_values = self._adv_collect_current_values()
        changes = new_values  # send full payload

        # disable UI during PUT
        self.setEnabled(False)
        self._adv_pending_changes = (building_key, changes)

        # register this dialog so PUT callback returns here
        self.api._adv_last_dialog_ref = weakref.ref(self)

        # PUT /geospatial/buildings-energy/{building_key}/?community_id=...&field_type=basic
        self.api.update_building(
            str(building_key),
            changes,
            community_id=community_id,
            field_type="basic",  # backend expects "basic" on update
        )

    # alias for expected public name
    _adv_on_commit_clicked = _adv_on_commit_clicked_remote_SAFE

    def _adv_on_update_finished(self, data, error):
        """
        Called after PUT finishes (success or error).
        - re-sync local layer attributes
        - show message
        - reload selected building from backend to refresh display
        """
        self.setEnabled(True)

        if error:
            QtWidgets.QMessageBox.critical(
                self,
                "Advanced Editing",
                f"Update failed: {error}",
            )
            return

        # Sync local QGIS layer attributes if possible
        lyr = getattr(self, "_adv_layer", None)
        if lyr and self._adv_fid is not None and hasattr(self, "_adv_pending_changes"):
            _, changes = self._adv_pending_changes

            # map changed attr names -> field indexes
            changed_idxs = {
                lyr.fields().indexOf(k): v
                for k, v in changes.items()
                if lyr.fields().indexOf(k) != -1
            }

            if changed_idxs:
                if not lyr.isEditable():
                    lyr.startEditing()
                lyr.beginEditCommand("Smart Downloader: attribute update (sync)")
                ok = True
                for idx, val in changed_idxs.items():
                    if not lyr.changeAttributeValue(self._adv_fid, idx, val):
                        ok = False
                        break
                if ok:
                    lyr.endEditCommand()
                    lyr.commitChanges()
                else:
                    lyr.destroyEditCommand()

        QtWidgets.QMessageBox.information(
            self,
            "Advanced Editing",
            "Attributes updated successfully.",
        )

        # refresh remote view after update
        self._adv_load_selected()

    def _adv_on_cancel_clicked(self):
        """
        Reset table values back to original layer attributes (for basic undo)
        OR if remote payload is present, reset to that.
        """
        # Priority: if we already loaded remote advanced payload, use that.
        if self._adv_remote_payload:
            self._adv_build_table_from_remote(self._adv_remote_payload)
            return

        # Fallback: restore layer snapshot
        if not self._adv_original_attrs or not getattr(self, "_adv_layer", None):
            self._adv_clear()
            return

        lyr = self._adv_layer
        fields = lyr.fields()
        for row, fname in enumerate(self._adv_row_to_field):
            orig_val = self._adv_original_attrs.get(fname, "")
            w = self.tableAttributes.cellWidget(row, 1)
            if isinstance(w, QComboBox):
                # try to reset combobox to original value if present
                val_as_str = "" if orig_val is None else str(orig_val)
                idx_to_set = -1
                for i in range(w.count()):
                    if str(w.itemData(i)) == val_as_str:
                        idx_to_set = i
                        break
                if idx_to_set >= 0:
                    w.setCurrentIndex(idx_to_set)
            else:
                item = self.tableAttributes.item(row, 1)
                if item:
                    item.setText("" if orig_val is None else str(orig_val))

    # ---------- small utilities from original mixin ----------

    def _adv_norm(self, v):
        if hasattr(v, "toString"):
            return v.toString(Qt.ISODate)
        return str(v)


# --------------------------------------------------------------------------------------
# Ensure SmartDownloaderDialog has required Qt signals
# --------------------------------------------------------------------------------------
if not hasattr(SmartDownloaderDialog, "_adv_api_get_finished"):
    SmartDownloaderDialog._adv_api_get_finished = QtCore.pyqtSignal(object, object)
if not hasattr(SmartDownloaderDialog, "_adv_api_update_finished"):
    SmartDownloaderDialog._adv_api_update_finished = QtCore.pyqtSignal(object, object)


# --------------------------------------------------------------------------------------
# Constructor wrapping
# We store the real/original __init__ once as _SDD_real_init,
# then install a safe wrapper that calls it and runs _adv_setup_fixed_SAFE.
# --------------------------------------------------------------------------------------

if not hasattr(SmartDownloaderDialog, "_SDD_real_init"):
    SmartDownloaderDialog._SDD_real_init = SmartDownloaderDialog.__init__


def _final_constructor_SAFE(self, iface, parent=None):
    """
    Wrapper around the original SmartDownloaderDialog initializer.
    After running the original UI init, we run Advanced Editing setup.
    """
    SmartDownloaderDialog._SDD_real_init(self, iface, parent)
    _AdvancedEditingMixin._adv_setup_fixed_SAFE(self)


SmartDownloaderDialog.__init__ = _final_constructor_SAFE


# --------------------------------------------------------------------------------------
# Bind mixin methods onto SmartDownloaderDialog if they don't already exist
# (public names must remain stable for the rest of the plugin)
# --------------------------------------------------------------------------------------

for _name in (
    "_adv_setup_fixed_SAFE",
    "_adv_init_table",
    "_adv_clear",
    "_adv_on_active_layer_changed",
    "_adv_on_selection_changed",
    "_adv_load_selected_v2_SAFE",
    "_adv_load_selected",
    "_adv_on_remote_loaded",
    "_adv_build_table_from_remote",
    "_adv_collect_current_values",
    "_adv_on_commit_clicked_remote_SAFE",
    "_adv_on_commit_clicked",
    "_adv_on_update_finished",
    "_adv_on_cancel_clicked",
    "_adv_norm",
):
    if not hasattr(SmartDownloaderDialog, _name):
        setattr(SmartDownloaderDialog, _name, getattr(_AdvancedEditingMixin, _name))

# Also expose SAFE aliases explicitly, in case other code expects these names:
SmartDownloaderDialog._adv_setup_fixed = SmartDownloaderDialog._adv_setup_fixed_SAFE
SmartDownloaderDialog._adv_on_commit_clicked = SmartDownloaderDialog._adv_on_commit_clicked_remote_SAFE
SmartDownloaderDialog._adv_load_selected = SmartDownloaderDialog._adv_load_selected_v2_SAFE

# ===================== END ADVANCED EDITING EXTENSION =====================



