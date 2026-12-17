"use client";
import { useState } from "react";
const layers = ["Envelope", "Structure", "Systems", "Interior"];
const descriptions = [
  "Roof and exterior enclosure",
  "Columns and floor assemblies",
  "Electrical and mechanical services",
  "Partitions and occupied space",
];
export function BuildingCutaway() {
  const [layer, setLayer] = useState(0);
  const color = (n: number) => (n === layer ? "#ea9c60" : "#73adbd");
  return (
    <div className="cutaway">
      <div className="cutaway-top">
        <span>FIG. 01</span>
        <span>BUILDING SYSTEMS / AXONOMETRIC</span>
      </div>
      <svg
        viewBox="0 0 560 320"
        role="img"
        aria-label={`Architectural cutaway highlighting ${layers[layer]}`}
      >
        <defs>
          <pattern
            id="blueprint-grid"
            width="16"
            height="16"
            patternUnits="userSpaceOnUse"
          >
            <path
              d="M16 0H0V16"
              fill="none"
              stroke="#54859c"
              strokeOpacity=".23"
              strokeWidth=".7"
            />
          </pattern>
          <pattern
            id="hatch"
            width="5"
            height="5"
            patternUnits="userSpaceOnUse"
            patternTransform="rotate(35)"
          >
            <path d="M0 0V5" stroke="#85b2be" strokeWidth="1" />
          </pattern>
        </defs>
        <rect width="560" height="320" fill="url(#blueprint-grid)" />
        <g fill="none" stroke="#5d8ca0" strokeWidth=".8" opacity=".7">
          <path
            d="M42 266l310 42 177-80M73 275l285 38M76 257l-20 27m298 9 10 23M472 230l40-19"
            strokeDasharray="4 4"
          />
          <path d="M72 104v165m-6-165h12m-12 165h12M465 97l37-18m-37 151 37-18m0-133v133" />
        </g>
        <g stroke="#8ab9c7" strokeWidth="1.3" strokeLinejoin="round">
          <path d="M100 255l255-51 110 54-255 51z" fill="#193d50" />
          <path d="M100 255v8l110 54 255-51v-8l-255 51z" fill="#235368" />
          {[0, 1, 2].map((i) => (
            <g key={i}>
              <path
                d={`M100 ${99 + i * 53}l255 -51 110 54 -255 51z`}
                fill={layer === 1 ? "#624936" : "#204355"}
                stroke={color(1)}
              />
              <path
                d={`M100 ${99 + i * 53}l255 -51v7l-255 51z`}
                fill="url(#hatch)"
                stroke={color(1)}
              />
              <path
                d={`M355 ${48 + i * 53}l110 54v7l-110-54z`}
                fill="#295669"
                stroke={color(1)}
              />
            </g>
          ))}
          <g
            transform="translate(100 99) skewY(-11.3)"
            fill="none"
            stroke={color(1)}
            strokeWidth="3"
          >
            {[0, 64, 128, 191, 255].map((x) => (
              <path key={x} d={`M${x} 0v159`} />
            ))}
          </g>
          <g
            transform="translate(355 48) skewY(26.1)"
            fill="none"
            stroke={color(0)}
          >
            <path d="M0 0h110v159H0z" fill="#20485a" fillOpacity=".8" />
            {[22, 44, 66, 88].map((x) => (
              <path key={x} d={`M${x} 0v159`} />
            ))}
            {[16, 32, 69, 85, 122, 138].map((y) => (
              <path key={y} d={`M0 ${y}h110`} />
            ))}
          </g>
          <g
            transform="translate(100 99) skewY(-11.3)"
            fill="none"
            stroke={color(2)}
            strokeWidth="2.2"
          >
            {[20, 73, 126].map((y) => (
              <g key={y}>
                <path d={`M8 ${y}h237v10h-54v11m-63-21v15H76`} />
                <circle cx="76" cy={y + 15} r="3" fill="#e9a16c" />
              </g>
            ))}
          </g>
          <g
            transform="translate(100 99) skewY(-11.3)"
            stroke={color(3)}
            fill="#24495a"
            strokeWidth="1.5"
          >
            {[27, 80, 133].map((y) => (
              <g key={y}>
                <path
                  d={`M34 ${y}v24h26v-24zM143 ${y}v24h28v-24zM205 ${y}v24h23v-24z`}
                />
                <path d={`M34 ${y + 8}h26m83 0h28m34 0h23`} fill="none" />
              </g>
            ))}
          </g>
          <path
            d="M100 99l255-51 110 54-255 51z"
            fill="none"
            stroke={color(0)}
            strokeWidth="3"
          />
          <path
            d="M114 101l239-48 94 46-239 48z"
            fill="none"
            stroke={color(0)}
            strokeDasharray="5 3"
          />
          <path
            d="M100 99v159m255-210v159m110-105v159"
            fill="none"
            stroke="#a0c9d1"
            strokeWidth="2"
          />
        </g>
        <g fill="none" stroke="#efab76" strokeWidth="1.2">
          <path
            d={
              [
                "M401 67l31-32h55",
                "M101 188l-37-18H25",
                "M230 162l-43-28H37",
                "M179 228l-41 33H49",
              ][layer]
            }
          />
          <circle
            cx={[401, 101, 230, 179][layer]}
            cy={[67, 188, 162, 228][layer]}
            r="4"
            fill="#eaa06b"
          />
        </g>
        <g
          fill="#a4cad5"
          fontFamily="IBM Plex Mono, monospace"
          fontSize="8"
          letterSpacing="1"
        >
          <text x="22" y="300">
            SECTION A–A
          </text>
          <text x="474" y="300">
            NTS
          </text>
        </g>
      </svg>
      <div className="layer-controls" aria-label="Building layers">
        {layers.map((name, i) => (
          <button
            key={name}
            aria-pressed={i === layer}
            onClick={() => setLayer(i)}
          >
            <span>{String(i + 1).padStart(2, "0")}</span>
            {name}
          </button>
        ))}
      </div>
      <p className="layer-caption">{descriptions[layer]}</p>
    </div>
  );
}
