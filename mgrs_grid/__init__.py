def classFactory(iface):
    from .mgrs_grid import MgrsGridPlugin
    return MgrsGridPlugin(iface)
