"""Train Isolation Forest only on available real opt-in pseudonymous reports."""
from collections import defaultdict
from datetime import timedelta
from report_trust import distance_m
from report_trust_config import SETTINGS

def behavior_anomaly_scores(rows, minimum=None):
    """Return {report_id: normality_0_to_100}; insufficient real data => {}.
    Rows: (id, token_hash, latitude, longitude, created_at).
    A browser token is self-asserted and NOT an authenticated identity.
    """
    minimum=SETTINGS.min_anomaly_samples if minimum is None else minimum
    if len(rows)<minimum:
        return {}
    try:
        import numpy as np
        from sklearn.ensemble import IsolationForest
    except ImportError:
        return {}
    by_token=defaultdict(list)
    for rid,token,lat,lng,created in rows:
        if not token or lat is None or lng is None or created is None:
            continue
        by_token[token].append((str(rid),(float(lat),float(lng)),created))
    vectors=[]
    ids=[]
    for token,events in by_token.items():
        events.sort(key=lambda e:e[2])
        prior=[]
        for rid,loc,t in events:
            one_day=[entry for entry in prior if 0<=(t-entry[2]).total_seconds()<=86400]
            last_ten=[entry for entry in one_day if (t-entry[2]).total_seconds()<=600]
            duplicate=sum(distance_m(loc,previous[1])<=30 for previous in last_ten)
            max_speed=0.
            if prior:
                previous=prior[-1]
                elapsed=(t-previous[2]).total_seconds()
                if elapsed>0:
                    max_speed=min(500.,distance_m(loc,previous[1])/elapsed*3.6)
            vectors.append([1+len(one_day),duplicate,max_speed])
            ids.append(rid)
            prior.append((rid,loc,t))
    if len(vectors)<minimum: return {}
    x=np.asarray(vectors,dtype=float)
    if not np.isfinite(x).all(): return {}
    model=IsolationForest(n_estimators=100,random_state=42,contamination="auto")
    model.fit(x)
    margins=model.decision_function(x)
    # Decision margins are model outputs; 0-100 is a display normality scale,
    # NOT a calibrated probability of honesty.
    return {rid:max(0.,min(100.,50.+float(margin)*150.))
            for rid,margin in zip(ids,margins)}
