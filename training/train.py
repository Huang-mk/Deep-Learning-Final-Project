"""Fine-tune a four-class orientation detector. Evaluation uses complete uncropped pages."""
import argparse
import hashlib
import json
import math
import random
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from torchvision.models import mobilenet_v3_small, MobileNet_V3_Small_Weights

from generate import CACHE, PAGES, ROOT, SEED, layouts, PER_LAYOUT

REPORT = ROOT.parent / "reports" / "orientation"
WEIGHTS = CACHE / "best.pt"
MEAN = (.485, .456, .406)
STD = (.229, .224, .225)


def classifier(pretrained=True):
    net = mobilenet_v3_small()
    if pretrained:
        src = MobileNet_V3_Small_Weights.IMAGENET1K_V1.url
        cache = CACHE / src.split("/")[-1]
        if not cache.exists():
            torch.hub.download_url_to_file(src, cache, hash_prefix="047dcff4")
        assert hashlib.sha256(cache.read_bytes()).hexdigest().startswith("047dcff4")
        net.load_state_dict(torch.load(cache, weights_only=True))
    net.classifier[-1] = nn.Linear(net.classifier[-1].in_features, 4)
    return net


def input_split(split):
    ids = [index for index, group in layouts().items() if group == split]
    images = np.concatenate([np.load(PAGES / f"{k:03d}.npy") for k in ids])
    assert images.shape == (PER_LAYOUT*len(ids), 2, 224, 224)
    return torch.as_tensor(images)


def batches(pages, size, train, device):
    n = pages.size(0)
    mean = torch.tensor(MEAN, device=device).view(1,3,1,1)
    std = torch.tensor(STD, device=device).view(1,3,1,1)
    index = torch.randperm(4*n) if train else torch.arange(4*n)
    for indices in index.split(size):
        base, orientation = indices//4, indices%4
        crop = (torch.rand(len(base)) < 0.25).long() if train else torch.zeros_like(base)
        # Keep only the current batch on the GPU to fit laptop GPUs.
        raw = pages[base, crop].to(device).unsqueeze(1).float() / 255
        y = orientation.to(device)
        if train:
            count = len(base)
            angle = (torch.rand(count, device=device)-.5) * .14
            zoom = torch.rand(count, device=device) * .15 + .91
            c, s = torch.cos(angle) * zoom, torch.sin(angle) * zoom
            x0, y0 = (torch.rand(2, count, device=device) - .5) * .08
            matrix = torch.stack((c,-s,x0,s,c,y0), dim=1).view(-1,2,3)
            grid = F.affine_grid(matrix, raw.shape, align_corners=False)
            raw = F.grid_sample(raw, grid, padding_mode="border", align_corners=False)
            raw += torch.randn_like(raw) * .012
            rgb = raw * (.85 + .21 * torch.rand(count,3,1,1, device=device))
        else:
            rgb = raw
        x = (rgb.clamp(0,1) - mean) / std
        x_t = x.transpose(-1,-2)
        x = torch.where((y%2 == 1).view(-1,1,1,1), x_t, x)
        x = torch.where(((y == 1) | (y == 2)).view(-1,1,1,1), x.flip(-1), x)
        x = torch.where((y >= 2).view(-1,1,1,1), x.flip(-2), x)
        yield x.contiguous(memory_format=torch.channels_last), y


@torch.no_grad()
def evaluate(net, pages, size, device):
    net.eval()
    guesses, labels, losses = [], [], []
    for x, y in batches(pages, size, False, device):
        z = net(x)
        losses.append(F.cross_entropy(z, y, reduction="sum").item())
        guesses.extend(z.argmax(1).cpu().tolist())
        labels.extend(y.cpu().tolist())
    mat = np.zeros((4,4), dtype=int)
    np.add.at(mat, (labels, guesses), 1)
    return dict(loss=sum(losses)/len(labels), accuracy=float(mat.trace()/mat.sum()),
                confusion=mat.tolist(), errors=[i for i, (a,b) in enumerate(zip(labels,guesses)) if a != b])


def run(epochs, batch, device):
    torch.manual_seed(SEED)
    random.seed(SEED)
    np.random.seed(SEED)
    torch.set_num_threads(4)
    gpu = device == "cuda"
    hw = torch.cuda.get_device_name() if gpu else "CPU"
    print("Training on", hw)
    net = classifier().to(device=device, memory_format=torch.channels_last)
    optimizer = torch.optim.AdamW(net.parameters(), weight_decay=.01)
    schedule = torch.optim.lr_scheduler.OneCycleLR(
        optimizer, max_lr=.001, epochs=epochs, steps_per_epoch=math.ceil(9600/batch), pct_start=.14)
    scaler = torch.amp.GradScaler("cuda", enabled=gpu)
    train, val = input_split("train"), input_split("val")
    history = []
    best = (-1., -float("inf"))
    REPORT.mkdir(parents=True, exist_ok=True)
    for i in range(epochs):
        start = time.monotonic()
        net.train()
        total, ok, loss_sum = 0, 0, 0.
        for x, y in batches(train, batch, True, device):
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast("cuda", enabled=gpu):
                z = net(x)
                loss = F.cross_entropy(z, y, label_smoothing=.018)
            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()
            schedule.step()
            total += len(y)
            ok += (z.argmax(1) == y).sum().item()
            loss_sum += loss.item()*len(y)
        results = evaluate(net, val, batch, device)
        row = dict(epoch=i+1, train_accuracy=ok/total, train_loss=loss_sum/total,
                   val_accuracy=results["accuracy"], val_loss=results["loss"],
                   seconds=round(time.monotonic()-start, 2))
        history.append(row)
        print(row, flush=True)
        score = results["accuracy"], -results["loss"]
        if score > best:
            best = score
            torch.save(net.state_dict(), WEIGHTS)
            best_epoch = i+1
        meta = dict(seed=SEED, device=hw, epochs=epochs, batch=batch, history=history,
                    peak_cuda_mib=round(torch.cuda.max_memory_allocated()/2**20,1) if gpu else 0,
                    best_epoch=best_epoch, layouts=layouts())
        (REPORT / "history.json").write_text(json.dumps(meta, indent=2))
    net.load_state_dict(torch.load(WEIGHTS, map_location=device, weights_only=True))
    score = evaluate(net, input_split("test"), batch, device)
    print("Holdout", score)
    (REPORT / "test.json").write_text(json.dumps(score, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=12)
    parser.add_argument("--batch", type=int, default=64)
    parser.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    opt = parser.parse_args()
    run(opt.epochs, opt.batch, opt.device)
