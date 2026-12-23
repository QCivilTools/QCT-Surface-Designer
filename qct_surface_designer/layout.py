"""Earthworks printout: an A3 print layout with map, tables and legend."""
import html
from datetime import datetime

from qgis.core import (QgsLayoutExporter, QgsLayoutFrame, QgsLayoutItemLabel,
                       QgsLayoutItemLegend, QgsLayoutItemManualTable,
                       QgsLayoutItemMap, QgsLayoutItemPage,
                       QgsLayoutItemPicture, QgsLayoutItemScaleBar,
                       QgsLayoutPoint, QgsLayoutSize, QgsLayoutTableColumn,
                       QgsMapLayerLegendUtils, QgsPrintLayout, QgsProject,
                       QgsRectangle, QgsScaleBarSettings, QgsTableCell,
                       QgsTextFormat, QgsUnitTypes)
from qgis.PyQt.QtCore import QRectF, Qt
from qgis.PyQt.QtGui import QColor

from . import pdfinfo
from .geometry_tin import TinError

NORTH = ":/images/north_arrows/layout_default_north_arrow.svg"
CSS = ("<style>body{font-family:Arial,sans-serif;font-size:9pt;margin:0}"
       "table{border-collapse:collapse;width:100%}"
       "td,th{border:0.3mm solid #999;padding:1mm 1.5mm}"
       "th{background:#e3eef8;text-align:left}td.n{text-align:right}"
       "h1{font-size:16pt;margin:0;color:#1565C0}"
       "h2{font-size:10pt;margin:0 0 1mm 0;color:#1565C0}</style>")


def _label(layout, text, x, y, w, h):
    item = QgsLayoutItemLabel(layout)
    item.setMode(QgsLayoutItemLabel.Mode.ModeHtml)
    item.setText(CSS + text)
    layout.addLayoutItem(item)
    item.attemptMove(QgsLayoutPoint(x, y))
    item.attemptResize(QgsLayoutSize(w, h))
    return item


def _table(layout, rows, widths, x, y, header=True, colours=None):
    """A layout table (editable in the designer). rows[0] is the header."""
    table = QgsLayoutItemManualTable.create(layout)
    body = rows[1:] if header else rows
    contents = []
    for r, row in enumerate(body):
        cells = []
        for c, value in enumerate(row):
            cell = QgsTableCell(value)
            if colours and c == 0 and colours[r]:
                cell.setBackgroundColor(QColor(colours[r]))
            if c and isinstance(value, (int, float)):
                cell.setHorizontalAlignment(Qt.AlignmentFlag.AlignRight)
            cells.append(cell)
        contents.append(cells)
    table.setTableContents(contents)
    if header:
        table.setHeaders([QgsLayoutTableColumn(h) for h in rows[0]])
        table.setIncludeTableHeader(True)
    else:
        table.setIncludeTableHeader(False)
    table.setColumnWidths(widths)
    for setter in ("setContentTextFormat", "setHeaderTextFormat"):
        fmt = QgsTextFormat()
        fmt.setSize(8)
        if setter == "setHeaderTextFormat":
            font = fmt.font()
            font.setBold(True)
            fmt.setFont(font)
        if hasattr(table, setter):
            getattr(table, setter)(fmt)
    table.setCellMargin(1.0)
    layout.addMultiFrame(table)
    frame = QgsLayoutFrame(layout, table)
    frame.attemptMove(QgsLayoutPoint(x, y))
    frame.attemptResize(QgsLayoutSize(sum(widths) + 2 + len(widths) * 2,
                                      5.2 * len(rows) + 4))
    table.addFrame(frame)
    frame.setHideBackgroundIfEmpty(True)
    # the frame takes the table's real size, so no row is cut off
    table.refresh()
    size = table.totalSize()
    if size.height() > 0:
        frame.attemptResize(QgsLayoutSize(size.width() + 0.5,
                                          size.height() + 0.5))
    return table, frame


def _height(frame):
    return frame.sizeWithUnits().height()


def _title_block(layout, cells, x, y, w, h):
    """Rows of labelled boxes (labels as table headers) across the page."""
    rows = [r for r in cells if r]
    rh = h / len(rows)
    for i, row in enumerate(rows):
        weights = [3.0 if lb in ("Drawing", "Project", "Notes",
                                 "Design file") else 1.6 for lb, _ in row]
        cols = len(row)
        usable = w - cols * 2.0 - 1.0
        widths = [usable * wt / sum(weights) for wt in weights]
        table = QgsLayoutItemManualTable.create(layout)
        table.setTableContents([[QgsTableCell(str(v)) for _, v in row]])
        table.setHeaders([QgsLayoutTableColumn(lb) for lb, _ in row])
        table.setIncludeTableHeader(True)
        table.setColumnWidths(widths)
        for setter, size, grey in (("setHeaderTextFormat", 6.5, True),
                                   ("setContentTextFormat", 9, False)):
            fmt = QgsTextFormat()
            fmt.setSize(size)
            if grey:
                fmt.setColor(QColor(90, 90, 90))
            if hasattr(table, setter):
                getattr(table, setter)(fmt)
        table.setCellMargin(1.0)
        layout.addMultiFrame(table)
        frame = QgsLayoutFrame(layout, table)
        frame.attemptMove(QgsLayoutPoint(x, y + i * rh))
        frame.attemptResize(QgsLayoutSize(w, rh))
        table.addFrame(frame)


def volume_rows(rows, res):
    info = [["Existing", res["base"]], ["Design", res["design"]],
            ["Area", res["area_name"]],
            ["Cell size", "{:g} m".format(res["cell"])]]
    return info + [[lb, "{:,.{}f} {}".format(v, 2 if u == "m" else 1, u)]
                   for lb, v, u in rows]


def range_rows(ranges):
    head = ["", "Type", "From m", "To m", "Area m\u00b2", "Volume m\u00b3"]
    return [head] + [
        ["", k, "{:.2f}".format(lo), "{:.2f}".format(hi),
         "{:,.1f}".format(area), "{:,.1f}".format(vol)]
        for k, lo, hi, area, vol in ranges]


def _seg(scale, width_mm):
    """A round segment length (m) for a 4-segment bar of ~width_mm."""
    target = width_mm * scale / 1000.0 / 4
    for m in (0.1, 0.2, 0.5, 1, 2, 2.5, 5, 10, 20, 25, 50, 100, 200, 250,
              500, 1000, 2000, 5000):
        if m >= target * 0.7:
            return m
    return target


def make_layout(name, title, depth_layer, layers, crs, extent, rows, res,
                range_rows_in, colours, design_file, scale=0, info=None):
    """A3 landscape layout; replaces a layout of the same name.

    scale: map scale 1:n, or 0 for the largest standard scale that fits.
    info: project information (pdfinfo.load_info()); a title block is
    added when info["show"] is set.
    """
    info = info or {}
    block = pdfinfo.block_height(info)
    bottom = 287.0 - (block + 3 if block else 0)
    project = QgsProject.instance()
    manager = project.layoutManager()
    old = manager.layoutByName(name)
    if old is not None:
        manager.removeLayout(old)
    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    layout.setName(name)
    page = layout.pageCollection().page(0)
    page.setPageSize("A3", QgsLayoutItemPage.Orientation.Landscape)

    _label(layout, "<h1>{}</h1>".format(html.escape(title)), 10, 8, 290, 12)
    map_h = bottom - 22
    view = layout_map = QgsLayoutItemMap(layout)
    layout_map.attemptSetSceneRect(QRectF(10, 22, 290, map_h))
    layout_map.setFrameEnabled(True)
    layout_map.setCrs(crs)
    layout_map.setLayers(layers)
    layout.addLayoutItem(layout_map)
    box = QgsRectangle(extent)
    box.scale(1.08)
    layout_map.zoomToExtent(box)
    if not crs.isGeographic():
        if not scale:
            scale = pdfinfo.pick_scale(max(box.width() / 290.0,
                                           box.height() / map_h) * 1000.0)
        layout_map.setScale(scale)
        bar = QgsLayoutItemScaleBar(layout)
        bar.setStyle("Single Box")
        bar.setLinkedMap(view)
        bar.setUnits(QgsUnitTypes.DistanceUnit.DistanceMeters)
        bar.setMapUnitsPerScaleBarUnit(1.0)
        bar.setUnitLabel("m")
        bar.setSegmentSizeMode(
            QgsScaleBarSettings.SegmentSizeMode.SegmentSizeFixed)
        bar.setNumberOfSegmentsLeft(0)
        bar.setNumberOfSegments(4)
        bar.setUnitsPerSegment(_seg(scale, 60))
        bar.setHeight(2.5)
        bar.setBackgroundEnabled(True)
        bar.setBackgroundColor(QColor(255, 255, 255, 220))
        layout.addLayoutItem(bar)
        bar.attemptMove(QgsLayoutPoint(14, bottom - 13))
        _label(layout, "<p style='font-size:9pt;margin:0;background:"
               "rgba(255,255,255,0.85)'>Scale {} at A3</p>".format(
                   pdfinfo.scale_text(scale)), 14, bottom - 19, 50, 5)
    arrow = QgsLayoutItemPicture(layout)
    arrow.setPicturePath(NORTH)
    arrow.setLinkedMap(view)
    layout.addLayoutItem(arrow)
    arrow.attemptMove(QgsLayoutPoint(284, 25))
    arrow.attemptResize(QgsLayoutSize(12, 14))

    _label(layout, "<h2>Volumes (solid, no bulking)</h2>", 306, 22, 104, 6)
    vol = volume_rows(rows, res)
    _, frame = _table(layout, vol, [42, 58], 306, 29, header=False)
    top = 29 + _height(frame) + 5
    _label(layout, "<h2>Depth ranges (cut -, fill +)</h2>", 306, top, 104, 6)
    rng = range_rows(range_rows_in)
    _, frame = _table(layout, rng, [5, 10, 14, 14, 26, 27], 306, top + 7,
                      colours=colours)
    top += 7 + _height(frame) + 5
    legend = QgsLayoutItemLegend(layout)
    legend.setTitle("Legend")
    legend.setAutoUpdateModel(False)
    legend.setLinkedMap(view)
    legend.setColumnCount(2)
    legend.setSplitLayer(True)
    root = legend.model().rootGroup()
    root.clear()
    node = root.addLayer(depth_layer)
    node.setName("Cut / fill depth")
    nodes = legend.model().layerLegendNodes(node)
    keep = [i for i, n in enumerate(nodes)
            if (n.data(Qt.ItemDataRole.DisplayRole) or "").startswith(
                ("Cut", "Fill"))]
    QgsMapLayerLegendUtils.setLegendNodeOrder(node, keep)
    legend.model().refreshLayerLegend(node)
    for extra in layers:
        if extra.customProperty("qct_boundary"):
            root.addLayer(extra)
    layout.addLayoutItem(legend)
    legend.attemptMove(QgsLayoutPoint(306, top))
    room = (bottom if block else 268.0) - top
    for cols in (2, 3, 4):      # more columns when the page is short
        legend.setColumnCount(cols)
        legend.adjustBoxSize()
        if legend.sizeWithUnits().height() <= room:
            break
    if block:
        _title_block(layout, pdfinfo.title_cells(
            info, title, pdfinfo.scale_text(scale) if scale else "-",
            "1 of 1", design_file), 10, bottom + 3, 400, block)
    else:
        _label(layout, "<p style='font-size:7pt;color:#555'>{}<br>Design "
               "file: {}<br>QCT Surface Designer</p>".format(
                   datetime.now().strftime("%d %b %Y %H:%M"),
                   html.escape(design_file)), 306, 270, 104, 18)
    manager.addLayout(layout)
    return layout


def export_pdf(layout, path):
    exporter = QgsLayoutExporter(layout)
    settings = QgsLayoutExporter.PdfExportSettings()
    result = exporter.exportToPdf(path, settings)
    if result != QgsLayoutExporter.ExportResult.Success:
        raise TinError("The PDF could not be written. Is {} open in "
                       "another program?".format(path))
