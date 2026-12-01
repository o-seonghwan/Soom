"""Versioned, environment-configurable report assessment policy."""
import json
import math
import os
from dataclasses import dataclass, field

KEYS=("location","spatiotemporal","history","anomaly","timeliness")
DEFAULT_WEIGHTS={
    "location":.25,
    "spatiotemporal":.30,
    "history":.15,
    "anomaly":.20,
    "timeliness":.10,
}

@dataclass(frozen=True)
class TrustSettings:
    weights: dict[str,float] = field(default_factory=lambda:dict(DEFAULT_WEIGHTS))
    approve_threshold: float = 80.
    review_threshold: float = 50.
    nearby_radius_m: float = 30.
    nearby_window_seconds: int = 600
    min_anomaly_samples: int = 30
    min_spatiotemporal_points: int = 2
    version: str = "trust-v1"

    def validate(self):
        if set(self.weights)!=set(KEYS) or any(
            not math.isfinite(v) or v<0 or v>1 for v in self.weights.values()
        ) or abs(sum(self.weights.values())-1.)>1e-9:
            raise ValueError("Report trust weights must contain 5 nonnegative values summing to 1")
        if not (0<=self.review_threshold<=self.approve_threshold<=100):
            raise ValueError("Invalid trust score thresholds")
        if not (0<self.nearby_radius_m<=1000 and
                0<self.nearby_window_seconds<=86400 and
                2<=self.min_spatiotemporal_points<=100 and
                10<=self.min_anomaly_samples<=100000):
            raise ValueError("Invalid trust scoring spatial/ML settings")
        return self

def load_settings():
    weights=json.loads(os.getenv("REPORT_TRUST_WEIGHTS",json.dumps(DEFAULT_WEIGHTS)))
    if not isinstance(weights,dict):
        raise ValueError("REPORT_TRUST_WEIGHTS must be a JSON object")
    return TrustSettings(
        weights=weights,
        approve_threshold=float(os.getenv("REPORT_TRUST_APPROVE_THRESHOLD","80")),
        review_threshold=float(os.getenv("REPORT_TRUST_REVIEW_THRESHOLD","50")),
        nearby_radius_m=float(os.getenv("REPORT_TRUST_RADIUS_M","30")),
        nearby_window_seconds=int(os.getenv("REPORT_TRUST_WINDOW_SECONDS","600")),
        min_anomaly_samples=int(os.getenv("REPORT_TRUST_MIN_ANOMALY_SAMPLES","30")),
        min_spatiotemporal_points=int(os.getenv("REPORT_TRUST_MIN_ST_POINTS","2")),
        version=os.getenv("REPORT_TRUST_VERSION","trust-v1"),
    ).validate()

SETTINGS=load_settings()
