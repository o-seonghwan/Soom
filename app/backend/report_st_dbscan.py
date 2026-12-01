"""Spatiotemporal DBSCAN: both distance AND time must satisfy epsilon."""
from collections import deque
from report_trust_config import SETTINGS
from report_trust import distance_m

def st_dbscan(points, radius_m=None, window_seconds=None, min_samples=None):
    radius_m=SETTINGS.nearby_radius_m if radius_m is None else radius_m
    window_seconds=SETTINGS.nearby_window_seconds if window_seconds is None else window_seconds
    min_samples=SETTINGS.min_spatiotemporal_points if min_samples is None else min_samples
    if min_samples < 2 or radius_m <= 0 or window_seconds <= 0:
        raise ValueError("Invalid ST-DBSCAN parameters")
    n=len(points)
    neighbours=[[] for _ in range(n)]
    for i in range(n):
        pi=points[i]
        for j in range(i+1,n):
            pj=points[j]
            if abs((pi["observedAt"]-pj["observedAt"]).total_seconds())>window_seconds:
                continue
            if distance_m(pi["location"],pj["location"])<=radius_m:
                neighbours[i].append(j)
                neighbours[j].append(i)
    labels=[-1]*n
    visited=[False]*n
    cluster=0
    for idx in range(n):
        if visited[idx]: continue
        visited[idx]=True
        if len(neighbours[idx])+1 < min_samples: continue
        labels[idx]=cluster
        queue=deque(neighbours[idx])
        enqueued=set(neighbours[idx])
        while queue:
            q=queue.popleft()
            if not visited[q]:
                visited[q]=True
                if len(neighbours[q])+1>=min_samples:
                    for t in neighbours[q]:
                        if t not in enqueued:
                            queue.append(t);enqueued.add(t)
            if labels[q]==-1: labels[q]=cluster
        cluster+=1
    return labels
