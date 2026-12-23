"""Help pages shown on the right of the panel, one for each tab."""

LOG_NOTE = """
<h3>The panel</h3>
<ul>
<li>Each tab is a separate tool and chooses its own surfaces.</li>
<li>Click a group title to fold it away.</li>
<li><b>Float</b> turns the panel into its own window that you can move,
resize or maximise. <b>Dock</b> puts it back. Its place and size are
remembered.</li>
<li>Help and Log sit beside the tools when the panel is wide, and below
them when it is narrow. <b>Hide help and log</b> gives all the space to the
tools.</li>
</ul>

<h3>Log</h3>
<p>The <b>Log</b> tab beside this help lists every message with its time:
builds, volumes, warnings and errors. The latest message also shows under
the progress bar. Warnings open the Log tab. <b>Save log</b> writes it to a
text file. The messages also go to the QGIS Log Messages panel.</p>
"""

STYLE = """<style>
h2{color:#1565C0;margin-bottom:2px} h3{color:#1565C0;margin-bottom:2px}
li{margin-bottom:3px} td{padding:2px 6px 2px 0}
</style>"""

DEFINITION = """
<h2>Definition</h2>
<p>Makes a surface: a TIN (triangles) from survey, design lines, a DEM or an
existing TIN. Choose the surface to work on at the top of this tab.</p>

<h3>How to use</h3>
<ol>
<li>Set the QGIS project to metres, for example NZTM2000 (EPSG:2193).</li>
<li><b>New file</b>: name the design file. Your surfaces are saved in
it.</li>
<li><b>New</b>: name a surface, for example EG or Design.</li>
<li>Under <b>Add data</b> choose the type and layer, then <b>Add from
layer</b>. Repeat for each layer.</li>
<li>Add an <b>Outer boundary</b> from a layer, or <b>Draw on map</b>.</li>
<li><b>Build surface</b>.</li>
<li><b>Generate contours</b> if you need them.</li>
</ol>
<p>After changing the data or a source layer, press <b>Build surface</b>
again.</p>

<h3>Data types</h3>
<table>
<tr><td><b>Points</b></td><td>Level from the 3D point or a number
field.</td></tr>
<tr><td><b>Breaklines / contours</b></td><td>3D lines, or 2D lines with a
level field. Use for kerbs, banks, drains and pad edges.</td></tr>
<tr><td><b>DEM raster</b></td><td><b>Exact</b> uses every pixel. For a
large DEM set <b>Max level error</b>, for example 0.05 m.</td></tr>
<tr><td><b>TIN layer</b></td><td>Uses an existing TIN as it is. See
below.</td></tr>
<tr><td><b>Outer boundary</b></td><td>Keeps the surface inside. Blue on
the map when drawn.</td></tr>
<tr><td><b>Hide boundary</b></td><td>Cuts a hole, for example a building.
Red on the map when drawn.</td></tr>
</table>

<h3>The TIN on the map</h3>
<p><b>Build surface</b> adds the TIN as a mesh layer called
<i>&lt;surface&gt; TIN</i>, coloured by level. QGIS draws meshes quickly,
even with millions of triangles. Triangle edges are shown up to 300,000
triangles; for larger surfaces turn them on in the layer's Symbology (Mesh).
The mesh file (.ply, or .2dm on older QGIS) is saved next to the design file
and replaced at each build. The first time a very large mesh is drawn, QGIS
takes a few seconds to prepare it; after that it redraws quickly.</p>

<h3>Surface from a TIN</h3>
<ol>
<li><b>New</b> surface. A TIN must be its only data.</li>
<li>Type <b>TIN layer</b>, choose the layer, <b>Add from layer</b>.</li>
<li>Add boundaries if needed, then <b>Build surface</b>.</li>
</ol>
<p>It reads 3D triangle polygons (Road Design Suite, Surface Designer), QCT
Surfaces shapefiles (Z1, Z2, Z3 fields) and QGIS mesh layers. The triangles
are not changed. To make a raster or other layers from it, use the
<b>Exchange</b> tab.</p>

<h3>Drawing on the map</h3>
<ul>
<li>Left click: add a corner</li>
<li>Right click: finish</li>
<li>Backspace: undo the last corner</li>
<li>Esc: cancel</li>
</ul>
<p>The drawn shape stays on the map until you remove it from <b>Surface
data</b>. QGIS snapping works while drawing.</p>

<h3>Settings</h3>
<ul>
<li><b>Max triangle length</b>: removes long triangles across gaps and
around the edge.</li>
<li><b>Level tolerance</b>: breaklines that meet within this height
difference are joined.</li>
</ul>

<h3>Method</h3>
<ol>
<li>Points closer than 5 mm become one point. A point on a breakline is
ignored and the breakline level is used.</li>
<li>Breaklines are joined where they cross or touch.</li>
<li>All points are joined by <b>Delaunay triangulation</b>, which avoids
thin triangles where it can.</li>
<li>Each breakline is put in as triangle edges, so no triangle crosses
it. No extra points are added along it.</li>
<li>Triangles over the maximum length are removed.</li>
<li>Triangles are cut exactly on the boundaries. Boundary levels come from
the surface.</li>
</ol>
<p>Each triangle is a flat plane. Contours are straight lines across the
triangles and are not smoothed.</p>

<h3>Method for a DEM</h3>
<ul>
<li><b>Exact</b>: every pixel centre is a TIN corner, so the surface equals
the DEM at each pixel. Each square of four pixels is split along the
diagonal with the smaller level difference. NoData stays open. Limit 2.5
million pixels.</li>
<li><b>Max level error</b>: starts with few pixels and keeps adding the
worst ones until every pixel is within the error you set.</li>
</ul>
<p>After the build, the surface is checked against every DEM pixel and the
differences are shown in the Log tab.</p>
<p>The surface stops at the outer pixel centres, half a pixel inside the DEM
edge. If you mix a DEM with points or breaklines, all the points are
triangulated together, the limit is 1.5 million pixels and NoData gaps are
filled over.</p>

<h3>Level conflicts</h3>
<p>If two breaklines meet at different levels, the one higher in the
<b>Surface data</b> list is used. The other is left out between its two
nearest vertices. Each place is marked with a red cross in the
<i>conflicts</i> layer. Keep the top and bottom lines of a vertical face at
least 10 mm apart.</p>
"""

EARTHWORKS = """
<h2>Earthworks</h2>
<p>Measures cut and fill between an existing and a design surface.</p>

<h3>How to use</h3>
<ol>
<li><b>Existing</b>: choose the ground, either a surface or a DEM.</li>
<li><b>Design</b>: choose the finished surface.</li>
<li><b>Boundary</b>: choose one of these:
<ul>
<li><b>Whole overlap</b>: everywhere both surfaces exist</li>
<li><b>From layer</b>: a polygon layer. Tick <b>Selected features only</b>
to use just the polygons selected in QGIS.</li>
<li><b>Draw on map</b>: press <b>Draw</b>, left click each corner, right
click to finish</li>
</ul></li>
<li>Set the <b>Cell size</b>.</li>
<li><b>Calculate earthworks</b>, then <b>Save CSV</b> if needed.</li>
</ol>
<p>The drawn boundary is orange. It stays on the map and is saved with the
QGIS project. <b>Clear</b> removes it.</p>

<h3>Depth ranges</h3>
<p>The table splits the area by cut or fill depth and gives the area and
volume of each range. The depth map uses the same colours. Cut depths are
negative, fill depths positive. Volumes are shown positive for both.</p>
<ol>
<li>Choose <b>Equal interval</b> (for example every 0.5 m) or <b>Number of
ranges</b> (the same number in cut and in fill).</li>
<li>Choose <b>Colours</b>: a ramp and how to use it. <b>Whole ramp</b>
spreads every range over all the colours, deepest cut first and highest
fill last. <b>Cut in first half, fill in second half</b> keeps them apart:
red-blue gives red cut and blue fill.</li>
<li><b>Create ranges</b>. It uses the depths of the last calculation.</li>
<li>To change a range, double click its <b>From</b> or <b>To</b>. Click a
colour to change it. <b>Add</b> and <b>Remove</b> change the rows.</li>
</ol>
<p>The table and depth map update straight away. The ranges are kept with
the QGIS project and used for the next calculation. A range includes its
From depth but not its To depth, except for the deepest fill range. Depths
outside every range are clear on the map and shown under the table.</p>
<p><b>Save CSV</b> includes the table.</p>

<h3>Printing</h3>
<p><b>Print to PDF</b> makes an A3 page: the map with the depth map and the
boundary, the volume table (with deepest cut and highest fill), the depth
range table, the legend, a scale bar and a north arrow. The map shows the
layers that are on in QGIS, centred on the boundary (or the depth map).</p>
<p><b>Map scale</b>: Auto picks the largest standard scale (1:100, 1:200,
1:250, 1:500 ...) at which the area fits; or choose one. The scale is
printed above the scale bar.</p>
<p><b>Project info...</b>: project, client, job number, site, drawn and
checked by, revision and notes. Tick <b>Show project information on
PDFs</b> to print them in a title block along the bottom, with the drawing
title, scale, date and sheet. They are kept in the QGIS project and used
by the sections PDF too.</p>
<p><b>Open in layout</b> opens the same page in the QGIS layout designer,
to move items, add a title block or print. The layout is kept in the
project's layouts and replaced the next time you print the same
surfaces.</p>

<h3>Method</h3>
<p><b>Grid method.</b> The area is divided into square cells.</p>
<ol>
<li>Both levels are read at the centre of each cell. A TIN level comes from
the triangle plane. A DEM level comes from triangles between the pixel
centres, the same way an exact surface is made.</li>
<li>Depth = design level - existing level.</li>
<li>Volume = sum of depth x cell area. Cut and fill are added up
separately.</li>
<li>Cells on the boundary count only for the part inside it (256 test
points in each cell).</li>
</ol>
<p>Net = cut - fill. A positive net is surplus material.</p>
<p>Volumes are <b>solid</b>. Topsoil strip, bulking and compaction are not
included.</p>

<h3>Cell size</h3>
<p>0.5 m suits most sites. Use 0.1 to 0.25 m for small or detailed work. To
check, halve the cell size and calculate again. If the volume hardly
changes, the size is small enough.</p>

<h3>Checking a surface against its DEM</h3>
<p>Choose the DEM as Existing and the surface as Design. An exact surface
gives zero cut and fill at any cell size, apart from the outer half pixel and
NoData edges.</p>
<p>If you use the QGIS raster calculator instead, export the GeoTIFF at the
DEM pixel size first.</p>

<h3>Area with no data</h3>
<p>The part of the boundary where one of the surfaces is missing. It is not
counted in the volumes.</p>
"""

ANALYSIS = """
<h2>Analysis</h2>
<p>Long sections and cross sections of surfaces and DEMs along an
alignment.</p>

<h3>How to use</h3>
<ol>
<li><b>Alignment</b>: <b>Draw on map</b> (left click each point, right
click to finish) or <b>From layer</b>: a line layer with one line, or tick
<b>Selected feature</b> and select the line in QGIS.</li>
<li>Set the <b>Start chainage</b>, and tick <b>Reverse direction</b> to run
the other way. The alignment shows purple on the map, with a bar at its
start.</li>
<li>Tick the <b>Surfaces</b> to compare: design surfaces and DEM layers.
Each gets the colour shown beside it.</li>
<li><b>Long section</b> or <b>Cross sections</b>. The results open in the
<b>Sections</b> window, which you can move, resize or maximise.</li>
</ol>

<h3>Sections window</h3>
<ul>
<li><b>Long section</b>: levels against chainage. Move the mouse over it to
read every level; a red cross shows the place on the map.</li>
<li><b>Cross sections</b>: choose a chainage in the list; that section
shows red on the map. Offsets are negative to the left. Tick <b>1:1
scale</b> for true shape.</li>
<li><b>Table</b>: chainage, easting, northing and each level, at the
interval you set.</li>
<li>Mouse wheel zooms (Ctrl + wheel: along the chainage only), drag pans,
double click fits.</li>
<li><b>Save CSV</b>, <b>Save image</b> (PNG of the plot shown), <b>Save
PDF</b> and <b>Save
DXF</b> (lines in metres, levels times the vertical scale; cross sections
in columns).</li>
</ul>
<h3>Sections PDF</h3>
<p><b>Save PDF</b> asks what to print, then makes A3 pages:</p>
<ul>
<li><b>Plan</b>: the alignment and the cross section lines, labelled with
chainages, over the layers that are on in QGIS (aerials and others), with
a north arrow and scale bar.</li>
<li><b>Long section</b> below the plan, then <b>cross sections</b>, six a
page, all at one scale.</li>
<li>Each has a <b>horizontal scale</b> (Auto picks the largest standard
scale that fits) and a <b>vertical exaggeration</b>: vertical scale =
horizontal scale / exaggeration. The scales are printed on each page.
A scale that is too large for the page is reported in the Log.</li>
<li><b>Project information</b> prints the title block (see Earthworks,
Project info).</li>
</ul>

<h3>Method</h3>
<p>A section of a TIN surface is exact: it has a level at every triangle
edge the line crosses, plus the alignment points, and the surface is
straight between them. <b>Sample every</b> adds points at that spacing. A
DEM is read every half pixel (or at your spacing) using the same triangles
between pixel centres as the Earthworks tab, so a DEM and an exact surface
made from it give the same section. Gaps show where a surface has no
data.</p>
<p>The first ticked surface sets the coordinate system; the others must use
the same one.</p>
"""

FEATURES = """
<h2>Feature Lines</h2>
<p>3D lines from a surface: strings along triangle edges (kerbs, lips,
crowns, batter tops and toes) and lines draped onto the surface.</p>
<p>All new lines go into one <i>feature lines</i> layer in the design file,
with the <b>Name</b> you set, how they were made, the surface, lengths and
levels. Edit or delete them there like any QGIS layer.</p>

<h3>Strings on the surface</h3>
<ul>
<li><b>Pick on map</b>: press <b>Pick</b>, then click near a triangle edge.
The string is followed both ways as long as the next edge turns less than
<b>Max turn between edges</b> and has a similar grade break. Picked strings
show green. Right click or <b>Undo</b> removes the last one. <b>Save
picked</b> writes them.</li>
<li><b>All grade breaks</b>: every string where the slope changes across
the edges by at least <b>Min grade break</b>, longer than <b>Min
length</b>. Tick <b>Include outer edge and holes</b> for the surface
boundary too.</li>
</ul>

<h3>Create feature lines</h3>
<ul>
<li><b>Lines</b>: <b>From layer</b>, a line layer or a polygon layer (each
outline and hole becomes a closed line), all or selected features; or
<b>Draw on map</b> (drawn lines show orange until created).</li>
<li><b>Levels</b>: <b>From the surface</b> drapes each line: it gets a
vertex at every triangle edge it crosses, so it follows the surface
exactly, and parts off the surface are left out. <b>Fixed level</b> gives
every vertex the level you set.</li>
<li><b>Extra point every</b> adds vertices at that spacing.</li>
</ul>

<h3>Edit feature line</h3>
<ol>
<li><b>Select line on map</b>, then click a feature line. It opens in the
<b>Feature line editor</b>, a window you can move and resize. Its vertices
show on the map; selected ones are red.</li>
<li>The table lists each vertex with chainage, level, grade ahead and
length ahead. Double click a <b>Level</b> to change it, or a <b>Grade
ahead</b> to change the level of the next vertex. The profile below
updates.</li>
<li>Select rows for the tools (with none selected they work on every
vertex):
<ul>
<li><b>Raise / lower</b> by the value beside it.</li>
<li><b>Set level</b> to the value beside it.</li>
<li><b>Grade between</b>: a straight grade from the first to the last
selected vertex.</li>
<li><b>From surface</b>: levels from the surface chosen in this tab.</li>
<li><b>Insert points</b> every so many metres, on the grade between
vertices.</li>
<li><b>Weed points</b>: remove vertices that are on a straight line and on
grade within the height beside it.</li>
<li><b>Reverse</b> the direction. <b>Undo</b> steps back.</li>
</ul></li>
<li><b>Save to layer</b> writes the line, with its lengths and levels.</li>
</ol>
<p>To move, add or delete vertices in plan, use the QGIS vertex tool on the
<i>feature lines</i> layer, save, then check the levels in the editor.</p>

<h3>Drop points on grade</h3>
<p>Leaves out points that lie on the straight grade between their
neighbours within this height, for lighter lines. Bends in plan are always
kept.</p>
"""


EXCHANGE = """
<h2>Exchange</h2>
<p>Turns a surface into other layers and files. Choose the surface at the top
of this tab.</p>

<h3>Convert to layers</h3>
<p>Each layer is written to the design file and added to the map. Running it
again replaces it.</p>
<table>
<tr><td><b>Triangles</b></td><td>Each triangle as a 3D polygon with corner
levels (z1, z2, z3), average level, slope %, aspect and area. Aspect is the
compass bearing the triangle faces, 0 = north; flat triangles get -1.</td></tr>
<tr><td><b>Points</b></td><td>Every triangle corner as a 3D point with its
level.</td></tr>
<tr><td><b>Outline</b></td><td>The outer edge of the surface with its holes,
as one polygon. Useful as an Earthworks boundary.</td></tr>
</table>
<p>For a large surface, tick <b>Only in the current map view</b> to convert
just what you can see. A million triangles take a few minutes to write.</p>

<h3>GeoTIFF</h3>
<p>Set the cell size, then <b>Export GeoTIFF</b>. The raster is added to the
map. For a surface made from a DEM, the DEM's pixel size is suggested.</p>
<p><b>Method</b>: each cell takes the TIN level at the cell centre, read from
the triangle plane. Cells outside the surface are NoData (-9999). The grid
lines up with the DEM if the surface was made from one, otherwise with whole
multiples of the cell size.</p>

<h3>Points file</h3>
<p>Saves every triangle corner as point, easting, northing, level and code
(the surface name) in a CSV file.</p>

<h3>Contours and TIN</h3>
<p>Contours are a layer in the design file. The TIN is a mesh file (.ply or
.2dm) next to it. Right click a layer in QGIS and choose Export to save it in
another format.</p>
"""


def _planned(key):
    from .tabs.planned_tab import PLANNED
    title, items = PLANNED[key]
    return "<h2>{}</h2><p>Coming in a later version:</p><ul>{}</ul>".format(
        title, "".join("<li>{}</li>".format(i) for i in items))


PAGES = (DEFINITION, ANALYSIS, FEATURES, "grading", EARTHWORKS, "edits",
         EXCHANGE)


def page(index, version):
    text = PAGES[index]
    if "<" not in text:
        text = _planned(text)
    return "{}{}{}<hr><p>QCT Surface Designer {}</p>".format(
        STYLE, text, LOG_NOTE, version)
