"""Paired-branch experiments: metaorders (impact & decay) and passive-order scenarios."""
import sys, copy, math, json, time, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from simcore.engine import SimEngine
from simcore import rules as R
from simcore.book import BUY, SELL
sym=sys.argv[1]; seeds=[int(x) for x in sys.argv[2].split(',')]; out=sys.argv[3]
fracs=[0.005,0.02,0.06]
rows=[]
def lm(m): return math.log(m.mid_c())
for seed in seeds:
    eng = SimEngine(state_file=None, load_state=False, symbols=[sym], seed=seed, user_cash=5e9)
    m=eng.markets[sym]
    eng.run_until(R.T_0930+1800)
    snap = copy.deepcopy(eng)
    sig=m.sigma
    # --- metaorders
    for f in fracs:
        a = copy.deepcopy(snap); b = copy.deepcopy(snap); ma, mb = a.markets[sym], b.markets[sym]
        Q=int(mb.V*f)//100*100; dur=max(600.0, min(5400.0, f*mb.V/(0.15*mb.V/14400.0))); n=int(dur//20); child=max(100,(Q//n)//100*100)
        d0=lm(mb)-lm(ma); done=0; t=a.t
        while done<Q:
            t+=20; a.run_until(t); b.run_until(t)
            ask=mb.book.best_ask()
            if ask is None: continue
            q=min(child,Q-done)
            if b.place_order(sym,'BUY','LIMIT',ask/100.0,q)['ok']: done+=q
        peak=(lm(mb)-lm(ma)-d0)/sig; post=[]
        for w in (600,1800,3600):
            tt=min(R.T_1457-1,t+w); a.run_until(tt); b.run_until(tt); post.append((lm(mb)-lm(ma)-d0)/sig)
        rows.append({'seed':seed,'kind':'meta','f':f,'peak':peak,'post':post})
    # --- passive scenarios (size = 3% of ADV, below the "huge" threshold where possible)
    for kind in ('bid_best','bid_deep','bid_inside','cancel_best','spoof'):
        a = copy.deepcopy(snap); b = copy.deepcopy(snap); ma, mb = a.markets[sym], b.markets[sym]
        bid,ask=mb.book.best_bid(),mb.book.best_ask()
        q=int(mb.V*0.01)//100*100
        q=min(q, 900000, int(9e6/(bid/100.0))//100*100)
        d0=lm(mb)-lm(ma); t=a.t
        oid=None
        if kind=='bid_best': r=b.place_order(sym,'BUY','LIMIT',bid/100.0,q)
        elif kind=='bid_deep': r=b.place_order(sym,'BUY','LIMIT',max(mb.dn,bid-max(8,int(bid*0.004)))/100.0,q)
        elif kind=='bid_inside':
            px = bid+1 if ask-bid>1 else bid
            r=b.place_order(sym,'BUY','LIMIT',px/100.0,q)
        else:
            r=b.place_order(sym,'BUY','LIMIT',bid/100.0,q)
        oid=r['order']['oid'] if r.get('ok') else None
        res=[]
        marks=(10,60,300,900)
        for i,w in enumerate(marks):
            tt=t+w
            if kind in ('cancel_best','spoof') and oid and i==1:
                pass
            a.run_until(tt); b.run_until(tt)
            if kind=='cancel_best' and w==60 and oid: b.cancel_order(oid)
            if kind=='spoof' and w==10 and oid: b.cancel_order(oid)
            res.append((lm(mb)-lm(ma)-d0)/sig)
        rows.append({'seed':seed,'kind':kind,'q_over_V':q/mb.V,'res':res})
    print('seed',seed,'ok',flush=True)
json.dump(rows,open(out,'w'))
