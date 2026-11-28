# Changelog

## 1.8.0
- New level above the 100 km squares: when the view is wider than about 3000 km, the grid zones (6° by 8°) are drawn with their designations, down to a view of the whole globe. Also available as "Grid zones only" in the menu.
- A grid layer that is switched off in the layer list now stays off when the grid is redrawn.
- Grid layers are kept and refilled while panning instead of being removed and added again, which is faster and keeps the layer list steady.
- Fixed: an old grid could stay on screen after zooming out too far.

## 1.7.2
- Fixed: no usable grid was drawn in a view across the 180 degree meridian.
- Fixed: squares lying across the boundary between two latitude bands (for example 64° N between bands V and W) are now cut at the boundary and carry the correct grid zone designation on each side.
- Grid layers are now named by grid zone, for example "zone 34V".
- Tested with a traverse of 41 places around the world in three projections and three zoom levels.

## 1.7.1
- NATO style: the north diagram now gives the angle between neighbouring norths.
- NATO style: the grid zone designation and the 100 km square are stated once, in the grid reference box.

## 1.7.0
- The print layout now states the magnetic declination, calculated with the World Magnetic Model (WMM2025) for the middle of the sheet and the current date.
- The NATO style gives the declination with its annual change, the grid-magnetic angle and the rule for converting a magnetic azimuth to a grid azimuth, and its north diagram shows grid, true and magnetic north.
- A declination can be typed in by hand instead.

## 1.6.0
- New NATO style option for the print layout, following the layout conventions of the DGIWG Defence Topographic Map (DTM50): black grid lines and numbers, grid numbers on all four sides, geographic ticks with latitude and longitude, cyan numbered ticks for a neighbouring UTM zone, three bar scales, geodetic notes, a grid reference box, a WGS 84 banner and a grid north and true north diagram.
- The plugin metadata now carries the changelog.

## 1.5.1
- Fixed: in QGIS 4 every redraw of the grid added another empty "MGRS grid" group to the layer list.
- "Remove the grid" now removes the group as well.

## 1.5
- Code tidied for the QGIS plugin repository: enum references written in the fully scoped form that Qt 6 and QGIS 4 require, and a clean result from the Bandit, detect-secrets and Flake8 checks.
- Works in QGIS 4 as well as QGIS 3; tested on QGIS 3.44 and QGIS 4.0. The minimum QGIS version is now 3.40.
- Licensed under the GNU General Public License, version 2 or later.

## 1.4
- The print layout marks a reference point automatically: a red circle on a grid line crossing near the lower left corner, with its full MGRS coordinate in the legend. A point of your own can be typed instead.
- Added the 1:15 000 scale.

## 1.3
- Print layout: smaller page margins, a lower legend strip and thicker grid lines.
- Print layout: optional reference point marked on the map.

## 1.2
- New button that makes a print layout of the current view with the MGRS grid, with a choice of paper size, orientation, scale, grid square size, resolution and legend, and optional direct PDF export.

## 1.1
- New tool to read the MGRS coordinate of a clicked point (copied to the clipboard).
- New tool to go to a typed MGRS coordinate.
- New icons.

## 1.0
- First packaged version: MGRS grid for the current map view with 100 m, 1 km, 10 km and 100 km squares, edge labels on the grid lines, heavier lines at the next size up, and a grid that follows the view.
