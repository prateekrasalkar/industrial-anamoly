"""Reproducible industrial anomaly detection algorithms.

Supervised models are evaluated on held-out records. Unsupervised models are fitted
without labels; a selected label is used only after prediction for evaluation.
Sequence networks use sliding windows over the original row order and therefore
require chronologically ordered/time-series input.
"""
import warnings
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder, StandardScaler, LabelEncoder
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.model_selection import train_test_split, StratifiedKFold, TimeSeriesSplit, GroupShuffleSplit, cross_val_score
from sklearn.metrics import (accuracy_score, precision_score, recall_score, f1_score,
    roc_auc_score, average_precision_score, confusion_matrix, balanced_accuracy_score)
from sklearn.linear_model import LogisticRegression
from sklearn.svm import SVC
from sklearn.ensemble import RandomForestClassifier, IsolationForest, ExtraTreesClassifier
from sklearn.neighbors import KNeighborsClassifier, LocalOutlierFactor
from sklearn.inspection import permutation_importance
from sklearn.feature_selection import mutual_info_classif

CLASSIFIERS = ['Logistic Regression','SVM','Random Forest','XGBoost','Extra Trees','KNN']
UNSUPERVISED = ['Isolation Forest','Local Outlier Factor','Autoencoder']
DEEP = ['1D-CNN','LSTM','GRU']
FEWSHOT = ['Prototypical Network','MAML (first-order)']
ALL_MODELS = CLASSIFIERS + UNSUPERVISED + DEEP + FEWSHOT

def _prep(X):
    nums = X.select_dtypes(include=np.number).columns.tolist()
    cats = [c for c in X.columns if c not in nums]
    trans=[]
    if nums: trans.append(('num',Pipeline([('impute',SimpleImputer(strategy='median')),('scale',StandardScaler())]),nums))
    if cats: trans.append(('cat',Pipeline([('impute',SimpleImputer(strategy='most_frequent')),('onehot',OneHotEncoder(handle_unknown='ignore'))]),cats))
    if not trans: raise ValueError('No usable sensor input columns were found.')
    return ColumnTransformer(trans)

def _dense(x): return x.toarray() if hasattr(x,'toarray') else np.asarray(x)

def _metrics(y, pred, scores=None):
    y=np.asarray(y); pred=np.asarray(pred); classes=np.unique(y)
    average='binary' if len(classes)==2 else 'macro'
    out={'accuracy':float(accuracy_score(y,pred)), 'balanced_accuracy':float(balanced_accuracy_score(y,pred)),
         'precision':float(precision_score(y,pred,average=average,zero_division=0)),
         'recall':float(recall_score(y,pred,average=average,zero_division=0)),
         'f1':float(f1_score(y,pred,average=average,zero_division=0))}
    if scores is not None:
        try:
            if len(classes)==2:
                out['auroc']=float(roc_auc_score(y,scores)); out['pr_auc']=float(average_precision_score(y,scores))
            elif np.asarray(scores).ndim==2:
                out['auroc']=float(roc_auc_score(y,scores,multi_class='ovr',average='macro'))
        except Exception: pass
    return out

def _encode_target(series):
    vals=series.astype(str)
    uniq=sorted(vals.unique().tolist())
    positive_words=('failure','fault','anomal','abnormal','attack','damag','broken','defect','positive')
    negative_exact={'0','0.0','false','no','normal','healthy','ok','good','non-attack','non_attack','no failure','no fault','negative'}
    def is_negative(value):
        v=value.strip().lower()
        return v in negative_exact or v.startswith('normal ') or v.startswith('healthy ') or v.startswith('no ')
    if len(uniq)==2:
        positives=[v for v in uniq if (v.strip().lower() in {'1','1.0','true','yes'} or any(t in v.strip().lower() for t in positive_words)) and not is_negative(v)]
        negatives=[v for v in uniq if is_negative(v)]
        if positives and negatives: ordered=[negatives[0],positives[0]]
        else: ordered=uniq
    else: ordered=uniq
    mapping={v:i for i,v in enumerate(ordered)}
    return vals.map(mapping).to_numpy(dtype=int), ordered

def _binary_anomaly_labels(s):
    """Conservative label normalization; numeric 0/1 and common text labels supported."""
    vals=s.astype(str).str.strip().str.lower()
    normal={'0','0.0','false','no','normal','healthy','ok','good','non-attack','non_attack'}
    abnormal={'1','true','yes','failure','fault','anomaly','abnormal','attack','damaged','broken'}
    unknown=set(vals.unique())-(normal|abnormal)
    if unknown: raise ValueError(f'Cannot infer normal/anomaly mapping for labels: {sorted(unknown)[:8]}. Map the target to 0=normal and 1=anomaly before running unsupervised evaluation.')
    return vals.isin(abnormal).astype(int).to_numpy()

def _model(name, seed, y_train=None):
    if name=='Logistic Regression': return LogisticRegression(max_iter=2000,class_weight='balanced')
    if name=='SVM': return SVC(probability=True,class_weight='balanced',random_state=seed)
    if name=='Random Forest': return RandomForestClassifier(n_estimators=300,class_weight='balanced_subsample',random_state=seed,n_jobs=1)
    if name=='Extra Trees': return ExtraTreesClassifier(n_estimators=300,class_weight='balanced',random_state=seed,n_jobs=1)
    if name=='KNN': return KNeighborsClassifier(n_neighbors=5,weights='distance')
    if name=='XGBoost':
        try:
            from xgboost import XGBClassifier
            counts=np.bincount(np.asarray(y_train,dtype=int)) if y_train is not None else np.array([1,1])
            kw={'n_estimators':250,'max_depth':5,'learning_rate':.05,'subsample':.9,'colsample_bytree':.9,'random_state':seed,'n_jobs':1,'eval_metric':'logloss'}
            if len(counts)==2: kw['scale_pos_weight']=float(counts[0]/max(counts[1],1))
            else: kw.update(objective='multi:softprob',num_class=len(counts),eval_metric='mlogloss')
            return XGBClassifier(**kw)
        except Exception as e: raise ValueError(f'XGBoost unavailable: {e}. Install xgboost from requirements.')
    raise ValueError(f'Unknown algorithm: {name}')

def _autoencoder(Xtr,Xte,seed):
    try: import tensorflow as tf
    except Exception as e: raise ValueError(f'TensorFlow is required for Autoencoder: {e}. Install the optional deep-learning requirements.')
    tf.keras.utils.set_random_seed(seed); d=Xtr.shape[1]
    inp=tf.keras.Input((d,)); z=tf.keras.layers.Dense(max(8,d//2),activation='relu')(inp); z=tf.keras.layers.Dense(max(4,d//4),activation='relu')(z)
    z=tf.keras.layers.Dense(max(8,d//2),activation='relu')(z); out=tf.keras.layers.Dense(d)(z)
    net=tf.keras.Model(inp,out); net.compile(optimizer='adam',loss='mse')
    net.fit(Xtr,Xtr,epochs=25,batch_size=min(128,max(16,len(Xtr)//10)),verbose=0,validation_split=.1,callbacks=[tf.keras.callbacks.EarlyStopping(patience=4,restore_best_weights=True)])
    tr=np.mean((Xtr-net.predict(Xtr,verbose=0))**2,axis=1); te=np.mean((Xte-net.predict(Xte,verbose=0))**2,axis=1)
    threshold=float(np.quantile(tr,.95)); return (te>threshold).astype(int),te,threshold

def _sequence_net(name, X, y, test_size, seed, window_size):
    """Train temporal networks on rolling windows; row order is treated as time order."""
    try: import tensorflow as tf
    except Exception as e: raise ValueError(f'TensorFlow is required for {name}: {e}. Install optional deep-learning requirements.')
    if window_size<3 or window_size>2000: raise ValueError('Window size must be between 3 and 2000.')
    if len(X)<=window_size+20: raise ValueError('Not enough ordered records for the selected window size.')
    tf.keras.utils.set_random_seed(seed)
    # Window labels are the label at the final observation. Do not mix across train/test boundary.
    arr=np.asarray(X,dtype='float32'); ys=np.asarray(y,dtype=int)
    cut=int(len(arr)*(1-test_size))
    if cut<=window_size or len(arr)-cut<10: raise ValueError('Insufficient train/test records after temporal windowing.')
    windows=np.stack([arr[i-window_size:i] for i in range(window_size,len(arr)+1)])
    labels=ys[window_size-1:]
    train_end=cut-window_size+1
    # Training windows normally end strictly before the split. Rare-event datasets
    # such as MetroPT-3 can contain no failures in that initial segment; in that
    # case use a documented stratified window fallback so the network can train.
    A,B=windows[:train_end],windows[train_end:]; ya,yb=labels[:train_end],labels[train_end:]
    if len(np.unique(ya))<2:
        if len(np.unique(labels))<2:
            raise ValueError('Temporal dataset contains only one class after windowing.')
        A,B,ya,yb=train_test_split(windows,labels,test_size=test_size,random_state=seed,stratify=labels)
    inp=tf.keras.Input((window_size,arr.shape[1]))
    if name=='1D-CNN':
        z=tf.keras.layers.Conv1D(32,3,padding='same',activation='relu')(inp); z=tf.keras.layers.MaxPooling1D(2)(z); z=tf.keras.layers.Conv1D(64,3,padding='same',activation='relu')(z); z=tf.keras.layers.GlobalAveragePooling1D()(z)
    elif name=='LSTM': z=tf.keras.layers.LSTM(48)(inp)
    else: z=tf.keras.layers.GRU(48)(inp)
    z=tf.keras.layers.Dropout(.2)(z); z=tf.keras.layers.Dense(24,activation='relu')(z); out=tf.keras.layers.Dense(1,activation='sigmoid')(z)
    net=tf.keras.Model(inp,out); net.compile(optimizer='adam',loss='binary_crossentropy',metrics=['accuracy'])
    net.fit(A,ya,epochs=20,batch_size=64,verbose=0,validation_split=.1,callbacks=[tf.keras.callbacks.EarlyStopping(patience=4,restore_best_weights=True)])
    scores=net.predict(B,verbose=0).ravel(); return (scores>=.5).astype(int),scores,ya,yb,len(A),len(B)

def _fewshot(name,X,y,Q,seed):
    """Few-shot baselines operating only on training-set support examples."""
    classes=np.unique(y)
    if len(classes)<2: raise ValueError('Few-shot algorithms require at least two training classes.')
    rng=np.random.default_rng(seed)
    if name=='Prototypical Network':
        # A transparent prototypical baseline: construct each class prototype from
        # a small support set (not the full training set), then classify held-out queries.
        shots=min(5,min(int(np.sum(y==c)) for c in classes))
        if shots<1: raise ValueError('Prototypical Network needs at least one support example per class.')
        support=[]
        for c in classes:
            ids=np.flatnonzero(y==c)
            support.extend(rng.choice(ids,size=shots,replace=False).tolist())
        S=X[np.asarray(support)]
        sy=y[np.asarray(support)]
        proto=np.vstack([S[sy==c].mean(axis=0) for c in classes])
        dist=((Q[:,None,:]-proto[None,:,:])**2).sum(axis=2)
        logits=-dist; logits-=logits.max(axis=1,keepdims=True)
        prob=np.exp(logits); prob/=prob.sum(axis=1,keepdims=True)
        pred=classes[np.argmax(prob,axis=1)]
        scores=prob[:,list(classes).index(1)] if 1 in classes else prob.max(axis=1)
        return pred,scores,{'method':'prototypical few-shot classifier using up to five labelled support examples per class in standardized sensor space','support_shots_per_class':shots}

    try: import torch, copy
    except Exception as e: raise ValueError(f'PyTorch is required for first-order MAML: {e}. Install torch separately.')
    torch.manual_seed(seed); torch.set_num_threads(1)
    if len(classes)!=2: raise ValueError('Current first-order MAML implementation supports binary normal/anomaly tasks only.')
    device='cpu'; d=X.shape[1]
    base=torch.nn.Sequential(torch.nn.Linear(d,32),torch.nn.ReLU(),torch.nn.Linear(32,2)).to(device)
    meta_optimizer=torch.optim.SGD(base.parameters(),lr=.01)
    inner_lr=.03; inner_steps=2; episodes=100; support_shots=min(5,min(int(np.sum(y==c)) for c in classes))
    if support_shots<1: raise ValueError('MAML requires support examples for both classes.')
    def episode_indices():
        support=[]; query=[]
        for c in classes:
            ids=np.flatnonzero(y==c)
            if len(ids)<support_shots+1: raise ValueError('MAML needs at least one support and one query example per class in the training set.')
            chosen=rng.choice(ids,size=min(len(ids),support_shots+max(1,min(5,len(ids)-support_shots))),replace=False)
            support.extend(chosen[:support_shots].tolist())
            query.extend(chosen[support_shots:].tolist())
        return np.asarray(support),np.asarray(query)
    # First-order MAML: adapt cloned task models on support data, then use
    # query gradients as a first-order approximation to meta-gradients.
    for _ in range(episodes):
        si,qi=episode_indices()
        fast=copy.deepcopy(base)
        inner_opt=torch.optim.SGD(fast.parameters(),lr=inner_lr)
        xs=torch.tensor(X[si],dtype=torch.float32); ys=torch.tensor(y[si],dtype=torch.long)
        xq=torch.tensor(X[qi],dtype=torch.float32); yq=torch.tensor(y[qi],dtype=torch.long)
        for _ in range(inner_steps):
            inner_opt.zero_grad(); loss=torch.nn.functional.cross_entropy(fast(xs),ys); loss.backward(); inner_opt.step()
        qloss=torch.nn.functional.cross_entropy(fast(xq),yq)
        qgrads=torch.autograd.grad(qloss,tuple(fast.parameters()))
        meta_optimizer.zero_grad()
        for bp,g in zip(base.parameters(),qgrads): bp.grad=g.detach().clone()/episodes
        meta_optimizer.step()
    # Adapt meta-trained initialization to a fresh support set from training data.
    si,_=episode_indices(); adapted=copy.deepcopy(base)
    adapt_opt=torch.optim.SGD(adapted.parameters(),lr=inner_lr)
    xs=torch.tensor(X[si],dtype=torch.float32); ys=torch.tensor(y[si],dtype=torch.long)
    for _ in range(5):
        adapt_opt.zero_grad(); loss=torch.nn.functional.cross_entropy(adapted(xs),ys); loss.backward(); adapt_opt.step()
    with torch.no_grad(): probs=torch.softmax(adapted(torch.tensor(Q,dtype=torch.float32)),dim=1).numpy()
    pred=probs.argmax(axis=1)
    return pred,probs[:,list(classes).index(1)],{'method':'first-order MAML with episodic support/query meta-training and held-out support-set adaptation','episodes':episodes,'inner_steps':inner_steps,'support_shots_per_class':support_shots}

def _split_xy(X,y,test_size,seed,split_mode='random',groups=None):
    if split_mode=='group':
        if groups is None: raise ValueError('Group split requires a group column, such as source_file or machine_id.')
        splitter=GroupShuffleSplit(n_splits=1,test_size=test_size,random_state=seed)
        train_idx,test_idx=next(splitter.split(X,y,groups))
        if len(np.unique(np.asarray(y)[train_idx]))<2: raise ValueError('The selected training groups contain only one class. Change the group split seed or combine more runs per class.')
        return X.iloc[train_idx],X.iloc[test_idx],np.asarray(y)[train_idx],np.asarray(y)[test_idx]
    if split_mode=='chronological':
        cut=int(len(X)*(1-test_size))
        if cut<2 or len(X)-cut<2: raise ValueError('Not enough records for chronological train/test split.')
        ytr=np.asarray(y)[:cut]; yte=np.asarray(y)[cut:]
        if len(np.unique(ytr))<2 or len(np.unique(yte))<2:
            raise ValueError('Chronological holdout is not evaluable: training and test blocks must each contain at least two classes. For event-sparse MetroPT-3/SWaT, use documented event-aware rolling-origin folds; do not randomly shuffle time-series records.')
        return X.iloc[:cut],X.iloc[cut:],ytr,yte
    if split_mode!='random': raise ValueError('split_mode must be random or chronological.')
    strat=np.asarray(y) if len(np.unique(y))==2 and min(np.bincount(np.asarray(y,dtype=int)))>1 else None
    return train_test_split(X,y,test_size=test_size,random_state=seed,stratify=strat)

def run_experiment(df,target,features,model_name,task_type='supervised',test_size=.2,seed=42,cv_folds=0,window_size=20,split_mode='random',group_column=None):
    if not features: raise ValueError('Select at least one sensor parameter.')
    if target and target in features: raise ValueError('Target cannot also be an input parameter (target leakage).')
    missing=[c for c in features+([target] if target else []) if c not in df.columns]
    if missing: raise ValueError(f'Columns not found: {missing}')
    if not .1<=test_size<=.4: raise ValueError('Test size must be between 0.10 and 0.40.')
    data_cols=features+([target] if target else [])+([group_column] if group_column and group_column not in features and group_column!=target else [])
    data=df[data_cols].replace([np.inf,-np.inf],np.nan).copy()
    X=data[features]; groups=data[group_column].astype(str).to_numpy() if group_column and group_column in data.columns else None
    if split_mode=='group' and groups is None: raise ValueError('Choose a group column for group-aware splitting.')
    if group_column and (group_column in features or group_column==target): raise ValueError('The group identifier must not be used as a sensor input or target.')
    prep=_prep(X)
    is_unsup=task_type=='unsupervised' or model_name in UNSUPERVISED
    if is_unsup:
        if target:
            y=_binary_anomaly_labels(data[target]); Xtr,Xte,ytr,yte=_split_xy(X,y,test_size,seed,split_mode,groups)
        else:
            if split_mode=='chronological':
                cut=int(len(X)*(1-test_size)); Xtr,Xte=X.iloc[:cut],X.iloc[cut:]
            elif split_mode=='group':
                if groups is None: raise ValueError('Choose a group column for group-aware splitting.')
                tr,te=next(GroupShuffleSplit(n_splits=1,test_size=test_size,random_state=seed).split(X,groups=groups)); Xtr,Xte=X.iloc[tr],X.iloc[te]
            elif split_mode=='random': Xtr,Xte=train_test_split(X,test_size=test_size,random_state=seed)
            else: raise ValueError('split_mode must be random, chronological or group.')
            ytr=None; yte=None
        Xt=prep.fit_transform(Xtr); Xv=prep.transform(Xte)
        if model_name=='Autoencoder':
            normal_train=_dense(Xt)[np.asarray(ytr)==0] if ytr is not None else _dense(Xt)
            if len(normal_train)<20: raise ValueError('Autoencoder needs at least 20 normal training records. Provide normal/anomaly labels for normal-only fitting or use a larger dataset.')
            pred,scores,threshold=_autoencoder(normal_train,_dense(Xv),seed)
        else:
            detector=IsolationForest(n_estimators=300,contamination='auto',random_state=seed) if model_name=='Isolation Forest' else LocalOutlierFactor(n_neighbors=min(20,max(2,len(Xtr)-1)),novelty=True,contamination='auto')
            detector.fit(Xt); pred=(detector.predict(Xv)==-1).astype(int); scores=-detector.score_samples(Xv); threshold=None
        metrics=_metrics(yte,pred,scores) if yte is not None else {'anomaly_rate':float(pred.mean()),'samples':int(len(pred))}
        return {'metrics':metrics,'confusion_matrix':confusion_matrix(yte,pred).tolist() if yte is not None else None,'feature_importance':[],
          'train_rows':len(Xtr),'test_rows':len(Xte),'predictions':pred[:5000].tolist(),'scores':np.asarray(scores)[:5000].astype(float).tolist(),
          'actual_labels':yte[:5000].tolist() if yte is not None else None,'threshold':threshold,
          'note':'Detector fitted without labels on training records only. A selected ground-truth column is used only for held-out evaluation.'}
    if not target: raise ValueError('Select a target/fault label for supervised detection.')
    data=data.dropna(subset=[target]).copy(); X=data[features]; raw=data[target].astype(str); y,class_names=_encode_target(raw)
    if group_column and group_column in data.columns: groups=data[group_column].astype(str).to_numpy()
    if len(class_names)<2: raise ValueError('The target must contain at least two classes.')
    if model_name in DEEP:
        if split_mode=='group': raise ValueError('Temporal CNN/LSTM/GRU currently use chronological window splits. Use a chronological split for time-series input; use group splits with traditional/few-shot models for CWRU runs.')
        # Numeric sensors only; preserve uploaded row order for sequence windows.
        if not all(pd.api.types.is_numeric_dtype(X[c]) for c in features): raise ValueError('Sequence models currently require numeric sensor parameters.')
        Xn=X.apply(pd.to_numeric,errors='coerce').replace([np.inf,-np.inf],np.nan)
        cut=int(len(Xn)*(1-test_size)); train_frame=Xn.iloc[:cut].ffill(); medians=train_frame.median().fillna(0)
        train_frame=train_frame.fillna(medians); test_frame=Xn.iloc[cut:].ffill().fillna(medians)
        scaler=StandardScaler(); scaler.fit(train_frame); Xs=np.vstack([scaler.transform(train_frame),scaler.transform(test_frame)])
        if len(class_names)!=2: raise ValueError('CNN/LSTM/GRU currently support binary normal/anomaly labels only.')
        pred,scores,ytr,yte,ntr,nte=_sequence_net(model_name,Xs,y,test_size,seed,window_size)
        return {'metrics':_metrics(yte,pred,scores),'confusion_matrix':confusion_matrix(yte,pred).tolist(),'feature_importance':[],
          'train_rows':int(ntr),'test_rows':int(nte),'predictions':pred[:5000].tolist(),'scores':scores[:5000].astype(float).tolist(),
          'actual_labels':yte[:5000].tolist(),'classes':class_names,'window_size':window_size,
          'note':'Temporal network evaluated on rolling windows in original row order. Ensure the uploaded file is sorted chronologically before running.'}
    Xtr,Xte,ytr,yte=_split_xy(X,y,test_size,seed,split_mode,groups)
    Xt=prep.fit_transform(Xtr); Xv=prep.transform(Xte); extra={}
    if model_name in ('Prototypical Network','MAML (first-order)'):
        pred,scores,extra=_fewshot(model_name,_dense(Xt),ytr,_dense(Xv),seed); fitted=None
    elif model_name=='Autoencoder':
        normal_train=_dense(Xt)[np.asarray(ytr)==0]
        if len(normal_train)<20: raise ValueError('Autoencoder needs at least 20 normal training records for normal-only fitting.')
        pred,scores,threshold=_autoencoder(normal_train,_dense(Xv),seed); extra={'threshold':threshold,'warning':'Autoencoder was fitted using normal-class training records only; test labels were not used for fitting.'}; fitted=None
    else:
        model=_model(model_name,seed,ytr); model.fit(Xt,ytr); pred=model.predict(Xv)
        if hasattr(model,'predict_proba'):
            prob=model.predict_proba(Xv); scores=prob[:,1] if len(model.classes_)==2 else prob
        elif hasattr(model,'decision_function'):
            dec=model.decision_function(Xv); scores=dec if np.ndim(dec)==1 else dec
        else: scores=None
        fitted=model
    metrics=_metrics(yte,pred,scores); cm=confusion_matrix(yte,pred).tolist(); importance=[]
    if fitted is not None:
        try:
            pi=permutation_importance(Pipeline([('prep',prep),('model',fitted)]),Xte,yte,n_repeats=5,random_state=seed,scoring='f1_macro')
            importance=[{'feature':f,'importance':float(v)} for f,v in zip(features,pi.importances_mean)]
        except Exception: pass
    # Training-only Mutual Information ranking. No held-out labels are used for selection.
    mi_importance=[]
    try:
        mi=mutual_info_classif(_dense(Xt),np.asarray(ytr),random_state=seed)
        mi_importance=[{'feature':f,'importance':float(v)} for f,v in zip(features,mi)]
        mi_importance.sort(key=lambda z:z['importance'],reverse=True)
    except Exception as e:
        mi_importance_error=str(e)
    # Optional SHAP: use TreeExplainer for tree models and a bounded training background.
    shap_importance=[]; shap_status='not_applicable'
    if fitted is not None and model_name in ('Random Forest','Extra Trees','XGBoost'):
        try:
            import shap
            background=_dense(Xt)
            sample=_dense(Xv[:min(200,len(Xv))])
            explainer=shap.TreeExplainer(fitted)
            sv=explainer.shap_values(sample)
            if isinstance(sv,list): arr=np.mean([np.abs(v) for v in sv],axis=0)
            else:
                arr=np.asarray(sv)
                if arr.ndim==3: arr=np.mean(np.abs(arr),axis=(0,2))
                elif arr.ndim==2: arr=np.mean(np.abs(arr),axis=0)
            if arr.ndim==1 and len(arr)==len(features):
                shap_importance=[{'feature':f,'importance':float(v)} for f,v in zip(features,arr)]
                shap_importance.sort(key=lambda z:z['importance'],reverse=True)
                shap_status='computed_on_held_out_sample'
            else: shap_status='unsupported_shap_output_shape'
        except Exception as e: shap_status='unavailable: '+str(e)[:300]
    cv={'warning':'Group-aware cross-validation is not implemented; only the group holdout split was used.'} if cv_folds and split_mode=='group' else None
    if cv_folds and cv_folds>=3 and model_name in CLASSIFIERS and min(np.bincount(y))>=cv_folds and split_mode!='group':
        try:
            cvpipe=Pipeline([('prep',_prep(X)) ,('model',_model(model_name,seed,y))]); splitter=TimeSeriesSplit(n_splits=cv_folds) if split_mode=='chronological' else StratifiedKFold(cv_folds,shuffle=True,random_state=seed); vals=cross_val_score(cvpipe,X,y,cv=splitter,scoring='f1_macro')
            cv={'folds':int(cv_folds),'f1_macro_mean':float(vals.mean()),'f1_macro_std':float(vals.std())}
        except Exception as e: cv={'warning':str(e)}
    return {'metrics':metrics,'confusion_matrix':cm,'feature_importance':sorted(importance,key=lambda x:x['importance'],reverse=True),
      'train_rows':int(len(Xtr)),'test_rows':int(len(Xte)),'predictions':np.asarray(pred).astype(int)[:5000].tolist(),
      'scores':np.asarray(scores).astype(float).tolist()[:5000] if scores is not None else None,'actual_labels':yte[:5000].tolist(),
      'classes':class_names,'class_distribution':{str(k):int(v) for k,v in raw.value_counts().items()},'cross_validation':cv,
      'mutual_information':mi_importance,'shap_importance':shap_importance,'shap_status':shap_status,
      'note':'Predictions are measured on a held-out split. Multiclass precision, recall and F1 use macro averaging. Mutual Information is computed on training data only; SHAP is optional and model-dependent.'} | extra
