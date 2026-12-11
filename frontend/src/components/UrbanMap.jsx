import { useEffect, useState } from "react";
import {
  MapContainer,
  TileLayer,
  Marker,
  Popup,
  useMap,
  useMapEvents,
  Rectangle,
  ImageOverlay,
} from "react-leaflet";

import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { apiUrl } from "../api";

const urbanIcon = new L.DivIcon({
  className: "urban-map-marker",
  html: '<div class="urban-map-marker-inner"></div>',
  iconSize: [22, 22],
  iconAnchor: [11, 11],
});

function MapClickHandler({ onSelect }) {
  useMapEvents({
    click(event) {
      onSelect(event.latlng);
    },
  });

  return null;
}

// Re-centre the map when a different city is loaded.
function MapUpdater({ center, bounds }) {
  const map = useMap();

  useEffect(() => {
    if (bounds) {
      map.fitBounds(bounds, { padding: [20, 20] });
    } else {
      map.setView(center, 12);
    }
  }, [map, center, bounds]);

  return null;
}

export default function UrbanMap() {
  const [analysis, setAnalysis] = useState(null);
  
  const [selection, setSelection] = useState(null);
  const [showPrediction, setShowPrediction] = useState(true);

  useEffect(() => {
    function loadLatestAnalysis() {
      try {
        const saved = localStorage.getItem(
          "urbangreen_latest_analysis"
        );

        if (!saved) {
          setAnalysis(null);
          setSelection(null);
          return;
        }

        const data = JSON.parse(saved);

        setAnalysis(data);

        

        setSelection(null);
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

  const latitude = Number(analysis?.latitude);
  const longitude = Number(analysis?.longitude);

  const hasCoordinates =
    Number.isFinite(latitude) &&
    Number.isFinite(longitude);

  const center = hasCoordinates
    ? [latitude, longitude]
    : [13.1199405, 77.5847625];

  /*
   * The backend serves the prediction map for the latest
   * successfully analysed location.
   */
  const location = analysis?.study_area;

  const predictionUrl = location
    ? `${apiUrl("/api/v1/locations/maps/landcover")}?location=${encodeURIComponent(
        location
      )}`
    : "/maps/yelahanka-overlay.png";

  /*
   * The generic analysis endpoint currently returns statistics,
   * not the exact geographic bounds of the cropped raster.
   * Use a small approximate rectangle around the selected city
   * until exact raster bounds are returned by the backend.
   */
  const predictionBounds = hasCoordinates
    ? [
        [latitude - 0.01, longitude - 0.01],
        [latitude + 0.01, longitude + 0.01],
      ]
    : [
        [13.091018, 77.553177],
        [13.148863, 77.616348],
      ];

  const classes = [
    {
      key: "vegetation",
      label: "Vegetation",
      color: "#239b56",
    },
    {
      key: "built_up",
      label: "Built-up",
      color: "#d73027",
    },
    {
      key: "water",
      label: "Water",
      color: "#2c7fb8",
    },
    {
      key: "bare_land",
      label: "Bare land",
      color: "#d8b365",
    },
  ];

  const landCover = analysis?.land_cover;

  return (
    <div className="urban-map-wrapper">
      <div className="prediction-toggle">
        <label>
          <input
            type="checkbox"
            checked={showPrediction}
            onChange={(event) =>
              setShowPrediction(event.target.checked)
            }
          />
          Show U-Net land-cover prediction
        </label>
      </div>

      <MapContainer
        center={center}
        zoom={12}
        scrollWheelZoom
        className="urban-map"
      >
        <MapUpdater center={center} bounds={predictionBounds} />

        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />

        {showPrediction && (
          <ImageOverlay
            key={predictionUrl}
            url={predictionUrl}
            bounds={predictionBounds}
            opacity={0.75}
            zIndex={400}
          />
        )}

        <Rectangle
          bounds={predictionBounds}
          pathOptions={{
            color: "#245b40",
            weight: 2,
            fill: false,
          }}
        />

        <Marker
          position={
            selection
              ? [selection.lat, selection.lng]
              : center
          }
          icon={urbanIcon}
        >
          <Popup>
            <strong>Selected study location</strong>
            <br />
            {analysis?.display_name ||
              analysis?.city_name ||
              analysis?.study_area ||
              "Yelahanka, Bengaluru"}
            <br />
            Latitude: {(selection?.lat ?? center[0]).toFixed(5)}
            <br />
            Longitude: {(selection?.lng ?? center[1]).toFixed(5)}
          </Popup>
        </Marker>

        <MapClickHandler
          onSelect={(point) => {
            setSelection({
             lat: point.lat,
             lng: point.lng,
            });
          }}
        />
      </MapContainer>

      <div className="landcover-legend">
        <h4>Predicted Land Cover</h4>

        <div className="legend-items">
          {classes.map((item) => {
            const result = landCover?.[item.key];

            return (
              <div className="legend-item" key={item.key}>
                <span
                  className="legend-color"
                  style={{ backgroundColor: item.color }}
                />

                <span>
                  {item.label} —{" "}
                  {typeof result?.percentage === "number"
                    ? `${result.percentage.toFixed(2)}%`
                    : "Unavailable"}
                </span>
              </div>
            );
          })}
        </div>

        <p className="legend-note">
          Preliminary model predictions for the selected study
          area. Not independently validated.
        </p>
      </div>

      <div className="map-coordinate-panel">
        <span className="coordinate-label">STUDY LOCATION</span>

        <strong>
          {center[0].toFixed(5)}, {center[1].toFixed(5)}
        </strong>

        <p>
          {selection
            ? "Marker moved to the selected point. The prediction overlay still represents the analysed study area."
            : `Showing the analysed area for ${
                analysis?.display_name ||
                analysis?.city_name ||
                analysis?.study_area ||
                "Yelahanka, Bengaluru"
              }. Toggle the prediction overlay to inspect the map.`}
        </p>
      </div>
    </div>
  );
}