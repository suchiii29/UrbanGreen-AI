# 🌱 UrbanGreen AI

### Deep Learning for Sustainable Urban Planning

**An AI-powered geospatial intelligence platform for analysing urban environments using satellite imagery, deep learning and remote sensing.**

UrbanGreen AI is designed to transform satellite imagery and geographical data into meaningful environmental insights that can support sustainable urban planning.

The platform combines deep learning, satellite image processing and geospatial analytics to study urban expansion, green-space accessibility, land surface temperature and potential flood susceptibility.

---

## 🌍 Project Overview

Urbanisation is continuously transforming cities. Increasing built-up areas, declining vegetation, unequal access to green spaces, urban heat and flood susceptibility create significant environmental challenges.

UrbanGreen AI brings multiple geospatial analytical capabilities together in a unified web application.

The platform provides interactive visualisations, geographical maps and analytical statistics to help users understand urban environmental conditions.

## ✨ Key Features

### 🛰️ 1. Historical Land-Cover Change Detection

Analyse changes in land cover across different time periods using satellite imagery and deep learning.

Features:
- Satellite image comparison.
- Pixel-level land-cover classification.
- Vegetation change analysis.
- Built-up area expansion analysis.
- Water-body and bare-land change analysis.
- Land-cover transition statistics.

### 🌳 2. Green-Space Accessibility Analysis

Evaluate the geographical accessibility of urban parks and green spaces.

Features:
- Park and green-space data retrieval using OpenStreetMap.
- Geospatial accessibility analysis.
- Accessibility classification.
- Green-space statistics.
- Interactive accessibility visualisation.

### 🌡️ 3. Urban Heat Analysis

Estimate Land Surface Temperature using Landsat thermal satellite imagery.

Features:
- Landsat thermal-band processing.
- Cloud masking.
- Land Surface Temperature estimation.
- Temperature distribution analysis.
- Temperature statistics and visualisation.

### 🌊 4. Flood Susceptibility Analysis

Identify areas with relatively higher potential susceptibility to flooding using geographical and environmental factors.

Factors considered:
- Elevation.
- Terrain slope.
- Proximity to water bodies.
- Land-cover characteristics.

Features:
- Geospatial factor analysis.
- Weighted susceptibility scoring.
- Susceptibility classification.
- Flood susceptibility map generation.
- Statistical summaries.

**Note:** Flood susceptibility is a preliminary analytical assessment. It is not a real-time flood prediction or warning system.

### 🗺️ 5. Interactive Map Exploration

Explore geographical information and analytical outputs through an interactive mapping interface.

### 📊 6. Planning Insights

Present environmental analysis results in a form that can support urban planning and sustainability discussions.

---

## 🧠 Deep Learning Architecture

UrbanGreen AI incorporates a U-Net-based semantic segmentation model for satellite land-cover classification.

U-Net is a convolutional neural network architecture designed for pixel-level image segmentation.

### Satellite Input Bands

The model uses four Sentinel-2 spectral bands:

| Band | Description |
|---|---|
| B02 | Blue |
| B03 | Green |
| B04 | Red |
| B08 | Near Infrared |

### Land-Cover Categories

The classification pipeline focuses on four major categories:

- Vegetation
- Built-up areas
- Water bodies
- Bare land

### Machine Learning Pipeline

The machine learning workflow includes:

1. Satellite dataset acquisition.
2. Image preprocessing.
3. Label preparation.
4. Dataset preparation.
5. U-Net model training.
6. Model evaluation.
7. Land-cover prediction.
8. Map generation and visualisation.

### Machine Learning Scripts

Located in `backend/ml/`:

| File | Purpose |
|---|---|
| `train_unet.py` | U-Net model training |
| `evaluate_unet.py` | Model evaluation |
| `predict_landcover.py` | Land-cover prediction |
| `prepare_dataset.py` | Dataset preparation |
| `prepare_labels.py` | Training label preparation |
| `create_map_overlay.py` | Map visualisation and overlays |

---

## 🛰️ Satellite Data and Geospatial Sources

| Data Source | Application |
|---|---|
| Sentinel-2 | Multispectral land-cover analysis |
| Landsat 8/9 | Thermal analysis |
| ESA WorldCover | Land-cover reference labels |
| OpenStreetMap | Park and green-space information |
| Digital Elevation Model (DEM) | Terrain and elevation analysis |

Satellite data acquisition utilities are maintained in the backend.

These include scripts for Copernicus Data Space Ecosystem (CDSE) authentication and satellite-band downloads.

---

## 🛠️ Technology Stack

| Category | Technologies |
|---|---|
| Frontend | React, JavaScript, Vite |
| Backend | Python, FastAPI |
| Deep Learning | PyTorch, U-Net |
| Image Processing | NumPy, Rasterio |
| Geospatial Analysis | GeoPandas, SciPy |
| Satellite Imagery | Sentinel-2, Landsat |
| Geographical Data | OpenStreetMap |
| Visualisation | Matplotlib |
| Development | VS Code |
| Version Control | Git, GitHub |

---

## 🏗️ System Architecture

```text
             SATELLITE & GEO DATA
                      |
       Sentinel-2 / Landsat / DEM / OSM
                      |
                      v
              DATA ACQUISITION
                      |
             Image Preprocessing
                      |
                      v
             GEOSPATIAL PROCESSING
                      |
          +-----------+-----------+
          |           |           |
          v           v           v
       U-Net       Thermal     Terrain &
    Classification Processing  Spatial Analysis
          |           |           |
          +-----------+-----------+
                      |
                      v
               ANALYTICAL RESULTS
                      |
                      v
                FASTAPI BACKEND
                      |
                 REST APIs
                      |
                      v
                REACT FRONTEND
                      |
                      v
              URBANGREEN AI DASHBOARD
```

---

## 📂 Project Structure

```text
UrbanGreen-AI/
│
├── backend/
│   ├── app/
│   │   └── main.py
│   │
│   ├── geospatial/
│   │   ├── accessibility.py
│   │   ├── accessibility_statistics.py
│   │   ├── crop_location_bands.py
│   │   ├── flood_susceptibility.py
│   │   ├── landsat_thermal.py
│   │   ├── location_pipeline.py
│   │   └── park_data.py
│   │
│   ├── ml/
│   │   ├── train_unet.py
│   │   ├── evaluate_unet.py
│   │   ├── predict_landcover.py
│   │   ├── prepare_dataset.py
│   │   └── prepare_labels.py
│   │
│   ├── cdse_auth.py
│   ├── cdse_download.py
│   ├── download_bands.py
│   └── test_cdse_auth.py
│
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── assets/
│   │   ├── components/
│   │   ├── pages/
│   │   │   ├── ChangeAnalysis.jsx
│   │   │   ├── ExploreMap.jsx
│   │   │   ├── FloodSusceptibility.jsx
│   │   │   ├── GreenSpaces.jsx
│   │   │   ├── PlanningInsights.jsx
│   │   │   └── UrbanHeat.jsx
│   │   │
│   │   ├── App.jsx
│   │   ├── App.css
│   │   ├── index.css
│   │   └── main.jsx
│   │
│   ├── package.json
│   ├── package-lock.json
│   └── vite.config.js
│
├── data/
├── test_flood.py
├── .gitignore
└── README.md
```

*The structure above highlights the principal files. Additional scripts, configuration files and generated data may exist.*

---

## ⚙️ Installation and Setup

### Prerequisites

- Python 3.11
- Node.js
- npm
- Git

### 1. Clone the repository

```bash
git clone https://github.com/patilshreya24/UrbanGreen-AI.git

cd UrbanGreen-AI
```

### 2. Create a Python virtual environment

```bash
python3.11 -m venv .venv
source .venv/bin/activate
```

Activate it on Windows:

```powershell
.venv\Scripts\Activate.ps1
```

### 3. Install backend dependencies

Install the pinned direct backend dependencies:

```bash
python -m pip install -r backend/requirements.txt
```

For x86_64 Linux CPU deployments, use the generated transitive lock, which selects the PyTorch CPU wheel rather than resolving CUDA packages:

```bash
python -m pip install -r backend/requirements-linux-x86_64-cpu.txt
```

The Linux lock was resolved for Python 3.11 with binary wheels only, but a clean Linux installation was not run in this environment. Rasterio's PyPI wheels bundle GDAL and its dependencies, while GeoPandas' Shapely, Pyogrio, and PyProj wheels bundle their geospatial dependencies; source builds may require GDAL, GEOS, and PROJ development libraries plus a compiler. Rasterio notes that its wheels omit some optional GDAL drivers, so validate the actual formats required by the deployment image.

### 4. Configure environment variables

Create the backend environment file:

```bash
cp .env.example .env
```

Set `CDSE_USERNAME` and `CDSE_PASSWORD` in the backend environment or deployment secret manager. Never place them in a `VITE_*` variable: Vite variables are included in browser assets.

The backend also reads:

- `URBANGREEN_ML_DEVICE` (`auto`, `cpu`, or `mps`).
- `URBANGREEN_CORS_ORIGINS`, a comma-separated allowlist of exact frontend origins. When unset, localhost development origins are allowed. Configured origins cannot contain wildcards or paths.
- `URBANGREEN_OVERPASS_ENDPOINTS`, an optional comma-separated endpoint list.

For frontend development:

```bash
cp frontend/.env.example frontend/.env.local
```

`VITE_API_BASE_URL` defaults to `http://127.0.0.1:8000` during development. A production build requires this variable to be set to the deployed backend URL (use HTTPS for a public deployment). The build fails with a clear message if it is missing.

The CDSE token endpoint currently documents the `password` grant used by this project. If authentication reports that the account is not fully set up, sign in to the CDSE portal and complete any pending account setup before retrying; changing the grant type will not resolve that account state. Backend timing logs are JSON records and never include credentials or token values.

### Performance and caching

- First-time satellite acquisition downloads the four required 10 m bands; a complete scene can be hundreds of megabytes. After product resolution, a scene-specific manifest lets later calls reuse bands without another token or metadata lookup; file signatures and raster headers are checked.
- Cropped imagery is reused only for the same scene, coordinates, radius, and source-band signatures. The versioned cache manifest is ignored and rebuilt if those inputs change.
- Accessibility reuses successful green-space results in memory for 24 hours and OSMnx's exact-request disk cache under `cache/`; expired disk entries are removed. Overpass requests are serialized and retried a bounded number of times with jitter and `Retry-After` handling. When the primary public endpoint is overloaded, the app tries the configured alternatives; public endpoints remain subject to their own fair-use policies.
- Each accessibility operation shares a 45-second Overpass request budget, uses a maximum 15-second per-request timeout, and rejects response bodies larger than 32 MiB. Responses must have a JSON content type and a valid `elements` array. Failed or malformed provider responses produce an unavailable response; the app does not infer or fabricate missing green spaces.
- Set `URBANGREEN_OVERPASS_ENDPOINTS` in the root `.env` to a comma-separated list of HTTPS Overpass API base URLs, in primary-then-fallback order (maximum three). By default the app uses OSMnx's configured primary endpoint followed by `https://overpass.private.coffee/api` (formerly Kumi). Check each operator's [current usage policy](https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances); community instances are best-effort, not a production availability commitment. For staging or production, configure an authorized provider or a self-hosted instance.
- Accessibility responses identify the source and cache state for the walking network and green spaces, and include the source data timestamp when available. Application-memory cache entries include their cache timestamp.
- If all configured Overpass endpoints fail, the accessibility endpoint returns HTTP 503 with a safe message; it does not invent green spaces or metrics. Satellite, NDVI, and land-cover results remain available, and the frontend offers an accessibility-only retry.
- Satellite analysis and accessibility start independently after geocoding. Satellite maps can be displayed while accessibility is still running.

### U-Net device selection and benchmark

- Set `URBANGREEN_ML_DEVICE=auto`, `cpu`, or `mps` in the root `.env` file. `auto` prefers Apple MPS when available; otherwise it uses CPU. An unavailable or unsupported MPS operation falls back to CPU and is logged.
- On the tested 10-core Apple Silicon machine, CPU inference uses four PyTorch threads and MPS uses two.
- Run `python -m backend.benchmark_ml_device` from the project root to benchmark the trained model on a processed four-band raster. It reports model loading, input transfer, inference timings, and CPU/MPS class-map agreement. By default, it uses the most recently processed raster; pass `--input PATH` to select one explicitly.
- The benchmark is specific to the selected raster and installed hardware; it is not a full-analysis or cold-cache benchmark.

### 5. Start the backend

From the project root:

```bash
uvicorn backend.app.main:app --reload
```

Backend:

`http://127.0.0.1:8000`

API documentation:

`http://127.0.0.1:8000/docs`

### 6. Start the frontend

Open another terminal:

```bash
cd frontend

npm install

npm run dev
```

For a production build, provide the backend URL when building:

```bash
VITE_API_BASE_URL=https://your-backend.example npm run build
```

Set `URBANGREEN_CORS_ORIGINS` on the backend to the exact deployed frontend origin(s), for example `https://your-frontend.example`. Keep credentials only in the backend environment.

Frontend:

`http://localhost:5173`

### Staging API protection

The backend does not implement user authentication. CORS only controls which browser origins may read responses; it does not prevent direct API calls. Keep the staging backend private and do not expose it to the public internet until an identity-aware gateway (for example, Cloudflare Access or an equivalent OIDC-capable gateway) is configured in front of it. Apply rate limits to satellite analysis, historical comparison, and geospatial endpoints at that gateway. Do not put a shared API secret in a `VITE_*` variable.

Choose a gateway only after the staging host, domain, and identity provider are known. Cloudflare Access is one candidate for an existing Cloudflare-managed domain; its [self-hosted public-app setup](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/) requires an active domain configured on Cloudflare and an identity-provider policy. Confirm account-plan costs and DNS ownership before selecting it. Whichever gateway is chosen, restrict origin networking so clients cannot bypass the gateway and reach FastAPI directly. The frontend and API must also use an authentication flow compatible with cross-origin requests; do not assume CORS or a frontend-only check provides authorization.

The application permits one expensive satellite analysis at a time per backend worker. Concurrent analysis requests receive HTTP 429 with a `Retry-After` header. Until a shared job queue or distributed concurrency control is configured, run one Uvicorn worker and enforce limits at the gateway as well.

Current POST analysis routes accept their parameters in the query string and do not accept file uploads. Configure a small request-body limit at the gateway (64 KiB is sufficient for the current routes), cap request rates, and use a gateway timeout appropriate to measured end-to-end processing. A cold satellite download has not been timed on a staging host; move long-running analyses to background jobs if they exceed that host's request window.

For a single-process staging run, use:

```bash
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

This binds only to loopback for a same-host gateway. If the gateway runs separately, bind only to a private interface and enforce network rules that allow the gateway—not arbitrary clients—to reach FastAPI. Provide persistent writable storage for `data/satellite` and the OSMnx cache. Standard Linux hosts use CPU inference unless a compatible GPU is provisioned; Apple MPS is available only on supported Macs. Keep CDSE credentials in the backend secret manager and set `VITE_API_BASE_URL` and `URBANGREEN_CORS_ORIGINS` to the deployed HTTPS origins.

---

## 📊 Study Areas

The project has previously been tested using geographical study areas including:

- Yelahanka, Bengaluru, Karnataka.
- Mysuru, Karnataka.

The availability of results depends on the configured geographical area and the satellite and geospatial datasets available for processing.

---

## 🌱 Applications

UrbanGreen AI aims to support:

- Sustainable urban development.
- Urban expansion monitoring.
- Vegetation and land-cover monitoring.
- Green-space planning.
- Urban heat assessment.
- Preliminary flood susceptibility assessment.
- Environmental monitoring.
- Data-driven geographical planning.

---

## ⚠️ Limitations

- Land-cover classification performance depends on training data and model generalisation.
- Predictions outside the training region require independent validation.
- Land Surface Temperature is different from atmospheric air temperature.
- Flood susceptibility scores are preliminary indicators, not validated flood forecasts.
- Satellite imagery quality, cloud cover and data availability can affect analysis.
- Geospatial outputs depend on correct coordinate reference systems and spatial alignment.

---

## 🚀 Future Enhancements

- Integration with PostgreSQL and PostGIS.
- Improved deep-learning model validation.
- Expanded geographical coverage.
- Advanced flood-risk modelling.
- Automated satellite data acquisition.
- Historical environmental trend analysis.
- Improved interactive geospatial visualisations.
- Cloud deployment and scalable processing.

---

## 👩‍💻 Author

**Shreya Patil**

GitHub: [patilshreya24](https://github.com/patilshreya24)

---

## 📄 License

No open-source license has been specified yet. All rights are reserved by the project owner unless a license is added.