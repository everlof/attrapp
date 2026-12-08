"""Print the part of a visualInspect tree that a modal presentation consists of."""
import json, re, sys
def load(path):
    d = json.load(open(path))
    v = d.get("visual", d)
    return v if isinstance(v, list) else [v]
def show(node, depth, inside):
    if not isinstance(node, dict) or "class" not in node: return
    cls = re.sub(r"\$[0-9a-f]+", "$", node["class"])
    modal = re.search(r"Dimm|Sheet|Shadow|Grabber|Transition|Presentation|Rim|Alert|Popover|Clipping", cls)
    if depth <= 2 or modal or inside:
        layer = node.get("layer") or {}
        facts = {k: layer[k] for k in ("opacity", "backgroundColor", "cornerRadius", "cornerCurve", "maskedCorners", "shadowOpacity", "shadowRadius", "borderWidth", "masksToBounds") if k in layer and layer[k] not in (0, None, False, "circular", [])}
        frame = [round(v, 1) for v in node.get("frame", [])]
        print("  " * depth + cls[-46:], frame, json.dumps(facts) if facts else "", "(hidden)" if node.get("hidden") else "")
    for child in node.get("children", []):
        show(child, depth + 1, inside - 1 if inside else (1 if modal and "Hosting" not in cls else 0))
for window in load(sys.argv[1]):
    print("window:", window.get("class") or "", window.get("windowClass") or "")
    show(window.get("tree", window), 0, 0)
