"""FastAPI service for the Industrial Machine Anomaly Detection research workspace."""
import csv, io, json, shutil, uuid, itertools
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from dataset_engine import read_dataset, inspect_dataframe
from ml_engine import run_experiment, ALL_MODELS, CLASSIFIERS, UNSUPERVISED, DEEP, FEWSHOT
from database import init_db, engine

BASE=Path(__file__).resolve().parent; DATA_DIR=BASE/'datasets'; DATA_DIR.mkdir(exist_ok=True)
BUNDLED_DIR=BASE/'research_datasets'
app=FastAPI(title='Industrial Machine Anomaly Detection Research Workspace',version='5.0.0',description='Dataset inspection, anomaly prediction, sensor-subset experiments and reproducible model evaluation.')
origins=[x.strip().rstrip('/') for x in __import__('os').getenv('CORS_ORIGINS','http://localhost:3000,http://127.0.0.1:3000').split(',') if x.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://industrial-anomaly.vercel.app",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
DATASETS={}

@app.on_event('startup')
def startup():
    init_db()
    with engine.begin() as c:
        rows=c.execute(text('SELECT dataset_id,name,path FROM datasets')).mappings().all()
    for r in rows:
        if Path(r['path']).exists(): DATASETS[r['dataset_id']]={'path':r['path'],'name':r['name']}

class RunRequest(BaseModel):
    dataset_id:str; target:str|None=None; features:list[str]=Field(min_length=1)
    model:str='Random Forest'; task_type:str='supervised'; test_size:float=Field(default=.2,ge=.1,le=.4)
    seed:int=42; cv_folds:int=Field(default=0,ge=0,le=10); window_size:int=Field(default=20,ge=3,le=2000); split_mode:str='random'; group_column:str|None=None
class BatchRequest(BaseModel):
    dataset_id:str; target:str; features:list[str]=Field(min_length=1); models:list[str]=Field(min_length=1)
    test_size:float=Field(default=.2,ge=.1,le=.4); seed:int=42; cv_folds:int=Field(default=0,ge=0,le=10); split_mode:str='random'; group_column:str|None=None
class SweepRequest(BaseModel):
    dataset_id:str; target:str; features:list[str]=Field(min_length=1,max_length=15)
    model:str='Random Forest'; test_size:float=Field(default=.2,ge=.1,le=.4); seed:int=42; split_mode:str='random'; group_column:str|None=None
    max_runs:int=Field(default=100,ge=1,le=150)

@app.get('/')
def health(): return {'status':'ok','service':'Industrial Machine Anomaly Detection Research Workspace','version':'5.1.0'}
@app.get('/api/models')
def models(): return {'models':ALL_MODELS,'classifiers':CLASSIFIERS,'unsupervised':UNSUPERVISED,'deep_learning':DEEP,'few_shot_meta_learning':FEWSHOT,'notes':{'deep_learning':'Temporal CNN/LSTM/GRU use rolling windows in original row order; sort the dataset by time first.','maml':'First-order MAML is an episodic binary-class baseline; document its assumptions.'}}

def _get_dataset(dataset_id):
    ds=DATASETS.get(dataset_id)
    if not ds or not Path(ds['path']).exists(): raise HTTPException(404,'Dataset is not available. Upload it again; saved experiment history remains available.')
    return ds

@app.post('/api/datasets/upload')
async def upload_dataset(file:UploadFile=File(...)):
    name=Path(file.filename or 'dataset').name; ext=Path(name).suffix.lower()
    if ext not in ['.csv','.mat','.xlsx','.xls','.parquet','.zip']:
        raise HTTPException(400,'Supported formats: CSV, MAT, XLSX, XLS, Parquet and ZIP containing tabular data.')
    did=str(uuid.uuid4()); path=DATA_DIR/f'{did}{ext}'
    try:
        with path.open('wb') as f: shutil.copyfileobj(file.file,f)
        df=read_dataset(str(path))
        if len(df)<10: raise ValueError('Dataset must contain at least 10 records.')
        if len(df.columns)<1: raise ValueError('Dataset has no columns.')
        info=inspect_dataframe(df); DATASETS[did]={'path':str(path),'name':name}
        with engine.begin() as c:
            c.execute(text('INSERT INTO datasets(dataset_id,name,path,row_count,columns_json) VALUES(:id,:name,:path,:rows,:cols)'),{'id':did,'name':name,'path':str(path),'rows':info['rows'],'cols':json.dumps(info['columns'])})
        return {'dataset_id':did,'name':name,**info}
    except HTTPException: path.unlink(missing_ok=True); raise
    except Exception as e: path.unlink(missing_ok=True); raise HTTPException(400,str(e))
    finally: await file.close()

@app.get('/api/datasets')
def dataset_history():
    with engine.begin() as c: rows=c.execute(text('SELECT dataset_id,name,row_count,created_at FROM datasets ORDER BY created_at DESC')).mappings().all()
    return [dict(x) for x in rows]

@app.get('/api/datasets/bundled')
def bundled_datasets():
    """List the five reproducible research datasets packaged with the platform."""
    return [{'dataset_id': f'bundled-{p.stem}', 'name': p.name, 'path': str(p), 'available': p.exists()}
            for p in sorted(BUNDLED_DIR.glob('*.csv'))]

@app.post('/api/datasets/bundled/register')
def register_bundled_dataset(dataset_id: str):
    """Register one packaged dataset so it can be used by run and sweep endpoints."""
    matches = {f'bundled-{p.stem}': p for p in BUNDLED_DIR.glob('*.csv')}
    path = matches.get(dataset_id)
    if path is None or not path.exists():
        raise HTTPException(404, 'Bundled dataset not found.')
    try:
        df = read_dataset(str(path)); info = inspect_dataframe(df)
        DATASETS[dataset_id] = {'path': str(path), 'name': path.name}
        with engine.begin() as c:
            params = {'id': dataset_id, 'name': path.name, 'path': str(path), 'rows': info['rows'],
                      'cols': json.dumps(info['columns'])}
            exists = c.execute(text('SELECT dataset_id FROM datasets WHERE dataset_id=:id'), {'id': dataset_id}).first()
            if exists:
                c.execute(text('''UPDATE datasets SET name=:name,path=:path,row_count=:rows,columns_json=:cols
                    WHERE dataset_id=:id'''), params)
            else:
                c.execute(text('''INSERT INTO datasets(dataset_id,name,path,row_count,columns_json)
                    VALUES(:id,:name,:path,:rows,:cols)'''), params)
        return {'dataset_id': dataset_id, 'name': path.name, **info}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.get('/api/datasets/{dataset_id}/profile')
def dataset_profile(dataset_id:str):
    ds=_get_dataset(dataset_id)
    try:
        df=read_dataset(ds['path']); return {'dataset_id':dataset_id,'name':ds['name'],**inspect_dataframe(df),
          'numeric_summary':df.describe(include='number').replace({float('nan'):None}).to_dict()}
    except Exception as e: raise HTTPException(400,str(e))

def _save_run(dataset_id,ds,target,features,model,task_type,test_size,seed,cv_folds=0,window_size=20,split_mode='random',group_column=None):
    df=read_dataset(ds['path'])
    result=run_experiment(df,target,features,model,task_type,test_size,seed,cv_folds,window_size,split_mode,group_column)
    prediction_summary={'predictions':result.get('predictions',[])[:5000], 'scores':result.get('scores',[])[:5000] if result.get('scores') is not None else None,
        'actual_labels':result.get('actual_labels',[])[:5000] if result.get('actual_labels') is not None else None,'classes':result.get('classes'), 'threshold':result.get('threshold')}
    config={'test_size':test_size,'seed':seed,'cv_folds':cv_folds,'window_size':window_size,'split_mode':split_mode,'group_column':group_column}
    record={'dataset_id':dataset_id,'dataset_name':ds['name'],'dataset_type':'uploaded','target':target or 'Unsupervised','model':model,'task_type':task_type,
        'parameters':features,'metrics':result['metrics'],'confusion_matrix':result.get('confusion_matrix'),'feature_importance':result.get('feature_importance',[]),
        'train_rows':result.get('train_rows'),'test_rows':result.get('test_rows'),'prediction_summary':prediction_summary,'config':config}
    with engine.begin() as c:
        q=c.execute(text('''INSERT INTO experiments(dataset_id,dataset_name,dataset_type,target,model,task_type,parameters,metrics,confusion_matrix,feature_importance,train_rows,test_rows,prediction_summary,config)
        VALUES(:dataset_id,:dataset_name,:dataset_type,:target,:model,:task_type,:parameters,:metrics,:cm,:fi,:train_rows,:test_rows,:pred,:config)
        RETURNING id'''),
        {**record,'parameters':json.dumps(features),'metrics':json.dumps(result['metrics']),'cm':json.dumps(record['confusion_matrix']),'fi':json.dumps(record['feature_importance']),
         'pred':json.dumps(prediction_summary),'config':json.dumps(config)})
        eid=q.scalar_one()
    return {'id':eid,**record,**result}

@app.post('/api/experiments/run')
def run(req:RunRequest):
    ds=_get_dataset(req.dataset_id)
    task=req.task_type
    if req.model in UNSUPERVISED: task='unsupervised'
    elif task=='unsupervised': raise HTTPException(400,'For unsupervised learning, choose Isolation Forest, Local Outlier Factor or Autoencoder.')
    try: return _save_run(req.dataset_id,ds,req.target,req.features,req.model,task,req.test_size,req.seed,req.cv_folds,req.window_size,req.split_mode,req.group_column)
    except Exception as e: raise HTTPException(400,str(e))

@app.post('/api/experiments/compare-models')
def compare_models(req:BatchRequest):
    ds=_get_dataset(req.dataset_id)
    if len(req.models)>8: raise HTTPException(400,'Run at most eight models in one batch to avoid exhausting system memory.')
    out=[]
    for model in req.models:
        try:
            task='unsupervised' if model in UNSUPERVISED else 'supervised'
            out.append(_save_run(req.dataset_id,ds,req.target,req.features,model,task,req.test_size,req.seed,req.cv_folds,20,req.split_mode,req.group_column))
        except Exception as e: out.append({'model':model,'error':str(e)})
    return {'results':out}

@app.post('/api/experiments/parameter-sweep')
def parameter_sweep(req:SweepRequest):
    """Run all 1-, 2-, 3-, and 4-sensor subsets plus the complete selected sensor set."""
    ds=_get_dataset(req.dataset_id); fs=req.features
    if req.model in UNSUPERVISED: raise HTTPException(400,'Parameter subset sweep is intended for supervised classifiers; run unsupervised detectors separately for each sensor configuration.')
    combos=[]
    for k in (1,2,3,4):
        if len(fs) >= k: combos.extend(list(itertools.combinations(fs,k)))
    full=tuple(fs)
    if full not in combos: combos.append(full)
    # Remove duplicate tuples while preserving order; avoid an accidental unbounded job.
    combos=list(dict.fromkeys(combos))
    if len(combos)>req.max_runs: raise HTTPException(400,f'This selection produces {len(combos)} runs. Increase max_runs (up to 150) or select fewer sensors.')
    results=[]
    for combo in combos:
        try:
            r=_save_run(req.dataset_id,ds,req.target,list(combo),req.model,'supervised',req.test_size,req.seed,0,20,req.split_mode,req.group_column)
            results.append({'id':r['id'],'parameters':list(combo),'parameter_count':len(combo),'model':req.model,'metrics':r['metrics'],'error':None})
        except Exception as e: results.append({'parameters':list(combo),'parameter_count':len(combo),'model':req.model,'error':str(e)})
    return {'dataset_name':ds['name'],'model':req.model,'total_configurations':len(combos),'completed':sum(x.get('error') is None for x in results),'results':results}

def _decode(row):
    d=dict(row)
    for k,default in [('parameters',[]),('metrics',{}),('confusion_matrix',None),('feature_importance',[]),('prediction_summary',{}),('config',{})]:
        try: d[k]=json.loads(d[k]) if d.get(k) else default
        except Exception: d[k]=default
    return d
@app.get('/api/experiments/history')
def history():
    with engine.begin() as c: rows=c.execute(text('SELECT * FROM experiments ORDER BY id DESC')).mappings().all()
    return [_decode(r) for r in rows]
@app.get('/api/experiments/compare/selected')
def compare(ids:str):
    wanted=[int(x) for x in ids.split(',') if x.strip().isdigit()]
    if not wanted: return []
    if len(wanted)>100: raise HTTPException(400,'Select no more than 100 experiment IDs.')
    with engine.begin() as c: rows=c.execute(text('SELECT * FROM experiments WHERE id IN ('+','.join(map(str,wanted))+') ORDER BY id')).mappings().all()
    return [_decode(r) for r in rows]
@app.get('/api/experiments/{experiment_id}')
def detail(experiment_id:int):
    with engine.begin() as c: r=c.execute(text('SELECT * FROM experiments WHERE id=:id'),{'id':experiment_id}).mappings().first()
    if not r: raise HTTPException(404,'Experiment not found')
    return _decode(r)
@app.get('/api/experiments/{experiment_id}/predictions.csv')
def prediction_csv(experiment_id:int):
    with engine.begin() as c: r=c.execute(text('SELECT * FROM experiments WHERE id=:id'),{'id':experiment_id}).mappings().first()
    if not r: raise HTTPException(404,'Experiment not found')
    d=_decode(r); p=d.get('prediction_summary') or {}; preds=p.get('predictions') or []; scores=p.get('scores') or []; actual=p.get('actual_labels') or []
    s=io.StringIO(); w=csv.writer(s); w.writerow(['test_record_index','actual_encoded_label','predicted_label','anomaly_score'])
    for i,v in enumerate(preds): w.writerow([i,actual[i] if i<len(actual) else '',v,scores[i] if i<len(scores) else ''])
    s.seek(0); return StreamingResponse(iter([s.getvalue()]),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename=experiment_{experiment_id}_predictions.csv'})
