# MGRS Grid, a QGIS plugin
# Copyright (C) 2026 Jussi Mattila
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details (file LICENSE).
#
# MGRS Grid: draws an MGRS grid for the current map view,
# with easting labels along the top edge and northing labels along the left edge.
import datetime
import math
import os
import re

from qgis.PyQt.QtCore import Qt, QPointF, QRectF, QSizeF, QTimer
from qgis.PyQt.QtGui import QAction, QColor, QFont, QIcon, QPolygonF
from qgis.PyQt.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QInputDialog, QLineEdit, QMenu, QToolButton,
)
from qgis.gui import QgsMapToolEmitPoint, QgsRubberBand, QgsVertexMarker

from .wmm import WMM_NAME, WMM_VALID_UNTIL, decimal_year, declination
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsFeature, QgsFillSymbol, QgsGeometry, QgsLayoutExporter, QgsLayoutItemLabel, QgsLayoutItemMap,
    QgsLayoutItem, QgsLayoutItemMapGrid, QgsLayoutItemMarker, QgsLayoutItemPage, QgsLayoutItemPicture,
    QgsLayoutItemPolyline,
    QgsLayoutItemScaleBar, QgsLayoutPoint, QgsLineSymbol, QgsMarkerSymbol, QgsNullSymbolRenderer,
    QgsPrintLayout, QgsSimpleMarkerSymbolLayer,
    QgsPalLayerSettings, QgsPointXY, QgsProject, QgsRectangle, QgsRuleBasedLabeling,
    QgsSingleSymbolRenderer, QgsTextBackgroundSettings, QgsTextBufferSettings, QgsTextFormat, QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)

BANDS = "CDEFGHJKLMNPQRSTUVWX"            # latitude bands, 8 degrees each from 80 S
ROW_LETTERS = "ABCDEFGHJKLMNPQRSTUV"       # 100 km rows, repeat every 2000 km
COL_LETTERS = ["ABCDEFGH", "JKLMNPQR", "STUVWXYZ"]  # 100 km columns, repeat every 3 zones
SPACING_NAMES = {100: "100 m", 1000: "1 km", 10000: "10 km", 100000: "100 km"}
ZONES_ONLY = 1000000     # stands for "grid zones only", the level above 100 km squares
MAX_CELLS = 20000                          # refuse to build more squares than this
GROUP_NAME = "MGRS grid"
NAVY = QColor(20, 40, 90)
BLACK = QColor(0, 0, 0)
CYAN = QColor(0, 150, 215)          # neighbouring zone on NATO style sheets
DATUM_BROWN = QColor(124, 37, 41)    # the datum banner on NATO style sheets


def band_letter(lat):
    index = int((lat + 80) // 8)
    return BANDS[max(0, min(index, 19))]


def band_lat_limits(band):
    south = -80 + 8 * BANDS.index(band)
    north = 84 if band == "X" else south + 8
    return south, north


def zone_lon_limits(zone, band):
    # normal zones are 6 degrees wide; Norway (band V) and Svalbard (band X) differ
    west = (zone - 1) * 6 - 180
    east = west + 6
    if band == "V":
        if zone == 31:
            east = 3
        if zone == 32:
            west = 3
    if band == "X":
        if zone in (32, 34, 36):
            return None
        if zone == 31:
            east = 9
        if zone == 33:
            west, east = 9, 21
        if zone == 35:
            west, east = 21, 33
        if zone == 37:
            west = 33
    return west, east


def zone_at(lon, lat):
    band = band_letter(lat)
    for zone in range(1, 61):
        limits = zone_lon_limits(zone, band)
        if limits and limits[0] <= lon < limits[1]:
            return zone
    return 60


def square_id(zone, easting, northing):
    cols = COL_LETTERS[(zone - 1) % 3]
    col = cols[(int(easting // 100000) - 1) % 8]
    row = int(northing // 100000) % 20
    if zone % 2 == 0:
        row = (row + 5) % 20   # even zones start their row letters at F
    return col + ROW_LETTERS[row]


def utm_crs(zone, north):
    return QgsCoordinateReferenceSystem("EPSG:%d" % ((32600 if north else 32700) + zone))


def to_mgrs(lon, lat, project):
    # the MGRS reference of a WGS84 position, to 1 m (digits are cut, not rounded)
    zone = zone_at(lon, lat)
    wgs = QgsCoordinateReferenceSystem("EPSG:4326")
    p = QgsCoordinateTransform(wgs, utm_crs(zone, lat >= 0), project).transform(QgsPointXY(lon, lat))
    e = int(math.floor(p.x()))
    n = int(math.floor(p.y()))
    return "%d%s %s %05d %05d" % (zone, band_letter(lat), square_id(zone, e, n), e % 100000, n % 100000)


def from_mgrs(text, project):
    # reads an MGRS reference; returns zone, north, band and the south-west corner and size of its square
    s = "".join(text.upper().split())
    m = re.match("^([0-9]{1,2})([C-HJ-NP-X])([A-HJ-NP-Z])([A-HJ-NP-V])([0-9]*)$", s)
    if not m:
        raise ValueError("Not an MGRS coordinate. Example: 34V EP 772 574")
    zone = int(m.group(1))
    band, col, row, digits = m.group(2), m.group(3), m.group(4), m.group(5)
    if zone < 1 or zone > 60:
        raise ValueError("The zone number must be between 1 and 60.")
    if len(digits) % 2 or len(digits) > 10:
        raise ValueError("The numbers need the same count of digits for easting and northing, at most 5 + 5.")
    if zone_lon_limits(zone, band) is None:
        raise ValueError("Zone %d does not exist in band %s." % (zone, band))
    cols = COL_LETTERS[(zone - 1) % 3]
    if col not in cols:
        raise ValueError("Square letter %s does not occur in zone %d." % (col, zone))
    half = len(digits) // 2
    size = 10 ** (5 - half)                 # 2 + 2 digits mean a 1 km square, 5 + 5 mean 1 m
    e = (cols.index(col) + 1) * 100000 + (int(digits[:half]) * size if half else 0)
    r = ROW_LETTERS.index(row)
    if zone % 2 == 0:
        r = (r - 5) % 20
    n = r * 100000 + (int(digits[half:]) * size if half else 0)
    # row letters repeat every 2000 km: step up until we are inside the latitude band
    north = band >= "N"
    wgs = QgsCoordinateReferenceSystem("EPSG:4326")
    central_meridian = (zone - 1) * 6 - 177
    lowest = QgsCoordinateTransform(wgs, utm_crs(zone, north), project).transform(
        QgsPointXY(central_meridian, band_lat_limits(band)[0])).y()
    lowest = math.floor(lowest / 100000) * 100000
    while n < lowest:
        n += 2000000
    return zone, north, band, e, n, size


def colour_text(colour):
    # a QColor written the way symbol properties expect it: red,green,blue,alpha
    return "%d,%d,%d,%d" % (colour.red(), colour.green(), colour.blue(), colour.alpha())


def nice_number(value):
    # the first of 1, 2, 2.5 or 5 times a power of ten that is not below the value
    power = 10 ** math.floor(math.log10(value))
    for step in (1, 2, 2.5, 5, 10):
        if step * power >= value:
            return step * power
    return 10 * power


def wrap_longitude(lon):
    # bring a longitude back into the range from -180 to 180
    return (lon + 180.0) % 360.0 - 180.0


def nice_floor(value):
    # the largest of 1, 2, 2.5 or 5 times a power of ten that is not above the value
    power = 10 ** math.floor(math.log10(value))
    for step in (5, 2.5, 2, 1):
        if step * power <= value:
            return step * power
    return power


def degrees_minutes(lat, lon):
    # 61.8421, 22.4670 becomes 61°51'N 22°28'E
    parts = []
    for value, positive, negative in ((lat, "N", "S"), (lon, "E", "W")):
        minutes = int(round(abs(value) * 60))
        parts.append("%d°%02d'%s" % (minutes // 60, minutes % 60, positive if value >= 0 else negative))
    return " ".join(parts)


MONTHS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER",
          "NOVEMBER", "DECEMBER"]


def east_west(angle):
    # 9.87 becomes "9.9° EAST" and -1.3 becomes "1.3° WEST"
    return "%.1f° %s" % (abs(angle), "EAST" if angle >= 0 else "WEST")


def scale_text(scale):
    # 25000 becomes "1:25 000"
    return "1:" + "{:,}".format(int(round(scale))).replace(",", " ")


class PrintDialog(QDialog):
    # the options asked before a print layout is made
    def __init__(self, parent, default_title, default_reference):
        super().__init__(parent)
        self.setWindowTitle("MGRS print layout")
        form = QFormLayout(self)
        self.title = QLineEdit(default_title)
        form.addRow("Title", self.title)
        self.paper = QComboBox()
        self.paper.addItems(["A4", "A3", "A2", "A1", "A0", "Letter", "Legal"])
        self.paper.setCurrentText("A3")
        form.addRow("Paper size", self.paper)
        self.orientation = QComboBox()
        self.orientation.addItems(["Landscape", "Portrait"])
        form.addRow("Orientation", self.orientation)
        self.scale = QComboBox()
        self.scale.setEditable(True)
        self.scale.addItems(["Fit the current view", "1:5 000", "1:10 000", "1:15 000", "1:20 000", "1:25 000",
                             "1:50 000", "1:100 000", "1:250 000"])
        form.addRow("Scale", self.scale)
        self.squares = QComboBox()
        self.squares.addItems(["Automatic", "100 m", "1 km", "10 km", "100 km"])
        form.addRow("Grid squares", self.squares)
        self.dpi = QComboBox()
        self.dpi.setEditable(True)
        self.dpi.addItems(["150", "300", "600"])
        self.dpi.setCurrentText("300")
        form.addRow("Resolution (dpi)", self.dpi)
        self.legend = QCheckBox("Add a legend with the scale and grid details")
        self.legend.setChecked(True)
        form.addRow("", self.legend)
        self.reference = QLineEdit(default_reference)
        self.reference.setPlaceholderText("Automatic: a grid crossing at the lower left. Or type an MGRS coordinate")
        self.reference.setMinimumWidth(380)
        form.addRow("Reference point", self.reference)
        self.declination = QLineEdit("")
        self.declination.setPlaceholderText("Automatic from the World Magnetic Model. Or type degrees, east positive")
        form.addRow("Magnetic declination", self.declination)
        self.nato = QCheckBox("NATO style: black grid, numbers on all sides, geographic ticks, three bar scales")
        form.addRow("", self.nato)
        self.pdf = QCheckBox("Also save the map as a PDF file")
        form.addRow("", self.pdf)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def chosen_scale(self):
        # None means fit the current view; otherwise the number after "1:"
        digits = "".join(ch for ch in self.scale.currentText().split(":")[-1] if ch.isdigit())
        return float(digits) if digits and float(digits) > 0 else None

    def chosen_spacing(self):
        return {"100 m": 100, "1 km": 1000, "10 km": 10000, "100 km": 100000}.get(self.squares.currentText())

    def chosen_dpi(self):
        digits = "".join(ch for ch in self.dpi.currentText() if ch.isdigit())
        return min(max(int(digits), 50), 1200) if digits else 300


class MgrsPickTool(QgsMapToolEmitPoint):
    # map tool: shows the MGRS coordinate under the mouse and reads it on a click
    def __init__(self, plugin):
        super().__init__(plugin.iface.mapCanvas())
        self.plugin = plugin

    def canvasMoveEvent(self, event):
        text = self.plugin.mgrs_at(event.mapPoint())
        if text:
            self.plugin.iface.mainWindow().statusBar().showMessage("MGRS  " + text)

    def canvasReleaseEvent(self, event):
        self.plugin.pick(event.mapPoint())


class MgrsGridPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        self.spacing = None      # None means automatic square size
        self.active = False      # True while a grid is switched on
        self.busy = False
        self.last_key = None
        self.visible = {}        # layer kind -> ticked or not, kept across redraws
        self.marker = None
        self.square_band = None
        self.last_goto = ""
        self.last_point = ""     # offered as the reference point of a print layout

    # ---------- toolbar and menu ----------
    def initGui(self):
        window = self.iface.mainWindow()
        icon = QIcon(os.path.join(os.path.dirname(__file__), "icon.svg"))
        self.action = QAction(icon, "MGRS grid", window)
        self.action.setToolTip("Draw an MGRS grid for the current map view (automatic square size)")
        self.action.triggered.connect(lambda checked=False: self.make_grid(None))

        self.menu = QMenu(window)
        for spacing in (100, 1000, 10000, 100000):
            item = self.menu.addAction("%s squares" % SPACING_NAMES[spacing])
            item.triggered.connect(lambda checked=False, s=spacing: self.make_grid(s))
        item = self.menu.addAction("Grid zones only")
        item.triggered.connect(lambda checked=False: self.make_grid(ZONES_ONLY))
        self.menu.addSeparator()
        self.follow_action = self.menu.addAction("Follow the view")
        self.follow_action.setCheckable(True)
        self.follow_action.setChecked(True)
        item = self.menu.addAction("Set project CRS to the UTM zone of this view")
        item.triggered.connect(lambda checked=False: self.set_utm_crs())
        item = self.menu.addAction("Remove the grid")
        item.triggered.connect(lambda checked=False: self.remove_grid())
        item = self.menu.addAction("Clear the marker")
        item.triggered.connect(lambda checked=False: self.clear_marker())

        self.button = QToolButton()
        self.button.setDefaultAction(self.action)
        self.button.setMenu(self.menu)
        self.button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.toolbar_action = self.iface.addToolBarWidget(self.button)
        self.iface.addPluginToMenu("MGRS Grid", self.action)

        # two more buttons: read a coordinate by clicking, and go to a coordinate
        folder = os.path.dirname(__file__)
        self.pick_action = QAction(QIcon(os.path.join(folder, "icon_pick.svg")), "Read MGRS coordinate", window)
        self.pick_action.setToolTip("Click on the map to read the MGRS coordinate (it is copied to the clipboard)")
        self.pick_action.setCheckable(True)
        self.pick_tool = MgrsPickTool(self)
        self.pick_tool.setAction(self.pick_action)
        self.pick_action.triggered.connect(lambda checked=False: self.iface.mapCanvas().setMapTool(self.pick_tool))
        self.goto_action = QAction(QIcon(os.path.join(folder, "icon_goto.svg")), "Go to MGRS coordinate", window)
        self.goto_action.setToolTip("Type an MGRS coordinate and move the map there")
        self.goto_action.triggered.connect(lambda checked=False: self.go_to())
        self.print_action = QAction(QIcon(os.path.join(folder, "icon_print.svg")), "MGRS print layout", window)
        self.print_action.setToolTip("Make a print layout of this view with an MGRS grid")
        self.print_action.triggered.connect(lambda checked=False: self.print_layout())
        for action in (self.pick_action, self.goto_action, self.print_action):
            self.iface.addToolBarIcon(action)
            self.iface.addPluginToMenu("MGRS Grid", action)

        # redraw a moment after the user stops panning or zooming
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.setInterval(350)
        self.timer.timeout.connect(self.on_timer)
        self.iface.mapCanvas().extentsChanged.connect(self.on_extent_changed)

    def unload(self):
        self.iface.mapCanvas().extentsChanged.disconnect(self.on_extent_changed)
        self.timer.stop()
        self.iface.mapCanvas().unsetMapTool(self.pick_tool)
        self.clear_marker()
        self.iface.removeToolBarIcon(self.toolbar_action)
        self.iface.removePluginMenu("MGRS Grid", self.action)
        for action in (self.pick_action, self.goto_action, self.print_action):
            self.iface.removeToolBarIcon(action)
            self.iface.removePluginMenu("MGRS Grid", action)

    def message(self, text, level=Qgis.MessageLevel.Info):
        self.iface.messageBar().pushMessage("MGRS Grid", text, level=level, duration=6)

    # ---------- following the view ----------
    def view_key(self):
        canvas = self.iface.mapCanvas()
        return (canvas.extent().toString(3), canvas.mapSettings().destinationCrs().authid())

    def on_extent_changed(self):
        if self.active and self.follow_action.isChecked() and not self.busy:
            self.timer.start()

    def on_timer(self):
        if self.active and self.follow_action.isChecked() and self.view_key() != self.last_key:
            self.refresh(quiet=True)

    # ---------- helpers ----------
    def view_in_wgs84(self):
        # The view as a box of longitudes and latitudes. Longitudes are counted outwards from the middle
        # of the view, so a view across the 180 degree meridian gives a box that runs past 180 or -180.
        canvas = self.iface.mapCanvas()
        project = QgsProject.instance()
        map_crs = canvas.mapSettings().destinationCrs()
        to_wgs = QgsCoordinateTransform(map_crs, self.wgs, project)
        to_map = QgsCoordinateTransform(self.wgs, map_crs, project)
        whole_world = QgsRectangle(-180.0, -80.0, 180.0, 84.0)
        ext = canvas.extent()
        tolerance = max(ext.width(), ext.height()) * 0.02
        # maps in plain longitude and latitude or in a Mercator projection simply repeat sideways,
        # so a point past 180 degrees is still a real place there
        repeats = map_crs.isGeographic() or map_crs.projectionAcronym() in ("merc", "eqc", "mill")

        def on_the_globe(point):
            # the longitude and latitude of a map point, or None where the projection does not reach
            try:
                place = to_wgs.transform(point)
                back = to_map.transform(place)
            except Exception:
                return None
            if not (math.isfinite(place.x()) and math.isfinite(place.y())) or abs(place.y()) > 90:
                return None
            if repeats:
                return place
            if abs(back.x() - point.x()) > tolerance or abs(back.y() - point.y()) > tolerance:
                return None
            return place

        centre = on_the_globe(ext.center())
        if centre is None:
            return whole_world
        middle = centre.x()
        lons = []
        lats = []
        steps = 16
        for i in range(steps + 1):
            for j in range(steps + 1):
                if 0 < i < steps and 0 < j < steps:
                    continue        # points along the four edges are enough
                place = on_the_globe(QgsPointXY(ext.xMinimum() + ext.width() * i / steps,
                                                ext.yMinimum() + ext.height() * j / steps))
                if place is None:
                    return whole_world      # the view reaches beyond the edge of the map projection
                lon = place.x()
                while lon - middle > 180:
                    lon -= 360
                while lon - middle < -180:
                    lon += 360
                lons.append(lon)
                lats.append(place.y())
        west, east = min(lons), max(lons)
        if east - west >= 360:
            return whole_world
        # keep the middle of the box between -180 and 180
        turns = math.floor(((west + east) / 2.0 + 180.0) / 360.0) * 360.0
        west -= turns
        east -= turns
        # MGRS on UTM zones exists only between 80 S and 84 N
        return QgsRectangle(west, max(min(lats), -80), east, min(max(lats), 84))

    def auto_spacing(self, view):
        # pick the smallest square size that gives at most about 30 squares across the view
        mid = (view.yMinimum() + view.yMaximum()) / 2
        width = view.width() * 111320.0 * math.cos(math.radians(mid))
        height = view.height() * 111320.0
        for spacing in (100, 1000, 10000, 100000):
            if max(width, height) / spacing <= 30:
                return spacing
        return ZONES_ONLY       # wider than 3000 km: 100 km squares would be too small to read

    def zone_strips(self, view):
        # the part of each grid zone (UTM zone and latitude band) that the view covers
        south_edge, north_edge = view.yMinimum(), view.yMaximum()
        if view.xMaximum() > 180:
            # across the 180 degree meridian: one part on each side of it
            parts = [QgsRectangle(view.xMinimum(), south_edge, 180, north_edge),
                     QgsRectangle(-180, south_edge, view.xMaximum() - 360, north_edge)]
        elif view.xMinimum() < -180:
            parts = [QgsRectangle(view.xMinimum() + 360, south_edge, 180, north_edge),
                     QgsRectangle(-180, south_edge, view.xMaximum(), north_edge)]
        else:
            parts = [view]
        pieces = {}
        for zone in range(1, 61):
            for band in BANDS:
                lon = zone_lon_limits(zone, band)
                if lon is None:
                    continue
                south, north = band_lat_limits(band)
                for part in parts:
                    rect = QgsRectangle(lon[0], south, lon[1], north)
                    if not rect.intersects(part):
                        continue
                    rect = rect.intersect(part)
                    if rect.width() <= 0 or rect.height() <= 0:
                        continue
                    pieces.setdefault((zone, band), []).append(QgsGeometry.fromRect(rect))
        return {key: QgsGeometry.unaryUnion(geoms) for key, geoms in pieces.items()}

    def plan(self, view, spacing):
        # the extent of each grid zone piece in its own UTM coordinates, and the number of squares
        project = QgsProject.instance()
        jobs = []
        total = 0
        for (zone, band), strip in sorted(self.zone_strips(view).items()):
            north = band >= "N"
            crs = utm_crs(zone, north)
            strip = strip.densifyByDistance(0.05)   # so that zone edges stay curved correctly
            strip.transform(QgsCoordinateTransform(self.wgs, crs, project))
            box = strip.boundingBox()
            e0 = math.floor(box.xMinimum() / spacing) * spacing
            n0 = math.floor(box.yMinimum() / spacing) * spacing
            nx = int(math.ceil((box.xMaximum() - e0) / spacing))
            ny = int(math.ceil((box.yMaximum() - n0) / spacing))
            total += nx * ny
            jobs.append((zone, band, north, crs, strip, e0, n0, nx, ny))
        return jobs, total

    def remove_layers(self):
        project = QgsProject.instance()
        root = project.layerTreeRoot()
        seen = {}
        for layer in list(project.mapLayers().values()):
            if layer.customProperty("mgrs_grid") == "auto" and layer.providerType() == "memory":
                # note whether this kind of layer was ticked, so that the next redraw keeps it that way
                node = root.findLayer(layer.id())
                kind = layer.customProperty("mgrs_kind")
                if node is not None and kind:
                    seen[kind] = seen.get(kind, True) and node.itemVisibilityChecked()
                project.removeMapLayer(layer.id())
        self.visible.update(seen)

    def add_layer(self, group, layer, kind, on_top):
        # put a grid layer into the group, ticked or not as the user last left that kind of layer
        layer.setCustomProperty("mgrs_kind", kind)
        QgsProject.instance().addMapLayer(layer, False)
        node = group.insertLayer(0, layer) if on_top else group.addLayer(layer)
        if node is not None and not self.visible.get(kind, True):
            node.setItemVisibilityChecked(False)

    def put_layer(self, group, key, layer, kind, on_top, used):
        # Show a freshly built grid layer. If a layer for the same thing is already in the project,
        # only its contents are replaced, which keeps the layer list steady and the user's ticks intact.
        project = QgsProject.instance()
        used.add(key)
        old = None
        for candidate in project.mapLayers().values():
            if candidate.customProperty("mgrs_grid") == "auto" and candidate.customProperty("mgrs_key") == key:
                old = candidate
                break
        if (old is not None and old.providerType() == "memory" and old.crs() == layer.crs()
                and old.wkbType() == layer.wkbType()):
            provider = old.dataProvider()
            provider.truncate()
            provider.addFeatures(list(layer.getFeatures()))
            old.updateExtents()
            old.setName(layer.name())
            old.triggerRepaint()
            return
        if old is not None:
            project.removeMapLayer(old.id())
        layer.setCustomProperty("mgrs_key", key)
        self.add_layer(group, layer, kind, on_top)

    def remove_unused(self, used):
        # take away grid layers that the current view no longer needs
        project = QgsProject.instance()
        root = project.layerTreeRoot()
        for layer in list(project.mapLayers().values()):
            if layer.customProperty("mgrs_grid") == "auto" and layer.customProperty("mgrs_key") not in used:
                node = root.findLayer(layer.id())
                kind = layer.customProperty("mgrs_kind")
                if node is not None and kind:
                    self.visible[kind] = node.itemVisibilityChecked()
                project.removeMapLayer(layer.id())

    def remove_grid(self):
        self.active = False
        self.remove_layers()
        # take the empty group away as well
        root = QgsProject.instance().layerTreeRoot()
        group = root.findGroup(GROUP_NAME)
        while group is not None and len(group.children()) == 0:
            root.removeChildNode(group)
            group = root.findGroup(GROUP_NAME)
        self.iface.mapCanvas().refresh()

    # kept so that older calls still work
    def remove_old_grids(self):
        self.remove_grid()

    def set_utm_crs(self):
        try:
            centre = self.view_in_wgs84().center()
            centre = QgsPointXY(wrap_longitude(centre.x()), centre.y())
        except Exception:
            self.message("Could not work out where the view is.", Qgis.MessageLevel.Warning)
            return
        zone = zone_at(centre.x(), centre.y())
        crs = utm_crs(zone, centre.y() >= 0)
        QgsProject.instance().setCrs(crs)
        self.message("Project CRS set to %s (UTM zone %d)." % (crs.authid(), zone))

    # ---------- reading and finding coordinates ----------
    def mgrs_at(self, map_point):
        canvas = self.iface.mapCanvas()
        try:
            p = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), self.wgs,
                                       QgsProject.instance()).transform(map_point)
        except Exception:
            return None
        if not (-80 <= p.y() <= 84) or not math.isfinite(p.x()):
            return None
        return to_mgrs(wrap_longitude(p.x()), p.y(), QgsProject.instance())

    def pick(self, map_point):
        text = self.mgrs_at(map_point)
        if text is None:
            self.message("This point is outside the area covered by MGRS on UTM zones.", Qgis.MessageLevel.Warning)
            return
        QApplication.clipboard().setText(text)
        self.show_marker(map_point, None)
        self.last_point = text
        self.message("%s   (copied to the clipboard)" % text)

    def go_to(self):
        text, ok = QInputDialog.getText(self.iface.mainWindow(), "Go to MGRS coordinate",
                                        "MGRS coordinate, for example 34V EP 772 574:", text=self.last_goto)
        if ok and text.strip():
            self.go_to_text(text)

    def go_to_text(self, text):
        project = QgsProject.instance()
        try:
            zone, north, band, e, n, size = from_mgrs(text, project)
        except ValueError as error:
            self.message(str(error), Qgis.MessageLevel.Warning)
            return
        crs = utm_crs(zone, north)
        middle = QgsPointXY(e + size / 2.0, n + size / 2.0)
        # a reference whose square lies far outside its latitude band is a typing mistake
        where = QgsCoordinateTransform(crs, self.wgs, project).transform(middle)
        lat = where.y()
        south, top = band_lat_limits(band)
        west, east = zone_lon_limits(zone, band)
        if lat < south - 1 or lat > top + 1 or where.x() < west - 0.5 or where.x() > east + 0.5:
            self.message("That square does not exist in band %s of zone %d." % (band, zone), Qgis.MessageLevel.Warning)
            return
        self.last_goto = " ".join(text.upper().split())
        canvas = self.iface.mapCanvas()
        to_map = QgsCoordinateTransform(crs, canvas.mapSettings().destinationCrs(), project)
        square = QgsGeometry.fromRect(QgsRectangle(e, n, e + size, n + size)).densifyByCount(8)
        square.transform(to_map)
        half = max(size * 3, 750)             # show some surroundings, at least 1.5 km across
        view = QgsGeometry.fromRect(QgsRectangle(middle.x() - half, middle.y() - half,
                                                 middle.x() + half, middle.y() + half)).densifyByCount(8)
        view.transform(to_map)
        canvas.setExtent(view.boundingBox())
        canvas.refresh()
        self.show_marker(to_map.transform(middle), square if size >= 10 else None)
        self.last_point = self.last_goto
        self.message("Showing %s" % self.last_goto)

    def show_marker(self, map_point, square):
        self.clear_marker()
        canvas = self.iface.mapCanvas()
        self.marker = QgsVertexMarker(canvas)
        self.marker.setCenter(map_point)
        self.marker.setIconType(QgsVertexMarker.IconType.ICON_CROSS)
        self.marker.setColor(QColor(235, 140, 0))
        self.marker.setIconSize(20)
        self.marker.setPenWidth(3)
        if square is not None:
            self.square_band = QgsRubberBand(canvas, Qgis.GeometryType.Polygon)
            self.square_band.setToGeometry(square, None)
            self.square_band.setColor(QColor(235, 140, 0))
            self.square_band.setFillColor(QColor(242, 182, 50, 55))
            self.square_band.setWidth(2)

    def clear_marker(self):
        scene = self.iface.mapCanvas().scene()
        for item in (self.marker, self.square_band):
            if item is not None:
                scene.removeItem(item)
        self.marker = None
        self.square_band = None
        self.last_point = ""

    # ---------- print layout ----------
    def print_layout(self):
        project = QgsProject.instance()
        dialog = PrintDialog(self.iface.mainWindow(), project.title() or project.baseName() or "MGRS map", "")
        if not dialog.exec():
            return
        pdf_path = None
        if dialog.pdf.isChecked():
            pdf_path, chosen = QFileDialog.getSaveFileName(self.iface.mainWindow(), "Save the map as PDF",
                                                           dialog.title.text() + ".pdf", "PDF (*.pdf)")
            if not pdf_path:
                return
        layout = self.build_layout(dialog.title.text(), dialog.paper.currentText(),
                                   dialog.orientation.currentText() == "Landscape", dialog.chosen_scale(),
                                   dialog.chosen_spacing(), dialog.chosen_dpi(), dialog.legend.isChecked(), pdf_path,
                                   dialog.reference.text(), dialog.nato.isChecked(), dialog.declination.text())
        if layout is not None:
            self.iface.openLayoutDesigner(layout)

    def layout_label(self, layout, text, x, y, w, h, size, bold, colour=NAVY, align=None, frame=False):
        label = QgsLayoutItemLabel(layout)
        label.setText(text)
        if align is not None:
            label.setHAlign(align)
        if frame:
            label.setFrameEnabled(True)
            label.setMargin(1.2)
        font = QFont()
        font.setBold(bold)
        text_format = QgsTextFormat()
        text_format.setFont(font)
        text_format.setSize(size)
        text_format.setColor(colour)
        try:
            label.setTextFormat(text_format)
        except AttributeError:        # QGIS older than 3.30
            font.setPointSizeF(size)
            label.setFont(font)
        label.attemptSetSceneRect(QRectF(x, y, w, h))
        layout.addLayoutItem(label)
        return label

    def build_layout(self, title, paper, landscape, scale, spacing, dpi, legend, pdf_path=None, reference="",
                     nato=False, declination_text=""):
        # scale None fits the current view; spacing None picks the square size from the scale
        project = QgsProject.instance()
        canvas = self.iface.mapCanvas()
        try:
            centre = self.view_in_wgs84().center()
            centre = QgsPointXY(wrap_longitude(centre.x()), centre.y())
        except Exception:
            self.message("Could not work out where the view is.", Qgis.MessageLevel.Warning)
            return None
        # the map is drawn in the UTM zone of the middle of the view, so the grid is straight
        zone = zone_at(centre.x(), centre.y())
        north = centre.y() >= 0
        crs = utm_crs(zone, north)
        to_utm = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), crs, project)
        view_utm = to_utm.transformBoundingBox(canvas.extent())
        middle = view_utm.center()

        layout = QgsPrintLayout(project)
        layout.initializeDefaults()
        page = layout.pageCollection().page(0)
        orientation = QgsLayoutItemPage.Orientation.Landscape if landscape else QgsLayoutItemPage.Orientation.Portrait
        page.setPageSize(paper, orientation)
        page_w = page.pageSize().width()
        page_h = page.pageSize().height()
        layout.renderContext().setDpi(dpi)

        # millimetres: page margin, room for the grid numbers, and a strip for the legend
        margin = 5
        if nato:
            # grid numbers on all four sides with geographic values outside them, and a title band on top
            room_left = room_right = room_top = room_bottom = 12
            title_band = 8
            strip = 34 if legend else 0
        else:
            room_left, room_top, room_right, room_bottom = 7, 5, 0, 0
            title_band = 0
            strip = 22 if legend else 0
        gap = 2 if legend else 0
        map_x = margin + room_left
        map_y = margin + title_band + room_top
        map_w = page_w - margin - room_right - map_x
        map_h = page_h - margin - strip - gap - room_bottom - map_y

        if scale is None:
            scale = nice_number(max(view_utm.width() / (map_w / 1000.0), view_utm.height() / (map_h / 1000.0)))
        if spacing is None:
            spacing = 100000
            for candidate in (100, 1000, 10000, 100000):
                if candidate >= 0.008 * scale:      # squares at least 8 mm on paper
                    spacing = candidate
                    break
        if map_w / 1000.0 * scale / spacing > 250:
            self.message("%s squares are too small to print at %s. Choose larger squares or a larger scale."
                         % (SPACING_NAMES[spacing], scale_text(scale)), Qgis.MessageLevel.Warning)
            return None
        half_w = map_w / 1000.0 * scale / 2
        half_h = map_h / 1000.0 * scale / 2
        extent = QgsRectangle(middle.x() - half_w, middle.y() - half_h, middle.x() + half_w, middle.y() + half_h)

        # the three norths at the middle of the sheet. Angles are clockwise, so east is positive.
        to_wgs = QgsCoordinateTransform(crs, self.wgs, project)
        here = to_wgs.transform(extent.center())
        up = QgsCoordinateTransform(self.wgs, crs, project).transform(QgsPointXY(here.x(), here.y() + 0.01))
        # true north seen from grid north
        convergence = math.degrees(math.atan2(up.x() - extent.center().x(), up.y() - extent.center().y()))
        today = datetime.date.today()
        if declination_text.strip():
            try:
                magnetic = float(declination_text.replace(",", ".").replace("°", "").strip())
            except ValueError:
                self.message("Magnetic declination: type a number of degrees, east positive, or leave it empty.",
                             Qgis.MessageLevel.Warning)
                return None
            yearly = None
            magnetic_source = "ENTERED BY HAND"
        else:
            year = decimal_year(today)
            # magnetic north seen from true north, and how much that changes in a year
            magnetic = declination(here.y(), here.x(), year)
            yearly = declination(here.y(), here.x(), year + 1) - magnetic
            magnetic_source = "%s, %s %d" % (WMM_NAME, MONTHS[today.month - 1], today.year)
            if year >= WMM_VALID_UNTIL:
                magnetic_source += ", MODEL OUT OF DATE"
                self.message("The magnetic model in this plugin has expired. Check the declination or type it in.",
                             Qgis.MessageLevel.Warning)
        north_info = (convergence, magnetic, yearly, magnetic_source)

        map_item = QgsLayoutItemMap(layout)
        map_item.attemptSetSceneRect(QRectF(map_x, map_y, map_w, map_h))
        map_item.setCrs(crs)
        # everything visible in the view, except the on-screen grid, which the layout draws itself
        map_item.setLayers([layer for layer in canvas.layers() if layer.customProperty("mgrs_grid") != "auto"])
        map_item.setKeepLayerSet(True)
        map_item.setExtent(extent)
        map_item.setScale(scale)
        map_item.setFrameEnabled(True)
        layout.addLayoutItem(map_item)

        # grid lines with the MGRS numbers on the top and left edges
        digits = 5 - int(round(math.log10(spacing)))
        if digits:
            expression = "lpad(to_string(to_int(floor((@grid_number %% 100000) / %d))), %d, '0')" % (spacing, digits)
        else:
            offset = 5 if zone % 2 == 0 else 0
            expression = ("if(@grid_axis = 'x', substr('%s', to_int(@grid_number / 100000), 1), "
                          "substr('%s', ((to_int(@grid_number / 100000) + %d) %% 20) + 1, 1))"
                          % (COL_LETTERS[(zone - 1) % 3], ROW_LETTERS, offset))
        grid = QgsLayoutItemMapGrid("MGRS", map_item)
        map_item.grids().addGrid(grid)
        grid.setCrs(crs)
        grid.setUnits(QgsLayoutItemMapGrid.GridUnit.MapUnit)
        grid.setIntervalX(spacing)
        grid.setIntervalY(spacing)
        grid.setStyle(QgsLayoutItemMapGrid.GridStyle.Solid)
        ink = "0,0,0,255" if nato else "20,40,90,190"
        grid.setLineSymbol(QgsLineSymbol.createSimple({"color": ink, "width": "0.2" if nato else "0.25"}))
        grid.setAnnotationEnabled(True)
        grid.setAnnotationFormat(QgsLayoutItemMapGrid.AnnotationFormat.CustomFormat)
        grid.setAnnotationExpression(expression)
        font = QFont()
        font.setBold(True)
        text_format = QgsTextFormat()
        text_format.setFont(font)
        text_format.setSize(8)
        text_format.setColor(BLACK if nato else NAVY)
        grid.setAnnotationTextFormat(text_format)
        grid.setAnnotationFrameDistance(1.2)
        side = QgsLayoutItemMapGrid.BorderSide
        show = QgsLayoutItemMapGrid.DisplayMode
        for edge in (side.Left, side.Right, side.Top, side.Bottom):
            grid.setAnnotationPosition(QgsLayoutItemMapGrid.AnnotationPosition.OutsideMapFrame, edge)
            grid.setAnnotationDirection(QgsLayoutItemMapGrid.AnnotationDirection.Horizontal, edge)
        # northings on the left and eastings on top; the NATO style repeats them on the right and bottom
        grid.setAnnotationDisplay(show.LatitudeOnly, side.Left)
        grid.setAnnotationDisplay(show.LongitudeOnly, side.Top)
        grid.setAnnotationDisplay(show.LatitudeOnly if nato else show.HideAll, side.Right)
        grid.setAnnotationDisplay(show.LongitudeOnly if nato else show.HideAll, side.Bottom)
        if spacing < 100000:
            heavy = QgsLayoutItemMapGrid("MGRS heavy lines", map_item)
            map_item.grids().addGrid(heavy)
            heavy.setCrs(crs)
            heavy.setUnits(QgsLayoutItemMapGrid.GridUnit.MapUnit)
            heavy.setIntervalX(spacing * 10)
            heavy.setIntervalY(spacing * 10)
            heavy.setStyle(QgsLayoutItemMapGrid.GridStyle.Solid)
            heavy.setLineSymbol(QgsLineSymbol.createSimple({"color": "0,0,0,255" if nato else "20,40,90,240",
                                                            "width": "0.45" if nato else "0.6"}))
        other_zones = self.nato_grids(map_item, crs, zone, north, extent, scale, spacing, digits) if nato else []

        # the reference point: a red circle on the map with its coordinate in the legend.
        # Left empty, it is the grid line crossing nearest the lower left corner of the sheet.
        spot = None
        reference_text = ""
        reference_note = "Reference point, marked with a red circle on the map"
        if reference.strip():
            try:
                r_zone, r_north, r_band, r_e, r_n, r_size = from_mgrs(reference, project)
            except ValueError as error:
                self.message("Reference point: %s" % error, Qgis.MessageLevel.Warning)
                return None
            spot = QgsPointXY(r_e + r_size / 2.0, r_n + r_size / 2.0)
            spot = QgsCoordinateTransform(utm_crs(r_zone, r_north), crs, project).transform(spot)
            # written out as zone and band, square, easting, northing
            compact = "".join(reference.upper().split())
            numbers = compact[len(str(r_zone)) + 3:]
            reference_text = ("%d%s %s %s %s" % (r_zone, r_band, compact[len(str(r_zone)) + 1:len(str(r_zone)) + 3],
                                                 numbers[:len(numbers) // 2], numbers[len(numbers) // 2:])).strip()
        else:
            inset = 0.008 * scale        # keep the circle at least 8 mm inside the map frame
            r_e = math.ceil((extent.xMinimum() + inset) / spacing) * spacing
            r_n = math.ceil((extent.yMinimum() + inset) / spacing) * spacing
            spot = QgsPointXY(r_e, r_n)
            latitude = QgsCoordinateTransform(crs, self.wgs, project).transform(spot).y()
            reference_text = "%d%s %s %05d %05d" % (zone, band_letter(latitude), square_id(zone, r_e, r_n),
                                                    r_e % 100000, r_n % 100000)
            reference_note = "Reference point, the red circle at the lower left of the map"
        if extent.contains(spot):
            symbol = QgsMarkerSymbol.createSimple({"name": "circle", "color": "0,0,0,0", "size": "5",
                                                   "outline_color": "210,30,30,255", "outline_width": "0.8"})
            if reference.strip():
                # a typed point also gets a cross; a grid crossing is already marked by the lines
                symbol.appendSymbolLayer(QgsSimpleMarkerSymbolLayer.create(
                    {"name": "cross", "size": "9", "outline_color": "210,30,30,255", "outline_width": "0.5"}))
            marker = QgsLayoutItemMarker(layout)
            marker.setSymbol(symbol)
            layout.addLayoutItem(marker)
            marker.setReferencePoint(QgsLayoutItem.ReferencePoint.Middle)
            marker.attemptMove(QgsLayoutPoint(map_x + (spot.x() - extent.xMinimum()) / scale * 1000.0,
                                              map_y + (extent.yMaximum() - spot.y()) / scale * 1000.0,
                                              Qgis.LayoutUnit.Millimeters))
        else:
            reference_text = ""
            if reference.strip():
                self.message("The reference point is outside the sheet, so it was left out.", Qgis.MessageLevel.Warning)

        # which grid zone and 100 km squares the sheet covers
        squares = []
        bands = []
        e = math.floor(extent.xMinimum() / 100000) * 100000
        while e < extent.xMaximum():
            n = math.floor(extent.yMinimum() / 100000) * 100000
            while n < extent.yMaximum():
                name = square_id(zone, e, n)
                if name not in squares:
                    squares.append(name)
                n += 100000
            e += 100000
        for x in (extent.xMinimum(), extent.xMaximum()):
            for y in (extent.yMinimum(), extent.yMaximum()):
                letter = band_letter(to_wgs.transform(QgsPointXY(x, y)).y())
                if letter not in bands:
                    bands.append(letter)
        zones = ", ".join("%d%s" % (zone, letter) for letter in sorted(bands))

        if nato:
            self.nato_margin(layout, map_item, title, legend, page_w, page_h, margin, strip, map_x, map_w,
                             scale, spacing, zone, crs, extent, zones, squares, other_zones, reference_text,
                             north_info)
        elif legend:
            heavy_note = ", heavy lines every %s" % SPACING_NAMES[spacing * 10] if spacing < 100000 else ""
            lines = [
                "Scale %s   |   MGRS grid, %s squares%s" % (scale_text(scale), SPACING_NAMES[spacing], heavy_note),
                "Grid zone designation %s   |   100 km square%s %s"
                % (zones, "s" if len(squares) > 1 else "", ", ".join(squares)),
                "%s (%s)   |   Grid north is up" % (crs.description(), crs.authid()),
            ]
            if reference_text:
                lines.append("%s: %s" % (reference_note, reference_text))
            grid_magnetic = convergence + magnetic
            lines.append("Magnetic declination %s (%s)   |   Magnetic north is %s of grid north"
                         % (east_west(magnetic).lower(), magnetic_source.title().replace("Wmm", "WMM"),
                            east_west(grid_magnetic).lower()))
            strip_y = page_h - margin - strip
            self.layout_label(layout, title, map_x, strip_y, map_w * 0.6, 6, 13, True)
            self.layout_label(layout, "\n".join(lines), map_x, strip_y + 6, map_w * 0.62, strip - 6, 7.5, False)

            segment = nice_number(0.02 * scale)      # two segments, together 40 to 50 mm long
            bar = QgsLayoutItemScaleBar(layout)
            bar.setStyle("Single Box")
            bar.setLinkedMap(map_item)
            if segment >= 1000:
                bar.setUnits(Qgis.DistanceUnit.Kilometers)
                bar.setUnitsPerSegment(segment / 1000.0)
                bar.setUnitLabel("km")
            else:
                bar.setUnits(Qgis.DistanceUnit.Meters)
                bar.setUnitsPerSegment(segment)
                bar.setUnitLabel("m")
            bar.setNumberOfSegments(2)
            bar.setNumberOfSegmentsLeft(0)
            bar.setHeight(2.2)
            bar.update()
            layout.addLayoutItem(bar)
            bar.attemptMove(QgsLayoutPoint(map_x + map_w * 0.64, strip_y + 4, Qgis.LayoutUnit.Millimeters))

            arrow = QgsLayoutItemPicture(layout)
            arrow.setPicturePath(":/images/north_arrows/layout_default_north_arrow.svg")
            arrow.attemptSetSceneRect(QRectF(map_x + map_w - 10, strip_y + 1, 10, strip - 2))
            layout.addLayoutItem(arrow)

        # a name that is not taken yet
        manager = project.layoutManager()
        base = "%s, %s" % (title or "MGRS map", scale_text(scale))
        name = base
        number = 2
        while manager.layoutByName(name) is not None:
            name = "%s (%d)" % (base, number)
            number += 1
        layout.setName(name)
        manager.addLayout(layout)

        if pdf_path:
            settings = QgsLayoutExporter.PdfExportSettings()
            settings.dpi = dpi
            result = QgsLayoutExporter(layout).exportToPdf(pdf_path, settings)
            if result == QgsLayoutExporter.ExportResult.Success:
                self.message("Saved %s" % pdf_path)
            else:
                self.message("The PDF could not be saved.", Qgis.MessageLevel.Warning)
        return layout

    # ---------- NATO style: extra grids and the margin ----------
    def nato_grids(self, map_item, crs, zone, north, extent, scale, spacing, digits):
        # geographic ticks around the frame, and cyan ticks for any neighbouring UTM zone on the sheet
        project = QgsProject.instance()
        Grid = QgsLayoutItemMapGrid
        side = Grid.BorderSide
        show = Grid.DisplayMode

        def ticks_only(name, grid_crs, interval, colour, style, tick, annotated, distance=0, size=6):
            grid = Grid(name, map_item)
            map_item.grids().addGrid(grid)
            grid.setCrs(grid_crs)
            grid.setUnits(Grid.GridUnit.MapUnit)
            grid.setIntervalX(interval)
            grid.setIntervalY(interval)
            grid.setStyle(Grid.GridStyle.FrameAnnotationsOnly)
            grid.setFrameStyle(style)
            grid.setFrameWidth(tick)
            grid.setFramePenSize(0.15)
            grid.setFramePenColor(colour)
            grid.setAnnotationEnabled(annotated)
            if annotated:
                text_format = QgsTextFormat()
                text_format.setSize(size)
                text_format.setColor(colour)
                grid.setAnnotationTextFormat(text_format)
                grid.setAnnotationFrameDistance(distance)
                for edge in (side.Left, side.Right, side.Top, side.Bottom):
                    grid.setAnnotationPosition(Grid.AnnotationPosition.OutsideMapFrame, edge)
                # written along the frame on the sides, so that they fit in the margin
                for edge in (side.Left, side.Right):
                    grid.setAnnotationDirection(Grid.AnnotationDirection.Vertical, edge)
                    grid.setAnnotationDisplay(show.LatitudeOnly, edge)
                for edge in (side.Top, side.Bottom):
                    grid.setAnnotationDirection(Grid.AnnotationDirection.Horizontal, edge)
                    grid.setAnnotationDisplay(show.LongitudeOnly, edge)
            return grid

        # geographic ticks: closer together on large scale sheets
        if scale >= 150000:
            minutes = 15
        elif scale >= 75000:
            minutes = 10
        elif scale >= 35000:
            minutes = 5
        elif scale >= 15000:
            minutes = 1
        else:
            minutes = 0.5
        graticule = ticks_only("Geographic ticks", self.wgs, minutes / 60.0, BLACK,
                               Grid.FrameStyle.InteriorExteriorTicks, 1.2, True, 5.0, 6)
        if minutes < 1:
            graticule.setAnnotationFormat(Grid.AnnotationFormat.DegreeMinuteSecond)
        else:
            graticule.setAnnotationFormat(Grid.AnnotationFormat.DegreeMinute)
        graticule.setAnnotationPrecision(0)

        # which other UTM zones does the sheet reach into?
        to_wgs = QgsCoordinateTransform(crs, self.wgs, project)
        others = []
        for fx in (0.0, 0.5, 1.0):
            for fy in (0.0, 0.5, 1.0):
                point = to_wgs.transform(QgsPointXY(extent.xMinimum() + fx * extent.width(),
                                                    extent.yMinimum() + fy * extent.height()))
                other = zone_at(point.x(), point.y())
                if other != zone and other not in others:
                    others.append(other)
        if digits == 0:
            return others      # no neighbour ticks on a sheet of 100 km squares
        expression = "lpad(to_string(to_int(floor((@grid_number %% 100000) / %d))), %d, '0')" % (spacing, digits)
        for other in others:
            other_crs = utm_crs(other, north)
            ticks_only("Zone %d ticks" % other, other_crs, spacing, CYAN, Grid.FrameStyle.ExteriorTicks, 1.0, False)
            numbered = ticks_only("Zone %d numbered ticks" % other, other_crs, spacing * 5, CYAN,
                                  Grid.FrameStyle.ExteriorTicks, 1.8, True, 8.2, 6)
            numbered.setAnnotationFormat(Grid.AnnotationFormat.CustomFormat)
            numbered.setAnnotationExpression(expression)
        return others

    def nato_margin(self, layout, map_item, title, legend, page_w, page_h, margin, strip, map_x, map_w,
                    scale, spacing, zone, crs, extent, zones, squares, other_zones, reference_text, north_info):
        # sheet name on top; notes, bar scales, grid reference box, datum banner and north diagram below
        project = QgsProject.instance()
        centre_align = Qt.AlignmentFlag.AlignHCenter
        self.layout_label(layout, title.upper(), map_x, margin, map_w, 7, 13, True, BLACK, centre_align)
        if not legend:
            return
        x0 = margin + 2
        width = page_w - 2 * margin - 4
        y0 = page_h - margin - strip
        to_wgs = QgsCoordinateTransform(crs, self.wgs, project)

        convergence, magnetic, yearly, magnetic_source = north_info
        grid_magnetic = convergence + magnetic      # magnetic north seen from grid north
        if abs(convergence) < 0.005:
            convergence_note = "GRID NORTH AND TRUE NORTH COINCIDE AT SHEET CENTRE"
        else:
            convergence_note = ("GRID CONVERGENCE AT SHEET CENTRE: %.1f°, TRUE NORTH %s OF GRID NORTH"
                                % (abs(convergence), "EAST" if convergence > 0 else "WEST"))
        magnetic_note = "MAGNETIC DECLINATION (%s): %s" % (magnetic_source, east_west(magnetic))
        if yearly is not None:
            magnetic_note += ", ANNUAL CHANGE %s" % east_west(yearly)
        angle_note = ("GRID-MAGNETIC ANGLE: %.1f°, MAGNETIC NORTH %s OF GRID NORTH"
                      % (abs(grid_magnetic), "EAST" if grid_magnetic >= 0 else "WEST"))
        azimuth_note = ("MAGNETIC TO GRID AZIMUTH: %s %.1f°"
                        % ("ADD" if grid_magnetic >= 0 else "SUBTRACT", abs(grid_magnetic)))

        interval = {100: "100 METER", 1000: "1,000 METER", 10000: "10,000 METER", 100000: "100,000 METER"}[spacing]
        grid_note = "GRID: %s UTM ZONE %d (BLACK NUMBERED LINES)" % (interval, zone)
        for other in other_zones:
            grid_note += "\n          %s UTM ZONE %d (BLUE NUMBERED TICKS)" % (interval, other)
        south_west = to_wgs.transform(QgsPointXY(extent.xMinimum(), extent.yMinimum()))
        north_east = to_wgs.transform(QgsPointXY(extent.xMaximum(), extent.yMaximum()))
        notes = [
            "ELLIPSOID: WGS 84",
            grid_note,
            "PROJECTION: TRANSVERSE MERCATOR",
            "HORIZONTAL DATUM: WGS 84",
            convergence_note,
            magnetic_note,
            angle_note,
            azimuth_note,
            "SHEET CORNERS: SW %s, NE %s" % (degrees_minutes(south_west.y(), south_west.x()),
                                             degrees_minutes(north_east.y(), north_east.x())),
        ]
        notes_size = 6 if width >= 280 else 5
        self.layout_label(layout, "\n".join(notes), x0, y0, width * 0.31, strip, notes_size, False, BLACK)

        # scale note above three bar scales that start at the same place
        scale_note = "SCALE 1:" + "{:,}".format(int(round(scale)))
        self.layout_label(layout, scale_note, x0 + width * 0.33, y0, width * 0.27, 5, 9, True, BLACK)
        metres = nice_floor(0.02 * scale)
        if metres >= 1000:
            bars = [(Qgis.DistanceUnit.Kilometers, metres / 1000.0, "KILOMETERS")]
        else:
            bars = [(Qgis.DistanceUnit.Meters, metres, "METERS")]
        bars.append((Qgis.DistanceUnit.Miles, nice_floor(0.02 * scale / 1609.344), "STATUTE MILES"))
        bars.append((Qgis.DistanceUnit.NauticalMiles, nice_floor(0.02 * scale / 1852.0), "NAUTICAL MILES"))
        bar_format = QgsTextFormat()
        bar_format.setSize(6)
        bar_format.setColor(BLACK)
        for row, (unit, per_segment, label) in enumerate(bars):
            bar = QgsLayoutItemScaleBar(layout)
            bar.setStyle("Single Box")
            bar.setLinkedMap(map_item)
            bar.setUnits(unit)
            bar.setUnitsPerSegment(per_segment)
            bar.setUnitLabel(label)
            bar.setNumberOfSegments(2)
            bar.setNumberOfSegmentsLeft(0)
            bar.setHeight(1.5)
            bar.setTextFormat(bar_format)
            bar.update()
            layout.addLayoutItem(bar)
            bar.attemptMove(QgsLayoutPoint(x0 + width * 0.33, y0 + 5.5 + 8 * row, Qgis.LayoutUnit.Millimeters))

        # grid reference box, with the red circle on the map as the worked example
        box = ["GRID REFERENCE", "GRID ZONE DESIGNATION: %s" % zones,
               "100,000 M SQUARE IDENTIFICATION: %s" % ", ".join(squares)]
        if reference_text:
            box.append("EXAMPLE, RED CIRCLE ON THE MAP:")
            box.append(reference_text)
        box_height = 4 + 2.6 * len(box)
        self.layout_label(layout, "\n".join(box), x0 + width * 0.66, y0 + 1, width * 0.2, box_height, 6, False,
                          BLACK, None, True)

        # datum banner, and under it a small diagram of grid, true and magnetic north
        banner_size = 20 if page_w >= 400 else 14
        self.layout_label(layout, "WGS 84", x0 + width * 0.87, y0, width * 0.13, 8, banner_size, True,
                          DATUM_BROWN, Qt.AlignmentFlag.AlignRight)
        base_x = x0 + width * 0.935
        base_y = y0 + strip - 5
        length = 13.0
        spread = 24            # degrees between neighbouring prongs as drawn
        pen = QgsLineSymbol.createSimple({"color": "0,0,0,255", "width": "0.15"})

        def prong(angle, name):
            # a line from the base point, the angle in degrees clockwise from straight up
            end_x = base_x + length * math.sin(math.radians(angle))
            end_y = base_y - length * math.cos(math.radians(angle))
            line = QgsLayoutItemPolyline(QPolygonF([QPointF(base_x, base_y), QPointF(end_x, end_y)]), layout)
            line.setSymbol(pen.clone())
            layout.addLayoutItem(line)
            shift = 3.2 if angle > 0 else (-3.2 if angle < 0 else 0)
            self.layout_label(layout, name, end_x - 4 + shift, end_y - 3.2, 8, 3, 5.5, True, BLACK, centre_align)

        # the three norths in their true order from west to east, spread evenly so that all can be read
        norths = sorted([(0.0, "GN"), (convergence, "TN"), (grid_magnetic, "MN")])
        grid_place = [name for angle, name in norths].index("GN")
        for place, (angle, name) in enumerate(norths):
            prong((place - grid_place) * spread, name)
        # between each pair of neighbours: a dashed arc and the real angle between them
        dashed = QgsLineSymbol.createSimple({"color": "0,0,0,255", "width": "0.12", "use_custom_dash": "1",
                                             "customdash": "0.8;0.4"})
        for place in range(len(norths) - 1):
            first = (place - grid_place) * spread
            points = []
            for step in range(7):
                drawn = math.radians(first + spread * step / 6.0)
                points.append(QPointF(base_x + 8.5 * math.sin(drawn), base_y - 8.5 * math.cos(drawn)))
            arc = QgsLayoutItemPolyline(QPolygonF(points), layout)
            arc.setSymbol(dashed.clone())
            layout.addLayoutItem(arc)
            between = math.radians(first + spread / 2.0)
            value = "%.1f°" % (norths[place + 1][0] - norths[place][0])
            self.layout_label(layout, value, base_x + 10.6 * math.sin(between) - 3.5,
                              base_y - 10.6 * math.cos(between) - 1.2, 7, 2.6, 4.5, False, BLACK, centre_align)
        self.layout_label(layout, "NOT TO ANGLE", x0 + width * 0.87, y0 + strip - 4.2,
                          width * 0.13, 4, 4.5, False, BLACK, centre_align)

    # ---------- the grid ----------
    def make_grid(self, spacing=None):
        self.spacing = spacing
        self.active = True
        self.refresh(quiet=False)

    def refresh(self, quiet=False):
        if self.busy:
            return
        self.busy = True
        try:
            self.build(quiet)
        finally:
            self.busy = False
            self.last_key = self.view_key()

    def build(self, quiet):
        project = QgsProject.instance()
        try:
            view = self.view_in_wgs84()
        except Exception:
            if not quiet:
                self.message("Could not work out where the view is.", Qgis.MessageLevel.Warning)
            return
        if view.width() <= 0 or view.height() <= 0:
            self.remove_layers()        # nothing to draw here, and an old grid must not stay behind
            self.iface.mapCanvas().refresh()
            if not quiet:
                self.message("The view is outside the area covered by MGRS on UTM zones.", Qgis.MessageLevel.Warning)
            return

        spacing = self.spacing or self.auto_spacing(view)
        jobs = []
        if spacing != ZONES_ONLY:
            jobs, total = self.plan(view, spacing)
            if total > MAX_CELLS:
                if not quiet:
                    self.message("%s squares would need about %d squares in this view. "
                                 "Zoom in or choose a larger square size."
                                 % (SPACING_NAMES[spacing], total), Qgis.MessageLevel.Warning)
                    return
                # while following the view, fall back to the automatic size instead of complaining
                spacing = self.auto_spacing(view)
                jobs = []
                if spacing != ZONES_ONLY:
                    jobs, total = self.plan(view, spacing)
                    if total > MAX_CELLS:
                        spacing = ZONES_ONLY

        root = project.layerTreeRoot()
        # an empty group counts as false in QGIS 4, so test for None and not for truth
        group = root.findGroup(GROUP_NAME)
        if group is None:
            group = root.insertGroup(0, GROUP_NAME)
        used = set()        # the layers this view needs; the rest are removed at the end

        if spacing == ZONES_ONLY:
            zones = self.build_zone_boxes(view)
            self.put_layer(group, "zones", zones, "zones", False, used)
            self.remove_unused(used)
            self.iface.mapCanvas().refresh()
            if not quiet:
                self.message("%d grid zones." % zones.featureCount())
            return

        count = 0
        for job in jobs:
            cells = self.build_cells(spacing, *job)
            if cells.featureCount() == 0:
                continue
            where = "%d%s" % (job[0], job[1])
            self.put_layer(group, "squares " + where, cells, "squares", False, used)
            count += cells.featureCount()
            major = self.build_major_lines(spacing, *job)
            if major is not None and major.featureCount() > 0:
                self.put_layer(group, "lines " + where, major, "lines", True, used)
        labels = self.build_labels(spacing, jobs, view)
        self.put_layer(group, "labels", labels, "labels", True, used)
        self.remove_unused(used)
        self.iface.mapCanvas().refresh()
        if not quiet:
            self.message("%d squares of %s." % (count, SPACING_NAMES[spacing]))

    def build_zone_boxes(self, view):
        # the grid zones in the view (6 degrees wide, 8 degrees high), each named with its designation
        layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=gzd:string(3)", "MGRS grid zones", "memory")
        layer.setCustomProperty("mgrs_grid", "auto")
        features = []
        for (zone, band), box in sorted(self.zone_strips(view).items()):
            # the whole zone is drawn, not only the part in the view, so that its name sits in the middle
            lon = zone_lon_limits(zone, band)
            south, north = band_lat_limits(band)
            whole = QgsGeometry.fromRect(QgsRectangle(lon[0], south, lon[1], north)).densifyByDistance(0.5)
            feature = QgsFeature(layer.fields())
            feature.setGeometry(whole)
            feature.setAttributes(["%d%s" % (zone, band)])
            features.append(feature)
        layer.dataProvider().addFeatures(features)
        layer.updateExtents()
        symbol = QgsFillSymbol.createSimple({"style": "no", "outline_color": "20,40,90,200", "outline_width": "0.3"})
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))
        settings = QgsPalLayerSettings()
        settings.fieldName = "gzd"
        text = QgsTextFormat()
        font = QFont()
        font.setBold(True)
        text.setFont(font)
        text.setSize(11)
        text.setColor(NAVY)
        buffer = QgsTextBufferSettings()
        buffer.setEnabled(True)
        buffer.setSize(0.8)
        buffer.setColor(QColor(255, 255, 255))
        text.setBuffer(buffer)
        settings.setFormat(text)
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        layer.setLabelsEnabled(True)
        return layer

    def build_cells(self, spacing, zone, band, north, crs, strip, e0, n0, nx, ny):
        name = "MGRS %s, zone %d%s" % (SPACING_NAMES[spacing], zone, band)
        uri = ("Polygon?crs=%s&field=mgrs:string(20)&field=gzd:string(3)&field=sq100km:string(2)"
               "&field=easting:string(5)&field=northing:string(5)") % crs.authid()
        layer = QgsVectorLayer(uri, name, "memory")
        layer.setCustomProperty("mgrs_grid", "auto")
        engine = QgsGeometry.createGeometryEngine(strip.constGet())
        engine.prepareGeometry()
        digits = 5 - int(round(math.log10(spacing)))   # 1 km squares use 2 digits each way

        features = []
        for i in range(nx):
            for j in range(ny):
                e = e0 + i * spacing
                n = n0 + j * spacing
                cell = QgsGeometry.fromRect(QgsRectangle(e, n, e + spacing, n + spacing))
                if not engine.contains(cell.constGet()):
                    # square on the edge of a grid zone or of the view: cut it
                    if not engine.intersects(cell.constGet()):
                        continue
                    cell = cell.intersection(strip)
                    if cell.isEmpty() or cell.type() != Qgis.GeometryType.Polygon:
                        continue
                gzd = "%d%s" % (zone, band)
                square = square_id(zone, e, n)
                east = str(int(e % 100000) // spacing).zfill(digits) if digits else ""
                north_part = str(int(n % 100000) // spacing).zfill(digits) if digits else ""
                feature = QgsFeature(layer.fields())
                feature.setGeometry(cell)
                feature.setAttributes([("%s %s %s %s" % (gzd, square, east, north_part)).strip(),
                                       gzd, square, east, north_part])
                features.append(feature)
        layer.dataProvider().addFeatures(features)
        layer.updateExtents()
        symbol = QgsFillSymbol.createSimple({"style": "no", "outline_color": "20,40,90,150", "outline_width": "0.18"})
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))
        return layer

    def build_major_lines(self, spacing, zone, band, north, crs, strip, e0, n0, nx, ny):
        # heavier lines at the next size up, e.g. every 10 km on a 1 km grid
        if spacing >= 100000:
            return None
        major = spacing * 10
        name = "MGRS %s lines, zone %d%s" % (SPACING_NAMES[major], zone, band)
        layer = QgsVectorLayer("MultiLineString?crs=%s" % crs.authid(), name, "memory")
        layer.setCustomProperty("mgrs_grid", "auto")
        box = strip.boundingBox()
        lines = []
        e = math.ceil(box.xMinimum() / major) * major
        while e <= box.xMaximum():
            lines.append([QgsPointXY(e, box.yMinimum()), QgsPointXY(e, box.yMaximum())])
            e += major
        n = math.ceil(box.yMinimum() / major) * major
        while n <= box.yMaximum():
            lines.append([QgsPointXY(box.xMinimum(), n), QgsPointXY(box.xMaximum(), n)])
            n += major
        features = []
        for points in lines:
            geom = QgsGeometry.fromPolylineXY(points).intersection(strip)
            if geom.isEmpty() or geom.type() != Qgis.GeometryType.Line:
                continue
            geom.convertToMultiType()
            feature = QgsFeature()
            feature.setGeometry(geom)
            features.append(feature)
        layer.dataProvider().addFeatures(features)
        layer.updateExtents()
        symbol = QgsLineSymbol.createSimple({"color": "20,40,90,230", "width": "0.5"})
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))
        return layer

    # ---------- labels along the edges of the view ----------
    def build_labels(self, spacing, jobs, view):
        project = QgsProject.instance()
        canvas = self.iface.mapCanvas()
        map_crs = canvas.mapSettings().destinationCrs()
        ext = canvas.extent()
        px = canvas.mapUnitsPerPixel()
        top_y = ext.yMaximum() - 24 * px
        left_x = ext.xMinimum() + 30 * px
        right_x = ext.xMaximum() - 30 * px
        top = QgsGeometry.fromPolylineXY([QgsPointXY(ext.xMinimum(), top_y), QgsPointXY(ext.xMaximum(), top_y)])
        left = QgsGeometry.fromPolylineXY([QgsPointXY(left_x, ext.yMinimum()), QgsPointXY(left_x, ext.yMaximum())])
        right = QgsGeometry.fromPolylineXY([QgsPointXY(right_x, ext.yMinimum()), QgsPointXY(right_x, ext.yMaximum())])
        digits = 5 - int(round(math.log10(spacing)))

        found = {"top": [], "left": [], "right": []}   # lists of (position along the edge, text, point)
        for zone, band, north, crs, strip, e0, n0, nx, ny in jobs:
            to_map = QgsCoordinateTransform(crs, map_crs, project)
            box = strip.boundingBox()

            def crossing(points, edges):
                # where the centre line of a column or row meets an edge of the view
                line = QgsGeometry.fromPolylineXY(points).intersection(strip)
                if line.isEmpty() or line.type() != Qgis.GeometryType.Line:
                    return None, None
                line = line.densifyByCount(20)
                line.transform(to_map)
                for edge_name, edge in edges:
                    hit = line.intersection(edge)
                    if not hit.isEmpty():
                        return edge_name, hit.centroid().asPoint()
                return None, None

            for i in range(nx + 1):
                e = e0 + i * spacing
                # numbers sit on the grid line itself; 100 km square letters sit mid-square
                centre = e if digits else e + spacing / 2.0
                name, point = crossing([QgsPointXY(centre, box.yMinimum()), QgsPointXY(centre, box.yMaximum())],
                                       [("top", top)])
                if point is None:
                    continue
                text = str(int(e % 100000) // spacing).zfill(digits) if digits else square_id(zone, e, 0)[0]
                found["top"].append((point.x(), text, point))
            for j in range(ny + 1):
                n = n0 + j * spacing
                centre = n if digits else n + spacing / 2.0
                name, point = crossing([QgsPointXY(box.xMinimum(), centre), QgsPointXY(box.xMaximum(), centre)],
                                       [("left", left), ("right", right)])
                if point is None:
                    continue
                text = str(int(n % 100000) // spacing).zfill(digits) if digits else square_id(zone, 500000, n)[1]
                found[name].append((point.y(), text, point))

        layer = QgsVectorLayer("Point?field=text:string(12)&field=edge:string(6)", "MGRS labels", "memory")
        layer.setCrs(map_crs)
        layer.setCustomProperty("mgrs_grid", "auto")
        features = []

        def add(text, edge, point):
            feature = QgsFeature(layer.fields())
            feature.setGeometry(QgsGeometry.fromPointXY(point))
            feature.setAttributes([text, edge])
            features.append(feature)

        # keep the corner free for the square name, and skip labels that would sit too close together
        gaps = {"top": 58 * px, "left": 30 * px, "right": 30 * px}
        for edge, items in found.items():
            last = None
            for position, text, point in sorted(items, key=lambda item: item[0]):
                if edge == "top" and position < ext.xMinimum() + 140 * px:
                    continue
                if edge != "top" and position > ext.yMaximum() - 54 * px:
                    continue
                if last is not None and position - last < gaps[edge]:
                    continue
                last = position
                add(text, edge, point)

        # the square name in the top left corner, taken from the middle of the view
        centre = view.center()
        centre = QgsPointXY(wrap_longitude(centre.x()), centre.y())
        zone = zone_at(centre.x(), centre.y())
        crs = utm_crs(zone, centre.y() >= 0)
        utm = QgsCoordinateTransform(self.wgs, crs, project).transform(centre)
        corner_text = "%d%s %s" % (zone, band_letter(centre.y()), square_id(zone, utm.x(), utm.y()))
        add(corner_text, "corner", QgsPointXY(ext.xMinimum() + 66 * px, top_y))

        layer.dataProvider().addFeatures(features)
        layer.updateExtents()
        layer.setRenderer(QgsNullSymbolRenderer())

        root = QgsRuleBasedLabeling.Rule(None)
        rule = QgsRuleBasedLabeling.Rule(self.label_settings(NAVY, QColor(255, 255, 255, 225), QColor(20, 40, 90, 110)))
        rule.setFilterExpression("\"edge\" <> 'corner'")
        root.appendChild(rule)
        dark = QColor(20, 40, 90, 235)
        rule = QgsRuleBasedLabeling.Rule(self.label_settings(QColor(255, 255, 255), dark, dark))
        rule.setFilterExpression("\"edge\" = 'corner'")
        root.appendChild(rule)
        layer.setLabeling(QgsRuleBasedLabeling(root))
        layer.setLabelsEnabled(True)
        return layer

    def label_settings(self, text_colour, fill_colour, stroke_colour):
        settings = QgsPalLayerSettings()
        settings.fieldName = "text"
        settings.placement = Qgis.LabelPlacement.OverPoint
        settings.placementSettings().setOverlapHandling(Qgis.LabelOverlapHandling.AllowOverlapIfRequired)
        text = QgsTextFormat()
        font = QFont()
        font.setBold(True)
        text.setFont(font)
        text.setSize(15)
        text.setColor(text_colour)
        background = QgsTextBackgroundSettings()
        background.setEnabled(True)
        background.setType(QgsTextBackgroundSettings.ShapeType.ShapeRectangle)
        background.setSizeType(QgsTextBackgroundSettings.SizeType.SizeBuffer)
        background.setSize(QSizeF(1.1, 0.5))
        background.setRadii(QSizeF(1.0, 1.0))
        background.setFillSymbol(QgsFillSymbol.createSimple({
            "color": colour_text(fill_colour), "outline_color": colour_text(stroke_colour), "outline_width": "0.12"}))
        text.setBackground(background)
        settings.setFormat(text)
        return settings
