from hashlib import sha256
import json

import numpy as np
from sklearn.linear_model import LogisticRegression

from domain.person_period import covariates, expansion


def estimate(history,weave,vent_open,passes):
    observed=sum(row["observed_fade"] for row in history)
    if len(history)<40 or min(observed,len(history)-observed)<8:
        raise ValueError("Stable and censored reference runs are both required")
    features,events=expansion(history)
    model=LogisticRegression(C=4.0,max_iter=500,random_state=67)
    model.fit(features,events)
    hazards=model.predict_proba([covariates(minute,weave,vent_open,passes) for minute in range(1,13)])[:,1]
    stable=1-np.cumprod(1-hazards)
    curve=[(minute,round(float(h),8),round(float(s),8))
           for minute,(h,s) in enumerate(zip(hazards,stable,strict=True),1)]
    due=next((minute for minute,_,p in curve if p>=0.75),None)
    digest=sha256(json.dumps(history,sort_keys=True).encode()).hexdigest()
    return due,curve,digest,len(history)-observed,len(events)
