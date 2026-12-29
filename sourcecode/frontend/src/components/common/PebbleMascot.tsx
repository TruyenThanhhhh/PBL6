import { useId } from "react"
import { cn } from "@/utils/cn"

export type PebbleMood = "happy" | "curious" | "serene" | "wink" | "cozy" | "wave"

interface PebbleMascotProps {
  mood?: PebbleMood
  className?: string
  animate?: boolean
  size?: "sm" | "md" | "lg" | "xl"
}

const SIZE_MAP = {
  sm: "w-16 h-16",
  md: "w-28 h-24",
  lg: "w-44 h-40",
  xl: "w-64 h-60 sm:w-72 sm:h-68",
}

/**
 * Tactile 3D-shaded Terracotta Clay Mascot inspired by the Pebble aesthetic.
 * Uses unique SVG gradient IDs via useId() so multiple instances render cleanly on the same page.
 */
export function PebbleMascot({
  mood = "happy",
  className,
  animate = true,
  size = "md",
}: PebbleMascotProps) {
  const uid = useId().replace(/:/g, "")
  const bodyGradId = `pebble-body-${uid}`
  const rimGradId = `pebble-rim-${uid}`
  const shadowGradId = `pebble-shadow-${uid}`
  const armGradId = `pebble-arm-${uid}`
  const grainFilterId = `pebble-grain-${uid}`

  const isDarkBg = mood === "cozy"

  return (
    <div
      className={cn(
        "relative inline-flex select-none items-center justify-center",
        SIZE_MAP[size],
        animate && "animate-pebble-float",
        className,
      )}
      aria-hidden="true"
    >
      <svg
        viewBox="0 0 240 220"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="h-full w-full overflow-visible drop-shadow-[0_14px_24px_rgba(122,60,30,0.16)] transition-transform duration-300 group-hover:scale-[1.04]"
      >
        <defs>
          {/* Rich matte terracotta clay 3D radial shading */}
          <radialGradient id={bodyGradId} cx="38%" cy="28%" r="72%" fx="34%" fy="24%">
            <stop offset="0%" stopColor="#ECA982" />
            <stop offset="34%" stopColor="#D6875D" />
            <stop offset="72%" stopColor="#B8643C" />
            <stop offset="100%" stopColor="#8A4121" />
          </radialGradient>

          {/* Soft clay highlight on upper dome */}
          <radialGradient id={rimGradId} cx="35%" cy="22%" r="48%">
            <stop offset="0%" stopColor="#FFF2E8" stopOpacity="0.48" />
            <stop offset="60%" stopColor="#F8C8A8" stopOpacity="0.12" />
            <stop offset="100%" stopColor="#C8754B" stopOpacity="0" />
          </radialGradient>

          {/* Arm clay gradient for waving pose */}
          <radialGradient id={armGradId} cx="35%" cy="30%" r="75%">
            <stop offset="0%" stopColor="#E69E76" />
            <stop offset="65%" stopColor="#BF6B42" />
            <stop offset="100%" stopColor="#8E4424" />
          </radialGradient>

          {/* Soft warm ambient contact shadow */}
          <radialGradient id={shadowGradId} cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor={isDarkBg ? "#0E0B0A" : "#6B381F"} stopOpacity={isDarkBg ? "0.62" : "0.26"} />
            <stop offset="65%" stopColor={isDarkBg ? "#0E0B0A" : "#6B381F"} stopOpacity={isDarkBg ? "0.28" : "0.1"} />
            <stop offset="100%" stopColor="#6B381F" stopOpacity="0" />
          </radialGradient>

          {/* Subtle organic matte clay micro-texture */}
          <filter id={grainFilterId} x="-5%" y="-5%" width="110%" height="110%">
            <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" result="noise" />
            <feColorMatrix
              type="matrix"
              values="0 0 0 0 0.35  0 0 0 0 0.16  0 0 0 0 0.08  0 0 0 0.055 0"
              in="noise"
              result="warmNoise"
            />
            <feComposite in="warmNoise" in2="SourceGraphic" operator="in" result="clipped" />
            <feBlend in="SourceGraphic" in2="clipped" mode="multiply" />
          </filter>
        </defs>

        {/* Ground contact shadow */}
        <ellipse cx="120" cy="196" rx="74" ry="13" fill={`url(#${shadowGradId})`} />

        {/* Waving clay arm (for mood="wave") */}
        {mood === "wave" ? (
          <g className={animate ? "animate-pebble-wave" : undefined}>
            <path
              d="M174 148 C194 142, 214 126, 215 108 C216 95, 203 91, 195 101 C188 110, 180 120, 168 124 Z"
              fill={`url(#${armGradId})`}
            />
          </g>
        ) : null}

        {/* Main organic clay pebble body */}
        <g filter={`url(#${grainFilterId})`}>
          <path
            d="M119 30 C166 30, 194 82, 195 138 C196 176, 167 195, 119 195 C70 195, 43 176, 44 138 C45 84, 72 30, 119 30 Z"
            fill={`url(#${bodyGradId})`}
          />
          {/* Top-left warm specular sheen */}
          <path
            d="M119 30 C166 30, 194 82, 195 138 C196 176, 167 195, 119 195 C70 195, 43 176, 44 138 C45 84, 72 30, 119 30 Z"
            fill={`url(#${rimGradId})`}
          />
        </g>

        {/* Subtle bottom-right reflected light for tactile clay realism */}
        <path
          d="M148 186 C172 180, 185 162, 187 136"
          stroke="#F6C5A2"
          strokeOpacity="0.22"
          strokeWidth="3.5"
          strokeLinecap="round"
        />

        {/* Soft rosy cheeks */}
        <ellipse cx="83" cy="126" rx="9" ry="5.5" fill="#E87A5D" fillOpacity="0.32" />
        <ellipse cx="155" cy="126" rx="9" ry="5.5" fill="#E87A5D" fillOpacity="0.32" />

        {/* === FACIAL EXPRESSIONS === */}
        {mood === "happy" || mood === "cozy" ? (
          <g>
            {/* Blinking glossy eyes */}
            <g className={animate ? "animate-pebble-blink" : undefined}>
              <circle cx="95" cy="112" r="7" fill="#231D1B" />
              <circle cx="92.8" cy="109.5" r="2.2" fill="#FFF8F3" />
              <circle cx="143" cy="112" r="7" fill="#231D1B" />
              <circle cx="140.8" cy="109.5" r="2.2" fill="#FFF8F3" />
            </g>
            {/* Joyful open D-smile */}
            <path
              d="M108 119 Q119 117 130 119 C130 132 124 137 119 137 C114 137 108 132 108 119 Z"
              fill="#231D1B"
            />
            <path
              d="M113 132 Q119 127 125 132 C123 135.5 115 135.5 113 132 Z"
              fill="#DE7460"
            />
          </g>
        ) : null}

        {mood === "curious" ? (
          <g>
            <g className={animate ? "animate-pebble-blink" : undefined}>
              <circle cx="96" cy="116" r="6.5" fill="#231D1B" />
              <circle cx="94" cy="113.8" r="2" fill="#FFF8F3" />
              <circle cx="142" cy="116" r="6.5" fill="#231D1B" />
              <circle cx="140" cy="113.8" r="2" fill="#FFF8F3" />
            </g>
            {/* Gentle sweet smile */}
            <path
              d="M112 126 Q119 133 126 126"
              stroke="#231D1B"
              strokeWidth="4.2"
              strokeLinecap="round"
            />
          </g>
        ) : null}

        {mood === "serene" ? (
          <g>
            {/* Peaceful closed U eyes */}
            <path
              d="M89 115 Q96 124 103 115"
              stroke="#231D1B"
              strokeWidth="4.2"
              strokeLinecap="round"
            />
            <path
              d="M135 115 Q142 124 149 115"
              stroke="#231D1B"
              strokeWidth="4.2"
              strokeLinecap="round"
            />
            <path
              d="M113 128 Q119 134 125 128"
              stroke="#231D1B"
              strokeWidth="3.8"
              strokeLinecap="round"
            />
          </g>
        ) : null}

        {mood === "wink" ? (
          <g>
            <circle cx="96" cy="115" r="6.5" fill="#231D1B" />
            <circle cx="94" cy="112.8" r="2" fill="#FFF8F3" />
            {/* Playful wink eye */}
            <path
              d="M135 113 L143 117 L135 121"
              stroke="#231D1B"
              strokeWidth="4.2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            <path
              d="M112 126 Q119 133 127 125"
              stroke="#231D1B"
              strokeWidth="4"
              strokeLinecap="round"
            />
          </g>
        ) : null}

        {mood === "wave" ? (
          <g>
            {/* Happy curved ^ ^ eyes */}
            <path
              d="M88 114 Q96 105 104 114"
              stroke="#231D1B"
              strokeWidth="4.4"
              strokeLinecap="round"
            />
            <path
              d="M134 114 Q142 105 150 114"
              stroke="#231D1B"
              strokeWidth="4.4"
              strokeLinecap="round"
            />
            <path
              d="M108 122 Q119 120 130 122 C130 134 124 139 119 139 C114 139 108 134 108 122 Z"
              fill="#231D1B"
            />
            <path
              d="M113 134 Q119 129 125 134 C123 137 115 137 113 134 Z"
              fill="#DE7460"
            />
          </g>
        ) : null}

        {/* === FLOATING DOODLE ACCENTS (EXACT PEBBLE CHARM) === */}
        {mood === "happy" ? (
          <g
            className={animate ? "animate-pebble-spark" : undefined}
            stroke="#593A2B"
            strokeWidth="3.6"
            strokeLinecap="round"
          >
            <line x1="46" y1="30" x2="56" y2="48" />
            <line x1="25" y1="53" x2="43" y2="63" />
            <line x1="22" y1="81" x2="39" y2="80" />
          </g>
        ) : null}

        {mood === "curious" || mood === "serene" ? (
          <g
            className={animate ? "animate-pebble-spark" : undefined}
            stroke="#593A2B"
            strokeWidth="3.4"
            strokeLinecap="round"
          >
            <line x1="186" y1="36" x2="177" y2="51" />
            <line x1="205" y1="54" x2="191" y2="63" />
            <line x1="211" y1="78" x2="196" y2="80" />
          </g>
        ) : null}

        {mood === "wink" ? (
          <g className={animate ? "animate-pebble-spark" : undefined}>
            {/* 4-point sparkle star */}
            <path
              d="M198 34 C198 46, 202 50, 214 50 C202 50, 198 54, 198 66 C198 54, 194 50, 182 50 C194 50, 198 46, 198 34 Z"
              fill="#3A2F2A"
            />
          </g>
        ) : null}

        {mood === "cozy" ? (
          <g className={animate ? "animate-pebble-spark" : undefined}>
            {/* Hand-drawn warm cream outline heart on dark banner */}
            <path
              d="M196 42 C192 33, 179 34, 178 44 C177 54, 190 63, 196 69 C202 63, 215 54, 214 44 C213 34, 200 33, 196 42 Z"
              stroke="#F5EFE8"
              strokeWidth="3.4"
              strokeLinecap="round"
              strokeLinejoin="round"
              transform="rotate(14 196 52)"
            />
          </g>
        ) : null}

        {mood === "wave" ? (
          <g
            className={animate ? "animate-pebble-spark" : undefined}
            stroke="#593A2B"
            strokeWidth="3.4"
            strokeLinecap="round"
          >
            <line x1="186" y1="34" x2="180" y2="50" />
            <line x1="206" y1="48" x2="195" y2="60" />
            <line x1="216" y1="71" x2="202" y2="75" />
          </g>
        ) : null}
      </svg>
    </div>
  )
}

/**
 * Cute angled mini terracotta pebble brand mark (for Navbar, Header, Login & Footer).
 */
export function PebbleBrandMark({ className = "h-7 w-7" }: { className?: string }) {
  const uid = useId().replace(/:/g, "")
  const gradId = `pebble-mark-${uid}`

  return (
    <svg
      viewBox="0 0 36 36"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={cn(
        "shrink-0 drop-shadow-[0_3px_6px_rgba(160,82,45,0.28)] transition-transform duration-300 group-hover:-rotate-6 group-hover:scale-110",
        className,
      )}
      aria-hidden="true"
    >
      <defs>
        <radialGradient id={gradId} cx="35%" cy="28%" r="72%">
          <stop offset="0%" stopColor="#EDA77E" />
          <stop offset="48%" stopColor="#CE7A4F" />
          <stop offset="100%" stopColor="#944724" />
        </radialGradient>
      </defs>
      <path
        d="M21.5 6.2 C28.2 7.2, 32 14.5, 30.2 21.8 C28.5 28.4, 21.5 31.2, 13.8 29.8 C6.8 28.5, 4.2 22.8, 6.2 16.4 C8.2 9.8, 14.8 5.2, 21.5 6.2 Z"
        fill={`url(#${gradId})`}
      />
      <ellipse cx="14.2" cy="13.5" rx="3.4" ry="2" transform="rotate(-24 14.2 13.5)" fill="#FFF2E8" fillOpacity="0.4" />
    </svg>
  )
}
