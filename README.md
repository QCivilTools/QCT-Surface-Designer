# QCT Surface Designer

QGIS plugin for TIN surfaces and earthworks. Part of the [QCivilTools](https://github.com/QCivilTools) suite.
Runs on QGIS 3.16 to 4.x and needs scipy, which the standard QGIS installers for Windows include.

Current build: **1.0.6 (test version)**

## Features
Seven tabs, each a separate tool that chooses its own surfaces:

- **Definition**: build TINs from points, 3D breaklines, contour lines, DEM
  rasters (every pixel, or within a set level error) and existing TIN or mesh
  layers. The TIN is shown as a mesh layer coloured by level, at any size.
  Outer and hide boundaries come from a layer or are drawn on the map. Set a
  maximum triangle length and generate contours. Places where breakline levels
  disagree are reported in a layer.
- **Analysis**: long and cross sections of surfaces and DEMs along an
  alignment drawn on the map or taken from a layer, exact at every triangle
  edge, in a resizable Sections window with plots and a table. Saves CSV, PNG,
  A3 PDF and DXF.
- **Feature Lines**: 3D lines from a surface: pick strings along triangle
  edges, extract all grade breaks, or create lines from line or polygon layers
  or drawing, with levels from the surface or a fixed level. A feature line
  editor sets levels and grades vertex by vertex.
- **Grading**, **Edits**: coming tools are listed in each tab.
- **Earthworks**: cut and fill between any two surfaces or DEM layers, over
  the whole overlap, a polygon layer (all or selected features) or a boundary
  drawn on the map. A depth range table (equal interval or number of ranges,
  any colour ramp) gives the area and volume of each range and colours the
  depth map. CSV summary and an A3 printout with map, tables and legend.
- **Exchange**: triangles (3D polygons with slope and aspect), 3D points and
  outline polygon layers, GeoTIFF and points CSV.

Surfaces are saved in a GeoPackage design file that the QGIS project
remembers. Help and a Log of every message sit beside the tools, or below them
when the panel is narrow. The panel can float as its own window.

## Install
Download `QCT-Surface-Designer-1_0_6.zip`, then in QGIS choose
**Plugins > Manage and Install Plugins > Install from ZIP**.
Open the plugin from **QCivilTools > Surface Designer**.

## Licence
GPL-3.0-or-later. See [LICENSE](LICENSE).
