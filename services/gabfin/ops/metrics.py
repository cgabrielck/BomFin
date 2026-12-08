"""Bounded in-process latency distributions with fixed non-secret labels."""
from collections import deque
import math
from threading import Lock

NAMES=frozenset(('cache_api_ms','risk_local_ms','protection_scheduler_lag_ms','research_submit_ms','quote_receive_to_ui_ms','provider_event_to_receive_ms'))


class Metrics:
    def __init__(self,capacity=4096):
        if type(capacity)!=int or not 1<=capacity<=100000:raise ValueError('Invalid metric capacity')
        self._values={name:deque(maxlen=capacity) for name in NAMES};self._lock=Lock()

    def observe(self,name,value):
        if name not in NAMES or type(value) not in (int,float) or not math.isfinite(value) or value<0:
            raise ValueError('Invalid metric observation')
        with self._lock:self._values[name].append(float(value))

    def summary(self):
        with self._lock:values={name:sorted(v) for name,v in self._values.items()}
        return {name:dict(samples=len(v),p95_ms=v[math.ceil(len(v)*.95)-1] if v else None,max_ms=v[-1] if v else None)
                for name,v in values.items()}
