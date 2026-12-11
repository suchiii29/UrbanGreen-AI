import { useEffect, useState } from "react";

import "./App.css";
import UrbanMap from "./components/UrbanMap";
import ExploreMap from "./pages/ExploreMap";
import GreenSpaces from "./pages/GreenSpaces";
import PlanningInsights from "./pages/PlanningInsights";
import ChangeAnalysis from "./pages/ChangeAnalysis";
import UrbanHeat from "./pages/UrbanHeat";
import FloodSusceptibility from "./pages/FloodSusceptibility";



const planningInsights = [
  {
    number: "01",
    title: "Green space distribution",
    description:
      "Identify neighbourhoods that may have insufficient access to green spaces.",
    tag: "Spatial analysis",
  },
  {
    number: "02",
    title: "Urban development pressure",
    description:
      "Compare built-up land with vegetation to identify areas requiring attention.",
    tag: "Land-cover analysis",
  },
  {
    number: "03",
    title: "Future planning opportunities",
    description:
      "Identify potential locations for parks, green corridors, and urban vegetation.",
    tag: "Planning recommendations",
  },
];

const navigation = [
  { name: "Overview", icon: "◫" },
  { name: "Green spaces", icon: "♧" },
  { name: "Planning insights", icon: "⌘" },
  { name: "Explore map", icon: "⌖" },
  { name: "Change analysis", icon: "↗" },
  { name: "Urban Heat", icon: "☀" },
  { name: "Flood Susceptibility", icon: "≋" },
];



function App() {
  const [location, setLocation] = useState(() => {
  try {
    const saved = localStorage.getItem("urbangreen_latest_analysis");

    if (saved) {
      const analysis = JSON.parse(saved);

      return (
        analysis.city_name ||
        analysis.display_name ||
        analysis.study_area ||
        ""
      );
    }
  } catch (error) {
    console.error("Unable to load saved location:", error);
  }

  return "";
});
  const [landCoverData, setLandCoverData] = useState(null);
  const [activePage, setActivePage] = useState("Overview");
  const [autoAnalyse, setAutoAnalyse] = useState(false);
  const [showNotice, setShowNotice] = useState(true);

  // Fetch land-cover statistics from FastAPI.
useEffect(() => {
  function loadLatestAnalysis() {
    try {
      const saved = localStorage.getItem(
        "urbangreen_latest_analysis"
      );

      if (!saved) {
        setLandCoverData(null);
        return;
      }

      const analysis = JSON.parse(saved);

      if (analysis.land_cover) {
        setLandCoverData({
          land_cover: analysis.land_cover,
          study_area: analysis.study_area,
          display_name:
            analysis.display_name ||
            analysis.city_name ||
            analysis.study_area,
        });
      }
    } catch (error) {
      console.error("Unable to load the latest analysis:", error);
    }
  }

  loadLatestAnalysis();

  window.addEventListener("storage", loadLatestAnalysis);

  return () => {
    window.removeEventListener("storage", loadLatestAnalysis);
  };
}, []);

  function renderPage() {
    switch (activePage) {
      case "Explore map":
        return <ExploreMap />;

      case "Green spaces":
  return (
    <GreenSpaces
      initialCity={location}
      autoAnalyse={autoAnalyse}
      onAutoAnalyseStart={() => setAutoAnalyse(false)}
    />
  );

      case "Planning insights":
  return <PlanningInsights />;

      case "Change analysis":
  return <ChangeAnalysis />;

      case "Urban Heat":
  return <UrbanHeat />;

      case "Flood Susceptibility":
  return <FloodSusceptibility />;

      case "Overview":
      default:
        return renderOverview();
    }
  }

  function renderOverview() {
    return (
      <div className="overview-content">
        <section className="welcome-section">
          <div>
            <div className="eyebrow">
              <span className="eyebrow-line" />
              URBAN ENVIRONMENT INTELLIGENCE
            </div>

            <h1>
              Understand your city.
              <br />
              <span>Plan a greener future.</span>
            </h1>

            <p className="welcome-description">
              Explore green spaces, understand urban development, and
              discover opportunities for more sustainable neighbourhoods.
            </p>
          </div>

          <div className="date-card">
            <span className="date-icon">✳</span>

            <div>
              <span>YOUR PLANNING WORKSPACE</span>
              <strong>Explore an urban area</strong>
            </div>
          </div>
        </section>

        <section className="location-panel">
          <div className="location-heading">
            <div className="location-symbol">⌖</div>

            <div>
              <h2>Select an area to explore</h2>
              <p>Start with a city or neighbourhood.</p>
            </div>
          </div>

          <form
  className="location-form"
  onSubmit={(event) => {
  event.preventDefault();

  const requestedLocation = location.trim().toLowerCase();

  if (!requestedLocation) return;

  const saved = localStorage.getItem(
    "urbangreen_latest_analysis"
  );

  if (saved) {
    try {
      const analysis = JSON.parse(saved);

      const savedNames = [
        analysis.city_name,
        analysis.study_area,
        analysis.display_name,
      ]
        .filter(Boolean)
        .map((name) => name.toLowerCase());

      const matches = savedNames.some(
        (name) =>
          name === requestedLocation ||
          name.startsWith(requestedLocation + ",") ||
          name.includes(requestedLocation)
      );

      if (matches && analysis.land_cover) {
        setActivePage("Planning insights");
        return;
      }
    } catch (error) {
      console.error("Could not read saved analysis:", error);
    }
  }
  setAutoAnalyse(true);
  setActivePage("Green spaces");
}}
>
  <label className="location-input-wrap">
    <span>⌕</span>

    <input
      aria-label="Urban area"
      value={location}
      onChange={(event) => setLocation(event.target.value)}
      placeholder="Enter a city or neighbourhood"
    />
  </label>

  <button
    type="submit"
    className="primary-button"
    disabled={!location.trim()}
  >
    Explore area <span>→</span>
  </button>
</form>

          <div className="location-footnote">
            <span>✳</span>
            Four-band Sentinel-2 imagery is processed for your selected
location. Predictions for locations outside the original
training area are preliminary and require independent validation.
          </div>
        </section>

        <section className="section-heading">
          <div>
            <div className="eyebrow">YOUR ANALYSIS</div>
            <h2>Urban environment overview</h2>
<p>
  Preliminary land-cover predictions for{" "}
  {landCoverData?.display_name || "your selected location"}.
</p>
          </div>

          <span className="pending-badge">
            <span className="status-dot" />
            {landCoverData ? "Predictions loaded" : "No analysis yet"}
          </span>
        </section>

        <section className="metrics-grid">
          <article className="metric-card">
            <div className="metric-top">
              <span>Green cover</span>
              <span className="metric-icon green">♧</span>
            </div>

            <div className="metric-value">
              {landCoverData
                ? `${landCoverData.land_cover.vegetation.percentage.toFixed(2)}%`
                : "—"}
            </div>

            <p>Model-predicted vegetation coverage</p>

            <div className="metric-footer">
              Preliminary U-Net prediction
            </div>
          </article>

          <article className="metric-card">
            <div className="metric-top">
              <span>Built-up area</span>
              <span className="metric-icon sand">▦</span>
            </div>

            <div className="metric-value">
              {landCoverData
                ? `${landCoverData.land_cover.built_up.percentage.toFixed(2)}%`
                : "—"}
            </div>

            <p>Model-predicted developed surfaces</p>

            <div className="metric-footer">
              Preliminary U-Net prediction
            </div>
          </article>

          <article className="metric-card">
            <div className="metric-top">
              <span>Water coverage</span>
              <span className="metric-icon blue">≈</span>
            </div>

            <div className="metric-value">
              {landCoverData
                ? `${landCoverData.land_cover.water.percentage.toFixed(2)}%`
                : "—"}
            </div>

            <p>Model-predicted water coverage</p>

            <div className="metric-footer">
              Preliminary U-Net prediction
            </div>
          </article>

          <article className="metric-card">
            <div className="metric-top">
              <span>Bare land</span>
              <span className="metric-icon sand">▦</span>
            </div>

            <div className="metric-value">
              {landCoverData
                ? `${landCoverData.land_cover.bare_land.percentage.toFixed(2)}%`
                : "—"}
            </div>

            <p>Model-predicted bare land coverage</p>

            <div className="metric-footer">
              Preliminary U-Net prediction
            </div>
          </article>
        </section>

        <section className="lower-grid">
          <article className="map-card">
            <div className="card-heading">
              <div>
                <div className="eyebrow">GEOSPATIAL EXPLORER</div>
                <h2>Explore your urban landscape</h2>
              </div>

              <span className="map-status">Interactive map</span>
            </div>

            <UrbanMap />
          </article>

          <article className="model-card">
            <div className="model-card-top">
              <span className="model-icon">✳</span>
              <span className="model-label">AI ENGINE</span>
            </div>

            <h2>Deep-learning analysis</h2>

            <p>
              Our four-band U-Net model predicts land-cover patterns
              from satellite imagery to support preliminary urban
              environmental analysis.
            </p>

            <div className="model-progress">
              <div>
                <span>Model status</span>
                <strong>Trained · 4-band U-Net</strong>
              </div>

              <div className="progress-track">
                <div className="progress-fill" />
              </div>
            </div>

            <div className="model-detail">
              <span>Model architecture</span>
              <strong>Four-band U-Net</strong>
            </div>

            <div className="model-detail">
              <span>Input</span>
              <strong>Blue, green, red, near-infrared</strong>
            </div>

            <div className="model-detail">
              <span>Output</span>
              <strong>Pixel-level land-cover map</strong>
            </div>
          </article>
        </section>

        <section className="section-heading insight-heading">
          <div>
            <div className="eyebrow">BEYOND GREEN COVER</div>
            <h2>Planning intelligence</h2>
            <p>
              Turn environmental observations into practical planning
              opportunities.
            </p>
          </div>
        </section>

        <section className="insights-grid">
          {planningInsights.map((insight) => (
            <article className="insight-card" key={insight.number}>
              <span className="insight-number">{insight.number}</span>
              <span className="insight-tag">{insight.tag}</span>
              <h3>{insight.title}</h3>
              <p>{insight.description}</p>
              <span className="insight-arrow">↗</span>
            </article>
          ))}
        </section>

        {showNotice && (
          <div className="notice" role="status">
            <span>ⓘ</span>

            <p>
              {landCoverData
                ? "Four-band U-Net predictions are available for the selected location. Results are preliminary and have not been independently validated. The model was trained using Yelahanka data, so predictions for other cities require further validation."
                : "No saved analysis is available yet. Explore an area to run satellite and land-cover analysis."}
            </p>

            <button
              type="button"
              onClick={() => setShowNotice(false)}
              aria-label="Dismiss notice"
            >
              ×
            </button>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <button
          type="button"
          className="brand"
          onClick={() => setActivePage("Overview")}
          aria-label="Go to Overview"
        >
          <div className="brand-icon">U</div>

          <div>
            <span className="brand-name">urbangreen</span>
            <span className="brand-caption">
              INTELLIGENCE PLATFORM
            </span>
          </div>
        </button>

        <div className="workspace-label">WORKSPACE</div>

        <nav className="navigation">
          {navigation.map((item) => (
            <button
              key={item.name}
              type="button"
              className={`nav-item ${
                activePage === item.name ? "active" : ""
              }`}
              onClick={() => setActivePage(item.name)}
              aria-current={
                activePage === item.name ? "page" : undefined
              }
            >
              <span className="nav-icon">{item.icon}</span>
              <span>{item.name}</span>

              {item.name === "Explore map" && (
                <span className="nav-arrow">↗</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="ai-status">
            <span className="status-dot" />

            <div>
              <strong>AI analysis workspace</strong>
              <span>
                {landCoverData
                  ? "Prediction data available"
                  : "Checking prediction data"}
              </span>
            </div>
          </div>

          <div className="profile">
            <div className="profile-avatar">UG</div>

            <div>
              <strong>UrbanGreen AI</strong>
              <span>Development workspace</span>
            </div>
          </div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumb">
            Workspace <span>/</span> {activePage}
          </div>

          <div className="topbar-right">
            <span className="environment-badge">
              <span className="status-dot" />
              Development
            </span>

            <div className="topbar-avatar">U</div>
          </div>
        </header>

        <div className="page-content">
          {renderPage()}

          <footer className="footer">
            <span>URBANGREEN AI</span>
            <span>Deep learning for sustainable urban planning</span>
          </footer>
        </div>
      </main>
    </div>
  );
}

export default App;