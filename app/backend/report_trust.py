"""Advisory report-quality scoring. Scores are NOT truth probabilities or automatic moderation."""
from datetime import datetime, timezone
from math import asin, cos, radians, sin, sqrt, exp
from statistics import median
from report_trust_config import SETTINGS

def distance_m(a, b):
    lat1,lon1=map(radians,a);lat2,lon2=map(radians,b)
    h=sin((lat2-lat1)/2)**2+cos(lat1)*cos(lat2)*sin((lon2-lon1)/2)**2
    return 12742000*asin(min(1,sqrt(max(0,h))))

def clamp(x):
    return max(0.,min(100.,float(x)))

def recommendation(score, settings=SETTINGS):
    if score >= settings.approve_threshold: return "approve_recommended"
    if score >= settings.review_threshold: return "additional_review"
    return "priority_review"

def evaluate_report(report, neighbors=(), history=(), behavior=(), settings=SETTINGS, provenance="production"):
    """Data mapping: id,location,observedAt,createdAt,gpsAccuracyM,reporterLocation,reporterTokenHash.
    Neighbors are prefiltered in PostGIS; ST-DBSCAN expands in space AND time.
    Unknown measurements score neutrally, not as evidence of misconduct.
    """
    reasons={}
    loc=report.get("location")
    valid=bool(loc and len(loc)==2 and -90<=loc[0]<=90 and -180<=loc[1]<=180 and loc != [0,0] and loc != (0,0))
    gps=report.get("gpsAccuracyM")
    origin=report.get("reporterLocation")
    if not valid:
        location=0; reasons["location"]="신고 좌표 유효성 실패; 관리자 확인 필요"
    elif gps is None or origin is None:
        location=60; reasons["location"]="GPS 정확도 또는 신고 당시 위치 미제공(중립적 제한 평가)"
    else:
        d=distance_m(loc,origin)
        accuracy=100 if gps<=15 else 80 if gps<=50 else 60 if gps<=100 else 35
        proximity=100 if d<=30 else 80 if d<=100 else 55 if d<=500 else 25
        location=clamp(.5*accuracy+.5*proximity)
        reasons["location"]=f"GPS 정확도 {gps:.0f}m, 신고 지점까지 {d:.0f}m"
    t=report.get("observedAt"); token=report.get("reporterTokenHash")
    matches=[]
    for n in neighbors:
        if n.get("id")==report.get("id") or not n.get("location") or not n.get("observedAt") or not t: continue
        if abs((n["observedAt"]-t).total_seconds())<=settings.nearby_window_seconds and distance_m(loc,n["location"])<=settings.nearby_radius_m:
            matches.append(n)
    # ST-DBSCAN: temporal + spatial neighbor graph. The target point is a core
    # only with >= min_spatiotemporal_points including itself; matches with distinct
    # self-asserted tokens are corroborating signals, NOT verified independent users.
    unique={n.get("reporterTokenHash") for n in matches if n.get("reporterTokenHash") and n.get("reporterTokenHash")!=token}
    # ST-DBSCAN applies a joint spatial AND temporal neighborhood.
    # PostGIS performs the indexed candidate prefilter, then the clustering below
    # expands dense neighborhoods. Identity tokens are self-asserted, not verified.
    from report_st_dbscan import st_dbscan
    cluster_points=[report]+matches
    labels=st_dbscan(cluster_points,settings.nearby_radius_m,
                     settings.nearby_window_seconds,settings.min_spatiotemporal_points)
    cluster_size=sum(label==labels[0] for label in labels) if labels[0]>=0 else 1
    if cluster_size<settings.min_spatiotemporal_points:
        cross=50;reasons["spatiotemporal"]="30m·10분 내 ST-DBSCAN 군집 미형성; 단독 신고는 허위 근거가 아님"
    elif not unique or not token:
        cross=50;reasons["spatiotemporal"]=f"ST-DBSCAN 군집 {cluster_size}건, 독립 신고자 확인 불가(중립)"
    else:
        cross=clamp(65+min(3,len(unique))*10)
        reasons["spatiotemporal"]=f"ST-DBSCAN 군집 {cluster_size}건, 서로 다른 가명 브라우저 식별자 {len(unique)}개(실제 독립 사용자 인증 아님)"
    if not token:
        hist=50;reasons["history"]="익명 신고: 이력 연결 불가(중립)"
    else:
        valid_decisions=[h for h in history if h in ("verified","rejected")]
        if not valid_decisions:
            hist=50;reasons["history"]="확정된 이전 신고 이력 없음(베이지안 중립 사전분포)"
        else:
            # Beta(2,2) prior; do not treat rejected labels as proven falsehood.
            yes=sum(x=="verified" for x in valid_decisions)
            posterior=(yes+2)/(len(valid_decisions)+4)
            hist=clamp(posterior*100)
            reasons["history"]=f"베타-이항 사후평균(승인 {yes}, 반려 {len(valid_decisions)-yes}); 반려=허위 확정 아님"
    # IsolationForest can only be fitted when there is enough observed behavior.
    # Otherwise, keep a neutral score rather than manufacturing anomalies.
    anomaly=50
    if report.get("anomalyScore") is not None:
        anomaly=clamp(report["anomalyScore"])
        reasons["anomaly"]="실제 익명화된 신고 행동 표본 기반 Isolation Forest 정상도(확률 아님)"
    elif len(behavior)>=settings.min_anomaly_samples:
        try:
            from sklearn.ensemble import IsolationForest
            import numpy as np
            def vector(v): return [float(v.get(k,0)) for k in ("reports24h","duplicateCount","maxSpeedKmh")]
            X=np.asarray([vector(b) for b in behavior],dtype=float)
            target=np.asarray([vector(report.get("behavior",{}))],dtype=float)
            model=IsolationForest(n_estimators=100,contamination="auto",random_state=42)
            model.fit(X)
            raw=float(model.decision_function(target)[0])
            anomaly=clamp(50+raw*150)
            reasons["anomaly"]="실제 행동 표본 기반 Isolation Forest 정상도(예측 점수, 확률 아님)"
        except (ImportError,ValueError,TypeError):
            reasons["anomaly"]="이상치 모델 사용 불가; 중립 점수"
    else:
        reasons["anomaly"]=f"Isolation Forest 학습 표본 부족({len(behavior)}/{settings.min_anomaly_samples}); 중립 점수"
    created=report.get("createdAt")
    if t is None or created is None:
        timely=50;reasons["timeliness"]="목격·등록 시각 확인 불가(중립)"
    else:
        delay=(created-t).total_seconds()
        if delay < -300:
            timely=50;reasons["timeliness"]="목격 시각이 등록보다 미래임: 시계 오차·입력 오류 확인 필요"
        elif delay <= 3600: timely=100;reasons["timeliness"]="목격 후 1시간 이내 등록"
        elif delay <= 86400: timely=80;reasons["timeliness"]="목격 후 24시간 이내 등록"
        else: timely=50;reasons["timeliness"]="오래된 신고: 사실 여부의 근거가 아니므로 중립 평가"
    components={"location":location,"spatiotemporal":cross,"history":hist,"anomaly":anomaly,"timeliness":timely}
    score=round(sum(components[k]*settings.weights[k] for k in settings.weights),2)
    return {"score":score,"recommendation":recommendation(score,settings),
        "components":components,"reasons":reasons,"methodVersion":settings.version,
        "provenance":provenance,"advisoryOnly":True}
