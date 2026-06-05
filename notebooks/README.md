# Notebooks — PoC Laboratuvarı

Statik Kaggle verisi üzerinden Bronze→Silver→Gold + classifier + regressor
pipeline'ını prototipliyoruz.

---

## Çalıştırma Sırası

| # | Notebook | Çıktı |
|---|---|---|
| 00 | `00_kurulum.ipynb` | `data/processed/poc/bronze.parquet` |
| 01 | `01_bronze_inceleme.ipynb` | inspection report |
| 02 | `02_eda_uçuşlar.ipynb` | flight EDA grafikleri |
| 03 | `03_eda_hava_durumu.ipynb` | weather EDA grafikleri |
| 04 | `04_silver_dönüşüm.ipynb` | `data/processed/poc/silver.parquet` |
| 05 | `05_gold_özellik_mühendisliği.ipynb` | `data/processed/poc/gold.parquet` |
| 06 | `06_baseline_random_forest.ipynb` | RF baseline metrics + MLflow run |
| 07 | `07_xgboost_lightgbm_optuna.ipynb` | 4 champion model + 200+ MLflow runs |
| 08 | `08_değerlendirme_yorumlama.ipynb` | test metrics + SHAP + threshold |
| 09 | `09_mlflow_handoff.ipynb` | Registry'de `*-poc@Staging` |

Her notebook bağımsız re-runnable. 00→09 sıralı `Run All` reproducibility için.

---

## İlk Çalıştırma — Adım Adım

### 1. Stack ayakta mı?

```bash
make ps
```

Hepsi `healthy` olmalı, özellikle `mlflow` (notebook'lar `http://mlflow:5050`'e
yazar).

### 2. Bağımlılıklar

```bash
make install         # uv sync --all-extras
```

### 3. Kaggle credential

Kaggle dataset (~1.5GB) indirmek için iki yol:

**A) Kaggle API (önerilen)**

1. https://www.kaggle.com/settings/account → API → "Create New Token"
2. İndirilen `kaggle.json`'u şuraya kopyala:
   ```bash
   mkdir -p ~/.kaggle
   mv ~/Downloads/kaggle.json ~/.kaggle/kaggle.json
   chmod 600 ~/.kaggle/kaggle.json
   ```
3. `00_kurulum.ipynb` otomatik indirir.

**B) Manuel browser**

1. https://www.kaggle.com/datasets/threnjen/2019-airline-delays-and-cancellations
2. "Download" → ZIP'i `data/external/kaggle/` altına unzip
3. `00_kurulum.ipynb` cell'inde `KAGGLE_API = False` yapıp parquet dönüşümü cell'inden başla.

### 4. JupyterLab başlat

```bash
make notebook
```

Tarayıcıda http://localhost:8888 açılır (token terminal çıktısında). Sıralı
açılan 10 notebook'u görürsün.

### 5. 00→09 sırayla Run All

Her notebook bağımsız ama 00→09 sıralı çalıştırmak ilk turda zorunlu (parquet
checkpoint bağımlılığı).

---

## MLflow ile Etkileşim

Notebook'lar `MLFLOW_TRACKING_URI` env'ini okur. `make notebook` zaten container
dışında çalışıyor — host'tan MLflow `http://localhost:5050`. Notebook hücreleri:

```python
import os
os.environ["MLFLOW_TRACKING_URI"] = "http://localhost:5050"
```

Tüm runlar http://localhost:5050'de gözükür.

PoC modelleri Registry'ye **`-poc` suffix'li** isimlerle kaydedilir:
- `adp-delay-classifier-poc`
- `adp-delay-regressor-poc`

Canlı sistem (Phase F) suffix'siz isim kullanacak.

---

## Output Yönetimi

Notebook output'ları (cell çıktıları + grafikler) **şu an commit ediliyor** —
PR review ve hızlı tarama kolaylığı için. Trade-off: git diff'lerde gürültü.

İleride `nbstripout` pre-commit hook eklenirse output'lar commit'ten önce
otomatik temizlenir. Şu an manuel:

```
JupyterLab → Edit → Clear All Outputs → Save
```

---

## Yeniden Üretim Garantisi

- `RANDOM_STATE = 42` her notebook'ta sabit
- Optuna sampler `seed=42`
- Train/val/test split chronological 70/15/15
- 00→09 sırayla `Run All` aynı metrics üretir (±%1)

Bir notebook diğerinin çıktısına bağımlıysa parquet checkpoint var:
`data/processed/poc/bronze.parquet`, `silver.parquet`, `gold.parquet`.

---

## Sorun Giderme

| Hata | Çözüm |
|---|---|
| `kaggle.json not found` | Yukarıdaki adım 3 |
| `MLflow connection refused` | `make ps` → mlflow healthy değilse `make up` |
| `MemoryError` (Optuna 50 trial) | Notebook 07'de `N_TRIALS=10` yap |
| `ModuleNotFoundError: shap` | `uv sync --all-extras --frozen` |
| Notebook çekirdeği `adp` paketi göremiyor | `make install` sonrası `python -m ipykernel install --user --name adp` |
