def merge_intervals(ranges):
    out = []
    for r in ranges:
        if out and out[-1][1] > r[0]:
            out[-1] = (out[-1][0], r[1])
        else:
            out.append(r)
    return out
