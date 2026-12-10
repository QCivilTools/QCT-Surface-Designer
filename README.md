# QCT Surface Designer

QGIS plugin for TIN surfaces and earthworks. Part of the [QCivilTools](https://github.com/QCivilTools) suite.
Runs on QGIS 3.16 to 4.x and needs scipy, which the standard QGIS installers for Windows include.

Current build: **1.0.4 (test version)**

## Features
- **Surface**: build TINs from points, 3D breaklines, contour lines, DEM rasters
  (every pixel, or within a set level error) and existing TIN or mesh layers.
  The TIN is shown as a mesh layer coloured by level, at any size.
  Outer and hide boundaries come from a layer or are drawn on the map. Set a
  maximum triangle length and generate contours. Places where breakline levels
  disagree are reported in a layer.
- **Earthworks**: calculate cut and fill between any two surfaces or DEM layers,
  over the whole overlap, a polygon layer (all or selected features) or a
  boundary drawn on the map. A depth range table (equal interval or number of
  ranges, any colour ramp) gives the area and volume of each range and colours
  the depth map. CSV summary.
- **Export**: GeoTIFF and TIN points CSV.

Surfaces are saved in a GeoPackage design file that the QGIS project remembers.
Each tab has help with steps and the method on the right of the panel, beside a
Log of every message.

## Install
Download `QCT-Surface-Designer-1_0_4.zip`, then in QGIS choose
**Plugins > Manage and Install Plugins > Install from ZIP**.
Open the plugin from **QCivilTools > Surface Designer**.

## Licence
GPL-3.0-or-later. See [LICENSE](LICENSE).
