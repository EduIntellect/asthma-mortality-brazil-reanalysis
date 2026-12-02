"""Regenerate the Brazil-2014-standardised series of the IBGE 2024 scenarios with FIXED weights.

Decision (corresponding author, 2026-12-02): the Brazil 2014 standard population is the 2014 single-year
population of the IBGE 2018 revision, normalised within each age domain, and is held fixed for both
denominator revisions. Before this change each revision derived its own weights (analysis.R, make_rates).

Only the rows of the form brazil2014_<domain> in rates_by_year.csv and rate_trends.csv, and the Brazil2014 rows of
standard_weights.csv, in revision/results/<scenario>/ibge2024/ depend on the weights. Every other file and row is
left byte-identical. Counts, crude rates, WHO rates, count models and Kitagawa decompositions do not use the
Brazil 2014 weights.

  python3 regenerate_fixed_weights_2024.py --check   # reproduce the stored own-weight 2024 outputs; write nothing
  python3 regenerate_fixed_weights_2024.py --write   # check first, then rewrite the dependent rows in place

Requires numpy, pandas and scipy (t distribution). The R pipeline (analysis.R/run.R) carries the same change via
--weights-population for future full reruns; this script is the audited path for the stored outputs because the
raw SIM caches are not in the repository.
"""
import argparse, hashlib, json, re, sys
from pathlib import Path
import numpy as np, pandas as pd
from scipy import stats

root = Path(__file__).resolve().parents[2]
res = root / 'revision/results'
SCENARIOS = ['corrected', 'age_days', 'covid_original', 'covid_retained', 'historical_dedup', 'without_2020', 'prepandemic']
DOMAINS = {'ge7': (7, 90), 'age_5_34': (5, 34), 'age_7_34': (7, 34), 'age_35_59': (35, 59), 'age_ge60': (60, 90)}
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()


def years_of(scenario):
    cfg = (res / scenario / 'ibge2024' / 'configuration.R').read_text()
    m = re.search(r'years\s*=\s*(c\([^)]*\)|\d{4}:\d{4})', cfg, re.S)
    expr = m.group(1)
    if ':' in expr:
        a, b = map(int, expr.split(':')); return list(range(a, b + 1))
    return [int(x) for x in re.findall(r'\d{4}', expr)]


def weights(pop, lo, hi):
    w = pop[(pop.year == 2014) & (pop.age >= lo) & (pop.age <= hi)][['age', 'population']].copy()
    w['weight'] = w.population / w.population.sum()
    assert abs(w.weight.sum() - 1) < 1e-14
    return w[['age', 'weight']]


def asr(agg, pop, w, lo, hi, years):
    g = pop[pop.year.isin(years) & (pop.age >= lo) & (pop.age <= hi)][['year', 'age', 'population']]
    m = g.merge(agg.rename(columns={'age_floor': 'age'}), on=['year', 'age'], how='left')
    m['n_deaths'] = m.n_deaths.fillna(0)
    assert len(m) == len(years) * (hi - lo + 1) and (m.population > 0).all() and not m.duplicated(['year', 'age']).any()
    m['rate'] = m.n_deaths / m.population * 1e5
    b = m.merge(w, on='age')
    return (b.rate * b.weight).groupby(b.year).sum().sort_index()


def trend(series, n_deaths_total):
    y = series.index.values.astype(float); r = series.values; n = len(y)
    X = np.c_[np.ones(n), y]; XtX_inv = np.linalg.inv(X.T @ X); b = XtX_inv @ X.T @ r
    res_ = r - X @ b; df = n - 2; s2 = res_ @ res_ / df; se = float(np.sqrt(s2 * XtX_inv[1, 1])); slope = float(b[1])
    q = stats.t.ppf(.975, df); p = float(2 * stats.t.sf(abs(slope / se), df))
    return dict(n_years=n, first_year=int(y[0]), last_year=int(y[-1]), total_deaths=n_deaths_total, first_rate=r[0], last_rate=r[-1],
                absolute_change=r[-1] - r[0], relative_change=(r[-1] / r[0] - 1) * 100, slope=slope, se=se,
                ci_low=slope - q * se, ci_high=slope + q * se, p_value=p, df_residual=df)


def compute(scenario, own):
    d = res / scenario / 'ibge2024'
    agg = pd.read_csv(d / 'annual_aggregates.csv'); pop24 = pd.read_csv(d / 'population_by_age.csv')
    pop18 = pd.read_csv(res / scenario / 'ibge2018' / 'population_by_age.csv')
    years = years_of(scenario); out = {}
    for name, (lo, hi) in DOMAINS.items():
        w = weights(pop24 if own else pop18, lo, hi)
        s = asr(agg, pop24, w, lo, hi, years)
        rb = pd.read_csv(d / 'rates_by_year.csv'); tot = int(rb[rb.series == f'crude_{name}'].n_deaths.sum())
        out[name] = dict(series=s, trend=trend(s, tot), weights=w)
    return years, out


def fnum(x):  # R write.csv style: up to 15 significant digits
    return repr(int(x)) if float(x).is_integer() and abs(x) < 1e15 and not isinstance(x, float) else format(float(x), '.15g')


def check_scenario(scenario, own=True):
    d = res / scenario / 'ibge2024'
    rates = pd.read_csv(d / 'rates_by_year.csv'); tr = pd.read_csv(d / 'rate_trends.csv').set_index('series')
    sw = pd.read_csv(d / 'standard_weights.csv')
    years, out = compute(scenario, own=True)
    worst = 0.0
    for name, o in out.items():
        s = rates[rates.series == f'brazil2014_{name}'].set_index('year').rate
        worst = max(worst, float((s - o['series']).abs().max()))
        row = tr.loc[f'brazil2014_{name}']
        for k in ['first_rate', 'last_rate', 'absolute_change', 'relative_change', 'slope', 'se', 'ci_low', 'ci_high', 'p_value']:
            worst = max(worst, abs(row[k] - o['trend'][k]) / max(1.0, abs(row[k])) if k in ('relative_change',) else abs(row[k] - o['trend'][k]))
        assert int(row.n_years) == o['trend']['n_years'] and int(row.total_deaths) == o['trend']['total_deaths']
        stored = sw[(sw.standard == 'Brazil2014') & (sw.domain == name)].set_index('age_band').weight
        mine = o['weights'].set_index(o['weights'].age.astype(str)).weight
        worst = max(worst, float((stored.sort_index() - mine.sort_index()).abs().max()))
    return years, worst


def rewrite(scenario):
    d = res / scenario / 'ibge2024'; years, out = compute(scenario, own=False)
    changed = {}
    # rates_by_year.csv: replace only the rate field of brazil2014_* rows
    p = d / 'rates_by_year.csv'; before = sha(p); lines = p.read_text().split('\n'); new = []
    for ln in lines:
        m = re.match(r'^(\d{4}),(\d+),(\d+),([^,]+),"brazil2014_(\w+)"$', ln)
        if m:
            y = int(m.group(1)); name = m.group(5)
            ln = f'{y},{m.group(2)},{m.group(3)},{format(float(out[name]["series"][y]), ".15g")},"brazil2014_{name}"'
        new.append(ln)
    p.write_text('\n'.join(new)); changed[str(p.relative_to(root))] = (before, sha(p))
    # rate_trends.csv
    p = d / 'rate_trends.csv'; before = sha(p); lines = p.read_text().split('\n'); new = []
    for ln in lines:
        m = re.match(r'^"brazil2014_(\w+)",', ln)
        if m:
            t = out[m.group(1)]['trend']
            ln = (f'"brazil2014_{m.group(1)}",{t["n_years"]},{t["first_year"]},{t["last_year"]},{t["total_deaths"]},'
                  + ','.join(format(float(t[k]), '.15g') for k in ['first_rate', 'last_rate', 'absolute_change', 'relative_change', 'slope', 'se', 'ci_low', 'ci_high', 'p_value'])
                  + f',{t["df_residual"]}')
        new.append(ln)
    p.write_text('\n'.join(new)); changed[str(p.relative_to(root))] = (before, sha(p))
    # standard_weights.csv: Brazil2014 rows become the IBGE 2018 rows (kept in file order)
    p = d / 'standard_weights.csv'; before = sha(p); src = (res / scenario / 'ibge2018' / 'standard_weights.csv').read_text().split('\n')
    brz = [l for l in src if l.startswith('"Brazil2014"')]
    lines = p.read_text().split('\n'); new = []; i = 0
    for ln in lines:
        if ln.startswith('"Brazil2014"'):
            new.append(brz[i]); i += 1
        else:
            new.append(ln)
    assert i == len(brz), (i, len(brz))
    p.write_text('\n'.join(new)); changed[str(p.relative_to(root))] = (before, sha(p))
    return changed


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--check', action='store_true'); g.add_argument('--write', action='store_true'); a = ap.parse_args()
    report = {}
    for sc in SCENARIOS:
        years, worst = check_scenario(sc)
        print(f'{sc:17s} years={years[0]}..{years[-1]} n={len(years)}  max|stored - recomputed(own weights)| = {worst:.3e}')
        assert worst < 1e-9, f'control failed for {sc}'
    if a.write:
        for sc in SCENARIOS:
            report[sc] = rewrite(sc)
        (res / 'ibge2024_fixed_weights_provenance.json').write_text(json.dumps(
            dict(decision='Brazil 2014 standard = IBGE 2018-revision 2014 population, fixed for both revisions',
                 date='2026-12-02', base_commit='bf1331f', script='revision/scripts/regenerate_fixed_weights_2024.py',
                 controls='own-weight recomputation reproduced the stored 2024 files (max abs diff < 1e-9) for all 7 scenarios before rewriting',
                 files_sha256_before_after=report), indent=1) + '\n')
        print('rewritten; provenance written')
