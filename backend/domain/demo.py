from math import exp, log1p
from random import Random


def reference():
    rng=Random(202667)
    for index in range(164):
        weave="dense" if index%2 else "open"
        vent_open=bool(index%3)
        passes=rng.randint(1,4)
        cutoff=rng.randint(4,12)
        event=False
        for minute in range(1,cutoff+1):
            logit=-4.8+2.1*log1p(minute)-0.4*(weave=="dense")+0.58*vent_open+0.43*(passes-2)
            if rng.random()<1/(1+exp(-logit)):
                event=True
                break
        yield f"FADE-RUN-{index:03}",weave,vent_open,passes,minute,event
