"""Configurable scoring policy; changing settings does not affect the routing risk model."""
from dataclasses import dataclass, field

@dataclass(frozen=True)
class TrustSettings:
    weights: dict[str, float] = field(default_factory=lambda: {
        "location": .25, "spatiotemporal": .30, "history": .15,
        "anomaly": .20, "timeliness": .10,
    })
    approve_threshold: float = 80.0
    review_threshold: float = 50.0
    nearby_radius_m: float = 30.0
    nearby_window_seconds: int = 600
    min_anomaly_samples: int = 30
    min_spatiotemporal_points: int = 2
    version: str = "trust-v1"
    def validate(self):
        if abs(sum(self.weights.values()) - 1.0) > 1e-9:
            raise ValueError("Scoring weights must sum to 1.")
        if not (0 <= self.review_threshold <= self.approve_threshold <= 100):
            raise ValueError("Invalid thresholds.")
        return self

SETTINGS = TrustSettings().validate()
