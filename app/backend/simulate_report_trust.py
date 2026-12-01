"""Offline synthetic test cases, never written to the production report tables."""
import json
from datetime import datetime,timedelta,timezone
from report_trust import evaluate_report
from report_st_dbscan import st_dbscan

when=datetime(2026,12,1,9,0,tzinfo=timezone.utc)
def item(id,lat,lon,minute=0,token=None,gps=None):
    t=when+timedelta(minutes=minute)
    return {"id":id,"location":[lat,lon],"observedAt":t,"createdAt":t+timedelta(minutes=5),
        "reporterTokenHash":token,"gpsAccuracyM":gps,
        "reporterLocation":[lat,lon] if gps is not None else None}

def run():
    a=item("synthetic-a",37.501,127.049,token="sim-device-a",gps=12)
    b=item("synthetic-b",37.50105,127.04905,minute=2,token="sim-device-b",gps=15)
    c=item("synthetic-c",37.50109,127.04905,minute=3,token="sim-device-c",gps=10)
    cases=[
        ("isolated",item("synthetic-single",37.5,127.04)),
        ("corroborated",a),
        ("stale",item("synthetic-old",37.51,127.05)),
    ]
    cases[2][1]["createdAt"]+=timedelta(days=20)
    results=[]
    for name,r in cases:
        peers=[b,c] if name=="corroborated" else []
        result=evaluate_report(r,peers,provenance="simulation")
        results.append({"case":name,"score":result["score"],
           "recommendation":result["recommendation"],"components":result["components"],
           "source":"simulation_only","is_ground_truth":False})
    print(json.dumps({"dataset":"SIMULATED / NOT LIVE",
       "postgis_connected":False,"verified_real_cases":0,
       "st_dbscan_labels":st_dbscan([a,b,c]),"results":results},
       ensure_ascii=False,indent=2))
if __name__=="__main__": run()
