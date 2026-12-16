import sys, time, math, statistics as st, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from simcore.engine import SimEngine
from simcore import rules as R
from simcore.book import BUY, SELL
syms=sys.argv[1].split(','); days=int(sys.argv[2]); seed=int(sys.argv[3]) if len(sys.argv)>3 else 7
eng = SimEngine(state_file=None, load_state=False, symbols=syms, seed=seed)
depth={s:[] for s in syms}; spread={s:[] for s in syms}
rets={s:[] for s in syms}; rng_={s:[] for s in syms}; vols={s:[] for s in syms}; shares={s:[] for s in syms}
t0=time.time()
for d in range(days):
    t=R.T_0930
    while t < R.DAY_END:
        t+=60; eng.run_until(t)
        for s in syms:
            m=eng.markets[s]
            if m.phase=='CONTINUOUS' and m.book.best_bid() and m.book.best_ask():
                depth[s].append((m.book.depth_qty(BUY,5)+m.book.depth_qty(SELL,5))/200)
                spread[s].append(m.book.best_ask()-m.book.best_bid())
    for s in syms:
        m=eng.markets[s]; h=m.history[-1]; pc=m.history[-2]['close']
        rets[s].append(h['close']/pc-1); rng_[s].append((h['high']-h['low'])/pc); vols[s].append(m.volume/m.V); shares[s].append(m.participant_shares())
    if d<days-1: eng.next_day()
print('elapsed %.0fs for %d days'%(time.time()-t0,days))
for s in syms:
    m=eng.markets[s]
    sh={k:round(100*st.mean(x[k] for x in shares[s])) for k in 'RQIH'}
    print(m.spec.name,'σ_target %.2f%%'%(100*m.sigma),'ret_sd %.2f%%'%(100*(st.pstdev(rets[s]) if len(rets[s])>1 else abs(rets[s][0]))),
          'rets',[round(100*x,2) for x in rets[s]],'range %.2f%%'%(100*st.mean(rng_[s])),'vol×ADV %.2f'%st.mean(vols[s]),
          'top5(avg lots/side) %d'%st.median(depth[s]),'spread(ticks) med %d'%st.median(spread[s]),'shares',sh,'tgt',m.calib['shares_target'])
from collections import Counter
print('cases',Counter((c['owner_cls'],c['kind']) for c in eng.regulator.cases))
