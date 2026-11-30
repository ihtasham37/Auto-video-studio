# DocuStudio_AI — Runtime Notebooks (Phase 4)

This directory contains the outbound GPU runtime launcher notebooks for **Google Colab** and **Kaggle**.

## Available Launchers

- `DocuStudio_Kaggle_AllInOne.ipynb` — **Option 1 All-in-One Kaggle Engine** (runs Backend + SQLite + FFmpeg + Cloudflare Tunnel + Auto-Paired GPU Worker in one notebook; just paste the printed URL into the Desktop `.exe`)
- `DocuStudio_Colab.ipynb` — Google Colab GPU worker launcher (pairs with an external backend)
- `DocuStudio_Kaggle.ipynb` — Kaggle GPU worker launcher (pairs with an external backend; requires Kaggle Internet ON)

## Option 1: All-in-One Kaggle + Lightweight Laptop `.exe`

1. Open `DocuStudio_Kaggle_AllInOne.ipynb` on Kaggle with **GPU** and **Internet ON**, then click **Run All**.
2. Copy the printed `https://....trycloudflare.com` URL.
3. Paste that URL into the **DocuStudio_AI Desktop `.exe`** on your laptop. Backend, SQLite, FFmpeg, and the Kaggle GPU are immediately connected, and outputs auto-sync to `Documents/DocuStudio_Projects/`.

## How Outbound Pairing Works (External Backend)

1. Open **GPU Runtime** in the DocuStudio_AI web frontend.
2. Select **Google Colab** or **Kaggle Notebook** and click **Generate Pairing Token**.
3. Open the corresponding worker-only notebook (`DocuStudio_Colab.ipynb` or `DocuStudio_Kaggle.ipynb`) and run the cells in order.
4. Paste your reachable FastAPI Backend URL and the one-time pairing token (masked via `getpass`).
5. The notebook runs the shared `runtime_worker` package, inspects multi-GPU/CPU hardware via `torch.cuda`, `nvidia-smi`, and `psutil`, exchanges the pairing token for a short-lived session credential, and maintains authenticated heartbeats.
6. No notebook ports are opened to the public internet. Interrupting the cell or revoking from the studio UI cleanly terminates the session.
