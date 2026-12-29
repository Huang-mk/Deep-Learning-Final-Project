"""Train the small line-pair network and export deterministic NumPy weights."""
from pathlib import Path
import argparse
import hashlib
import json
import numpy as np
import torch
from torch import nn

ROOT=Path(__file__).resolve().parents[1]
CACHE=ROOT/'training/.cache/doclaynet'


def evaluate(net,rows):
    net.eval()
    with torch.no_grad():
        truth=rows[:,-1].bool()
        probabilities=net(rows[:,:-1]).squeeze(1).sigmoid()
        pred=probabilities>=.5
        tp=int((truth & pred).sum())
        fp=int((~truth & pred).sum())
        fn=int((truth & ~pred).sum())
        tn=len(rows)-tp-fp-fn
        return dict(accuracy=float((truth==pred).float().mean()),
                    balanced_accuracy=.5*(tp/max(1,tp+fn)+tn/max(1,tn+fp)),
                    correct_joins=tp,wrong_joins=fp,missed_joins=fn,correct_splits=tn)


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--epochs',type=int,default=32)
    cli.add_argument('--device',default='cuda' if torch.cuda.is_available() else 'cpu')
    args=cli.parse_args()
    torch.manual_seed(3050)
    torch.set_num_threads(4)
    manifest=CACHE/'shards.json'
    files=[CACHE/name for name in json.loads(manifest.read_text())] if manifest.exists() else sorted(CACHE.glob("cells-*.npz"))
    def read(split):
        arrays=[]
        for path in files:
            with np.load(path,allow_pickle=False) as shard:
                if split in shard:
                    arrays.append(shard[split])
        return torch.tensor(np.concatenate(arrays),device=args.device)
    train,val,test=map(read,['train','val','test'])
    info=dict(dataset="DocLayNet 1.0",seed=3050,device=args.device,
              pages=json.loads((CACHE/'pages.json').read_text()),
              pairs=dict(train=len(train),val=len(val),test=len(test)),
              classes=['different block','same block'],history=[])
    if args.device=='cuda':
        info['gpu']=torch.cuda.get_device_name()
    print(info,flush=True)
    net=nn.Sequential(nn.Linear(15,48),nn.ReLU(),nn.Linear(48,24),nn.ReLU(),nn.Linear(24,1)).to(args.device)
    optim=torch.optim.AdamW(net.parameters(),lr=.004)
    scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(optim,T_max=args.epochs)
    loss_fn=nn.BCEWithLogitsLoss()
    best=-1
    for epoch in range(args.epochs):
        net.train()
        for ids in torch.randperm(len(train),device=args.device).split(8192):
            data=train[ids]
            optim.zero_grad(set_to_none=True)
            loss=loss_fn(net(data[:,:-1]).flatten(),data[:,-1])
            loss.backward()
            optim.step()
        scheduler.step()
        metrics=evaluate(net,val)
        info['history'].append(metrics)
        print(epoch+1,metrics,flush=True)
        if metrics['accuracy']>best:
            best=metrics['accuracy']
            state={name:p.detach().clone() for name,p in net.state_dict().items()}
            info['epoch']=epoch+1
    net.load_state_dict(state)
    info['test']=evaluate(net,test)
    weights={}
    for i,layer in enumerate((net[0],net[2],net[4])):
        weights['w'+str(i)]=layer.weight.detach().cpu().numpy().T
        weights['b'+str(i)]=layer.bias.detach().cpu().numpy()
    tmp=CACHE/'new-paragraph.npz'
    np.savez(tmp,**weights)
    tmp.replace(ROOT/'models/paragraph.npz')
    info['sha256']=hashlib.sha256((ROOT/'models/paragraph.npz').read_bytes()).hexdigest()
    dest=ROOT/'reports/paragraph'
    dest.mkdir(exist_ok=True)
    (dest/'metrics.json').write_text(json.dumps(info,indent=2)+'\n')
    print(info['test'])


if __name__=='__main__':
    main()
