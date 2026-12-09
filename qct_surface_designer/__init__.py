"""QCT Surface Designer - part of the QCivilTools suite."""


def classFactory(iface):
    import sys
    for name in [m for m in sys.modules if m.startswith(__name__ + ".")]:
        del sys.modules[name]
    from .plugin import SurfaceDesignerPlugin
    return SurfaceDesignerPlugin(iface)
