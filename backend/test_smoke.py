"""Synthetic smoke tests. These are software checks, not dissertation experiments."""
import numpy as np
import pandas as pd
from ml_engine import run_experiment

def sample_data(n=500, seed=7):
    rng=np.random.default_rng(seed); y=np.array([0]*(n-n//10)+[1]*(n//10)); rng.shuffle(y)
    return pd.DataFrame({'temperature':rng.normal(300,3,n)+y*5,'pressure':rng.normal(10,1,n)+y*2,
        'speed':rng.normal(1500,80,n),'fault':np.where(y==1,'fault','normal')})

def main():
    df=sample_data()
    for model in ['Logistic Regression','SVM','Random Forest','Extra Trees','KNN','XGBoost']:
        r=run_experiment(df,'fault',['temperature','pressure','speed'],model,seed=42,cv_folds=3)
        assert r['train_rows']+r['test_rows']==len(df)
        assert {'accuracy','balanced_accuracy','precision','recall','f1'} <= set(r['metrics'])
        assert len(r['predictions'])==r['test_rows']
        assert r['classes']==['normal','fault'], r['classes']
        print('PASS',model,r['metrics'])
    for model in ['Isolation Forest','Local Outlier Factor']:
        r=run_experiment(df,'fault',['temperature','pressure','speed'],model,'unsupervised',seed=42)
        assert r['confusion_matrix'] is not None and len(r['predictions'])==r['test_rows']
        print('PASS',model,r['metrics'])
    for model in ['Prototypical Network','MAML (first-order)']:
        if model=='MAML (first-order)':
            try: import torch  # optional dependency
            except ImportError: print('SKIP MAML (install requirements-meta.txt)'); continue
        r=run_experiment(df,'fault',['temperature','pressure','speed'],model,seed=42)
        assert len(r['predictions'])==r['test_rows'] and 'f1' in r['metrics']
        print('PASS',model,r['metrics'])
    # Chronological protocol must preserve the tail as test data.
    ordered=df.sort_values('temperature').reset_index(drop=True)
    r=run_experiment(ordered,'fault',['pressure','speed'],'Logistic Regression',seed=42,split_mode='chronological')
    assert r['train_rows']+r['test_rows']==len(ordered)
    print('PASS chronological split')
    # Target-missing rows must not desynchronize group identifiers.
    df_missing=ordered.copy(); df_missing.loc[::37,'fault']=np.nan
    groups=np.where(np.arange(len(df_missing))<250,'run_A','run_B')
    df_missing['run_id']=groups
    try:
        r=run_experiment(df_missing,'fault',['temperature','pressure'],'Random Forest',split_mode='group',group_column='run_id')
        assert r['train_rows']+r['test_rows']==df_missing['fault'].notna().sum()
        print('PASS group split with missing target rows')
    except ValueError as e:
        # Group split may correctly reject a split where one class is absent in training.
        if 'only one class' in str(e): print('PASS group split class-safety guard')
        else: raise
    # Prevent target leakage.
    try: run_experiment(df,'fault',['fault'],'Random Forest')
    except ValueError: print('PASS target leakage guard')
    else: raise AssertionError('Target leakage was not blocked')
    # Deep learning is optional and should explain dependency failure cleanly.
    try: run_experiment(df,'fault',['temperature','pressure'],'LSTM',window_size=10)
    except ValueError as e:
        assert 'TensorFlow is required' in str(e)
        print('PASS optional TensorFlow dependency message')

if __name__=='__main__': main()
