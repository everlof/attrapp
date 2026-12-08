"""Compare view trees from the visualInspect command: how many views of each run sit where the reference has them.

usage: compare_trees.py [-v] REFERENCE.json RUN.json NAME [RUN.json NAME ...]

Each file is the JSON that `attrapp command LABEL '{"operation":"visualInspect","capture":false}'` prints,
or the Simulator reference's equivalent. Views are paired by class and order within the class, private
class names with their `$hex` suffix removed, and a frame matches within a third of a point.
"""
import json, sys, collections
def flat(tree):
    out=[]
    def walk(t):
        if not isinstance(t, dict) or 'class' not in t: return
        out.append(t)
        for c in t.get('children',[]): walk(c)
    walk(tree)
    return out
def vis(p):
    d=json.load(open(p)); v=d['visual']
    return v[0] if isinstance(v,list) else v
def norm(c):
    import re
    return re.sub(r'\$[0-9a-f]+', '$', c)
def groups(views):
    g=collections.defaultdict(list)
    for t in views: g[norm(t['class'])].append(t)
    return g
REF=[a for a in sys.argv[1:] if a!="-v"][0]
ref=groups(flat(vis(REF)["tree"]))
verbose = '-v' in sys.argv
args=[a for a in sys.argv[1:] if a!="-v"][1:]
for p,name in zip(args[0::2], args[1::2]):
    cur=groups(flat(vis(p)['tree']))
    paired=exact=xw=0; bad=collections.Counter(); examples=[]
    for cls, rv in ref.items():
        cv=cur.get(cls)
        if not cv or len(cv)!=len(rv): continue
        for a,b in zip(rv,cv):
            if a['frame'][2] <= 0 or a['frame'][3] <= 0: continue
            paired+=1
            ok=all(abs(x-y)<0.34 for x,y in zip(a['frame'], b['frame']))
            exact+=ok
            xok=abs(a['frame'][0]-b['frame'][0])<0.34 and abs(a['frame'][2]-b['frame'][2])<0.34
            xw+=xok
            if not ok:
                bad[cls]+=1
                if len(examples)<14: examples.append((cls[-44:], [round(v,2) for v in a['frame']], [round(v,2) for v in b['frame']]))
    total_ref=sum(len(v) for v in ref.values())
    print('%-20s sim views %d, paired by class+order %d: frame within 1/3 pt %d (%.0f%%); x and width match %d (%.0f%%)' % (name, total_ref, paired, exact, 100*exact/max(1,paired), xw, 100*xw/max(1,paired)))
    if verbose:
        for e in examples: print('      ', e)
