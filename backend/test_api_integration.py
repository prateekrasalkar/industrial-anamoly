"""Local API integration smoke test using synthetic data only."""
import os, tempfile, io
from pathlib import Path
import numpy as np
import pandas as pd

TMP = tempfile.TemporaryDirectory()
os.environ['DATABASE_URL'] = f"sqlite:///{Path(TMP.name) / 'integration.db'}"
from fastapi.testclient import TestClient
from main import app

rng = np.random.default_rng(17)
n = 360
y = np.array([0] * 324 + [1] * 36)
rng.shuffle(y)
df = pd.DataFrame({
    'temperature': rng.normal(300, 3, n) + y * 5,
    'pressure': rng.normal(10, 1, n) + y * 2,
    'speed': rng.normal(1500, 70, n),
    'machine_condition': np.where(y == 1, 'failure', 'normal')
})

with TestClient(app) as client:
    response = client.post('/api/datasets/upload', files={'file': ('synthetic.csv', df.to_csv(index=False), 'text/csv')})
    assert response.status_code == 200, response.text
    did = response.json()['dataset_id']
    payload = {'dataset_id': did, 'target': 'machine_condition', 'features': ['temperature','pressure','speed'], 'model': 'Random Forest', 'task_type': 'supervised', 'test_size': .2, 'seed': 42}
    run = client.post('/api/experiments/run', json=payload)
    assert run.status_code == 200, run.text
    result = run.json()
    assert result['train_rows'] + result['test_rows'] == n
    assert len(result['predictions']) == result['test_rows']
    detail = client.get(f"/api/experiments/{result['id']}")
    assert detail.status_code == 200 and detail.json()['train_rows'] == result['train_rows']
    csv = client.get(f"/api/experiments/{result['id']}/predictions.csv")
    assert csv.status_code == 200 and 'predicted_label' in csv.text
    sweep = client.post('/api/experiments/parameter-sweep', json={**payload, 'max_runs': 20})
    assert sweep.status_code == 200, sweep.text
    assert sweep.json()['completed'] == 7
    history = client.get('/api/experiments/history')
    assert history.status_code == 200 and len(history.json()) == 8
    print('PASS API dataset upload')
    print('PASS API supervised anomaly/fault experiment')
    print('PASS API saved experiment detail and row counts')
    print('PASS API prediction CSV export')
    print('PASS API 1/2/3/full sensor sweep (duplicate full set removed)')
    print('PASS API experiment history')

TMP.cleanup()
