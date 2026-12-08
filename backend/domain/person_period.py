from math import log1p


def covariates(minute,weave,vent_open,stroke_layers):
    return [log1p(minute),float(weave=="dense"),float(vent_open),(stroke_layers-2)/2]


def expansion(history):
    features, events = [], []
    for row in history:
        for minute in range(1,row["end_minute"]+1):
            features.append(covariates(minute,row["weave"],row["vent_open"],row["stroke_layers"]))
            events.append(int(row["observed_fade"] and minute==row["end_minute"]))
    return features,events
