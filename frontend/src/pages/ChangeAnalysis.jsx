import { useEffect, useState } from "react";
import { apiUrl } from "../api";

const CLASSES = [
  { key: "vegetation", label: "Vegetation", color: "#239b56" },
  { key: "built_up", label: "Built-up", color: "#d73027" },
  { key: "water", label: "Water", color: "#2c7fb8" },
  { key: "bare_land", label: "Bare land", color: "#d8b365" },
];

export default function ChangeAnalysis() {
  const [analysis, setAnalysis] = useState(null);
  const [error, setError] = useState("");

  const [comparison, setComparison] = useState(null);
  const [comparisonError, setComparisonError] = useState("");
  const [comparisonLoading, setComparisonLoading] = useState(false);

  const [olderStart, setOlderStart] = useState("2023-01-01");
  const [olderEnd, setOlderEnd] = useState("2023-03-31");
  const [newerStart, setNewerStart] = useState("2026-01-01");
  const [newerEnd, setNewerEnd] = useState("2026-03-31");

  useEffect(() => {
    function loadAnalysis() {
      try {
        const saved = localStorage.getItem("urbangreen_latest_analysis");

        if (!saved) {
          setAnalysis(null);
          setError(
            "No location has been analysed yet. Visit Green Spaces and analyse a city first."
          );
          return;
        }

        const data = JSON.parse(saved);

        if (!data.land_cover || !data.study_area) {
          setAnalysis(null);
          setError(
            "Land-cover statistics are unavailable. Please analyse the city again."
          );
          return;
        }

        setAnalysis(data);
        setError("");
      } catch {
        setAnalysis(null);
        setError("Unable to read the saved analysis.");
      }
    }

    loadAnalysis();
    window.addEventListener("storage", loadAnalysis);

    return () => {
      window.removeEventListener("storage", loadAnalysis);
    };
  }, []);

  async function runHistoricalComparison(event) {
    event.preventDefault();

    if (
      analysis?.latitude == null ||
      analysis?.longitude == null
    ) {
      setComparisonError("Please analyse a city in Green Spaces first.");
      return;
    }

    setComparisonLoading(true);
    setComparisonError("");
    setComparison(null);

    try {
      const comparisonLocation =
        analysis.city_name || analysis.study_area;

      const params = new URLSearchParams({
        location: comparisonLocation,
        latitude: String(analysis.latitude),
        longitude: String(analysis.longitude),
        older_start_date: olderStart,
        older_end_date: olderEnd,
        newer_start_date: newerStart,
        newer_end_date: newerEnd,
        radius_km: "2",
        max_cloud_cover: "20",
      });

      const response = await fetch(
        `${apiUrl("/api/v1/locations/change-detection")}?${params.toString()}`,
        { method: "POST" }
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(
          data.detail || "Historical comparison failed."
        );
      }

      setComparison(data);
      localStorage.setItem(
        "urbangreen_historical_comparison",
        JSON.stringify(data)
      );
    } catch (err) {
      setComparisonError(
        err.message || "Unable to complete historical comparison."
      );
    } finally {
      setComparisonLoading(false);
    }
  }

  const landCover = analysis?.land_cover;

  const locationName =
    analysis?.display_name ||
    analysis?.city_name ||
    analysis?.study_area ||
    "your selected location";

  // Use the same location value sent to the backend when requesting map images.
  const comparisonLocation =
    comparison?.location ||
    analysis?.city_name ||
    analysis?.study_area ||
    "";

  const totalPixels = landCover
    ? CLASSES.reduce(
        (total, item) =>
          total + (landCover[item.key]?.pixels || 0),
        0
      )
    : 0;

  const maps = [
    {
      type: "older_landcover",
      title: "Older land-cover map",
      description: "U-Net prediction from the older observation period.",
    },
    {
      type: "newer_landcover",
      title: "Newer land-cover map",
      description: "U-Net prediction from the newer observation period.",
    },
    {
      type: "transition",
      title: "Land-cover transition map",
      description:
        "Orange marks pixels with a different predicted class; grey marks pixels with no detected difference.",
    },
  ];

  return (
    <div className="analysis-page">
      <section className="section-heading">
        <div>
          <div className="eyebrow">SATELLITE CHANGE INTELLIGENCE</div>
          <h2>Understand how your city evolves</h2>
          <p>
            Explore available land-cover information and prepare for
            historical comparison in {locationName}.
          </p>
        </div>

        <span className="pending-badge">
          <span className="status-dot" />
          Exploratory comparison
        </span>
      </section>

      <section className="analysis-panel">
        <div className="eyebrow">HISTORICAL COMPARISON</div>
        <h2>Compare land cover across years</h2>
        <p>
          Select two satellite observation periods to investigate
          possible changes in your city's land cover.
        </p>

        <form onSubmit={runHistoricalComparison}>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              gap: "20px",
              marginTop: "24px",
            }}
          >
            <div>
              <h3>Older observation period</h3>

              <label htmlFor="older-start">Start date</label>
              <input
                id="older-start"
                type="date"
                value={olderStart}
                onChange={(event) => setOlderStart(event.target.value)}
                required
                style={{
                  display: "block",
                  width: "100%",
                  padding: "10px",
                  marginTop: "8px",
                }}
              />

              <label
                htmlFor="older-end"
                style={{ display: "block", marginTop: "12px" }}
              >
                End date
              </label>
              <input
                id="older-end"
                type="date"
                value={olderEnd}
                onChange={(event) => setOlderEnd(event.target.value)}
                required
                style={{
                  display: "block",
                  width: "100%",
                  padding: "10px",
                  marginTop: "8px",
                }}
              />
            </div>

            <div>
              <h3>Newer observation period</h3>

              <label htmlFor="newer-start">Start date</label>
              <input
                id="newer-start"
                type="date"
                value={newerStart}
                onChange={(event) => setNewerStart(event.target.value)}
                required
                style={{
                  display: "block",
                  width: "100%",
                  padding: "10px",
                  marginTop: "8px",
                }}
              />

              <label
                htmlFor="newer-end"
                style={{ display: "block", marginTop: "12px" }}
              >
                End date
              </label>
              <input
                id="newer-end"
                type="date"
                value={newerEnd}
                onChange={(event) => setNewerEnd(event.target.value)}
                required
                style={{
                  display: "block",
                  width: "100%",
                  padding: "10px",
                  marginTop: "8px",
                }}
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={comparisonLoading || !analysis}
            style={{
              marginTop: "24px",
              padding: "12px 22px",
              border: "none",
              borderRadius: "8px",
              cursor: comparisonLoading ? "wait" : "pointer",
              fontWeight: 600,
            }}
          >
            {comparisonLoading
              ? "Comparing satellite imagery..."
              : "Run Historical Comparison"}
          </button>
        </form>

        {comparisonLoading && (
          <div className="notice" style={{ marginTop: "16px" }}>
            Processing two satellite observation periods. This may take
            several minutes.
          </div>
        )}

        {comparisonError && (
          <div
            className="notice error-message"
            role="alert"
            style={{ marginTop: "16px" }}
          >
            {comparisonError}
          </div>
        )}

        <h2 style={{ marginTop: "32px" }}>What can we compare?</h2>
        <p>
          The analysis uses satellite imagery to generate a land-cover
          prediction. A reference dataset may also be available for model
          evaluation, depending on the study area.
        </p>

        <div className="change-timeline">
          <article className="timeline-item">
            <div className="timeline-marker reference-marker" />
            <div className="timeline-content">
              <span className="timeline-year">2021</span>
              <h3>ESA WorldCover reference map</h3>
              <p>
                The WorldCover 2021 dataset was used as a reference for
                training and diagnostic evaluation in the original
                Yelahanka study area. Its availability and suitability
                for other locations must be verified separately.
              </p>
              <span className="dataset-badge">Reference dataset</span>
            </div>
          </article>

          <article className="timeline-item">
            <div className="timeline-marker prediction-marker" />
            <div className="timeline-content">
              <span className="timeline-year">
                {analysis?.acquisition_date || "Latest analysed image"}
              </span>
              <h3>Sentinel-2 satellite imagery</h3>
              <p>
                Satellite imagery processed for {locationName} to
                generate the current U-Net land-cover prediction.
              </p>
              <span className="dataset-badge">Model prediction</span>
            </div>
          </article>
        </div>
      </section>

      {error && (
        <div className="notice error-message" role="alert">
          <span>ⓘ</span>
          <p>{error}</p>
        </div>
      )}

      {landCover && (
        <>
          <section className="section-heading">
            <div>
              <div className="eyebrow">CURRENT LAND COVER</div>
              <h2>Predicted land-cover distribution</h2>
              <p>
                The current model-predicted land-cover distribution for{" "}
                {locationName}.
              </p>
            </div>
          </section>

          <section className="metrics-grid">
            {CLASSES.map((item) => {
              const result = landCover[item.key];
              if (!result) return null;

              return (
                <article className="metric-card" key={item.key}>
                  <div className="metric-top">
                    <span>{item.label}</span>
                    <span
                      className="legend-color"
                      style={{ backgroundColor: item.color }}
                    />
                  </div>

                  <div className="metric-value">
                    {Number(result.percentage).toFixed(2)}%
                  </div>

                  <p>
                    {Number(result.pixels).toLocaleString()} predicted pixels
                  </p>

                  <div className="metric-footer">
                    Preliminary model prediction
                  </div>
                </article>
              );
            })}
          </section>

          <section className="analysis-panel">
            <div className="eyebrow">LAND-COVER COMPOSITION</div>
            <h2>Current class distribution</h2>
            <p>
              Each bar represents the percentage of pixels assigned to a
              land-cover class in the current prediction.
            </p>

            <div className="planning-bars">
              {CLASSES.map((item) => {
                const result = landCover[item.key];
                if (!result) return null;

                const percentage = Number(result.percentage) || 0;

                return (
                  <div className="planning-bar-item" key={item.key}>
                    <div className="planning-bar-heading">
                      <span>{item.label}</span>
                      <strong>{percentage.toFixed(2)}%</strong>
                    </div>

                    <div
                      className="planning-bar-track"
                      role="img"
                      aria-label={`${item.label}: ${percentage.toFixed(2)} percent`}
                    >
                      <div
                        className="planning-bar-fill"
                        style={{
                          width: `${Math.min(100, percentage)}%`,
                          backgroundColor: item.color,
                        }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>

            <p className="change-total">
              {totalPixels.toLocaleString()} classified pixels
            </p>
          </section>
        </>
      )}

      <section className="analysis-panel">
        <div className="eyebrow">HISTORICAL COMPARISON</div>
        <h2>What can we compare?</h2>

        <div className="insight-list">
          <article className="insight-item">
            <span className="insight-number">01</span>
            <div>
              <h3>Vegetation patterns</h3>
              <p>
                Compare vegetation coverage across dates using compatible
                and consistently classified maps for the same location.
              </p>
            </div>
          </article>

          <article className="insight-item">
            <span className="insight-number">02</span>
            <div>
              <h3>Urban development</h3>
              <p>
                Investigate possible changes in built-up land using
                comparable imagery, matching class definitions, and
                consistent geographic coverage.
              </p>
            </div>
          </article>

          <article className="insight-item">
            <span className="insight-number">03</span>
            <div>
              <h3>Environmental monitoring</h3>
              <p>
                A validated change-detection workflow could help identify
                locations requiring closer environmental investigation.
              </p>
            </div>
          </article>
        </div>

        {comparison && (
          <div style={{ marginTop: "32px" }}>
            <div className="eyebrow">COMPARISON RESULTS</div>
            <h2>Land-cover changes</h2>
            <p>
              Compared{" "}
              {comparison.total_compared_pixels?.toLocaleString()} pixels
              across the two satellite observation periods.
            </p>

            <div className="planning-bars">
              {CLASSES.map((item) => {
                const result = comparison.land_cover_changes?.[item.key];
                if (!result) return null;

                const change = Number(
                  result.change_percentage_points
                ) || 0;

                const olderPercentage =
                  Number(result.older_percentage) || 0;
                const newerPercentage =
                  Number(result.newer_percentage) || 0;

                return (
                  <div className="planning-bar-item" key={item.key}>
                    <div className="planning-bar-heading">
                      <strong>{item.label}</strong>
                      <strong>
                        {change > 0 ? "+" : ""}
                        {change.toFixed(2)} percentage points
                      </strong>
                    </div>

                    <p>
                      Older: {olderPercentage.toFixed(2)}% | Newer:{" "}
                      {newerPercentage.toFixed(2)}%
                    </p>

                    <div className="planning-bar-track">
                      <div
                        className="planning-bar-fill"
                        style={{
                          width: `${Math.min(100, Math.abs(change) * 10)}%`,
                          backgroundColor: item.color,
                        }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>

            <div style={{ marginTop: "32px" }}>
              <div className="eyebrow">HISTORICAL MAPS</div>
              <h2>Visual land-cover comparison</h2>
              <p>
                Explore the two land-cover predictions and the pixels
                where the model detected a difference.
              </p>

              <div
                style={{
                  display: "grid",
                  gridTemplateColumns:
                    "repeat(auto-fit, minmax(260px, 1fr))",
                  gap: "20px",
                  marginTop: "20px",
                }}
              >
                {maps.map((map) => {
                  const mapUrl =
                    `${apiUrl("/api/v1/locations/change-detection/maps/")}` +
                    `${map.type}?location=${encodeURIComponent(comparisonLocation)}`;

                  return (
                    <article
                      key={map.type}
                      style={{
                        border: "1px solid #e2e8df",
                        borderRadius: "12px",
                        padding: "14px",
                        minWidth: 0,
                      }}
                    >
                      <h3>{map.title}</h3>
                      <p>{map.description}</p>
                      <img
                        src={mapUrl}
                        alt={`${map.title} for ${comparisonLocation}`}
                        loading="lazy"
                        style={{
                          display: "block",
                          width: "100%",
                          height: "auto",
                          minHeight: "180px",
                          objectFit: "contain",
                          background: "#f3f5f1",
                          borderRadius: "8px",
                        }}
                        onError={(event) => {
                          event.currentTarget.alt =
                            `${map.title} could not be loaded. Run the comparison again and check the backend map endpoint.`;
                        }}
                      />
                    </article>
                  );
                })}
              </div>
            </div>

            <div className="notice" style={{ marginTop: "24px" }}>
              <strong>Interpretation:</strong> These results represent
              differences between two U-Net model predictions. They are
              preliminary and have not been independently validated.
            </div>
          </div>
        )}
      </section>

      <div className="notice" role="note">
        <span>ⓘ</span>
        <p>
          <strong>Important limitation:</strong> The land-cover maps and
          comparison values are preliminary U-Net model predictions, not
          independently confirmed environmental changes. The U-Net model
          was trained using Yelahanka data, so predictions for other cities
          require independent validation.
        </p>
      </div>
    </div>
  );
}
