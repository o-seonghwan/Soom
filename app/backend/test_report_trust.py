"""Deterministic synthetic fixture tests: NEVER claim these are field observations."""
import unittest
from datetime import datetime, timedelta, timezone

from report_trust import evaluate_report, distance_m
from report_trust_config import SETTINGS, TrustSettings
from report_st_dbscan import st_dbscan
from report_behavior import behavior_anomaly_scores


NOW=datetime(2026,11,1,12,0,tzinfo=timezone.utc)
POINT=[37.501,127.049]
def report(identity="a",at=NOW,where=None,token="device-a",gps=None,user_location=None):
    return {
        "id":identity,"location":list(where or POINT),
        "observedAt":at,"createdAt":at+timedelta(minutes=3),
        "reporterTokenHash":token,"gpsAccuracyM":gps,"reporterLocation":user_location,
    }

class ReportTrustSimulationTests(unittest.TestCase):
    def test_default_weights(self):
        self.assertAlmostEqual(sum(SETTINGS.weights.values()),1.0)
        self.assertEqual(SETTINGS.weights["spatiotemporal"],.30)

    def test_no_corrob_does_not_mean_false(self):
        r=evaluate_report(report(token=None))
        self.assertEqual(r["components"]["spatiotemporal"],50)
        self.assertEqual(r["components"]["history"],50)
        self.assertEqual(r["recommendation"],"additional_review")
        self.assertEqual(r["provenance"],"production")  # Only engine provenance; test fixtures are synthetic.
        self.assertIn("단독",r["reasons"]["spatiotemporal"])

    def test_old_report_remains_neutral(self):
        r=report(at=NOW-timedelta(days=20))
        r["createdAt"]=NOW
        e=evaluate_report(r)
        self.assertEqual(e["components"]["timeliness"],50)
        self.assertIn("오래된",e["reasons"]["timeliness"])

    def test_invalid_location_requires_review(self):
        e=evaluate_report(report(where=[0,0]))
        self.assertEqual(e["components"]["location"],0)
        self.assertEqual(e["recommendation"],"priority_review")

    def test_gps_location_distance(self):
        r=report(gps=10,user_location=list(POINT))
        e=evaluate_report(r)
        self.assertEqual(e["components"]["location"],100)
        self.assertAlmostEqual(distance_m(POINT,POINT),0,places=4)

    def test_nearby_with_distinct_tokens_is_not_verified_identity(self):
        target=report()
        peer=report("peer",at=NOW+timedelta(minutes=1),where=[37.50105,127.049],token="device-b")
        e=evaluate_report(target,[peer])
        self.assertGreater(e["components"]["spatiotemporal"],50)
        self.assertIn("인증 아님",e["reasons"]["spatiotemporal"])

    def test_same_token_does_not_count_as_independent(self):
        e=evaluate_report(report(),[report("peer",token="device-a")])
        self.assertEqual(e["components"]["spatiotemporal"],50)

    def test_spatiotemporal_both_gates(self):
        a=report()
        b=report("b",at=NOW+timedelta(minutes=9),where=[37.5011,127.0491])
        c=report("c",at=NOW+timedelta(minutes=11),where=[37.5011,127.0491])
        d=report("d",at=NOW+timedelta(minutes=1),where=[37.504,127.049])
        self.assertEqual(st_dbscan([a,b],30,600,2),[0,0])
        self.assertEqual(st_dbscan([a,c],30,600,2),[-1,-1])
        self.assertEqual(st_dbscan([a,d],30,600,2),[-1,-1])

    def test_bayesian_prior_and_decisions(self):
        e=evaluate_report(report(),history=["verified"]*4)
        self.assertEqual(e["components"]["history"],75)
        self.assertIn("반려=허위 확정 아님",e["reasons"]["history"])

    def test_isolation_forest_insufficient_rows_neutral(self):
        e=evaluate_report(report(),behavior=[])
        self.assertEqual(e["components"]["anomaly"],50)
        self.assertEqual(behavior_anomaly_scores([],minimum=30),{})

    def test_recommendation_thresholds(self):
        from report_trust import recommendation
        self.assertEqual(recommendation(80),"approve_recommended")
        self.assertEqual(recommendation(79.99),"additional_review")
        self.assertEqual(recommendation(50),"additional_review")
        self.assertEqual(recommendation(49.99),"priority_review")

    def test_config_rejects_bad_weights(self):
        with self.assertRaises(ValueError):
            TrustSettings(weights={"location":.5}).validate()

if __name__=="__main__":
    unittest.main()
