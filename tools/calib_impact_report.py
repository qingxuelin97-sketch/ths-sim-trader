import json, glob, math, statistics as st, sys
rows=[]
for f in glob.glob(sys.argv[1]): rows+=json.load(open(f))
print('n rows',len(rows))
if not rows:
    sys.exit('no result rows yet')
meta=[r for r in rows if r['kind']=='meta']
fr=sorted({r['f'] for r in meta})
xs=[];ys=[]
print('Q/V    n   peak I/σ ± se     +10m    +30m    +60m   (60m/peak)   Y·√(Q/V)')
for f in fr:
    rr=[r for r in meta if r['f']==f]; pk=[r['peak'] for r in rr]
    se=st.pstdev(pk)/math.sqrt(len(pk)); mp=st.mean(pk)
    po=[st.mean(r['post'][i] for r in rr) for i in range(3)]
    print('%.3f %3d   %.3f ± %.3f   %.3f  %.3f  %.3f   %.2f   %.3f'%(f,len(rr),mp,se,po[0],po[1],po[2],po[2]/mp, 0.75*math.sqrt(f)))
    xs.append(math.log(f)); ys.append(math.log(max(1e-4,mp)))
n=len(xs)
if n < 2:
    sys.exit(0)
mx=sum(xs)/n; my=sum(ys)/n
slope=sum((x-mx)*(y-my) for x,y in zip(xs,ys))/sum((x-mx)**2 for x in xs)
print('log-log slope %.3f, implied Y %.2f'%(slope, math.exp(my-slope*mx)))
print('passive scenarios (mid change in σ units at +10s, +60s, +300s, +900s); size q/V')
for k in ('bid_best','bid_deep','bid_inside','cancel_best','spoof'):
    rr=[r for r in rows if r['kind']==k]
    if not rr: continue
    m=[st.mean(r['res'][i] for r in rr) for i in range(4)]
    se=[st.pstdev([r['res'][i] for r in rr])/math.sqrt(len(rr)) for i in range(4)]
    print('%-12s n=%d q/V=%.4f  '%(k,len(rr),st.mean(r['q_over_V'] for r in rr)), '  '.join('%+.3f±%.3f'%(a,b) for a,b in zip(m,se)))
