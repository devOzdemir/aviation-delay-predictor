"""One-shot scaffolding for the 10 PoC notebooks.

Run from repo root:
    uv run python scripts/_scaffold_notebooks.py

Idempotent — overwrites existing notebooks with the canonical scaffold. After
running, edit notebooks directly in JupyterLab (this script becomes a
historical reference; future edits won't flow back through here).
"""

from __future__ import annotations

from pathlib import Path

import nbformat as nbf

OUT_DIR = Path(__file__).resolve().parent.parent / "notebooks"


def md(text: str) -> dict:
    return nbf.v4.new_markdown_cell(text.strip("\n"))


def code(text: str) -> dict:
    return nbf.v4.new_code_cell(text.strip("\n"))


COMMON_SETUP_CODE = """\
# Ortak görsel kimlik + reproducibility
import os
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns

import sys
# adp paketinin import edilebilmesi için (notebooks/ alt dizininden çalışırken)
ROOT = Path.cwd().resolve()
while ROOT != ROOT.parent and not (ROOT / "pyproject.toml").exists():
    ROOT = ROOT.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from adp.utils.notebook_style import apply as apply_style
apply_style()

RANDOM_STATE = 42
np.random.seed(RANDOM_STATE)
warnings.filterwarnings("ignore", category=FutureWarning)

DATA_DIR = ROOT / "data" / "processed" / "poc"
DATA_DIR.mkdir(parents=True, exist_ok=True)
RAW_DIR = ROOT / "data" / "external" / "kaggle"

print(f"ROOT: {ROOT}")
print(f"Bronze/Silver/Gold parquet dizini: {DATA_DIR}")
"""


def build_00_kurulum() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.cells = [
        md("""
# 00 · Kurulum & Veri İndirme

Bu notebook PoC laboratuvarının ilk adımı:

1. Ortak görsel stili uygular (`adp.utils.notebook_style.apply`)
2. Kaggle API ile `threnjen/2019-airline-delays-and-cancellations` datasetini indirir
3. CSV'leri `data/processed/poc/bronze.parquet`'e çevirir

> **Önemli:** Devam etmeden önce `notebooks/README.md`'deki Kaggle credential
> kurulum adımlarını yaptığından emin ol.
"""),
        code(COMMON_SETUP_CODE),
        md("""
## 1. Kaggle Credential Kontrolü

`~/.kaggle/kaggle.json` veya `KAGGLE_USERNAME`/`KAGGLE_KEY` env değişkenleri
aranır. Bulunamazsa manuel indirme talimatına yönlendirilir.
"""),
        code("""
KAGGLE_AVAILABLE = False
kaggle_json = Path.home() / ".kaggle" / "kaggle.json"
if kaggle_json.exists():
    KAGGLE_AVAILABLE = True
    print(f"✓ Kaggle credential bulundu: {kaggle_json}")
elif os.environ.get("KAGGLE_API_TOKEN"):
    KAGGLE_AVAILABLE = True
    print("✓ Kaggle credential env'den okunuyor (KAGGLE_API_TOKEN)")
elif os.environ.get("KAGGLE_USERNAME") and os.environ.get("KAGGLE_KEY"):
    KAGGLE_AVAILABLE = True
    print("✓ Kaggle credential env'den okunuyor (USERNAME+KEY)")
else:
    print("✗ Kaggle credential YOK — manuel indirme yapın:")
    print("  https://www.kaggle.com/datasets/threnjen/2019-airline-delays-and-cancellations")
    print(f"  Unzip → {RAW_DIR}")
"""),
        md("""
## 2. Dataset İndirme

`kaggle` CLI dataset'i `data/external/kaggle/` altına indirir + unzip eder.
Daha önce indirilmişse atlar.
"""),
        code("""
RAW_DIR.mkdir(parents=True, exist_ok=True)
DATASET = "threnjen/2019-airline-delays-and-cancellations"
MAIN_FILE = "full_data_flightdelay.csv"  # 1.37GB — inline weather; raw/* dosyaları gereksiz

if KAGGLE_AVAILABLE and not (RAW_DIR / MAIN_FILE).exists():
    import subprocess
    import zipfile
    # sadece ana dosya — raw/ alt dizini skip (~700MB tasarruf)
    # Kaggle CLI 2.0'da -f + --unzip birlikte çalışmıyor; manuel unzip:
    subprocess.run(
        ["kaggle", "datasets", "download", "-d", DATASET,
         "-f", MAIN_FILE, "-p", str(RAW_DIR)],
        check=True,
    )
    zip_path = RAW_DIR / f"{MAIN_FILE}.zip"
    if zip_path.exists():
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(RAW_DIR)
        zip_path.unlink()

csv_files = sorted(RAW_DIR.glob("*.csv"))
print(f"İndirilen dosyalar ({len(csv_files)}):")
for f in csv_files:
    size_mb = f.stat().st_size / 1024 / 1024
    print(f"  {f.name}  ({size_mb:.1f} MB)")
"""),
        md("""
## 3. Bronze Parquet Üretimi

Kaggle CSV'lerini tek bir `bronze.parquet`'e birleştir. Parquet hızlı, sıkıştırılmış
ve dtype-aware → sonraki notebook'lar saniyeler içinde yüklenir.

> **Production analoğu:** `bronze_flight_scrapes` tablosu — append-only ham veri.
"""),
        code("""
# Ana flight tablosu (önce çek; weather/airport detail ayrı dosyalar olabilir)
main_csv = next((f for f in csv_files if "full" in f.name.lower() or "flights" in f.name.lower()), csv_files[0])
print(f"Ana dosya: {main_csv.name}")

df = pd.read_csv(main_csv, low_memory=False)
print(f"Satır: {len(df):,}  ·  Kolon: {len(df.columns)}")
print(f"Bellek: {df.memory_usage(deep=True).sum() / 1024**2:.1f} MB")
df.head()
"""),
        code("""
bronze_path = DATA_DIR / "bronze.parquet"
df.to_parquet(bronze_path, index=False, compression="snappy")
print(f"✓ Bronze yazıldı: {bronze_path}")
print(f"  Boyut: {bronze_path.stat().st_size / 1024**2:.1f} MB")
"""),
        md("""
## 4. Sonraki Adım

`01_bronze_inceleme.ipynb` → schema, dtype, missing değer keşfi.

---

### Production'a Aktarım

| Notebook adımı | Production karşılığı |
|---|---|
| Kaggle indirme | DHMİ scraper (`scripts/run_scraping.py` zaten dolu) |
| `bronze.parquet` yazma | `bronze_flight_scrapes` tablosuna `INSERT` (`scripts/run_scraping.py`) |

Bu notebook'tan modülarize edilecek production kodu **yok** — production'da
veri akışı zaten DHMİ scraper'ı tarafından sağlanıyor. Bu notebook sadece
PoC için statik veri kaynağı kuruyor.
"""),
    ]
    return nb


def build_01_bronze() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.cells = [
        md("""
# 01 · Bronze Veri İncelemesi

Schema keşfi: kolonlar, dtype'lar, eksik değerler, basit istatistikler.

> **Production analoğu:** Bronze tablosunu `psql` ile inceleme — `\\d`,
> `SELECT count(*)`, `SELECT * FROM bronze_flight_scrapes LIMIT 10`.
"""),
        code(COMMON_SETUP_CODE),
        code("""
import matplotlib.pyplot as plt
import seaborn as sns

bronze = pd.read_parquet(DATA_DIR / "bronze.parquet")
print(f"Satır: {len(bronze):,}  ·  Kolon: {len(bronze.columns)}")
bronze.head()
"""),
        md("## Veri Tipleri ve Bellek"),
        code("""
dtype_summary = bronze.dtypes.value_counts().to_frame("kolon_sayısı")
print(dtype_summary)
print(f"\\nToplam bellek: {bronze.memory_usage(deep=True).sum() / 1024**2:.1f} MB")
"""),
        md("## Eksik Değerler"),
        code("""
missing = bronze.isna().sum().sort_values(ascending=False)
missing_pct = (missing / len(bronze) * 100).round(2)
missing_df = pd.DataFrame({"missing": missing, "pct": missing_pct})
top_missing = missing_df[missing_df["missing"] > 0].head(20)
print(top_missing)
"""),
        code("""
fig, ax = plt.subplots(figsize=(10, 6))
top_missing.head(15)["pct"].plot(kind="barh", ax=ax)
ax.set_xlabel("Eksik (%)")
ax.set_title("En çok eksik değer içeren ilk 15 kolon")
ax.invert_yaxis()
plt.show()
"""),
        md("""
## Sayısal Dağılımlar (özet)

`describe()` ile sayısal kolonların dağılım özeti.
"""),
        code("""
bronze.select_dtypes(include="number").describe().T.round(2)
"""),
        md("""
## Kategorik Kolonlar — Benzersiz Değer Sayıları
"""),
        code("""
cat_cols = bronze.select_dtypes(include="object").columns
nunique = bronze[cat_cols].nunique().sort_values(ascending=False)
print(nunique.head(20))
"""),
        md("""
## Bulgular ve Sonraki Adımlar

- Hangi kolonlarda yüksek eksik değer var? (`CARRIER_DELAY`, `WEATHER_DELAY` vb.
  yalnızca delay olduğunda dolu olabilir — leakage tuzağı, 04'te drop edilecek)
- En sık görülen havayolları/havalimanları?
- Tarih ve zaman kolonları string mi int mi? (04'te parse'lanacak)

`02_eda_uçuşlar.ipynb` → uçuş seviyesinde görsel EDA.

---

### Production'a Aktarım

Bu notebook keşif amaçlı — production'a port edilecek kod yok. Üretim
ortamında aynı sorgular SQL ile yapılır:

```sql
SELECT column_name, data_type FROM information_schema.columns
WHERE table_name = 'bronze_flight_scrapes';
SELECT count(*) FROM bronze_flight_scrapes;
```
"""),
    ]
    return nb


def build_02_eda_flights() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.cells = [
        md("""
# 02 · Uçuş Verisi EDA

Görsel ağırlıklı keşif:

- Havayolu × havalimanı sıklık matrisi
- Status dağılımı
- Saat / gün / ay paternleri
- Target değişken `is_delayed` (delay > 15 dk) sınıf dengesi

> **Bu notebook'un amacı:** Modelden ne bekleyebileceğimizin sezgisini
> oluşturmak. Sınıf dengesi → F1 odaklı metric. Saat paterni → cyclical encoding
> kararı. Havayolu farklılığı → categorical encoding planı.
"""),
        code(COMMON_SETUP_CODE),
        code("""
import matplotlib.pyplot as plt
import seaborn as sns
from adp.utils.notebook_style import palette

bronze = pd.read_parquet(DATA_DIR / "bronze.parquet")
print(f"Satır: {len(bronze):,}")
"""),
        md("## Havayolu Frekansı (Top 15)"),
        code("""
airline_col = next((c for c in bronze.columns if "AIRLINE" in c.upper() or "CARRIER" in c.upper()), None)
print(f"Havayolu kolonu: {airline_col}")

if airline_col:
    top_airlines = bronze[airline_col].value_counts().head(15)
    fig, ax = plt.subplots()
    top_airlines.plot(kind="bar", ax=ax, color=palette()[0])
    ax.set_title("En sık havayolu (Top 15)")
    ax.set_ylabel("Uçuş sayısı")
    plt.xticks(rotation=45, ha="right")
    plt.show()
"""),
        md("## Origin Havalimanı Frekansı"),
        code("""
origin_col = next((c for c in bronze.columns if "ORIGIN" in c.upper() and "AIRPORT" in c.upper()), None)
if origin_col is None:
    origin_col = next((c for c in bronze.columns if c.upper() == "ORIGIN"), None)
print(f"Origin kolonu: {origin_col}")

if origin_col:
    top_origins = bronze[origin_col].value_counts().head(20)
    fig, ax = plt.subplots()
    top_origins.plot(kind="bar", ax=ax, color=palette()[1])
    ax.set_title("En sık origin havalimanı (Top 20)")
    ax.set_ylabel("Uçuş sayısı")
    plt.xticks(rotation=45, ha="right")
    plt.show()
"""),
        md("## Departure Delay Dağılımı"),
        code("""
delay_col = next((c for c in bronze.columns if "DEP" in c.upper() and "DELAY" in c.upper()), None)
print(f"Delay kolonu: {delay_col}")

if delay_col:
    delays = bronze[delay_col].dropna()
    delays_clipped = delays.clip(-30, 180)  # extreme outlier'ları kırp

    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    axes[0].hist(delays_clipped, bins=80, color=palette()[3], edgecolor="white")
    axes[0].axvline(15, color=palette()[0], linestyle="--", label="15 dk eşiği")
    axes[0].set_title("Departure Delay Dağılımı (-30 ile 180 dk arası)")
    axes[0].set_xlabel("Dakika")
    axes[0].legend()

    axes[1].boxplot(delays_clipped, vert=False)
    axes[1].set_title("Departure Delay Box-Plot")
    axes[1].set_xlabel("Dakika")
    plt.tight_layout()
    plt.show()
"""),
        md("""
## Sınıf Dengesi — `is_delayed` (delay > 15 dk)

ML target değişkenimiz binary classification için bu olacak. canlı pipeline'daki
`delay_threshold_minutes = 15` ile uyumlu.
"""),
        code("""
if delay_col:
    is_delayed = (bronze[delay_col] > 15).astype(int)
    rate = is_delayed.mean() * 100
    counts = is_delayed.value_counts().sort_index()

    fig, ax = plt.subplots(figsize=(8, 5))
    ax.bar(["On-time (0)", "Delayed (1)"], counts.values, color=[palette()[2], palette()[3]])
    ax.set_title(f"Sınıf dengesi — pozitif oran %{rate:.1f}")
    ax.set_ylabel("Uçuş sayısı")
    for i, v in enumerate(counts.values):
        ax.text(i, v, f"{v:,}", ha="center", va="bottom")
    plt.show()
    print(f"Pozitif oran: %{rate:.2f} — F1 odaklı metrik tercihiyle uyumlu")
"""),
        md("## Saat Paterni — Saatlik delay ortalaması"),
        code("""
sched_col = next((c for c in bronze.columns if "SCHEDULED" in c.upper() and "DEP" in c.upper()), None)
print(f"Scheduled departure kolonu: {sched_col}")

if sched_col and delay_col:
    # hhmm int → saat çıkar
    hours = (bronze[sched_col].astype(int) // 100).clip(0, 23)
    by_hour = pd.DataFrame({"hour": hours, "delay": bronze[delay_col]}).dropna().groupby("hour")["delay"].mean()

    fig, ax = plt.subplots()
    by_hour.plot(kind="line", marker="o", ax=ax, color=palette()[5])
    ax.set_title("Saatlik ortalama departure delay")
    ax.set_xlabel("Saat (UTC değil — local)")
    ax.set_ylabel("Ortalama delay (dk)")
    ax.set_xticks(range(0, 24, 2))
    plt.show()
"""),
        md("""
## Sonraki Adım & Notlar

- Sınıf dengesi tahminden hangi metric stratejisini onaylıyor?
- Saat paterninde belirgin tepe saatler hangileri? Bunlar `departure_hour`
  cyclical encoding ile yakalanacak (notebook 05).
- Havayolu × havalimanı interaction önemli mi? Tree-based model (XGBoost)
  bunu doğal olarak öğrenecek.

`03_eda_hava_durumu.ipynb` → hava değişkenleri × delay ilişkisi.

---

### Production'a Aktarım

EDA notebook'u — port edilecek kod yok. Bulgular ayrıca not
düşülebilir (saat paterni, sınıf dengesi).
"""),
    ]
    return nb


def build_03_eda_weather() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.cells = [
        md("""
# 03 · Hava Durumu EDA

Hava değişkenleri ile delay arasındaki ilişkiyi ortaya çıkarıyoruz:

- Sıcaklık, rüzgar, yağış, görüş dağılımları
- Korelasyon matrisi (hava × delay)
- Hangi hava değişkenleri sinyal taşıyor?

> **Production analoğu:** Open-Meteo'dan Silver weather kolonları
> (`origin_temperature_c`, `dest_visibility_m`, vb.) — `weather_client.py`
> tarafından doldurulur.
"""),
        code(COMMON_SETUP_CODE),
        code("""
import matplotlib.pyplot as plt
import seaborn as sns
from adp.utils.notebook_style import palette

bronze = pd.read_parquet(DATA_DIR / "bronze.parquet")

# Bu Kaggle dataset'inde inline weather kolonları var; isimlerini bul
weather_keywords = ["temp", "wind", "precip", "visib", "cloud", "weather"]
weather_cols = [c for c in bronze.columns if any(kw in c.lower() for kw in weather_keywords)]
print(f"Hava kolonları ({len(weather_cols)}):")
for c in weather_cols[:20]:
    print(f"  {c}")
"""),
        md("## Sıcaklık Dağılımı (Origin)"),
        code("""
temp_origin = next((c for c in weather_cols if "temp" in c.lower() and ("orig" in c.lower() or "dep" in c.lower())), None)
if temp_origin is None and weather_cols:
    temp_origin = next((c for c in weather_cols if "temp" in c.lower()), None)
print(f"Origin sıcaklık kolonu: {temp_origin}")

if temp_origin:
    fig, ax = plt.subplots()
    bronze[temp_origin].dropna().plot(kind="hist", bins=60, ax=ax, color=palette()[5], edgecolor="white")
    ax.set_title(f"Origin Sıcaklık Dağılımı — {temp_origin}")
    ax.set_xlabel("°C (veya °F, kontrol et)")
    plt.show()
"""),
        md("## Rüzgar Hızı vs Delay — Scatter"),
        code("""
wind_col = next((c for c in weather_cols if "wind" in c.lower() and "speed" in c.lower()), None)
delay_col = next((c for c in bronze.columns if "DEP" in c.upper() and "DELAY" in c.upper()), None)
print(f"Wind speed: {wind_col}  ·  Delay: {delay_col}")

if wind_col and delay_col:
    sample = bronze.sample(min(10_000, len(bronze)), random_state=RANDOM_STATE)
    fig, ax = plt.subplots()
    ax.scatter(sample[wind_col], sample[delay_col].clip(-30, 240), alpha=0.15, s=8, color=palette()[3])
    ax.axhline(15, color=palette()[0], linestyle="--", alpha=0.5)
    ax.set_xlabel("Wind speed")
    ax.set_ylabel("Delay (dk)")
    ax.set_title("Rüzgar hızı × Delay (10K sample)")
    plt.show()
"""),
        md("## Hava × Delay Korelasyon Matrisi"),
        code("""
if delay_col and weather_cols:
    cols_for_corr = [delay_col] + [c for c in weather_cols if bronze[c].dtype.kind in "fi"][:10]
    corr = bronze[cols_for_corr].corr()

    fig, ax = plt.subplots(figsize=(10, 8))
    sns.heatmap(corr, annot=True, fmt=".2f", cmap="RdBu_r", center=0, ax=ax, cbar_kws={"label": "Pearson r"})
    ax.set_title("Hava değişkenleri × Delay korelasyonu")
    plt.show()
"""),
        md("""
## Yorum

- Korelasyonlar **küçük olabilir** (genelde |r| < 0.1) — bu normal: hava
  delay'in çok değişkenli ve etkileşimli bir nedeni. Linear korelasyon zayıf
  olsa bile tree-based modeller bu sinyali yakalar.
- Görüş (visibility) ve yağış genelde en güçlü hava sinyalleri.

`04_silver_dönüşüm.ipynb` → Bronze → Silver pipeline (parsing, normalization).

---

### Production'a Aktarım

EDA — kod aktarımı yok. Ama `configs/model_config.yaml`'a feature öncelik
sırası önerisi düşülebilir (en korelasyonlu hava kolonları öne çıksın diye).
"""),
    ]
    return nb


def build_04_silver() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.cells = [
        md("""
# 04 · Bronze → Silver Dönüşümü

Production `parsers.py` + `pipeline.bronze_to_silver` mantığını **batch
vectorize edilmiş** halde uyguluyoruz:

1. Tarih + saat parsing → UTC timestamp
2. Status normalize (5-value enum)
3. IATA çözümleme (US havalimanları için zaten IATA — direkt geçer)
4. `departure_delay_min` hesabı
5. Leakage kolonlarını drop et (`CARRIER_DELAY`, `WEATHER_DELAY`, vb.)
6. Inclusion rule (US data'da scope yok → tümü dahil)

**Çıktı:** `data/processed/poc/silver.parquet`

> **Production analoğu:** `src/adp/features/parsers.py` (zaten dolu) +
> `pipeline.bronze_to_silver` (per-row). Bu notebook batch wrap'ler.
"""),
        code(COMMON_SETUP_CODE),
        code("""
bronze = pd.read_parquet(DATA_DIR / "bronze.parquet")
print(f"Bronze: {len(bronze):,} satır")
bronze.head(3)
"""),
        md("""
## 1. Kolon Standardizasyonu

Kaggle kolon isimleri → ADP Silver şeması.
"""),
        code("""
COL_MAP = {
    # bunları bronze'dan gerçek isimlere göre güncelle
    # örnek (gerçek isimleri 01'de gördük):
    "AIRLINE": "airline_name",
    "ORIGIN_AIRPORT": "origin_iata",
    "DEST_AIRPORT": "destination_iata",
    "DESTINATION_AIRPORT": "destination_iata",
    "SCHEDULED_DEPARTURE": "_scheduled_hhmm",
    "ACTUAL_DEPARTURE": "_actual_hhmm",
    "DEPARTURE_DELAY": "departure_delay_min",
    "DEP_DELAY": "departure_delay_min",
    "FLIGHT_NUMBER": "flight_number",
    "FL_NUM": "flight_number",
    "CANCELLED": "_cancelled",
    "DIVERTED": "_diverted",
    "YEAR": "_year",
    "MONTH": "_month",
    "DAY": "_day",
    "FL_DATE": "_fl_date",
}
present = {k: v for k, v in COL_MAP.items() if k in bronze.columns}
silver = bronze.rename(columns=present).copy()
print(f"Yeniden adlandırılan kolon sayısı: {len(present)}")
"""),
        md("""
## 2. Leakage Kolonları Drop

`CARRIER_DELAY`, `WEATHER_DELAY`, `NAS_DELAY`, `SECURITY_DELAY`, `LATE_AIRCRAFT_DELAY`
yalnızca delay olduğunda doluyor → 80% null + label leakage. Drop ediyoruz.
"""),
        code("""
LEAKAGE_PATTERNS = ["CARRIER_DELAY", "WEATHER_DELAY", "NAS_DELAY",
                    "SECURITY_DELAY", "LATE_AIRCRAFT_DELAY"]
to_drop = [c for c in silver.columns if any(p in c.upper() for p in LEAKAGE_PATTERNS)]
silver = silver.drop(columns=to_drop)
print(f"Drop edilen leakage kolonlar: {to_drop}")
"""),
        md("""
## 3. Tarih + Saat → UTC Timestamp

Kaggle data lokal time'da. Origin havalimanının timezone'una göre dönüştürmek
en doğrusu ama PoC için **UTC olarak ele alıyoruz** (batch model için
yeterli; production'da gerçek timezone kullanılır).
"""),
        code("""
# tarih formatı dataset'e bağlı; FL_DATE varsa onu kullan
if "_fl_date" in silver.columns:
    silver["flight_date"] = pd.to_datetime(silver["_fl_date"], errors="coerce").dt.date
elif "_year" in silver.columns:
    silver["flight_date"] = pd.to_datetime(
        silver[["_year", "_month", "_day"]].rename(columns={"_year": "year", "_month": "month", "_day": "day"}),
        errors="coerce",
    ).dt.date
else:
    raise ValueError("Tarih kolonu bulunamadı — bronze schema'yı kontrol et")

# hhmm int → datetime
def hhmm_to_time(v):
    if pd.isna(v):
        return None
    v = int(v)
    return f"{v // 100:02d}:{v % 100:02d}"

silver["_scheduled_str"] = silver["_scheduled_hhmm"].apply(hhmm_to_time) if "_scheduled_hhmm" in silver.columns else None
silver["_actual_str"] = silver["_actual_hhmm"].apply(hhmm_to_time) if "_actual_hhmm" in silver.columns else None

silver["scheduled_departure"] = pd.to_datetime(
    silver["flight_date"].astype(str) + " " + silver["_scheduled_str"], errors="coerce", utc=True
)
silver["estimated_departure"] = pd.to_datetime(
    silver["flight_date"].astype(str) + " " + silver["_actual_str"], errors="coerce", utc=True
)
print(silver[["scheduled_departure", "estimated_departure"]].head())
"""),
        md("""
## 4. Status Normalize

Kaggle data'da `CANCELLED`/`DIVERTED` bool flag → 5-value enum.
"""),
        code("""
def derive_status(row):
    if row.get("_cancelled", 0) == 1:
        return "cancelled"
    if row.get("_diverted", 0) == 1:
        return "departed"  # diverted = took off, so departed
    delay = row.get("departure_delay_min")
    if pd.notna(delay) and delay > 15:
        return "delayed"
    if pd.notna(delay):
        return "departed" if row["estimated_departure"] is not pd.NaT else "scheduled"
    return "scheduled"

silver["status"] = silver.apply(derive_status, axis=1)
print(silver["status"].value_counts())
"""),
        md("""
## 5. Geçici Kolonları Temizle ve Yaz
"""),
        code("""
KEEP = [
    "flight_number", "flight_date", "airline_name",
    "origin_iata", "destination_iata",
    "scheduled_departure", "estimated_departure",
    "departure_delay_min", "status",
]
# Hava kolonlarını da koru
weather_cols = [c for c in silver.columns if any(kw in c.lower() for kw in ["temp", "wind", "precip", "visib", "cloud", "weather"])]
KEEP += weather_cols

silver_final = silver[[c for c in KEEP if c in silver.columns]].copy()
silver_final["is_landed"] = silver_final["status"].isin(["departed"])  # Kaggle'da landed yok; departed = uçtu

silver_path = DATA_DIR / "silver.parquet"
silver_final.to_parquet(silver_path, index=False, compression="snappy")
print(f"✓ Silver yazıldı: {silver_path}")
print(f"  Satır: {len(silver_final):,}  ·  Kolon: {len(silver_final.columns)}")
silver_final.head()
"""),
        md("""
## Production'a Aktarım

| Notebook adımı | Production hedef |
|---|---|
| Kolon standardizasyonu (`COL_MAP`) | `src/adp/features/parsers.py` zaten DHMI alanlarını yönetiyor |
| Leakage drop | DHMI'de bu kolonlar yok — gerek yok |
| Tarih + saat → UTC | `parsers.parse_local_time_to_utc` zaten dolu, batch wrap notebook'a özgü |
| Status normalize | `parsers.normalize_status` zaten dolu (Turkish DHMI string'leri için) |
| Status enum (cancelled/delayed/departed/landed/scheduled) | Aynı enum kullanılıyor |

**Anahtar fark:** Notebook batch (DataFrame.apply), production tek-row
(`bronze_to_silver(bronze: dict) -> dict | None`). Logic aynı, döngü farklı.

`05_gold_özellik_mühendisliği.ipynb` → temporal features + cyclical encoding.
"""),
    ]
    return nb


def build_05_gold() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.cells = [
        md("""
# 05 · Silver → Gold Özellik Mühendisliği

ML-ready feature matrisi:

1. Temporal features: `departure_hour`, `dow`, `month`, `season`, `is_weekend`, `is_night_flight`
2. Cyclical encoding (sin/cos) — saat/gün/ay için
3. `route_key = origin + "_" + destination`
4. WMO weather code → `weather_category` (clear/cloudy/rain/snow/fog/...)
5. Target: `is_delayed = (departure_delay_min > 15)`
6. Inclusion rule: only `is_landed=True` AND not `cancelled` AND weather mevcut

**Çıktı:** `data/processed/poc/gold.parquet`

> **Production analoğu:** `src/adp/features/engineering.py` (BOŞ) —
> bu notebook'tan port edilecek.
"""),
        code(COMMON_SETUP_CODE),
        code("""
silver = pd.read_parquet(DATA_DIR / "silver.parquet")
print(f"Silver: {len(silver):,} satır")
silver.head(3)
"""),
        md("## 1. Temporal Features"),
        code("""
ts = silver["scheduled_departure"]
silver["departure_hour"] = ts.dt.hour
silver["departure_day_of_week"] = ts.dt.dayofweek  # 0=Mon
silver["departure_month"] = ts.dt.month

def season_from_month(m):
    if m in (3, 4, 5): return 1   # spring
    if m in (6, 7, 8): return 2   # summer
    if m in (9, 10, 11): return 3 # autumn
    return 4                       # winter

silver["departure_season"] = silver["departure_month"].apply(season_from_month)
silver["is_weekend"] = silver["departure_day_of_week"].isin([5, 6])
silver["is_night_flight"] = silver["departure_hour"].apply(lambda h: h >= 22 or h < 6)

print(silver[["departure_hour", "departure_day_of_week", "departure_month",
              "departure_season", "is_weekend", "is_night_flight"]].head())
"""),
        md("## 2. Cyclical Encoding (sin/cos)"),
        code("""
def cyclical(series, period):
    rad = 2 * np.pi * series / period
    return np.sin(rad), np.cos(rad)

silver["hour_sin"], silver["hour_cos"] = cyclical(silver["departure_hour"], 24)
silver["dow_sin"], silver["dow_cos"] = cyclical(silver["departure_day_of_week"], 7)
silver["month_sin"], silver["month_cos"] = cyclical(silver["departure_month"], 12)

silver[["hour_sin", "hour_cos", "dow_sin", "dow_cos", "month_sin", "month_cos"]].head()
"""),
        md("## 3. Route Key"),
        code("""
silver["route_key"] = silver["origin_iata"].astype(str) + "_" + silver["destination_iata"].astype(str)
print(f"Benzersiz route: {silver['route_key'].nunique():,}")
silver["route_key"].value_counts().head()
"""),
        md("""
## 4. Hava Kategorisi

Kaggle dataset'inde WMO code yoksa `weather_category` doğrudan oluşturulamaz —
PoC için hava değişkenlerinin kendisi zaten feature olarak girer.
DHMI production'ında WMO code mevcut → gerçek mapping uygulanır.
"""),
        code("""
# WMO code mapping (canlı pipeline ile aynı)
WMO_CATEGORY = {
    range(0, 1): "clear",
    range(1, 4): "cloudy",
    range(45, 49): "fog",
    range(51, 68): "rain",
    range(71, 78): "snow",
    range(80, 83): "showers",
    range(85, 87): "snow_showers",
    range(95, 100): "thunderstorm",
}

def map_wmo(code):
    if pd.isna(code):
        return "unknown"
    code = int(code)
    for r, cat in WMO_CATEGORY.items():
        if code in r:
            return cat
    return "other"

# Kaggle data'da WMO yoksa bu skip; gerçek production'da `origin_weather_code`
# ve `dest_weather_code` üzerinden mapping uygulanır.
print("WMO mapping fonksiyonu hazır — production'da kullanılacak")
"""),
        md("## 5. Target Değişken"),
        code("""
silver["is_delayed"] = (silver["departure_delay_min"] > 15).astype(int)
print(silver["is_delayed"].value_counts(normalize=True).round(3))
"""),
        md("""
## 6. Gold Inclusion Rule

Kural: yalnızca **landed flights with full weather** Gold'a girer.
Kaggle'da landed yok (departed kullanıyoruz). Cancelled olanları çıkar.
"""),
        code("""
mask = (silver["status"] != "cancelled") & silver["departure_delay_min"].notna()
print(f"Inclusion öncesi: {len(silver):,}")
print(f"Inclusion sonrası: {mask.sum():,}")

gold = silver.loc[mask].copy()
gold = gold.dropna(subset=["scheduled_departure", "origin_iata", "destination_iata"])

# Final kolonlar (canlı pipeline ile uyumlu)
GOLD_COLS = [
    "flight_date", "scheduled_departure",
    "departure_hour", "departure_day_of_week", "departure_month",
    "departure_season", "is_weekend", "is_night_flight",
    "hour_sin", "hour_cos", "dow_sin", "dow_cos", "month_sin", "month_cos",
    "origin_iata", "destination_iata", "airline_name", "route_key",
    "departure_delay_min", "is_delayed",
]
weather_cols = [c for c in gold.columns if any(kw in c.lower() for kw in ["temp", "wind", "precip", "visib", "cloud"])]
GOLD_COLS += weather_cols

gold_final = gold[[c for c in GOLD_COLS if c in gold.columns]].copy()
print(f"Final Gold: {len(gold_final):,} satır × {len(gold_final.columns)} kolon")
"""),
        code("""
gold_path = DATA_DIR / "gold.parquet"
gold_final.to_parquet(gold_path, index=False, compression="snappy")
print(f"✓ Gold yazıldı: {gold_path}")
gold_final.head()
"""),
        md("""
## Production'a Aktarım

**Hedef dosya:** `src/adp/features/engineering.py` (boş)

```python
# Önerilen imza
def build_gold_features(silver: SilverFlight) -> dict | None:
    \"\"\"Silver row → Gold dict, canlı pipeline ile uyumlu feature set.\"\"\"
    ...

def cyclical_encode(value: int, period: int) -> tuple[float, float]:
    rad = 2 * math.pi * value / period
    return math.sin(rad), math.cos(rad)

WMO_CATEGORY: dict[range, str] = {...}
def map_wmo_category(code: int | None) -> str: ...
```

**Test gerekli:** `tests/unit/test_engineering.py` (yok) —
- cyclical encoding (saat 0 ve 24 aynı sin/cos)
- WMO mapping happy paths + unknown
- season mapping
- inclusion rule (cancelled excluded)

`06_baseline_random_forest.ipynb` → ilk model + feature importance.
"""),
    ]
    return nb


def build_06_baseline() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.cells = [
        md("""
# 06 · Baseline — Random Forest

İlk model: scikit-learn `RandomForestClassifier` ve `RandomForestRegressor`,
default hyperparametrelerle. Hızlı.

Amaç:
- Eşik değerlerin (F1 ≥ 0.65, RMSE ≤ 25 dk) baseline olarak ne kadar uzakta
  olduğunu görmek
- Feature importance ile sinyal taşıyan kolonları tespit etmek
- MLflow'a ilk run'ları yazmak

> **Production analoğu:** `src/adp/models/preprocessing.py` (BOŞ) +
> `src/adp/models/train.py` (BOŞ) — bu notebook'tan port edilecek.
"""),
        code(COMMON_SETUP_CODE),
        code("""
import mlflow
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import (
    accuracy_score, classification_report, confusion_matrix, f1_score,
    mean_absolute_error, mean_squared_error, r2_score, roc_auc_score,
)
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder, StandardScaler
from sklearn.impute import SimpleImputer

# MLflow URI — host'tan çalıştırılırsa localhost:5050
os.environ.setdefault("MLFLOW_TRACKING_URI", "http://localhost:5050")
os.environ.setdefault("MLFLOW_S3_ENDPOINT_URL", "http://localhost:9000")
# Notebook host'tan koşar; .env'den AWS_* değişkenlerini yükle (varsa)
_env_path = ROOT / ".env"
if _env_path.exists():
    for _line in _env_path.read_text().splitlines():
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())
mlflow.set_tracking_uri(os.environ["MLFLOW_TRACKING_URI"])
print(f"MLflow URI: {mlflow.get_tracking_uri()}")
"""),
        code("""
gold = pd.read_parquet(DATA_DIR / "gold.parquet")
print(f"Gold: {len(gold):,} satır × {len(gold.columns)} kolon")
gold.head(3)
"""),
        md("## Train / Val / Test Split (Chronological)"),
        code("""
gold_sorted = gold.sort_values("scheduled_departure").reset_index(drop=True)
n = len(gold_sorted)
train_end = int(0.70 * n)
val_end = int(0.85 * n)

train = gold_sorted.iloc[:train_end]
val = gold_sorted.iloc[train_end:val_end]
test = gold_sorted.iloc[val_end:]
print(f"Train: {len(train):,}  ·  Val: {len(val):,}  ·  Test: {len(test):,}")
"""),
        md("## Feature/Target Ayrımı"),
        code("""
TARGET_CLF = "is_delayed"
TARGET_REG = "departure_delay_min"
DROP_FROM_X = [TARGET_CLF, TARGET_REG, "scheduled_departure", "flight_date"]

feature_cols = [c for c in gold.columns if c not in DROP_FROM_X]
num_cols = gold[feature_cols].select_dtypes(include="number").columns.tolist()
cat_cols = gold[feature_cols].select_dtypes(exclude="number").columns.tolist()

print(f"Sayısal feature: {len(num_cols)}  ·  Kategorik: {len(cat_cols)}")
"""),
        md("## Preprocessor (sklearn Pipeline)"),
        code("""
preprocessor = ColumnTransformer(
    transformers=[
        ("num", Pipeline([
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
        ]), num_cols),
        ("cat", Pipeline([
            ("impute", SimpleImputer(strategy="constant", fill_value="unknown")),
            ("encode", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1)),
        ]), cat_cols),
    ],
    verbose_feature_names_out=False,
)
"""),
        md("## Classifier (Random Forest)"),
        code("""
mlflow.set_experiment("adp_delay_classifier_poc")

with mlflow.start_run(run_name="rf_baseline"):
    pipe = Pipeline([
        ("pre", preprocessor),
        ("model", RandomForestClassifier(n_estimators=200, max_depth=15,
                                         class_weight="balanced",
                                         random_state=RANDOM_STATE, n_jobs=-1)),
    ])
    pipe.fit(train[feature_cols], train[TARGET_CLF])

    val_pred = pipe.predict(val[feature_cols])
    val_proba = pipe.predict_proba(val[feature_cols])[:, 1]
    f1 = f1_score(val[TARGET_CLF], val_pred)
    auc = roc_auc_score(val[TARGET_CLF], val_proba)

    mlflow.log_params({"model": "rf", "n_estimators": 200, "max_depth": 15})
    mlflow.log_metrics({"val_f1": f1, "val_roc_auc": auc})
    mlflow.sklearn.log_model(sk_model=pipe, artifact_path="model")

    print(f"Val F1: {f1:.3f}  ·  ROC-AUC: {auc:.3f}")
    print(f"Hedef F1 ≥ 0.65 → {'✓ ulaşıldı' if f1 >= 0.65 else '✗ tuning gerekli (notebook 07)'}")

    fig, ax = plt.subplots()
    cm = confusion_matrix(val[TARGET_CLF], val_pred)
    sns.heatmap(cm, annot=True, fmt="d", cmap="Blues", ax=ax)
    ax.set_xlabel("Predicted"); ax.set_ylabel("Actual"); ax.set_title("Confusion Matrix")
    plt.show()
"""),
        md("## Regressor (Random Forest)"),
        code("""
mlflow.set_experiment("adp_delay_regressor_poc")

# Sadece delayed flight'lar üzerinde regresyon
train_delayed = train[train[TARGET_CLF] == 1]
val_delayed = val[val[TARGET_CLF] == 1]
print(f"Delayed train: {len(train_delayed)}  ·  Delayed val: {len(val_delayed)}")

with mlflow.start_run(run_name="rf_baseline_reg"):
    reg_pipe = Pipeline([
        ("pre", preprocessor),
        ("model", RandomForestRegressor(n_estimators=200, max_depth=15,
                                        random_state=RANDOM_STATE, n_jobs=-1)),
    ])
    reg_pipe.fit(train_delayed[feature_cols], train_delayed[TARGET_REG])

    val_pred = reg_pipe.predict(val_delayed[feature_cols])
    rmse = mean_squared_error(val_delayed[TARGET_REG], val_pred) ** 0.5
    mae = mean_absolute_error(val_delayed[TARGET_REG], val_pred)
    r2 = r2_score(val_delayed[TARGET_REG], val_pred)

    mlflow.log_params({"model": "rf_reg", "n_estimators": 200, "max_depth": 15})
    mlflow.log_metrics({"val_rmse": rmse, "val_mae": mae, "val_r2": r2})
    mlflow.sklearn.log_model(sk_model=reg_pipe, artifact_path="model")

    print(f"Val RMSE: {rmse:.2f} dk  ·  MAE: {mae:.2f}  ·  R²: {r2:.3f}")
    print(f"Hedef RMSE ≤ 25 → {'✓ ulaşıldı' if rmse <= 25 else '✗ tuning gerekli (notebook 07)'}")
"""),
        md("## Feature Importance (Top 20)"),
        code("""
clf_pipe = pipe  # son fit edilmiş classifier
feature_names = clf_pipe.named_steps["pre"].get_feature_names_out()
importances = clf_pipe.named_steps["model"].feature_importances_
fi = pd.DataFrame({"feature": feature_names, "importance": importances}).sort_values("importance", ascending=False).head(20)

fig, ax = plt.subplots(figsize=(10, 8))
ax.barh(fi["feature"][::-1], fi["importance"][::-1])
ax.set_title("Random Forest Feature Importance (Top 20)")
plt.show()
fi
"""),
        md("""
## Production'a Aktarım

| Notebook adımı | Production hedef |
|---|---|
| `preprocessor` (ColumnTransformer) | `src/adp/models/preprocessing.py::build_preprocessor()` |
| Train/val/test chronological split | `src/adp/models/data_loader.py::chronological_split()` |
| Classifier eğitim + log | `src/adp/models/train.py::train_classifier()` |
| Regressor eğitim + log | `src/adp/models/train.py::train_regressor()` |

`07_xgboost_lightgbm_optuna.ipynb` → champion seçimi + 50 trial Optuna.
"""),
    ]
    return nb


def build_07_optuna() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.cells = [
        md("""
# 07 · XGBoost + LightGBM Hyperparameter Tuning

Optuna ile her iki algoritma için 50 trial hyperparameter search.
Classifier ve regressor ayrı ayrı.

> Süre: laptop'ta 5-15 dk arası. Hızlı iterasyon için `N_TRIALS = 10` yapabilirsin.

> **Production analoğu:** `src/adp/models/train.py::optuna_search()`.
"""),
        code(COMMON_SETUP_CODE),
        code("""
import mlflow
import optuna
from optuna.samplers import TPESampler
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder, StandardScaler
from sklearn.impute import SimpleImputer
from sklearn.metrics import f1_score, mean_squared_error
import xgboost as xgb
import lightgbm as lgb

os.environ.setdefault("MLFLOW_TRACKING_URI", "http://localhost:5050")
os.environ.setdefault("MLFLOW_S3_ENDPOINT_URL", "http://localhost:9000")
# Notebook host'tan koşar; .env'den AWS_* değişkenlerini yükle (varsa)
_env_path = ROOT / ".env"
if _env_path.exists():
    for _line in _env_path.read_text().splitlines():
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())
mlflow.set_tracking_uri(os.environ["MLFLOW_TRACKING_URI"])

N_TRIALS = 50  # hızlı iterasyon için 10'a düşürebilirsin
optuna.logging.set_verbosity(optuna.logging.WARNING)
"""),
        code("""
gold = pd.read_parquet(DATA_DIR / "gold.parquet").sort_values("scheduled_departure").reset_index(drop=True)
n = len(gold)
train = gold.iloc[:int(0.70 * n)]
val = gold.iloc[int(0.70 * n):int(0.85 * n)]

TARGET_CLF = "is_delayed"; TARGET_REG = "departure_delay_min"
DROP = [TARGET_CLF, TARGET_REG, "scheduled_departure", "flight_date"]
feature_cols = [c for c in gold.columns if c not in DROP]
num_cols = gold[feature_cols].select_dtypes(include="number").columns.tolist()
cat_cols = gold[feature_cols].select_dtypes(exclude="number").columns.tolist()

preprocessor = ColumnTransformer([
    ("num", Pipeline([("impute", SimpleImputer(strategy="median")),
                      ("scale", StandardScaler())]), num_cols),
    ("cat", Pipeline([("impute", SimpleImputer(strategy="constant", fill_value="unknown")),
                      ("encode", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1))]), cat_cols),
])

X_train = preprocessor.fit_transform(train[feature_cols])
X_val = preprocessor.transform(val[feature_cols])
y_train_clf = train[TARGET_CLF].values
y_val_clf = val[TARGET_CLF].values
"""),
        md("## XGBoost Classifier — Optuna Search"),
        code("""
def xgb_clf_objective(trial):
    params = {
        "n_estimators": trial.suggest_int("n_estimators", 100, 600),
        "max_depth": trial.suggest_int("max_depth", 3, 10),
        "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.3, log=True),
        "subsample": trial.suggest_float("subsample", 0.6, 1.0),
        "colsample_bytree": trial.suggest_float("colsample_bytree", 0.6, 1.0),
        "scale_pos_weight": trial.suggest_float("scale_pos_weight", 1.0, 6.0),
        "random_state": RANDOM_STATE,
        "tree_method": "hist",
        "n_jobs": -1,
    }
    model = xgb.XGBClassifier(**params)
    model.fit(X_train, y_train_clf, eval_set=[(X_val, y_val_clf)], verbose=False)
    pred = model.predict(X_val)
    return f1_score(y_val_clf, pred)

mlflow.set_experiment("adp_delay_classifier_poc")
with mlflow.start_run(run_name="xgb_optuna"):
    study = optuna.create_study(direction="maximize", sampler=TPESampler(seed=RANDOM_STATE))
    study.optimize(xgb_clf_objective, n_trials=N_TRIALS, show_progress_bar=True)
    mlflow.log_params(study.best_params)
    mlflow.log_metric("val_f1", study.best_value)
    print(f"XGBoost best F1: {study.best_value:.3f}  ·  params: {study.best_params}")
xgb_clf_best = study.best_params
"""),
        md("## LightGBM Classifier — Optuna Search"),
        code("""
def lgb_clf_objective(trial):
    params = {
        "n_estimators": trial.suggest_int("n_estimators", 100, 600),
        "num_leaves": trial.suggest_int("num_leaves", 15, 127),
        "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.3, log=True),
        "subsample": trial.suggest_float("subsample", 0.6, 1.0),
        "is_unbalance": True,
        "random_state": RANDOM_STATE,
        "n_jobs": -1,
        "verbose": -1,
    }
    model = lgb.LGBMClassifier(**params)
    model.fit(X_train, y_train_clf, eval_set=[(X_val, y_val_clf)])
    pred = model.predict(X_val)
    return f1_score(y_val_clf, pred)

with mlflow.start_run(run_name="lgb_optuna"):
    study_lgb = optuna.create_study(direction="maximize", sampler=TPESampler(seed=RANDOM_STATE))
    study_lgb.optimize(lgb_clf_objective, n_trials=N_TRIALS, show_progress_bar=True)
    mlflow.log_params(study_lgb.best_params)
    mlflow.log_metric("val_f1", study_lgb.best_value)
    print(f"LightGBM best F1: {study_lgb.best_value:.3f}")
lgb_clf_best = study_lgb.best_params
"""),
        md("## Champion Seçimi (Classifier)"),
        code("""
champion = "xgb" if study.best_value >= study_lgb.best_value else "lgb"
champion_score = max(study.best_value, study_lgb.best_value)
print(f"Champion: {champion}  ·  F1: {champion_score:.3f}")
print(f"Hedef F1 ≥ 0.65 → {'✓ geçti' if champion_score >= 0.65 else '✗ eşik revizyonu önerilir'}")
"""),
        md("""
## Regressor Tuning (XGBoost + LightGBM)

Yalnızca delayed flight'larda eğitim.
"""),
        code("""
train_d = train[train[TARGET_CLF] == 1]
val_d = val[val[TARGET_CLF] == 1]
X_train_r = preprocessor.fit_transform(train_d[feature_cols])
X_val_r = preprocessor.transform(val_d[feature_cols])
y_train_r = train_d[TARGET_REG].values
y_val_r = val_d[TARGET_REG].values

def xgb_reg_objective(trial):
    params = {
        "n_estimators": trial.suggest_int("n_estimators", 100, 600),
        "max_depth": trial.suggest_int("max_depth", 3, 10),
        "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.3, log=True),
        "tree_method": "hist", "random_state": RANDOM_STATE, "n_jobs": -1,
    }
    model = xgb.XGBRegressor(**params)
    model.fit(X_train_r, y_train_r, eval_set=[(X_val_r, y_val_r)], verbose=False)
    pred = model.predict(X_val_r)
    return mean_squared_error(y_val_r, pred) ** 0.5

mlflow.set_experiment("adp_delay_regressor_poc")
with mlflow.start_run(run_name="xgb_reg_optuna"):
    study_xgb_r = optuna.create_study(direction="minimize", sampler=TPESampler(seed=RANDOM_STATE))
    study_xgb_r.optimize(xgb_reg_objective, n_trials=N_TRIALS, show_progress_bar=True)
    mlflow.log_params(study_xgb_r.best_params)
    mlflow.log_metric("val_rmse", study_xgb_r.best_value)
    print(f"XGBoost regressor best RMSE: {study_xgb_r.best_value:.2f} dk")
xgb_reg_best = study_xgb_r.best_params
print(f"Hedef RMSE ≤ 25 → {'✓ geçti' if study_xgb_r.best_value <= 25 else '✗ eşik revizyonu önerilir'}")
"""),
        md("""
## Production'a Aktarım

**Hedef dosya:** `src/adp/models/train.py` (BOŞ)

```python
def optuna_search(
    X_train, y_train, X_val, y_val,
    algorithm: Literal["xgb", "lgb"],
    task: Literal["classifier", "regressor"],
    n_trials: int = 50,
) -> tuple[dict, float]:
    \"\"\"Returns (best_params, best_metric).\"\"\"
    ...

def champion_selection(
    candidates: list[tuple[str, float]]  # (algo, score)
) -> str: ...
```

`08_değerlendirme_yorumlama.ipynb` → test set + SHAP + threshold tuning.
"""),
    ]
    return nb


def build_08_eval() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.cells = [
        md("""
# 08 · Değerlendirme & Yorumlama

Champion modelleri test set üzerinde son kez değerlendir + SHAP analizi +
threshold tuning.

> **Production analoğu:** `src/adp/models/evaluate.py` (BOŞ)
"""),
        code(COMMON_SETUP_CODE),
        code("""
import mlflow
import shap
from sklearn.metrics import (
    f1_score, precision_score, recall_score, roc_auc_score, roc_curve,
    confusion_matrix, mean_absolute_error, mean_squared_error, r2_score,
)

os.environ.setdefault("MLFLOW_TRACKING_URI", "http://localhost:5050")
os.environ.setdefault("MLFLOW_S3_ENDPOINT_URL", "http://localhost:9000")
# Notebook host'tan koşar; .env'den AWS_* değişkenlerini yükle (varsa)
_env_path = ROOT / ".env"
if _env_path.exists():
    for _line in _env_path.read_text().splitlines():
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())
mlflow.set_tracking_uri(os.environ["MLFLOW_TRACKING_URI"])
"""),
        code("""
# Notebook 07'de saklanan champion params + preprocessor'ı yeniden eğitiyoruz
# (gerçek production'da MLflow Registry'den yüklenir)
gold = pd.read_parquet(DATA_DIR / "gold.parquet").sort_values("scheduled_departure").reset_index(drop=True)
n = len(gold)
train = gold.iloc[:int(0.70 * n)]
val = gold.iloc[int(0.70 * n):int(0.85 * n)]
test = gold.iloc[int(0.85 * n):]
print(f"Test: {len(test):,}")
"""),
        md("""
## Test Set Metrikleri (Classifier)

> **Not:** Notebook 07'deki en iyi modeli yeniden eğitip test setinde değerlendir.
> Burada şablon kod var; gerçek champion params'ı 07'den kopyala.
"""),
        code("""
# Champion model: PoC için sklearn HistGradientBoostingClassifier
# (XGBoost ile aynı aileden, native deps gerektirmez — laptop-friendly).
# Production'da notebook 07'deki Optuna champion params XGBoost'a verilir.
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder, StandardScaler
from sklearn.impute import SimpleImputer

TARGET_CLF = "is_delayed"
DROP = [TARGET_CLF, "departure_delay_min", "scheduled_departure", "flight_date"]
feature_cols = [c for c in gold.columns if c not in DROP]
num_cols = gold[feature_cols].select_dtypes(include="number").columns.tolist()
cat_cols = gold[feature_cols].select_dtypes(exclude="number").columns.tolist()

preprocessor = ColumnTransformer([
    ("num", Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]), num_cols),
    ("cat", Pipeline([("impute", SimpleImputer(strategy="constant", fill_value="unknown")),
                      ("encode", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1))]), cat_cols),
])

trainval = pd.concat([train, val])
X_tv = preprocessor.fit_transform(trainval[feature_cols])
y_tv = trainval[TARGET_CLF].values
X_test = preprocessor.transform(test[feature_cols])
y_test = test[TARGET_CLF].values

champion = HistGradientBoostingClassifier(
    max_iter=300, max_depth=8, learning_rate=0.1,
    class_weight="balanced", random_state=RANDOM_STATE,
)
champion.fit(X_tv, y_tv)

y_pred = champion.predict(X_test)
y_proba = champion.predict_proba(X_test)[:, 1]
print(f"F1: {f1_score(y_test, y_pred):.3f}")
print(f"Precision: {precision_score(y_test, y_pred):.3f}")
print(f"Recall: {recall_score(y_test, y_pred):.3f}")
print(f"ROC-AUC: {roc_auc_score(y_test, y_proba):.3f}")
"""),
        md("## ROC Curve + Confusion Matrix"),
        code("""
import seaborn as sns

fig, axes = plt.subplots(1, 2, figsize=(14, 5))

fpr, tpr, _ = roc_curve(y_test, y_proba)
axes[0].plot(fpr, tpr, label=f"AUC={roc_auc_score(y_test, y_proba):.3f}")
axes[0].plot([0, 1], [0, 1], "--", color="grey")
axes[0].set_xlabel("False Positive Rate")
axes[0].set_ylabel("True Positive Rate")
axes[0].set_title("ROC Curve")
axes[0].legend()

cm = confusion_matrix(y_test, y_pred)
sns.heatmap(cm, annot=True, fmt="d", cmap="Blues", ax=axes[1])
axes[1].set_title("Confusion Matrix (test)")
axes[1].set_xlabel("Predicted"); axes[1].set_ylabel("Actual")
plt.tight_layout()
plt.show()
"""),
        md("## Threshold Tuning"),
        code("""
thresholds = np.linspace(0.1, 0.9, 33)
f1_scores = [f1_score(y_test, (y_proba >= t).astype(int)) for t in thresholds]
best_t = thresholds[int(np.argmax(f1_scores))]
print(f"Default threshold (0.5) → F1: {f1_score(y_test, (y_proba >= 0.5).astype(int)):.3f}")
print(f"Optimal threshold ({best_t:.2f}) → F1: {max(f1_scores):.3f}")

fig, ax = plt.subplots()
ax.plot(thresholds, f1_scores, marker="o")
ax.axvline(best_t, linestyle="--", alpha=0.5)
ax.set_xlabel("Threshold"); ax.set_ylabel("F1"); ax.set_title("Threshold × F1")
plt.show()
"""),
        md("## SHAP Analizi"),
        code("""
# Test setten 200 satır sample (SHAP ağır)
sample_idx = np.random.RandomState(RANDOM_STATE).choice(len(X_test), size=min(200, len(X_test)), replace=False)
X_sample = X_test[sample_idx]

explainer = shap.TreeExplainer(champion)
shap_values = explainer.shap_values(X_sample)

shap.summary_plot(shap_values, X_sample,
                  feature_names=preprocessor.get_feature_names_out(),
                  max_display=15, show=True)
"""),
        md("""
## Production'a Aktarım

**Hedef dosya:** `src/adp/models/evaluate.py` (BOŞ)

```python
def evaluate_classifier(model, X_test, y_test) -> dict[str, float]:
    \"\"\"Returns: {f1, precision, recall, roc_auc}\"\"\"

def evaluate_regressor(model, X_test, y_test) -> dict[str, float]:
    \"\"\"Returns: {rmse, mae, r2}\"\"\"

def find_optimal_threshold(y_true, y_proba) -> float: ...

def plot_evaluation(metrics, save_dir) -> list[Path]:
    \"\"\"ROC + confusion + threshold plot → MLflow artifacts\"\"\"
```

`09_mlflow_handoff.ipynb` → Champion'ları Registry'ye Staging olarak yaz.
"""),
    ]
    return nb


def build_09_handoff() -> nbf.NotebookNode:
    nb = nbf.v4.new_notebook()
    nb.cells = [
        md("""
# 09 · MLflow Registry'ye Handoff

PoC champion modellerini MLflow Model Registry'ye **`-poc` suffix'li**
isimlerle Staging olarak yaz. Promotion threshold'ları geçtilerse Production'a
çıkar.

| Model | Registry adı | Hedef metric | Promotion eşiği |
|---|---|---|---|
| Classifier | `adp-delay-classifier-poc` | val F1 | ≥ 0.65 |
| Regressor | `adp-delay-regressor-poc` | val RMSE | ≤ 25 dk |

> Bu notebook'tan sonra `src/adp/models/*` modülleri doldurmaya başlanır.
"""),
        code(COMMON_SETUP_CODE),
        code("""
import mlflow
from mlflow import MlflowClient

os.environ.setdefault("MLFLOW_TRACKING_URI", "http://localhost:5050")
os.environ.setdefault("MLFLOW_S3_ENDPOINT_URL", "http://localhost:9000")
# Notebook host'tan koşar; .env'den AWS_* değişkenlerini yükle (varsa)
_env_path = ROOT / ".env"
if _env_path.exists():
    for _line in _env_path.read_text().splitlines():
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())
mlflow.set_tracking_uri(os.environ["MLFLOW_TRACKING_URI"])

client = MlflowClient()
"""),
        md("## En İyi Run'ı Bul (Classifier)"),
        code("""
exp = client.get_experiment_by_name("adp_delay_classifier_poc")
if exp is None:
    raise RuntimeError("adp_delay_classifier_poc experiment yok — notebook 06+07'yi çalıştır")

runs = client.search_runs(
    experiment_ids=[exp.experiment_id],
    order_by=["metrics.val_f1 DESC"],
    max_results=1,
)
best = runs[0]
print(f"Best run id: {best.info.run_id}")
print(f"Best val_f1: {best.data.metrics.get('val_f1', 'n/a')}")
"""),
        md("## Registry'ye Staging Olarak Kaydet"),
        code("""
model_uri = f"runs:/{best.info.run_id}/model"
result = mlflow.register_model(model_uri, "adp-delay-classifier-poc")
print(f"Registered version: {result.version}")

client.transition_model_version_stage(
    name="adp-delay-classifier-poc",
    version=result.version,
    stage="Staging",
    archive_existing_versions=True,
)
print("✓ Staging'e taşındı")
"""),
        md("## Promotion Eşiği Kontrolü"),
        code("""
val_f1 = best.data.metrics.get("val_f1", 0.0)
if val_f1 >= 0.65:
    client.transition_model_version_stage(
        name="adp-delay-classifier-poc",
        version=result.version,
        stage="Production",
        archive_existing_versions=True,
    )
    print(f"✓ Production'a promote edildi (F1={val_f1:.3f} ≥ 0.65)")
else:
    print(f"✗ Promotion eşiği geçilmedi (F1={val_f1:.3f} < 0.65) — Staging'de kalır")
"""),
        md("## Aynı Akış Regressor için"),
        code("""
exp_r = client.get_experiment_by_name("adp_delay_regressor_poc")
if exp_r is None:
    raise RuntimeError("adp_delay_regressor_poc experiment yok")

runs_r = client.search_runs(
    experiment_ids=[exp_r.experiment_id],
    order_by=["metrics.val_rmse ASC"],
    max_results=1,
)
best_r = runs_r[0]
val_rmse = best_r.data.metrics.get("val_rmse", float("inf"))
print(f"Best run RMSE: {val_rmse:.2f}")

result_r = mlflow.register_model(f"runs:/{best_r.info.run_id}/model", "adp-delay-regressor-poc")
client.transition_model_version_stage(
    name="adp-delay-regressor-poc",
    version=result_r.version,
    stage="Production" if val_rmse <= 25 else "Staging",
    archive_existing_versions=True,
)
print(f"✓ {'Production' if val_rmse <= 25 else 'Staging'}'de — version {result_r.version}")
"""),
        md("""
## Production Aktarım Checklist

PoC tamamlandı. Şimdi notebook'lardaki kodu `src/adp/`'a taşı:

| Notebook | Hedef dosya | Durum |
|---|---|---|
| 04 silver | `src/adp/features/parsers.py` | ✓ zaten dolu (Phase D) |
| 05 gold | `src/adp/features/engineering.py` | ⏳ port edilecek |
| 06 baseline preprocessor | `src/adp/models/preprocessing.py` | ⏳ port edilecek |
| 06 train fonksiyonları | `src/adp/models/train.py` | ⏳ port edilecek |
| 07 Optuna search | `src/adp/models/train.py::optuna_search` | ⏳ port edilecek |
| 08 evaluation | `src/adp/models/evaluate.py` | ⏳ port edilecek |
| 09 registry | `src/adp/models/train.py::register_champion` | ⏳ port edilecek |

Her port işlemi için:
1. Kodu modüle taşı, type hints ekle
2. `tests/unit/test_<module>.py` yaz
3. `make lint && make test` yeşil
4. Atomik commit (`feat(ml): port preprocessing from notebook 06`)

PoC sonrası bu adımlar Phase E olarak takvimlenir.
"""),
    ]
    return nb


BUILDERS = {
    "00_kurulum.ipynb": build_00_kurulum,
    "01_bronze_inceleme.ipynb": build_01_bronze,
    "02_eda_uçuşlar.ipynb": build_02_eda_flights,
    "03_eda_hava_durumu.ipynb": build_03_eda_weather,
    "04_silver_dönüşüm.ipynb": build_04_silver,
    "05_gold_özellik_mühendisliği.ipynb": build_05_gold,
    "06_baseline_random_forest.ipynb": build_06_baseline,
    "07_xgboost_lightgbm_optuna.ipynb": build_07_optuna,
    "08_değerlendirme_yorumlama.ipynb": build_08_eval,
    "09_mlflow_handoff.ipynb": build_09_handoff,
}


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, builder in BUILDERS.items():
        nb = builder()
        # JupyterLab metadata: kernel + dil bilgisi
        nb.metadata = {
            "kernelspec": {
                "display_name": "Python 3 (adp)",
                "language": "python",
                "name": "python3",
            },
            "language_info": {
                "name": "python",
                "version": "3.12",
            },
        }
        out = OUT_DIR / name
        nbf.write(nb, str(out))
        print(f"✓ {name}  ({len(nb.cells)} hücre)")
    print(f"\n{len(BUILDERS)} notebook yazıldı → {OUT_DIR}")


if __name__ == "__main__":
    main()
