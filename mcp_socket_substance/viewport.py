"""Camera, viewport and resource contact sheets."""
import math
import time
import uuid
import tempfile
from pathlib import Path
from . import authoring as a
from . import effects as fx


def _controls():
    from PySide6 import QtWidgets as w
    controls = w.QApplication.allWidgets()
    menus = [i for i in controls if isinstance(i, w.QComboBox) and i.isVisible()
             and i.findText("Material") >= 0 and i.findText("Single channel") >= 0]
    sliders = {i.objectName(): i for i in controls if i.objectName() in ("envRotation","pbrExposure")}
    return menus[0] if len(menus)==1 else None, sliders


def state():
    import substance_painter.display as d
    cam = d.Camera.get_default_camera()
    rid = d.get_environment_resource()
    menu, sliders = _controls()
    return dict(position=list(cam.position), rotation=list(cam.rotation), fov=cam.field_of_view,
                projection=cam.projection_type.name, orthographic_height=cam.orthographic_height,
                environment=rid.url() if rid else None,
                exposure=sliders["pbrExposure"].property("value") if "pbrExposure" in sliders else None,
                angle=sliders["envRotation"].property("value") if "envRotation" in sliders else None,
                mode=menu.currentText() if menu else None,index=menu.currentIndex() if menu else None,
                modes={str(i):menu.itemText(i) for i in range(menu.count())} if menu else {})


def orbit(position, rotation, pivot, degrees):
    """Y-axis orbit in Painter's XYZ camera convention."""
    x,y,z = map(math.radians,rotation)
    angle = math.radians(degrees)
    c,s = math.cos(angle),math.sin(angle)
    cx,cy,cz = map(math.cos,(x,y,z))
    sx,sy,sz = map(math.sin,(x,y,z))
    dx,dy,dz = (i-j for i,j in zip(position,pivot))
    pos = [pivot[0]+c*dx+s*dz, pivot[1]+dy, pivot[2]-s*dx+c*dz]
    ny = math.asin(max(-1,min(1,c*sy+s*cx*cy)))
    nx = math.atan2(sx*cy, -s*sy+c*cx*cy)
    nz = math.atan2(c*cy*sz-s*(sx*cz+cx*sy*sz), c*cy*cz+s*(sx*sz-cx*sy*cz))
    return pos, list(map(math.degrees,(nx,ny,nz)))


def camera(p):
    import substance_painter.display as d
    cam=d.Camera.get_default_camera()
    pos=fx.vector(p.get("position",list(cam.position)),3)
    rot=fx.vector(p.get("rotation",list(cam.rotation)),3)
    fov=fx.vector([p.get("fov",cam.field_of_view)],1)[0]
    if "orbit" in p:
        pos,rot=orbit(pos,rot,fx.vector(p["pivot"],3),p["orbit"])
    zoom=p.get("zoom",1)
    if not 0.05<=zoom<=20:
        raise ValueError("Expected zoom 0.05 to 20")
    if "zoom" in p and "pivot" in p:
        pivot=fx.vector(p["pivot"],3)
        pos=[o+(v-o)/zoom for o,v in zip(pivot,pos)]
    elif "zoom" in p:
        fov=math.degrees(2*math.atan(math.tan(math.radians(fov/2))/zoom))
    if not 1<=fov<=175:
        raise ValueError("Use a field of view from 1 to 175 degrees")
    cam.position=pos
    cam.rotation=rot
    if "zoom" in p and "pivot" not in p and cam.projection_type.name=="Orthographic":
        cam.orthographic_height=cam.orthographic_height/zoom
    else:
        cam.field_of_view=fov
    return dict(position=list(cam.position),rotation=list(cam.rotation),fov=cam.field_of_view)


def lighting(p):
    import substance_painter.display as d
    _,sliders=_controls()
    todo=[]
    for field,key in (("exposure","pbrExposure"),("rotation","envRotation")):
        if field in p:
            if key not in sliders:
                raise RuntimeError("Display Settings slider unavailable")
            item=sliders[key]
            if not item.property("min") <= p[field] <= item.property("max"):
                raise ValueError("Out of range: "+field)
            todo.append((item,float(p[field])))
    if "resource" in p:
        d.set_environment_resource(fx.resource(p))
    for item,value in todo:
        item.setProperty("value",value)
    result=state()
    return {k:result[k] for k in ("angle","exposure","environment")}


def _switch(menu,index):
    from PySide6.QtCore import Qt
    if not menu or not 0<=index<menu.count() or not (menu.model().flags(menu.model().index(index,0)) & Qt.ItemIsEnabled):
        raise ValueError("View is unavailable. Use get_view_state")
    menu.setCurrentIndex(index)
    menu.activated.emit(index)
    return dict(index=menu.currentIndex(),mode=menu.currentText())


def display(p):
    import substance_painter.layerstack as l
    menu,_=_controls()
    if menu is None:
        raise RuntimeError("Show Viewer3D in the English Painter interface")
    index=p.get("index")
    if index is None:
        match=[i for i in range(menu.count()) if menu.itemText(i)==p.get("mode")]
        if len(match)!=1:
            raise ValueError("Use numeric index from get_view_state for ambiguous labels")
        index=match[0]
    if not 0<=index<menu.count() or index==menu.count()-1 or menu.itemText(index) in ("Lighting","Single channel","Mesh maps"):
        raise ValueError("Choose a display mode, not a header or dialog")
    if menu.itemText(index)=="Mask":
        n=fx.find(a._stack(p),p)
        if not n.has_mask():
            raise ValueError("Mask required")
        l.set_selected_nodes([n])
        l.set_selection_type(n,l.SelectionType.Mask)
    return _switch(menu,index)


def sheet(frames, width=720):
    from PySide6 import QtCore as c, QtGui as g
    if not frames:
        raise ValueError("No matching images")
    cols=min(len(frames), 4 if width<400 else 2)
    height=max(90,round(width*frames[0][1].height()/max(1,frames[0][1].width())))
    height=min(height,width)
    canvas=g.QImage(cols*(width+4),((len(frames)+cols-1)//cols)*(height+40),g.QImage.Format_RGB32)
    canvas.fill(g.QColor("#202124"))
    pen=g.QPainter(canvas)
    try:
        pen.setPen(g.QColor("#f0f0f0"))
        pen.setFont(g.QFont("Segoe UI",10))
        for i,(label,img) in enumerate(frames):
            x,y=i%cols*(width+4),i//cols*(height+40)
            scaled=img.scaled(width,height,c.Qt.KeepAspectRatio,c.Qt.SmoothTransformation)
            pen.drawText(x+6,y+23,str(label)[:width//8])
            pen.drawImage(x+(width-scaled.width())//2,y+34,scaled)
    finally:
        pen.end()
    out=Path(tempfile.gettempdir())/"mcp_socket_substance"/("sheet_"+uuid.uuid4().hex+".png")
    out.parent.mkdir(exist_ok=True,parents=True)
    if not canvas.save(str(out)):
        raise RuntimeError("Failed to write sheet")
    return str(out)


def previews(p):
    from PySide6 import QtWidgets as w, QtGui as g
    view=next((x for x in w.QApplication.allWidgets() if x.objectName()=="resources" and x.isVisible()),None)
    if view is None:
        raise RuntimeError("Show Assets panel first")
    rows=[]
    model=view.model()
    for i in range(max(0,p.get("offset",0)),model.rowCount()):
        ix=model.index(i,0)
        name=str(ix.data())
        if p.get("query","").casefold() not in name.casefold():
            continue
        icon=ix.data(1)
        if isinstance(icon,g.QIcon) and not icon.isNull():
            rows.append((name,icon.pixmap(180,180).toImage()))
        if len(rows)>=min(24,p.get("limit",12)):
            break
    return dict(filepath=sheet(rows,180),names=[n for n,_ in rows],scope="current Assets list")


def capture(action,p,server):
    from PySide6 import QtGui as g, QtCore as c, QtWidgets as w
    import substance_painter.layerstack as l
    import substance_painter.display as d
    stack=a._stack(p)
    before=state()
    selected=l.get_selected_nodes(stack)
    part=l.get_selection_type(selected[0]) if len(selected)==1 and isinstance(selected[0],l.LayerNode) else None
    original=d.get_environment_resource()
    variants=action=="compare_variants"
    rows=p["uids"] if variants else p["views"]
    if not 1<=len(rows)<=8 or not 100<=p.get("wait_ms",750)<=3000:
        raise ValueError("Use 1-8 frames and wait_ms between 100 and 3000")
    targets=[]
    if variants:
        nodes=fx.layers(stack)
        targets=[a._lookup(nodes,uid) for uid in rows]
        if len(set(rows))!=len(rows) or not set(rows).issubset(a._ids(a._siblings(l,targets[0]))):
            raise ValueError("Choose distinct siblings")
    flags=[n.is_visible() for n in targets]
    frames=[]
    paths=[]
    try:
        for i,row in enumerate(rows):
            if variants:
                for j,n in enumerate(targets):
                    n.set_visible(j==i)
                label=targets[i].get_name()
            else:
                if set(row)-{"label","camera","lighting","view"}:
                    raise ValueError("Use label, camera, lighting or view")
                if "camera" in row:
                    camera({k:before[k] for k in ("position","rotation","fov")})
                    camera(row["camera"])
                if "lighting" in row:
                    lighting(row["lighting"])
                if "view" in row:
                    display(row["view"])
                label=row.get("label",str(i+1))
            end=time.monotonic()+p.get("wait_ms",750)/1000
            while time.monotonic()<end:
                w.QApplication.processEvents(c.QEventLoop.ExcludeUserInputEvents,15)
                time.sleep(.01)
            path=server._h_get_screenshot({"mode":"viewport","max_size":1100})["filepath"]
            img=g.QImage(path)
            if img.isNull():
                raise RuntimeError("No rendered frame")
            paths.append(path)
            frames.append((label,img))
    finally:
        for n,flag in zip(targets,flags):
            n.set_visible(flag)
        if not variants:
            if any("camera" in row for row in rows):
                camera({k:before[k] for k in ("position","rotation","fov")})
                if before["projection"]=="Orthographic":
                    d.Camera.get_default_camera().orthographic_height=before["orthographic_height"]
            if any("lighting" in row for row in rows):
                if original and original!=d.get_environment_resource():
                    d.set_environment_resource(original)
                lighting({k:v for k,v in (("rotation",before["angle"]),("exposure",before["exposure"])) if v is not None})
            if any("view" in row for row in rows):
                l.set_selected_nodes(selected)
                if part is not None:
                    l.set_selection_type(selected[0],part)
                if before["index"] is not None:
                    _switch(_controls()[0],before["index"])
    return dict(filepath=sheet(frames),frames=paths)

