import { useEffect, useState } from "react";
import { apiUrl } from "../api";

const API_URL = apiUrl("/api/v1/flood-susceptibility");
const MAP_URL = apiUrl("/api/v1/flood-susceptibility/map");

export default function FloodSusceptibility() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [mapVersion, setMapVersion] = useState(0);

  useEffect(() => {
    const controller = new AbortController();

    async function loadFloodData() {
      try {
        setLoading(true);
        setError("");

        const response = await fetch(API_URL, {
          signal: controller.signal,
        });

        if (!response.ok) {
          if (response.status === 404) {
            throw new Error(
              "Flood susceptibility is unavailable because the required Yelahanka land-cover or DEM input data is missing."
            );
          }
          throw new Error("Flood susceptibility analysis failed.");
        }

        const result = await response.json();

        setData(result);
        setMapVersion(Date.now());
      } catch (err) {
        if (err.name !== "AbortError") {
          setError(
            err instanceof TypeError
              ? "Unable to reach the flood analysis API. Please check your backend."
              : err.message || "Flood susceptibility analysis failed."
          );
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    }

    loadFloodData();

    return () => controller.abort();
  }, []);

  const zones = [
    {
      key: "Low",
      label: "Low susceptibility",
      color: "#2c7fb8",
    },
    {
      key: "Moderate",
      label: "Moderate susceptibility",
      color: "#f4bd55",
    },
    {
      key: "High",
      label: "High susceptibility",
      color: "#d73027",
    },
  ];

  const highPercentage =
    data?.zones?.High?.percentage ?? 0;

  const moderatePercentage =
    data?.zones?.Moderate?.percentage ?? 0;

  const lowPercentage =
    data?.zones?.Low?.percentage ?? 0;

  return (
    <div className="analysis-page">

      {/* PAGE HEADING */}

      <section className="section-heading">
        <div>
          <div className="eyebrow">
            URBAN FLOOD INTELLIGENCE
          </div>

          <h2>Understand flood susceptibility</h2>

          <p>
            Explore terrain, land-cover and water-proximity
            patterns to identify areas that may be more
            susceptible to flooding.
          </p>
        </div>

        <span className="pending-badge">
          <span className="status-dot" />
          Preliminary assessment
        </span>
      </section>

      {/* LOADING */}

      {loading && (
        <div className="notice" role="status">
          Generating flood susceptibility analysis...
        </div>
      )}

      {/* ERROR */}

      {error && (
        <div className="notice error-message" role="alert">
          {error}
        </div>
      )}

      {/* RESULTS */}

      {data && (
        <>

          {/* SUMMARY CARDS */}

          <section className="metrics-grid">

            <article className="metric-card">
              <div className="metric-top">
                <span>Land pixels analysed</span>
                <span className="metric-icon green">▦</span>
              </div>

              <div className="metric-value">
                {data.total_land_pixels.toLocaleString()}
              </div>

              <p>Valid land pixels in the study area</p>

              <div className="metric-footer">
                Yelahanka, Bengaluru
              </div>
            </article>

            <article className="metric-card">
              <div className="metric-top">
                <span>High susceptibility</span>
                <span className="metric-icon">▲</span>
              </div>

              <div className="metric-value">
                {highPercentage.toFixed(2)}%
              </div>

              <p>Land classified as high susceptibility</p>

              <div className="metric-footer">
                {data.zones.High.pixels.toLocaleString()} pixels
              </div>
            </article>

            <article className="metric-card">
              <div className="metric-top">
                <span>Moderate susceptibility</span>
                <span className="metric-icon sand">◈</span>
              </div>

              <div className="metric-value">
                {moderatePercentage.toFixed(2)}%
              </div>

              <p>Land classified as moderate susceptibility</p>

              <div className="metric-footer">
                {data.zones.Moderate.pixels.toLocaleString()} pixels
              </div>
            </article>

            <article className="metric-card">
              <div className="metric-top">
                <span>Low susceptibility</span>
                <span className="metric-icon blue">●</span>
              </div>

              <div className="metric-value">
                {lowPercentage.toFixed(2)}%
              </div>

              <p>Land classified as low susceptibility</p>

              <div className="metric-footer">
                {data.zones.Low.pixels.toLocaleString()} pixels
              </div>
            </article>

          </section>

          {/* MAP */}

          <section className="analysis-panel">

            <div className="section-heading">
              <div>
                <div className="eyebrow">
                  GEOSPATIAL VISUALIZATION
                </div>

                <h2>Flood susceptibility map</h2>

                <p>
                  Spatial distribution of preliminary
                  susceptibility scores across Yelahanka.
                </p>
              </div>
            </div>

            <div style={{
              width: "100%",
              overflow: "hidden",
              borderRadius: "12px",
              background: "#f5f5f5",
            }}>
              <img
                src={`${MAP_URL}?t=${mapVersion}`}
                alt="Flood susceptibility map of Yelahanka"
                style={{
                  display: "block",
                  width: "100%",
                  height: "auto",
                }}
              />
            </div>

            <p className="metric-footer">
              Existing water bodies are displayed separately
              from land susceptibility zones.
            </p>

          </section>

          {/* ZONE DISTRIBUTION */}

          <section className="analysis-panel">

            <div className="eyebrow">
              SUSCEPTIBILITY DISTRIBUTION
            </div>

            <h2>Land-area classification</h2>

            <p>
              Distribution of classified land pixels
              across the three susceptibility categories.
            </p>

            <div className="insight-list">

              {zones.map((zone) => {
                const result = data.zones[zone.key];

                return (
                  <div className="insight-item" key={zone.key}>

                    <div style={{ flex: 1 }}>

                      <div style={{
                        display: "flex",
                        justifyContent: "space-between",
                        gap: "12px",
                        marginBottom: "10px",
                      }}>
                        <strong>{zone.label}</strong>

                        <strong>
                          {result.percentage.toFixed(2)}%
                        </strong>
                      </div>

                      <div style={{
                        height: "10px",
                        background: "#e9ecef",
                        borderRadius: "20px",
                        overflow: "hidden",
                      }}>
                        <div style={{
                          width: `${result.percentage}%`,
                          height: "100%",
                          background: zone.color,
                          borderRadius: "20px",
                        }} />
                      </div>

                      <p style={{ marginTop: "8px" }}>
                        {result.pixels.toLocaleString()} pixels
                      </p>

                    </div>

                  </div>
                );
              })}

            </div>

          </section>

          {/* PLANNING OBSERVATIONS */}

          <section className="analysis-panel">

            <div className="eyebrow">
              URBAN PLANNING OBSERVATIONS
            </div>

            <h2>What the analysis indicates</h2>

            <div className="insight-list">

              <div className="insight-item">
                <span className="insight-number">01</span>

                <div>
                  <h3>Higher susceptibility areas</h3>

                  <p>
                    {highPercentage.toFixed(2)}% of analysed
                    land pixels fall within the high
                    susceptibility category. These areas
                    may warrant closer drainage and terrain
                    investigation.
                  </p>
                </div>
              </div>

              <div className="insight-item">
                <span className="insight-number">02</span>

                <div>
                  <h3>Moderate susceptibility areas</h3>

                  <p>
                    {moderatePercentage.toFixed(2)}% of
                    analysed land pixels are classified
                    as moderately susceptible. Further
                    local assessment may help identify
                    potential drainage concerns.
                  </p>
                </div>
              </div>

              <div className="insight-item">
                <span className="insight-number">03</span>

                <div>
                  <h3>Existing water bodies</h3>

                  <p>
                    Existing water bodies are represented
                    separately and are not included in
                    the land susceptibility percentages.
                  </p>
                </div>
              </div>

            </div>

          </section>

          {/* DISCLAIMER */}

          <div className="notice">
            <span>ⓘ</span>

            <p>
              This is a preliminary, heuristic flood
              susceptibility assessment based on elevation,
              slope, proximity to water bodies and predicted
              land cover. It is not a validated flood forecast
              or an official hazard map. Independent validation
              and local hydrological data are required before
              using these results for planning decisions.
            </p>
          </div>

        </>
      )}

    </div>
  );
}