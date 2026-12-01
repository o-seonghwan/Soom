"""PostGIS backed advisory assessment repository; isolated from the routing risk tables."""
import hashlib
from collections import Counter
from datetime import datetime, timedelta, timezone
from psycopg.types.json import Jsonb
from db import get_connection
from report_trust import evaluate_report, distance_m
from report_trust_config import SETTINGS
from report_behavior import behavior_anomaly_scores

def token_digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest() if token else None

def store_evidence(cur, report_id, report):
    point = report.reporterLocation
    cur.execute(
        """INSERT INTO public.report_evidence
           (report_id,gps_accuracy_m,reporter_location,reporter_token_hash)
           VALUES (%s,%s,CASE WHEN %s::float8 IS NULL THEN NULL
                  ELSE ST_SetSRID(ST_MakePoint(%s,%s),4326) END,%s)
           ON CONFLICT (report_id) DO NOTHING""",
        (report_id, report.gpsAccuracyM,
         point[0] if point else None, point[1] if point else None,
         point[0] if point else None, token_digest(report.reporterToken)),
    )

def _get_context(cur, report_ids):
    # Real production reports only; never mix in synthetic/test records.
    cur.execute("""
        SELECT r.id, r.report_type, ST_Y(r.location), ST_X(r.location),
               r.observed_at,r.created_at,r.status,
               e.gps_accuracy_m,ST_Y(e.reporter_location),
               ST_X(e.reporter_location),e.reporter_token_hash
        FROM public.reports r LEFT JOIN public.report_evidence e ON e.report_id=r.id
        WHERE r.id = ANY(%s::uuid[])
    """, (report_ids,))
    base={}
    for row in cur.fetchall():
        rid,kind,lat,lng,observed,created,status,gps,olat,olng,token=row
        base[str(rid)]={
            "id":str(rid),"type":kind,"location":[lat,lng],
            "observedAt":observed,"createdAt":created,"status":status,
            "gpsAccuracyM":gps,
            "reporterLocation":[olat,olng] if olat is not None else None,
            "reporterTokenHash":token,
        }
    # PostGIS indexed geography radius + SQL temporal window, not the routing DBSCAN CSV.
    cur.execute("""
      SELECT a.id,b.id
      FROM public.reports a
      JOIN public.reports b ON a.id<>b.id
       AND a.id=ANY(%s::uuid[])
       AND b.observed_at BETWEEN
           a.observed_at - (%s * INTERVAL '1 second')
           AND a.observed_at + (%s * INTERVAL '1 second')
       AND ST_DWithin(a.location::geography,b.location::geography,%s)
    """, (report_ids,SETTINGS.nearby_window_seconds,
          SETTINGS.nearby_window_seconds,SETTINGS.nearby_radius_m))
    edges={}
    peer_ids=set()
    for aid,bid in cur.fetchall():
        a,b=str(aid),str(bid)
        edges.setdefault(a,[]).append(b)
        peer_ids.add(str(bid))
    missing=list(peer_ids-{str(value) for value in report_ids})
    if missing:
        cur.execute("""
          SELECT r.id,ST_Y(r.location),ST_X(r.location),r.observed_at,
                 e.reporter_token_hash
          FROM public.reports r LEFT JOIN public.report_evidence e ON e.report_id=r.id
          WHERE r.id=ANY(%s::uuid[])
        """,(missing,))
        for rid,lat,lng,observed,token in cur.fetchall():
            base[str(rid)]={"id":str(rid),"location":[lat,lng],
               "observedAt":observed,"reporterTokenHash":token}
    # Historical administrator reviews are NOT independently verified ground truth.
    tokens={r.get("reporterTokenHash") for r in base.values() if r.get("reporterTokenHash")}
    histories={}
    if tokens:
        cur.execute("""
          SELECT e.reporter_token_hash, r.status
          FROM public.report_evidence e
          JOIN public.reports r ON r.id=e.report_id
          WHERE e.reporter_token_hash=ANY(%s)
            AND r.status IN ('verified','rejected')
        """,(list(tokens),))
        for token,status in cur.fetchall():
            histories.setdefault(token,[]).append(status)
    return base,edges,histories

def assess_admin_reports(reports):
    if not reports: return reports
    ids=[r["id"] for r in reports]
    with get_connection() as conn:
      with conn.cursor() as cur:
        base,edges,histories=_get_context(cur,ids)
        # Train only from real submitted opt-in browser histories. One fit per request.
        # This is bounded to prevent untrusted report traffic from causing an OOM.
        cur.execute("""
          SELECT r.id,e.reporter_token_hash,ST_Y(r.location),ST_X(r.location),r.created_at
          FROM public.reports r JOIN public.report_evidence e ON e.report_id=r.id
          WHERE e.reporter_token_hash IS NOT NULL
            AND r.created_at >= NOW() - INTERVAL '30 days'
          ORDER BY r.created_at DESC LIMIT 5000
        """)
        anomaly_by_report=behavior_anomaly_scores(cur.fetchall())
        for report in reports:
            rid=report["id"]; data=base[rid]; token=data.get("reporterTokenHash")
            peers=[base[x] for x in edges.get(rid,[]) if x in base]
            # Do not use a report's own final decision as its prior history.
            history=list(histories.get(token,[])) if token else []
            if data.get("status") in ("verified","rejected") and data.get("status") in history:
                history.remove(data["status"])
            if rid in anomaly_by_report and token:
                data["anomalyScore"]=anomaly_by_report[rid]
            assessment=evaluate_report(data,peers,history,behavior=())
            report["assessment"]=assessment
            cur.execute("""
               INSERT INTO public.report_assessments
                 (report_id,score,recommendation,components,reasons,provenance,method_version,assessed_at)
               VALUES (%s,%s,%s,%s,%s,'production',%s,NOW())
               ON CONFLICT (report_id) DO UPDATE SET
                 score=excluded.score,recommendation=excluded.recommendation,
                 components=excluded.components,reasons=excluded.reasons,
                 method_version=excluded.method_version,assessed_at=NOW()
            """,(rid,assessment["score"],assessment["recommendation"],
                  Jsonb(assessment["components"]),Jsonb(assessment["reasons"]),
                  assessment["methodVersion"]))
    return reports

def save_review_label(cur, report_id, decision, reviewer, note):
    cur.execute("""
      INSERT INTO public.report_review_labels
        (report_id,decision,reviewer_username,review_note,assessment)
      SELECT %s,%s,%s,%s,
        (SELECT jsonb_build_object('score',score,'recommendation',recommendation,
                'components',components,'methodVersion',method_version)
         FROM public.report_assessments WHERE report_id=%s)
    """, (report_id,decision,reviewer,note,report_id))
