#!/usr/bin/env python3
"""Consolidate frozen corrected results without running the analysis."""

import csv
import hashlib
import io
import json
from decimal import Decimal, getcontext
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = Path("revision/results")
YEARS = range(2014, 2022)
REVISIONS = (2018, 2024)
PUBLISHED = {
    "≥7": "ge7",
    "5–34": "age_5_34",
    "7–34": "age_7_34",
    "35–59": "age_35_59",
    "≥60": "age_ge60",
}
NEW_BANDS = {"60–64": (60, 64), "65–74": (65, 74), "75–84": (75, 84), "≥85": (85, 90)}
STANDARDISED = ("≥7", "5–34")
COLUMNS = ("deaths", "population", "crude_per_100k", "asr_brazil2014_per_100k")
# In Supplement.pdf order. SHA-256 of 56 extracted S2 rows serialised as
# year,deaths,population,rate\n (no thousands separators; rates at six decimals).
# The generator needs no PDF reader and does not read any non-results file.
S2_ORDER = (("≥7", False), ("≥7", True), ("5–34", False), ("5–34", True),
            ("7–34", False), ("35–59", False), ("≥60", False))
S2_PDF_SHA256 = "b2c94c308307712d7e935ecbc8c1b0839cbda2a134bc38333555505adcc9e1c6"
S2_ROWS_SHA256 = "40563bbb16fb705dc42bae799aaea059c2bc13f1accc71a958f52b82e8b565b9"
# Rounded numerical reference supplied for comparison. No correspondence is read.
REFERENCE = {
    "≥60": ("5.853", "5.203"),
    "60–64": ("1.935", "1.902"),
    "65–74": ("3.932", "3.339"),
    "75–84": ("9.642", "8.042"),
    "≥85": ("25.080", "23.135"),
}

# Preserve the full stored representation for existing rates. The new ratios
# can repeat in base 10: emit 50 significant digits, with exact delta fractions in QA.
getcontext().prec = 50


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_results(revision, name, keys, hashes):
    path = RESULTS / "corrected" / f"ibge{revision}" / name
    data = (ROOT / path).read_bytes()
    hashes[str(path)] = sha(data)
    rows = {}
    for row in csv.DictReader(io.StringIO(data.decode("utf-8"))):
        key = tuple(row[k] for k in keys)
        require(key not in rows, f"{path}: duplicate key {key}")
        rows[key] = row
    return rows


def decimal_string(ratio):
    return str(Decimal(ratio.numerator) / Decimal(ratio.denominator))


def generate():
    hashes, sources, table, new_ratios = {}, {}, {}, {}
    bands = tuple(PUBLISHED) + tuple(NEW_BANDS)
    keys = [(str(y), band) for y in YEARS for band in bands]

    for rev in REVISIONS:
        rates = load_results(rev, "rates_by_year.csv", ("year", "series"), hashes)
        sources[rev] = rates
        counts = load_results(rev, "annual_aggregates.csv", ("year", "age_floor"), hashes)
        population = load_results(rev, "population_by_age.csv", ("year", "age"), hashes)
        older_grid = {(str(y), str(a)) for y in YEARS for a in range(60, 91)}
        for label, data in (("deaths", counts), ("population", population)):
            require(older_grid <= data.keys(), f"IBGE {rev}: missing {label} keys: {sorted(older_grid - data.keys())}")

        for y in map(str, YEARS):
            for band, domain in PUBLISHED.items():
                crude = rates[y, f"crude_{domain}"]
                n, pop, rate = (crude[field] for field in ("n_deaths", "population", "rate"))
                asr = ""
                if band in STANDARDISED:
                    standard = rates[y, f"brazil2014_{domain}"]
                    require((n, pop) == (standard["n_deaths"], standard["population"]),
                            f"IBGE {rev}, {y}, {band}: crude and ASR counts/population disagree")
                    asr = standard["rate"]
                table[rev, y, band] = (n, pop, rate, asr)

            totals = [0, 0]
            for band, (lo, hi) in NEW_BANDS.items():
                # The source's terminal age 90 is the 90+ bin, included in ≥85.
                age_keys = [(y, str(a)) for a in range(lo, hi + 1)]
                n = sum(int(counts[key]["n_deaths"]) for key in age_keys)
                pop = sum(int(population[key]["population"]) for key in age_keys)
                require(n >= 0 and pop > 0, f"IBGE {rev}, {y}, {band}: invalid counts/population")
                ratio = Fraction(n * 100_000, pop)
                new_ratios[rev, y, band] = ratio
                table[rev, y, band] = (str(n), str(pop), decimal_string(ratio), "")
                totals[0] += n
                totals[1] += pop
            require(tuple(totals) == tuple(map(int, table[rev, y, "≥60"][:2])),
                    f"IBGE {rev}, {y}: older bands do not sum to the frozen ≥60 totals")

    for y, band in keys:
        require(table[2018, y, band][0] == table[2024, y, band][0],
                f"{y}, {band}: deaths differ between denominator revisions")

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["year", "age_group"] + [f"ibge{rev}_{c}" for rev in REVISIONS for c in COLUMNS])
    for y, band in keys:
        writer.writerow((y, band) + table[2018, y, band] + table[2024, y, band])
    saved = {(r["year"], r["age_group"]): r for r in csv.DictReader(io.StringIO(buffer.getvalue()))}
    source_cells = {}
    projection = []
    for rev in REVISIONS:
        cells = 0
        for band, standardised in S2_ORDER:
            series = ("brazil2014_" if standardised else "crude_") + PUBLISHED[band]
            columns = ("deaths", "population", COLUMNS[3 if standardised else 2])
            for y in map(str, YEARS):
                actual = tuple(saved[y, band][f"ibge{rev}_{c}"] for c in columns)
                expected = tuple(sources[rev][y, series][c] for c in ("n_deaths", "population", "rate"))
                require(actual == expected, f"IBGE {rev}, {y}, {series}: changed a frozen value")
                cells += 3
                if rev == 2018:
                    n, pop, rate = actual
                    projection.append(f"{y},{n},{pop},{Decimal(rate):.6f}\n")
        source_cells[str(rev)] = cells
    require(sha("".join(projection).encode()) == S2_ROWS_SHA256,
            "IBGE 2018: output does not match the 56 displayed rows of the pinned Supplement.pdf Table S2")

    comparisons = []
    for band, expected in REFERENCE.items():
        for year, reference in zip(("2014", "2021"), expected):
            value = saved[year, band]["ibge2018_crude_per_100k"]
            exact = new_ratios.get((2018, year, band), Fraction(value))
            delta = exact - Fraction(reference)
            shown = format(Decimal(value), ".3f")
            comparisons.append({
                "age_group": band, "year": int(year), "reference": reference,
                "table_rate": value, "table_rate_3dp": shown, "matches_at_3dp": shown == reference,
                "difference_table_minus_reference_exact": str(delta),
                "difference_decimal": decimal_string(delta),
            })

    headings = ["Year", "Age (years)"]
    for rev in REVISIONS:
        headings += [f"Deaths ({rev})", f"Population ({rev})", f"Crude ({rev})", f"ASR ({rev})"]
    lines = [
        "# Consolidated annual asthma mortality, Brazil, 2014–2021",
        "",
        "Corrected scenario. IBGE 2018 is the primary denominator; IBGE 2024 is shown separately.",
        "Crude and age-standardised rates (ASR) are per 100,000. ASR uses the Brazil 2014",
        "standard within the stated age domain; the standard is the 2014 population of the IBGE 2018 revision, fixed under both revisions. A blank ASR means not reported.",
        "Age ≥85 includes the top-coded 90+ bin. The groups ≥7 and 5–34 overlap.",
        "",
        "| " + " | ".join(headings) + " |",
        "| --- | --- | " + " | ".join(["---:"] * 8) + " |",
    ]
    for y, band in keys:
        fields = [y, band]
        for rev in REVISIONS:
            n, pop, crude, asr = table[rev, y, band]
            fields += [f"{int(n):,}", f"{int(pop):,}", f"{Decimal(crude):.3f}",
                       f"{Decimal(asr):.3f}" if asr else ""]
        lines.append("| " + " | ".join(fields) + " |")

    qa = {
        "scenario": "corrected",
        "input_sha256": hashes,
        "table_s2": {
            "status": "pass",
            "reference_pdf": "revision/deliverables/Supplement.pdf",
            "reference_pdf_sha256": S2_PDF_SHA256,
            "reference_commit": "bf1331f7fe23a5cf7c4bfe1c20fbc1a5f2efd765",
            "source_selection_verified_in": "revision/scripts/build_editorial.py",
            "projected_s2_rows_sha256": S2_ROWS_SHA256,
            "ibge2018_pdf_rows_matched_at_displayed_precision": len(projection),
            "rate_decimals_in_pdf": 6,
            "unrounded_exact_cell_comparisons_to_source_by_revision": source_cells,
            "ibge2024_comparison": "Same series in the versioned sensitivity CSV; not part of PDF Table S2.",
        },
        "older_bands": {
            "partition_of_ge60_deaths_and_population": "pass in all 8 years for both IBGE revisions",
            "rate_formula": "100000 * sum(deaths) / sum(population)",
            "new_rate_decimal_precision_significant_digits": getcontext().prec,
        },
        "amaury_comparison_ibge2018": comparisons,
    }
    outputs = {
        RESULTS / "consolidated_annual_table.csv": buffer.getvalue(),
        Path("revision/editorial/consolidated_annual_table.md"): "\n".join(lines) + "\n",
        Path("revision/qa/consolidated_annual_table_checks.json"): json.dumps(qa, ensure_ascii=False, indent=2) + "\n",
    }
    for path, content in outputs.items():
        (ROOT / path).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / path).write_text(content, encoding="utf-8")


if __name__ == "__main__":
    generate()
