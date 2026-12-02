"""Harmonised national trend comparison at ages >=7 (corrected selection, 2014-2021): Table S9.

Both denominator revisions are standardised to ONE standard: the 2014 single-year population of the IBGE 2018
revision, normalised within ages 7-90. The stored IBGE 2024 outputs (each revision with its own weights) are not
modified. Three specifications per revision:
  1. direct ASR over single-year ages, OLS slope per year (deaths per 100,000 per year, t interval, 6 df);
  2. log of the direct ASR with deaths and population first aggregated to the nine count-model bands (weights summed
     within bands), OLS on log(ASR), slope and t interval converted with 100*expm1 (% per year);
  3. age-adjusted negative binomial, nine bands: read unchanged from the stored count_models.csv.
Controls, which must pass before writing: with each revision's OWN weights, specification 1 reproduces the stored
brazil2014_ge7 slope and interval of rate_trends.csv (< 1e-9).
Reads only versioned CSVs. Writes revision/results/harmonised_trend_comparison/harmonised_trend_comparison.csv.
"""
from pathlib import Path
import numpy as np, pandas as pd
T6 = 2.4469118487  # qt(.975, 6)
root = Path(__file__).resolve().parents[2]; R = root / 'revision/results/corrected'
YRS = list(range(2014, 2022))
agg = pd.read_csv(R / 'ibge2018/annual_aggregates.csv').rename(columns={'age_floor': 'age'})
assert agg.equals(pd.read_csv(R / 'ibge2024/annual_aggregates.csv').rename(columns={'age_floor': 'age'}))
pop = {r: pd.read_csv(R / f'ibge{r}/population_by_age.csv') for r in (2018, 2024)}
def weights(p):
    w = p[(p.year == 2014) & p.age.between(7, 90)][['age', 'population']].copy(); w['weight'] = w.population / w.population.sum(); return w[['age', 'weight']]
def grid(p):
    m = p[p.year.isin(YRS) & p.age.between(7, 90)][['year', 'age', 'population']].merge(agg, on=['year', 'age'], how='left')
    m['n_deaths'] = m.n_deaths.fillna(0); assert len(m) == 8 * 84 and (m.population > 0).all(); return m
def ols(x, y):
    x = np.asarray(x, float); X = np.c_[np.ones(len(x)), x]; inv = np.linalg.inv(X.T @ X); b = inv @ X.T @ np.asarray(y, float)
    r = np.asarray(y, float) - X @ b; se = float(np.sqrt(r @ r / (len(x) - 2) * inv[1, 1])); return float(b[1]), se
def direct(p, w):
    m = grid(p).merge(w, on='age'); m['r'] = m.n_deaths / m.population * 1e5
    s = (m.r * m.weight).groupby(m.year).sum(); b, se = ols(s.index, s.values); return b, b - T6 * se, b + T6 * se
band = lambda a: pd.cut(a, [6, 14, 24, 34, 44, 54, 64, 74, 84, 200], labels=['7-14', '15-24', '25-34', '35-44', '45-54', '55-64', '65-74', '75-84', '85+'])
def log_nine(p, w):
    m = grid(p); m['band'] = band(m.age); bm = m.groupby(['year', 'band'], observed=True)[['n_deaths', 'population']].sum().reset_index()
    bm['rate'] = bm.n_deaths / bm.population * 1e5; ww = w.copy(); ww['band'] = band(ww.age); wb = ww.groupby('band', observed=True).weight.sum().reset_index()
    s = bm.merge(wb, on='band'); s = (s.rate * s.weight).groupby(s.year).sum(); b, se = ols(s.index, np.log(s.values))
    return 100 * np.expm1(b), 100 * np.expm1(b - T6 * se), 100 * np.expm1(b + T6 * se)
# controls: own weights reproduce the stored trends
for r in (2018, 2024):
    st = pd.read_csv(R / f'ibge{r}/rate_trends.csv').set_index('series').loc['brazil2014_ge7']
    got = direct(pop[r], weights(pop[r])); assert all(abs(a - b) < 1e-9 for a, b in zip(got, (st.slope, st.ci_low, st.ci_high))), f'control failed {r}'
w18 = weights(pop[2018]); rows = []
for r in (2018, 2024):
    cm = pd.read_csv(R / f'ibge{r}/count_models.csv'); nb = cm[(cm.series == 'age_adjusted_ge7') & (cm.model == 'negbin')].iloc[0]
    for spec, unit, vals in (('Direct ASR, single-year ages', 'deaths per 100,000 per year', direct(pop[r], w18)),
                             ('Log of direct ASR, nine age bands', '% per year', log_nine(pop[r], w18)),
                             ('Age-adjusted negative binomial, nine age bands', '% per year', (nb.annual_pct_change, nb.ci_low, nb.ci_high))):
        rows.append(dict(ibge_revision=r, specification=spec, unit=unit, estimate=vals[0], ci_low=vals[1], ci_high=vals[2],
                         weights='Brazil 2014, IBGE 2018 revision, fixed' if 'negative' not in spec else 'not applicable (band offset model, stored)'))
out = pd.DataFrame(rows); dest = root / 'revision/results/harmonised_trend_comparison'; dest.mkdir(parents=True, exist_ok=True)
out.to_csv(dest / 'harmonised_trend_comparison.csv', index=False, float_format='%.15g'); print(out.round(4).to_string(index=False))
