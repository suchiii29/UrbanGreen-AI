import { useState } from "react";
import { apiUrl } from "../api";

function UrbanHeat() {
  const [city, setCity] = useState("Bengaluru");
  const [latitude, setLatitude] = useState("12.9716");
  const [longitude, setLongitude] = useState("77.5946");

  const [startDate, setStartDate] = useState("2025-01-01");
  const [endDate, setEndDate] = useState("2025-03-31");

  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [mapVersion, setMapVersion] = useState(0);

  const analyseCity = async (e) => {
    e.preventDefault();

    setLoading(true);
    setError("");
    setResult(null);

    try {
      const params = new URLSearchParams({
        city_name: city,
        latitude: latitude,
        longitude: longitude,
        start_date: startDate,
        end_date: endDate,
        max_cloud_cover: 30,
      });

      const response = await fetch(
        `${apiUrl("/api/v1/urban-heat")}?${params}`
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Urban heat analysis failed.");
      }

      setResult(data);
      setMapVersion(Date.now());

    } catch (err) {
      setError(err.message);

    } finally {
      setLoading(false);
    }
  };

 const temperatureMap = result?.temperature_map_url
   ? `${apiUrl(result.temperature_map_url)}?t=${mapVersion}`
  : null;

  return (
    <div className="urban-heat-page">

      <div className="page-header">
        <h1>Urban Heat Analysis</h1>

        <p>
          Monitor land surface temperature and identify potential
          urban heat hotspots using Landsat satellite imagery.
        </p>
      </div>

      {/* CITY INPUT FORM */}

      <div className="heat-card">
        <h2>Study Area Configuration</h2>

        <form onSubmit={analyseCity}>

          <div>
            <label>City Name</label>
            <input
              type="text"
              value={city}
              onChange={(e) => setCity(e.target.value)}
              required
            />
          </div>

          <div>
            <label>Latitude</label>
            <input
              type="number"
              step="any"
              value={latitude}
              onChange={(e) => setLatitude(e.target.value)}
              required
            />
          </div>

          <div>
            <label>Longitude</label>
            <input
              type="number"
              step="any"
              value={longitude}
              onChange={(e) => setLongitude(e.target.value)}
              required
            />
          </div>

          <div>
            <label>Start Date</label>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              required
            />
          </div>

          <div>
            <label>End Date</label>
            <input
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
              required
            />
          </div>

          <button type="submit" disabled={loading}>
            {loading ? "Analysing..." : "Run Urban Heat Analysis"}
          </button>

        </form>
      </div>

      {/* ERROR MESSAGE */}

      {error && (
        <div className="heat-card">
          <p style={{ color: "red" }}>{error}</p>
        </div>
      )}

      {/* LOADING MESSAGE */}

      {loading && (
        <div className="heat-card">
          <p>Searching Landsat imagery and calculating temperature...</p>
        </div>
      )}

      {/* RESULTS */}

      {result && (

        <>

          <div className="heat-stats">

            <div className="heat-card">
              <h3>Minimum Temperature</h3>
              <h2>{result.minimum_temperature}°C</h2>
            </div>

            <div className="heat-card">
              <h3>Maximum Temperature</h3>
              <h2>{result.maximum_temperature}°C</h2>
            </div>

            <div className="heat-card">
              <h3>Average Temperature</h3>
              <h2>{result.average_temperature}°C</h2>
            </div>

            <div className="heat-card">
              <h3>Valid Pixels</h3>
              <h2>
                {result.valid_pixels?.toLocaleString("en-IN")}
              </h2>
            </div>

          </div>

          {/* TEMPERATURE MAP */}

          <div className="heat-map-container">

            <h2>Land Surface Temperature Map</h2>

            <p>
              City: {result.city} | Satellite: Landsat 9
            </p>

            <p>
              Acquisition Date:{" "}
              {new Date(result.acquisition_date).toLocaleDateString(
                "en-IN",
                {
                  day: "numeric",
                  month: "long",
                  year: "numeric",
                }
              )}
            </p>

            <img
              src={temperatureMap}
              alt={`${result.city} Land Surface Temperature Map`}
              className="heat-map-image"
            />
            
            <div className="temperature-legend">
              <span>Cooler surfaces</span>
              <div className="temperature-gradient"></div>
              <span>Hotter surfaces</span>
            </div>

          </div>

          {/* TEMPERATURE INFORMATION */}

          <div className="heat-info">

            <h2>Temperature Analysis</h2>

            <p>
              The map illustrates the spatial distribution of land
              surface temperature across {result.city}.
              Brighter regions indicate relatively warmer surfaces,
              while darker regions indicate relatively cooler surfaces.
            </p>

            <p>
              These results are preliminary and represent
              satellite-derived land surface temperature rather
              than air temperature.
            </p>

          </div>

        </>

      )}

    </div>
  );
}

export default UrbanHeat;