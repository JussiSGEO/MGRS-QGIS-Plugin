# MGRS Grid for QGIS

A QGIS plugin that draws a Military Grid Reference System (MGRS) grid over the current map view, reads and finds MGRS coordinates, and makes print layouts with the grid.

## What it does

The plugin adds four buttons to the QGIS toolbar.

**MGRS grid** draws a grid over whatever the map shows and keeps it up to date as you pan and zoom. The square size is chosen from the zoom level, or you can fix it at 100 m, 1 km, 10 km or 100 km from the menu beside the button. Easting numbers sit on the grid lines along the top edge of the view and northing numbers along the left edge, and the name of the 100 km square is shown in the corner. Lines at the next size up are drawn heavier. Every square carries its MGRS reference as an attribute.

**Read MGRS coordinate** gives the coordinate of a clicked point to 1 m and copies it to the clipboard. While the tool is active, the status bar shows the coordinate under the mouse.

**Go to MGRS coordinate** moves the map to a typed coordinate, at any precision from a 100 km square down to 1 m, and outlines the referenced square.

**MGRS print layout** builds a print layout of the current view with the grid. You choose the paper size, orientation, scale, square size and resolution. An optional legend gives the scale, a scale bar, the grid zone designation, the 100 km squares on the sheet, the coordinate system and a marked reference point with its full coordinate.

## Installation

Download the latest zip file from the [dist](dist) folder of this repository; the current one is [mgrs_grid_1.5.1.zip](dist/mgrs_grid_1.5.1.zip). In QGIS, open Plugins > Manage and Install Plugins > Install from ZIP, select the file and press Install Plugin.

The plugin needs QGIS 3.40 or newer and nothing else. It works in QGIS 3 and in QGIS 4, and has been tested on QGIS 3.44 and QGIS 4.0.

## Good to know

The grid covers the world between 80° S and 84° N, including the irregular zones over south-west Norway and Svalbard. The polar regions, where MGRS uses the Universal Polar Stereographic projection, are not drawn.

MGRS squares follow UTM zones. If the grid looks rotated against your map, choose "Set project CRS to the UTM zone of this view" from the menu and it will sit straight.

Square letters follow the modern WGS 84 lettering scheme. Old map sheets on other datums can use a different lettering.

The grid on screen is a temporary layer. To keep one, untick "Follow the view", then right-click the grid layer and choose Export > Save Features As.

A print layout uses the UTM zone at the middle of the view, so a sheet that straddles a zone boundary shows the grid of one zone only. Remember to add the copyright notice of your background map to the layout.

## Developer

Jussi Mattila, jussi@sgeo.fi

## Licence

MGRS Grid is free software, released under the GNU General Public License, version 2 or (at your option) any later version. The full text is in the [LICENSE](LICENSE) file.

Changes between versions are listed in [CHANGELOG.md](CHANGELOG.md).
