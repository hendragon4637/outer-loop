"""Reproduce the Berkeley (six largest departments, fall 1973) analysis: pooled vs stratified admission rates, Mantel-Haenszel common odds ratio, Breslow-Day heterogeneity.
Counts: UCBAdmissions (R datasets). Totals (2691/1198, 1835/557) are verified against the R documentation; per-department applicant counts and rounded rates against D2 (see check_research.py).
Stdlib only except scipy for chi-square p-values (optional)."""
import json, math, pathlib

HERE = pathlib.Path(__file__).resolve().parent
# dept: (male_admitted, male_rejected, female_admitted, female_rejected)
DATA = {"A": (512, 313, 89, 19), "B": (353, 207, 17, 8), "C": (120, 205, 202, 391),
        "D": (138, 279, 131, 244), "E": (53, 138, 94, 299), "F": (22, 351, 24, 317)}


def rate(a, b): return a / (a + b)


def chi2_sf(x, df):
    try:
        from scipy.stats import chi2
        return float(chi2.sf(x, df))
    except Exception:
        return None


def mh(strata):
    """Mantel-Haenszel OR for female vs male (admit odds), RBG variance, MH chi-square (with continuity correction)."""
    # table per stratum: a = female admitted, b = female rejected, c = male admitted, d = male rejected
    R = S = P = Q = PR = PS_QR = QS = 0.0
    num = den = 0.0
    sum_a = sum_e = sum_v = 0.0
    for ma, mr, fa, fr in strata:
        a, b, c, d = fa, fr, ma, mr
        n = a + b + c + d
        r_, s_ = a * d / n, b * c / n
        p_, q_ = (a + d) / n, (b + c) / n
        R += r_; S += s_; PR += p_ * r_; PS_QR += p_ * s_ + q_ * r_; QS += q_ * s_
        sum_a += a
        sum_e += (a + b) * (a + c) / n
        sum_v += (a + b) * (c + d) * (a + c) * (b + d) / (n * n * (n - 1))
    or_ = R / S
    var_log = PR / (2 * R * R) + PS_QR / (2 * R * S) + QS / (2 * S * S)
    se = math.sqrt(var_log)
    ci = (math.exp(math.log(or_) - 1.96 * se), math.exp(math.log(or_) + 1.96 * se))
    chi = (abs(sum_a - sum_e) - 0.5) ** 2 / sum_v
    chi_unc = (sum_a - sum_e) ** 2 / sum_v
    return or_, ci, chi, chi_unc


def breslow_day(strata, or_mh):
    """Breslow-Day test of a common odds ratio (female vs male) across strata."""
    stat = 0.0
    for ma, mr, fa, fr in strata:
        a_obs, n_f, n_adm = fa, fa + fr, fa + ma  # female admitted, female total, total admitted
        n_m = ma + mr
        # expected a under common OR: solve quadratic  (a)(n_m - n_adm + a) / ((n_f - a)(n_adm - a)) = OR
        A = 1 - or_mh
        B = or_mh * (n_f + n_adm) + n_m - n_adm
        C = -or_mh * n_f * n_adm
        if abs(A) < 1e-12:
            a_exp = -C / B
        else:
            disc = math.sqrt(B * B - 4 * A * C)
            cands = [(-B + disc) / (2 * A), (-B - disc) / (2 * A)]
            a_exp = [x for x in cands if max(0, n_adm - n_m) <= x <= min(n_f, n_adm)][0]
        b_exp, c_exp = n_f - a_exp, n_adm - a_exp
        d_exp = n_m - c_exp
        var = 1 / (1 / a_exp + 1 / b_exp + 1 / c_exp + 1 / d_exp)
        stat += (a_obs - a_exp) ** 2 / var
    return stat


def main():
    out = {"strata": {}}
    tm = [sum(v[0] for v in DATA.values()), sum(v[1] for v in DATA.values())]
    tf = [sum(v[2] for v in DATA.values()), sum(v[3] for v in DATA.values())]
    out["pooled"] = {"male_applicants": sum(tm), "male_admitted": tm[0], "male_rate": round(rate(*tm), 4),
                     "female_applicants": sum(tf), "female_admitted": tf[0], "female_rate": round(rate(*tf), 4)}
    pooled_or_f_vs_m = (tf[0] * tm[1]) / (tf[1] * tm[0])
    out["pooled"]["odds_ratio_female_vs_male"] = round(pooled_or_f_vs_m, 4)
    higher_f = 0
    for k, (ma, mr, fa, fr) in DATA.items():
        mrate, frate = rate(ma, mr), rate(fa, fr)
        higher_f += frate > mrate
        out["strata"][k] = {"male_n": ma + mr, "male_rate": round(mrate, 4), "female_n": fa + fr, "female_rate": round(frate, 4),
                            "female_share_of_applicants": round((fa + fr) / (ma + mr + fa + fr), 3)}
    out["departments_where_female_rate_is_higher"] = int(higher_f)
    or_, ci, chi, chi_unc = mh(list(DATA.values()))
    out["mantel_haenszel"] = {"odds_ratio_female_vs_male": round(or_, 4), "ci95": [round(ci[0], 4), round(ci[1], 4)], "chi2_cc": round(chi, 4), "p_cc": chi2_sf(chi, 1), "chi2_uncorrected": round(chi_unc, 4), "p_uncorrected": chi2_sf(chi_unc, 1)}
    bd = breslow_day(list(DATA.values()), or_)
    out["breslow_day"] = {"chi2": round(bd, 3), "df": 5, "p": chi2_sf(bd, 5)}
    ab = {k: v for k, v in DATA.items() if k != "A"}
    or_b, ci_b, _, _ = mh(list(ab.values()))
    out["mantel_haenszel_without_dept_A"] = {"odds_ratio_female_vs_male": round(or_b, 4), "ci95": [round(ci_b[0], 4), round(ci_b[1], 4)]}
    json.dump(out, open(HERE / "reproduction.json", "w"), indent=2)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
