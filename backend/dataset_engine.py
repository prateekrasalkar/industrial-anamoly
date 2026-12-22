"""Dataset readers and inspection utilities for industrial condition-monitoring files."""
from pathlib import Path
import io, zipfile
import numpy as np
import pandas as pd

def _read_csv(source):
    try: return pd.read_csv(source, low_memory=False)
    except UnicodeDecodeError:
        if hasattr(source, 'seek'): source.seek(0)
        return pd.read_csv(source, encoding='latin1', low_memory=False)

def _mat_to_frame(path):
    from scipy.io import loadmat
    raw = loadmat(path, squeeze_me=True, struct_as_record=False)
    signals = {}
    for key, value in raw.items():
        if key.startswith('__'): continue
        try: arr = np.asarray(value)
        except Exception: continue
        if not np.issubdtype(arr.dtype, np.number): continue
        arr = np.squeeze(arr)
        if arr.ndim == 1 and arr.size >= 10:
            signals[key] = arr.astype('float64', copy=False)
        elif arr.ndim == 2 and min(arr.shape) == 1 and arr.size >= 10:
            signals[key] = arr.reshape(-1).astype('float64', copy=False)
    if not signals:
        raise ValueError('No simple numeric vibration channels were found in this MAT file. For nested CWRU MAT files, export the selected DE/FE/BA time-series channel to CSV or use the provided CWRU feature-extraction utility.')
    n = min(map(len, signals.values()))
    return pd.DataFrame({k: v[:n] for k, v in signals.items()})

def read_dataset(path: str):
    p = Path(path); ext = p.suffix.lower()
    if ext == '.csv': return _read_csv(p)
    if ext in ('.xlsx', '.xls'): return pd.read_excel(p)
    if ext == '.parquet': return pd.read_parquet(p)
    if ext == '.mat': return _mat_to_frame(p)
    if ext == '.zip':
        with zipfile.ZipFile(p) as z:
            candidates = [n for n in z.namelist() if n.lower().endswith(('.csv','.xlsx','.xls','.parquet')) and not Path(n).name.startswith('._') and '__MACOSX' not in n]
            if not candidates: raise ValueError('ZIP must contain at least one CSV, XLSX, XLS or Parquet file.')
            if len(candidates) > 1:
                # Prefer the shallowest file; report the choice in metadata through source_file.
                candidates.sort(key=lambda n: (len(Path(n).parts), n.lower()))
            name = candidates[0]; data = io.BytesIO(z.read(name)); e = Path(name).suffix.lower()
            if e == '.csv': df = _read_csv(data)
            elif e in ('.xlsx','.xls'): df = pd.read_excel(data)
            else: df = pd.read_parquet(data)
            df.attrs['source_file'] = name
            return df
    raise ValueError('Supported formats: CSV, MAT, XLSX, XLS, Parquet or ZIP containing supported tabular data.')

def inspect_dataframe(df):
    preview = df.head(8).copy().replace({np.nan: None})
    cols = []
    for c in df.columns:
        s = df[c]
        cols.append({'name':str(c), 'dtype':str(s.dtype), 'numeric':bool(pd.api.types.is_numeric_dtype(s)),
                     'missing':int(s.isna().sum()), 'unique':int(s.nunique(dropna=True)),
                     'constant':bool(s.nunique(dropna=True) <= 1)})
    return {'rows':int(len(df)), 'columns':cols, 'preview':preview.to_dict(orient='records'),
            'duplicate_rows':int(df.duplicated().sum()), 'memory_mb':round(float(df.memory_usage(deep=True).sum()/1024**2),3),
            'source_file':df.attrs.get('source_file')}
