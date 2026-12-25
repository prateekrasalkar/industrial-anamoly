"""Run the reproducible five-dataset benchmark and write platform-ready results.

The benchmark uses nested top-k numeric sensor sets (1, 2, 3, and all sensors),
with the target excluded from the feature list. Results are written to CSV and
JSON so they can be imported into the experiment-history database or plotted.
"""
import json, time
from pathlib import Path
import pandas as pd
from ml_engine import run_experiment

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'research_datasets'
OUT = ROOT / 'benchmark_results'
OUT.mkdir(exist_ok=True)

CONFIG = {
    'AI4I_2020_Cleaned.csv': ('Machine failure', ['Logistic Regression', 'Random Forest', 'XGBoost', 'Isolation Forest', '1D-CNN']),
    'CWRU_Compact_Feature_Dataset.csv': ('fault_class', ['Random Forest', 'XGBoost', 'Isolation Forest', '1D-CNN']),
    'Hydraulic_Compact_Features.csv': ('stable_flag', ['Random Forest', 'XGBoost', 'Isolation Forest', '1D-CNN']),
    'MetroPT3_Compact_Labelled_1min.csv': ('failure_label', ['Random Forest', 'XGBoost', 'Isolation Forest', '1D-CNN']),
    'SWaT_Compact_10sec.csv': ('Normal/Attack', ['Random Forest', 'XGBoost', 'Isolation Forest', '1D-CNN']),
}

def numeric_features(df, target):
    cols = df.select_dtypes(include='number').columns.tolist()
    return [c for c in cols if c != target]

def main():
    rows = []
    for filename, (target, models) in CONFIG.items():
        path = DATA / filename
        df = pd.read_csv(path)
        if target not in df.columns:
            raise ValueError(f'{filename}: target {target!r} is missing')
        features = numeric_features(df, target)
        # Nested top-k sets are reproducible and avoid an unbounded combination count.
        ranked = sorted(features, key=lambda c: float(df[c].var(skipna=True) or 0), reverse=True)
        ks = [1, 2, 3, len(ranked)]
        sets = []
        for k in ks:
            chosen = ranked[:k]
            if chosen and chosen not in sets: sets.append(chosen)
        # Large time-series datasets are capped for the deep-model run; classical
        # runs use all rows. This keeps the benchmark executable on a workstation.
        for sensor_set in sets:
            for model in models:
                started = time.time()
                try:
                    work = df
                    effective_target = target
                    if filename == 'CWRU_Compact_Feature_Dataset.csv' and model in {'Isolation Forest', '1D-CNN'}:
                        work = work.copy()
                        work['binary_anomaly'] = work[target].astype(str).str.lower().ne('b').astype(int)
                        effective_target = 'binary_anomaly'
                    if model == '1D-CNN' and len(work) > 50000:
                        # Preserve both classes instead of taking a normal-only prefix.
                        groups = []
                        per_class = max(1, 50000 // max(work[effective_target].nunique(), 1))
                        for _, group in work.groupby(effective_target, dropna=False):
                            groups.append(group.sample(min(len(group), per_class), random_state=42))
                        work = pd.concat(groups, ignore_index=True)
                    task = 'unsupervised' if model in {'Isolation Forest', 'Local Outlier Factor', 'Autoencoder'} else 'supervised'
                    result = run_experiment(work, effective_target, sensor_set, model, task_type=task, test_size=.2, seed=42, cv_folds=3)
                    rows.append({'dataset': filename, 'target': target, 'model': model,
                                 'parameter_count': len(sensor_set), 'features': '|'.join(sensor_set),
                                 'rows_used': len(work), 'status': 'complete',
                                 'elapsed_seconds': round(time.time()-started, 2), **result['metrics']})
                    print('DONE', filename, model, len(sensor_set))
                except Exception as exc:
                    rows.append({'dataset': filename, 'target': target, 'model': model,
                                 'parameter_count': len(sensor_set), 'features': '|'.join(sensor_set),
                                 'rows_used': len(df), 'status': 'error', 'error': str(exc),
                                 'elapsed_seconds': round(time.time()-started, 2)})
                    print('ERROR', filename, model, len(sensor_set), exc)
    pd.DataFrame(rows).to_csv(OUT / 'five_dataset_benchmark.csv', index=False)
    (OUT / 'five_dataset_benchmark.json').write_text(json.dumps(rows, indent=2), encoding='utf-8')
    print(f'Wrote {len(rows)} benchmark rows to {OUT}')

if __name__ == '__main__':
    main()
