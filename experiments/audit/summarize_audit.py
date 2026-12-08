import json, sys
raw = open(sys.argv[1]).read()
try:
    d = json.loads(raw)
except Exception:
    print(raw[:1500]); raise SystemExit(1)
r = d.get('research', {})
print('error', d.get('error'), '| fixes', r.get('fixes'))
f = r.get('fonts', {})
for k in ['system-13', 'system-17', 'UICTFontTextStyleBody', 'UICTFontTextStyleFootnote', 'UICTFontTextStyleTitle0']:
    v = f.get(k)
    if v: print('  font %-28s size %-4s lineHeight %.2f sample %.2f space %.3f' % (k, v['size'], v['lineHeight'], v['sampleWidth'], v['spaceWidth']))
s = r.get('screen', {})
print('  screen bounds', s.get('bounds'), 'native', s.get('nativeBounds'), 'corner', s.get('_displayCornerRadius'), 'model', s.get('device.model'), s.get('device.systemName'), s.get('device.systemVersion'))
print('  probe', json.dumps(r.get('probe'), sort_keys=True))
for w in r.get('windows', []):
    print('  ', w['class'], w['bounds'], 'safe', w['safeAreaInsets'], 'margins', w['layoutMargins'])
    print('     traits', w['traits'][w['traits'].find(';')+2:w['traits'].find('UserInterfaceLayoutDirection')])
    for c in w['controllers'][:4]: print('     VC', c['class'][-34:], 'sysMin', c['systemMinimumLayoutMargins'], 'safe', c['viewSafeArea'], c['viewFrame'])
    for sl in w['sliders']: print('     slider value', sl['value'], 'behavioral', sl['behavioralStyle'])
    for sc in w['scrollViews'][:1]: print('     scroll', sc['class'], sc['frame'], 'margins', sc['layoutMargins'])
for w in r.get('nsWindows', []): print('  NS', w['class'], w['frame'])
