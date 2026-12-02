"""Leave-one-year-out slopes for the corrected IBGE 2018 analysis (Brazil 2014 ASR, ages >=7 and 5-34).

Same operations as analysis.R: single-year rates, fixed Brazil 2014 weights from the IBGE 2018 2014 population,
OLS of the standardised rate on calendar year, t-based 95% interval with n-2 residual df.
Controls (must pass before anything is written): the all-year and without_2020 rows of the stored rate_trends.csv.
Reads only versioned CSVs. Writes revision/results/leave_one_year_out/ibge2018/leave_one_year_out.csv.
"""
import sys
from pathlib import Path
import numpy as np, pandas as pd
T = {4: 2.7764451052, 5: 2.5705818366, 6: 2.4469118487}   # qt(.975, df)
root = Path(__file__).resolve().parents[2]; d = root / 'revision/results/corrected/ibge2018'
agg = pd.read_csv(d / 'annual_aggregates.csv').rename(columns={'age_floor': 'age'}); pop = pd.read_csv(d / 'population_by_age.csv')
YRS = list(range(2014, 2022)); DOM = {'ge7': (7, 90), 'age_5_34': (5, 34)}
def series(lo, hi):
    w = pop[(pop.year == 2014) & pop.age.between(lo, hi)][['age', 'population']].copy(); w['weight'] = w.population / w.population.sum()
    m = pop[pop.year.isin(YRS) & pop.age.between(lo, hi)][['year', 'age', 'population']].merge(agg, on=['year', 'age'], how='left')
    m['n_deaths'] = m.n_deaths.fillna(0); m['rate'] = m.n_deaths / m.population * 1e5
    b = m.merge(w[['age', 'weight']], on='age'); return (b.rate * b.weight).groupby(b.year).sum()
def ols(s):
    x = s.index.values.astype(float); y = s.values; n = len(x); X = np.c_[np.ones(n), x]; inv = np.linalg.inv(X.T @ X)
    b = inv @ X.T @ y; r = y - X @ b; df = n - 2; se = float(np.sqrt(r @ r / df * inv[1, 1])); q = T[df]
    return float(b[1]), float(b[1] - q * se), float(b[1] + q * se), df
tr = pd.read_csv(d / 'rate_trends.csv').set_index('series')
w2020 = pd.read_csv(root / 'revision/results/without_2020/ibge2018/rate_trends.csv').set_index('series')
rows = []
for name, (lo, hi) in DOM.items():
    s = series(lo, hi); ref = f'brazil2014_{name}'
    for got, exp, tag in [(ols(s), tr.loc[ref], 'all years'), (ols(s.drop(2020)), w2020.loc[ref], 'without 2020')]:
        assert all(abs(a - b) < 1e-9 for a, b in zip(got[:3], (exp.slope, exp.ci_low, exp.ci_high))), f'control failed: {name} {tag}'
    for y in YRS:
        sl, lo_, hi_, df = ols(s.drop(y)); rows.append(dict(domain=name, excluded_year=y, n_years=7, df_residual=df, slope=sl, ci_low=lo_, ci_high=hi_))
out = pd.DataFrame(rows)
for c in ('slope', 'ci_low', 'ci_high'): out[c + '_4dp'] = out[c].round(4)
dest = root / 'revision/results/leave_one_year_out/ibge2018'; dest.mkdir(parents=True, exist_ok=True)
out.to_csv(dest / 'leave_one_year_out.csv', index=False, float_format='%.15g'); print(out.round(6).to_string(index=False))
