"""Write a KiCad project (.kicad_pro, .kicad_sch, .kicad_pcb) from Sunday's own board model. Standard library only.

Sunday writes every symbol and footprint itself, from the pin contracts, its land-pattern data and its part sheets.
Nothing is copied from the KiCad, Espressif or Seeed libraries. The files use the KiCad 9 formats (schematic version
20250114, board version 20241229), which KiCad 9 and 10 open. Identifiers are stable UUIDs made from the project name
and each item's key, so the same plan writes the same files.

Conventions, as KiCad reads them. Symbol libraries use y up; a schematic uses y down, so a symbol pin at (px, py) sits
at (X + px, Y - py) on the sheet. A board uses millimetres with y down. Every footprint is placed unturned, so pad
positions and sizes are written as they are. Nets come from local labels on one sheet, so a net named GND is "/GND" on
the board. A pin the plan leaves unused gets a no-connect flag, and its pad gets KiCad's own name for that net,
"unconnected-(REF-PIN-PadN)", so the board matches the schematic.
"""
from __future__ import annotations

import json
import re
import uuid

SCH_VERSION, PCB_VERSION, GENERATOR_VERSION = 20250114, 20241229, "9.0"
GRID = 2.54
LAYER_TABLE = [(0, "F.Cu", "signal"), (2, "B.Cu", "signal"), (9, "F.Adhes", "user", "F.Adhesive"),
               (11, "B.Adhes", "user", "B.Adhesive"), (13, "F.Paste", "user"), (15, "B.Paste", "user"),
               (5, "F.SilkS", "user", "F.Silkscreen"), (7, "B.SilkS", "user", "B.Silkscreen"), (1, "F.Mask", "user"),
               (3, "B.Mask", "user"), (17, "Dwgs.User", "user", "User.Drawings"), (19, "Cmts.User", "user", "User.Comments"),
               (21, "Eco1.User", "user", "User.Eco1"), (23, "Eco2.User", "user", "User.Eco2"), (25, "Edge.Cuts", "user"),
               (27, "Margin", "user"), (31, "F.CrtYd", "user", "F.Courtyard"), (29, "B.CrtYd", "user", "B.Courtyard"),
               (35, "F.Fab", "user"), (33, "B.Fab", "user")]


def q(text):
    """A KiCad quoted string."""
    return json.dumps(str(text), ensure_ascii=False)


def n(value):
    """A number as KiCad writes it: up to four decimals, no trailing zeros."""
    text = f"{round(float(value), 4):.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


class Ids:
    def __init__(self, project):
        self.project = project

    def __call__(self, *key):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, "sunday-board/" + self.project + "/" + "/".join(map(str, key))))


def net_name(name):
    return "/" + name


def escape_netname(text):
    """KiCad's escaping for a pin name inside a generated net name (only what Sunday's pin names can contain)."""
    return text.replace("{", "{brace}").replace("/", "{slash}").replace("\n", "{return}").replace("\r", "{return}")


def unconnected_name(ref, pin_name, number):
    """KiCad's name for the net of a pin flagged no-connect, as eeschema makes it for an annotated, one-unit symbol."""
    if pin_name and pin_name != number:
        return f"unconnected-({ref}-{escape_netname(pin_name)}-Pad{escape_netname(number)})"
    return f"unconnected-({ref}-Pad{escape_netname(number)})"


# ---- project file

def project(name, rules, classes):
    """rules: design rules in mm. classes: [{name, track_width, clearance, nets}]."""
    default = next(c for c in classes if c["name"] == "Default")
    data = {
        "board": {"design_settings": {
            "defaults": {"board_outline_line_width": 0.05, "copper_line_width": 0.2, "courtyard_line_width": 0.05,
                         "fab_line_width": 0.1, "silk_line_width": 0.12},
            "drc_exclusions": [], "meta": {"version": 2},
            "rule_severities": {"clearance": "error", "copper_edge_clearance": "error", "courtyards_overlap": "error",
                                "hole_clearance": "error", "invalid_outline": "error", "items_not_allowed": "error",
                                "shorting_items": "error", "track_width": "error", "tracks_crossing": "error",
                                "unconnected_items": "error", "annular_width": "error", "drill_out_of_range": "error",
                                "via_dangling": "warning", "track_dangling": "warning", "missing_courtyard": "ignore",
                                "lib_footprint_issues": "warning", "lib_footprint_mismatch": "warning"},
            "rules": {"max_error": 0.005, "min_clearance": rules["min_clearance"], "min_connection": 0.0,
                      "min_copper_edge_clearance": rules["min_copper_edge_clearance"],
                      "min_hole_clearance": rules["min_hole_clearance"], "min_hole_to_hole": rules["min_hole_to_hole"],
                      "min_through_hole_diameter": rules["min_through_hole_diameter"],
                      "min_track_width": rules["min_track_width"], "min_via_annular_width": rules["min_via_annular_width"],
                      "min_via_diameter": rules["min_via_diameter"], "min_microvia_diameter": 0.2,
                      "min_microvia_drill": 0.1, "min_silk_clearance": 0.0, "min_text_height": 0.8,
                      "min_text_thickness": 0.08, "solder_mask_to_copper_clearance": 0.0,
                      "use_height_for_length_calcs": True},
            "track_widths": [0.0] + sorted({c["track_width"] for c in classes}),
            "via_dimensions": [{"diameter": 0.0, "drill": 0.0},
                               {"diameter": rules["via_diameter"], "drill": rules["via_drill"]}]}},
        "boards": [], "libraries": {"pinned_footprint_libs": [], "pinned_symbol_libs": []},
        "meta": {"filename": f"{name}.kicad_pro", "version": 3},
        "net_settings": {
            "classes": [{"name": c["name"], "clearance": c["clearance"], "track_width": c["track_width"],
                         "via_diameter": rules["via_diameter"], "via_drill": rules["via_drill"],
                         "microvia_diameter": 0.3, "microvia_drill": 0.1, "diff_pair_gap": 0.25,
                         "diff_pair_via_gap": 0.25, "diff_pair_width": 0.2, "line_style": 0, "wire_width": 6,
                         "bus_width": 12, "pcb_color": "rgba(0, 0, 0, 0.000)",
                         "schematic_color": "rgba(0, 0, 0, 0.000)",
                         "priority": 2147483647 if c["name"] == "Default" else i}
                        for i, c in enumerate(classes)],
            "meta": {"version": 4}, "net_colors": None, "netclass_assignments": None,
            "netclass_patterns": [{"netclass": c["name"], "pattern": net_name(net)}
                                  for c in classes if c is not default for net in c["nets"]]},
        "pcbnew": {"last_paths": {}, "page_layout_descr_file": ""},
        "schematic": {"legacy_lib_dir": "", "legacy_lib_list": []},
        "sheets": [], "text_variables": {}}
    return json.dumps(data, indent=2) + "\n"


# ---- schematic

def _effects(size=1.27, hide=False, justify=""):
    return (f"(effects (font (size {n(size)} {n(size)}))" + (f" (justify {justify})" if justify else "")
            + (" (hide yes)" if hide else "") + ")")


def symbol_layout(symbol):
    """Pin connection points in the library frame (y up) and the body box, for a box symbol with pins on two sides."""
    pins = symbol["pins"]
    left = pins[:(len(pins) + 1) // 2]
    right = pins[len(left):]
    rows = max(len(left), len(right), 1)
    top = (rows - 1) // 2
    longest = max([len(p["name"]) for p in pins] + [2])
    half = GRID * max(2, -(-(longest * 0.8 + 1.5) // GRID))
    spots = {}
    for k, pin in enumerate(left):
        spots[pin["number"]] = (-half - GRID, (top - k) * GRID, 0)
    for k, pin in enumerate(right):
        spots[pin["number"]] = (half + GRID, (top - k) * GRID, 180)
    box = (-half, (top + 1) * GRID, half, (top - rows) * GRID)
    return spots, box


def _lib_symbol(symbol):
    spots, (x0, y0, x1, y1) = symbol_layout(symbol)
    name = symbol["name"]
    pins = "".join(
        f"(pin {p['type']} line (at {n(spots[p['number']][0])} {n(spots[p['number']][1])} {spots[p['number']][2]}) "
        f"(length {n(GRID)}) (name {q(p['name'])} {_effects()}) (number {q(p['number'])} {_effects()}))"
        for p in symbol["pins"])
    hide_names = " (hide yes)" if symbol.get("hide_pin_names") else ""
    return (f"(symbol {q('Sunday:' + name)} (pin_names (offset 1.016){hide_names}) (exclude_from_sim no) "
            f"(in_bom yes) (on_board yes)"
            f"(property \"Reference\" {q(symbol['prefix'])} (at 0 {n(y0 + 1.27)} 0) {_effects()})"
            f"(property \"Value\" {q(name)} (at 0 {n(y1 - 1.27)} 0) {_effects()})"
            f"(property \"Footprint\" \"\" (at 0 0 0) {_effects(hide=True)})"
            f"(property \"Datasheet\" \"\" (at 0 0 0) {_effects(hide=True)})"
            f"(property \"Description\" {q(symbol.get('description', ''))} (at 0 0 0) {_effects(hide=True)})"
            f"(symbol {q(name + '_0_1')} (rectangle (start {n(x0)} {n(y0)}) (end {n(x1)} {n(y1)}) "
            f"(stroke (width 0.254) (type default)) (fill (type background))))"
            f"(symbol {q(name + '_1_1')} {pins}))")


PWR_FLAG = ("(symbol \"Sunday:PWR_FLAG\" (power) (pin_numbers (hide yes)) (pin_names (offset 0) (hide yes)) "
            "(exclude_from_sim no) (in_bom yes) (on_board yes)"
            "(property \"Reference\" \"#FLG\" (at 0 1.905 0) " + _effects(hide=True) + ")"
            "(property \"Value\" \"PWR_FLAG\" (at 0 3.81 0) " + _effects() + ")"
            "(property \"Footprint\" \"\" (at 0 0 0) " + _effects(hide=True) + ")"
            "(property \"Datasheet\" \"\" (at 0 0 0) " + _effects(hide=True) + ")"
            "(property \"Description\" \"Marks a net as powered, for the electrical rules check\" (at 0 0 0) "
            + _effects(hide=True) + ")"
            "(symbol \"PWR_FLAG_0_0\" (pin power_out line (at 0 0 90) (length 0) (name \"pwr\" " + _effects() + ") "
            "(number \"1\" " + _effects() + ")))"
            "(symbol \"PWR_FLAG_0_1\" (polyline (pts (xy 0 0) (xy 0 1.27) (xy -1.016 1.905) (xy 0 2.54) (xy 1.016 1.905) "
            "(xy 0 1.27)) (stroke (width 0) (type default)) (fill (type none)))))")


def schematic(name, title, parts, flags, ids):
    """parts: [{ref, symbol, value, footprint, pins_used: {number: net}, at: (X, Y)}]. flags: [(net, (X, Y))].

    Returns the schematic text and the sheet position of every pin's connection point, for the checks."""
    root = ids("schematic")
    libs = {p["symbol"]["name"]: _lib_symbol(p["symbol"]) for p in parts}
    out = [f"(kicad_sch (version {SCH_VERSION}) (generator \"sunday\") (generator_version {q(GENERATOR_VERSION)}) "
           f"(uuid {q(root)}) (paper \"A3\") (title_block (title {q(title)}) (rev \"A\") (company \"Sunday\")) "
           f"(lib_symbols {''.join(libs[k] for k in sorted(libs))}" + (PWR_FLAG if flags else "") + ")"]
    pins_at = {}
    for part in parts:
        X, Y = part["at"]
        ref, symbol = part["ref"], part["symbol"]
        spots, (x0, y0, x1, y1) = symbol_layout(symbol)
        sid = ids("symbol", ref)
        out.append(
            f"(symbol (lib_id {q('Sunday:' + symbol['name'])}) (at {n(X)} {n(Y)} 0) (unit 1) (exclude_from_sim no) "
            f"(in_bom yes) (on_board yes) (dnp no) (uuid {q(sid)})"
            f"(property \"Reference\" {q(ref)} (at {n(X)} {n(Y - y0 - 1.27)} 0) {_effects()})"
            f"(property \"Value\" {q(part['value'])} (at {n(X)} {n(Y - y1 + 1.27)} 0) {_effects()})"
            f"(property \"Footprint\" {q('Sunday:' + part['footprint'])} (at {n(X)} {n(Y)} 0) {_effects(hide=True)})"
            f"(property \"Datasheet\" {q(part.get('datasheet', ''))} (at {n(X)} {n(Y)} 0) {_effects(hide=True)})"
            f"(property \"Description\" {q(part.get('description', ''))} (at {n(X)} {n(Y)} 0) {_effects(hide=True)})"
            + "".join(f"(pin {q(p['number'])} (uuid {q(ids('pin', ref, p['number']))}))" for p in symbol["pins"])
            + f"(instances (project {q(name)} (path {q('/' + root)} (reference {q(ref)}) (unit 1)))))")
        for pin in symbol["pins"]:
            px, py, angle = spots[pin["number"]]
            x, y = X + px, Y - py
            pins_at[(ref, pin["number"])] = (x, y)
            net = part["pins_used"].get(pin["number"])
            if net is None:
                out.append(f"(no_connect (at {n(x)} {n(y)}) (uuid {q(ids('nc', ref, pin['number']))}))")
                continue
            # A short wire out from the pin, and the net's label at its end.
            step = -GRID if angle == 0 else GRID
            out.append(f"(wire (pts (xy {n(x)} {n(y)}) (xy {n(x + step)} {n(y)})) (stroke (width 0) (type default)) "
                       f"(uuid {q(ids('wire', ref, pin['number']))}))")
            out.append(_label(net, x + step, y, 180 if angle == 0 else 0, ids("label", ref, pin["number"])))
    for k, (net, (X, Y)) in enumerate(flags, 1):
        fid = ids("flag", net)
        out.append(f"(symbol (lib_id \"Sunday:PWR_FLAG\") (at {n(X)} {n(Y)} 0) (unit 1) (exclude_from_sim no) "
                   f"(in_bom yes) (on_board yes) (dnp no) (uuid {q(fid)})"
                   f"(property \"Reference\" \"#FLG{k:03d}\" (at {n(X)} {n(Y - 1.905)} 0) {_effects(hide=True)})"
                   f"(property \"Value\" \"PWR_FLAG\" (at {n(X)} {n(Y - 3.81)} 0) {_effects()})"
                   f"(property \"Footprint\" \"\" (at {n(X)} {n(Y)} 0) {_effects(hide=True)})"
                   f"(property \"Datasheet\" \"\" (at {n(X)} {n(Y)} 0) {_effects(hide=True)})"
                   f"(pin \"1\" (uuid {q(ids('flag-pin', net))}))"
                   f"(instances (project {q(name)} (path {q('/' + root)} (reference \"#FLG{k:03d}\") (unit 1)))))")
        out.append(f"(wire (pts (xy {n(X)} {n(Y)}) (xy {n(X + GRID * 2)} {n(Y)})) (stroke (width 0) (type default)) "
                   f"(uuid {q(ids('flag-wire', net))}))")
        out.append(_label(net, X + GRID * 2, Y, 0, ids("flag-label", net)))
    out.append("(sheet_instances (path \"/\" (page \"1\"))) (embedded_fonts no))")
    return "\n".join(out) + "\n", pins_at


def _label(net, x, y, angle, uid):
    justify = "left bottom" if angle == 0 else "right bottom"
    return f"(label {q(net)} (at {n(x)} {n(y)} {angle}) {_effects(justify=justify)} (uuid {q(uid)}))"


# ---- board

def _fp_line(a, b, layer, width, uid):
    return (f"(fp_line (start {n(a[0])} {n(a[1])}) (end {n(b[0])} {n(b[1])}) (stroke (width {n(width)}) (type solid)) "
            f"(layer {q(layer)}) (uuid {q(uid)}))")


def _rect_lines(rect, layer, width, ids, key):
    x0, y0, x1, y1 = rect
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return [_fp_line(corners[i], corners[(i + 1) % 4], layer, width, ids(key, layer, i)) for i in range(4)]


def footprint(fp, nets, ids, at=None, symbol_uuid=None):
    """One footprint. With at and nets it is the board's copy; without, the library's (no position or nets)."""
    ref = fp["ref"]
    head = [f"(footprint {q('Sunday:' + fp['name'])}", "(layer \"F.Cu\")", f"(uuid {q(ids('footprint', ref))})"]
    if at is not None:
        head.append(f"(at {n(at[0])} {n(at[1])})")
    head.append(f"(descr {q(fp.get('descr', ''))})")
    x0, y0, x1, y1 = fp["courtyard"]
    head.append(f"(property \"Reference\" {q(ref)} (at 0 {n(y0 - 0.8)} 0) (layer \"F.Fab\") (uuid {q(ids('ref', ref))}) "
                f"(effects (font (size 0.8 0.8) (thickness 0.12))))")
    head.append(f"(property \"Value\" {q(fp['value'])} (at 0 {n(y1 + 0.8)} 0) (layer \"F.Fab\") "
                f"(uuid {q(ids('value', ref))}) (effects (font (size 0.8 0.8) (thickness 0.12))))")
    head.append(f"(property \"Datasheet\" \"\" (at 0 0 0) (layer \"F.Fab\") (hide yes) (uuid {q(ids('datasheet', ref))}) "
                f"(effects (font (size 1 1) (thickness 0.15))))")
    head.append(f"(property \"Description\" {q(fp.get('descr', ''))} (at 0 0 0) (layer \"F.Fab\") (hide yes) "
                f"(uuid {q(ids('description', ref))}) (effects (font (size 1 1) (thickness 0.15))))")
    if symbol_uuid:
        head.append(f"(path {q('/' + symbol_uuid)})")
    attrs = {"smd": "(attr smd)", "through_hole": "(attr through_hole)",
             "board_only": "(attr board_only exclude_from_pos_files exclude_from_bom)"}
    head.append(attrs[fp["attr"]])
    head += _rect_lines(fp["courtyard"], "F.CrtYd", 0.05, ids, ("crtyd", ref))
    if fp.get("body"):
        head += _rect_lines(fp["body"], "F.Fab", 0.1, ids, ("fab", ref))
    for pad in fp["pads"]:
        (px, py), (w, h) = pad["at"], pad["size"]
        kind = pad["type"]
        if kind == "smd":
            layers = "\"F.Cu\" \"F.Mask\" \"F.Paste\""
        else:
            layers = "\"*.Cu\" \"*.Mask\"" if kind == "thru_hole" else "\"*.Cu\" \"*.Mask\""
        text = f"(pad {q(pad['number'])} {kind} {pad['shape']} (at {n(px)} {n(py)}) (size {n(w)} {n(h)})"
        if pad.get("drill"):
            text += f" (drill {n(pad['drill'])})"
        text += f" (layers {layers})"
        if nets is not None and pad.get("net"):
            number, name = nets[pad["net"]]
            text += f" (net {number} {q(name)})"
        if nets is not None and pad.get("pinfunction") is not None:
            text += f" (pinfunction {q(pad['pinfunction'])}) (pintype {q(pad['pintype'])})"
        text += f" (uuid {q(ids('pad', ref, pad['number'], pad['at'][0], pad['at'][1]))}))"
        head.append(text)
    head.append(")")
    return "\n".join(head)


def board(name, outline, placed, net_table, segments, vias, keepouts, thickness, ids):
    """placed: [(footprint, (x, y), symbol uuid or None)]. net_table: {key: (number, name)}, numbered from 1."""
    x0, y0, x1, y1 = outline
    layers = "".join(f"({row[0]} {q(row[1])} {row[2]}" + (f" {q(row[3])}" if len(row) > 3 else "") + ")"
                     for row in LAYER_TABLE)
    out = [f"(kicad_pcb (version {PCB_VERSION}) (generator \"sunday\") (generator_version {q(GENERATOR_VERSION)})",
           f"(general (thickness {n(thickness)}) (legacy_teardrops no))", "(paper \"A4\")", f"(layers {layers})",
           "(setup (pad_to_mask_clearance 0) (allow_soldermask_bridges_in_footprints no) (tenting front back) "
           "(pcbplotparams (layerselection 0x00000000_00000000_55555555_5755f5ff) "
           "(plot_on_all_layers_selection 0x00000000_00000000_00000000_00000000) (disableapertmacros no) "
           "(usegerberextensions no) (usegerberattributes yes) (usegerberadvancedattributes yes) "
           "(creategerberjobfile yes) (dashed_line_dash_ratio 12.000000) (dashed_line_gap_ratio 3.000000) "
           "(svgprecision 4) (plotframeref no) (mode 1) (useauxorigin no) (hpglpennumber 1) (hpglpenspeed 20) "
           "(hpglpendiameter 15.000000) (pdf_front_fp_property_popups yes) (pdf_back_fp_property_popups yes) "
           "(pdf_metadata yes) (pdf_single_document no) (dxfpolygonmode yes) (dxfimperialunits yes) "
           "(dxfusepcbnewfont yes) (psnegative no) (psa4output no) (plot_black_and_white yes) (sketchpadsonfab no) "
           "(plotpadnumbers no) (hidednponfab no) (sketchdnponfab yes) (crossoutdnponfab yes) "
           "(subtractmaskfromsilk no) (outputformat 1) (mirror no) (drillshape 1) (scaleselection 1) "
           "(outputdirectory \"\")))", "(net 0 \"\")"]
    for number, label in sorted(net_table.values()):
        out.append(f"(net {number} {q(label)})")
    for fp, at, sym in placed:
        out.append(footprint(fp, net_table, ids, at, sym))
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    for i in range(4):
        a, b = corners[i], corners[(i + 1) % 4]
        out.append(f"(gr_line (start {n(a[0])} {n(a[1])}) (end {n(b[0])} {n(b[1])}) (stroke (width 0.05) (type default)) "
                   f"(layer \"Edge.Cuts\") (uuid {q(ids('edge', i))}))")
    for k, zone in enumerate(keepouts):
        zx0, zy0, zx1, zy1 = zone["rect"]
        pts = " ".join(f"(xy {n(x)} {n(y)})" for x, y in ((zx0, zy0), (zx1, zy0), (zx1, zy1), (zx0, zy1)))
        out.append(f"(zone (net 0) (net_name \"\") (layers \"F.Cu\" \"B.Cu\") (uuid {q(ids('keepout', k))}) "
                   f"(name {q(zone['name'])}) (hatch edge 0.5) (connect_pads (clearance 0)) (min_thickness 0.25) "
                   "(filled_areas_thickness no) (keepout (tracks not_allowed) (vias not_allowed) (pads allowed) "
                   "(copperpour not_allowed) (footprints allowed)) (fill (thermal_gap 0.5) (thermal_bridge_width 0.5)) "
                   f"(polygon (pts {pts})))")
    for k, seg in enumerate(segments):
        number = net_table[seg["net"]][0]
        out.append(f"(segment (start {n(seg['start'][0])} {n(seg['start'][1])}) (end {n(seg['end'][0])} {n(seg['end'][1])}) "
                   f"(width {n(seg['width'])}) (layer {q(seg['layer'])}) (net {number}) (uuid {q(ids('segment', k))}))")
    for k, via in enumerate(vias):
        number = net_table[via["net"]][0]
        out.append(f"(via (at {n(via['at'][0])} {n(via['at'][1])}) (size {n(via['diameter'])}) (drill {n(via['drill'])}) "
                   f"(layers \"F.Cu\" \"B.Cu\") (net {number}) (uuid {q(ids('via', k))}))")
    out.append("(embedded_fonts no))")
    return "\n".join(out) + "\n"


SAFE_NET = re.compile(r"[A-Za-z0-9_+.\-]{1,32}")
