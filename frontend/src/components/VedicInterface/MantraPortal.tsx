import React, { useRef, useState } from 'react';

export type AssistantVisualState = 'idle' | 'listening' | 'thinking' | 'speaking';
export type PortalProjection = 'sudarshana' | 'vishvarupa';

interface MantraPortalProps {
  state: AssistantVisualState;
  projection: PortalProjection;
  assistantName: string;
}

/**
 * Circular 3D holographic centre portal recreated from
 * jarvis_core_holographic_hud/code.html & screen.png.
 * Animates the Sanskrit mantra spirals and concentric rings for
 * idle, listening, thinking, and speaking (no separate chakra overlay).
 */
export const MantraPortal: React.FC<MantraPortalProps> = ({
  state,
  projection,
  assistantName,
}) => {
  const rigRef = useRef<HTMLDivElement | null>(null);
  const [krishnaBroken, setKrishnaBroken] = useState(false);
  const [vishvarupaBroken, setVishvarupaBroken] = useState(false);

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const rig = rigRef.current;
    if (!rig) return;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    const rect = rig.getBoundingClientRect();
    const dx = (e.clientX - rect.left) / rect.width - 0.5;
    const dy = (e.clientY - rect.top) / rect.height - 0.5;
    rig.style.animation = 'none';
    rig.style.transform = `rotateX(${(-dy * 18).toFixed(1)}deg) rotateY(${(dx * 18).toFixed(1)}deg)`;
  };

  const handleMouseLeave = () => {
    const rig = rigRef.current;
    if (!rig) return;
    rig.style.transform = '';
    rig.style.animation = '';
  };

  const activeBroken = projection === 'sudarshana' ? krishnaBroken : vishvarupaBroken;

  return (
    <div
      className={`holo-stage-3d hud-state-${state} flex flex-col items-center justify-center`}
      data-testid="mantra-portal"
      data-state={state}
    >
      <div
        ref={rigRef}
        onMouseMove={handleMouseMove}
        onMouseLeave={handleMouseLeave}
        className="relative w-80 h-80 flex items-center justify-center holo-card-3d"
      >
        {/* Deep Plane: Counter-Rotating Cyan Sanskrit Mantra Spiral */}
        <div
          className="pointer-events-none absolute w-[400px] h-[400px]"
          style={{
            left: '50%',
            top: '50%',
            transform: 'translate(-50%, -50%) translateZ(-28px) scale(1.08)',
          }}
        >
          <svg
            className="w-full h-full mantra-spiral-ccw"
            style={{ color: 'var(--h-tertiary)' }}
            viewBox="0 0 384 384"
            fill="none"
            aria-hidden="true"
          >
            <defs>
              <path
                id="mantra-spiral-deep"
                d="M 358.0 192.0 L 352.9 235.0 L 336.6 275.4 L 310.5 310.5 L 276.0 337.5 L 235.5 354.5 L 192.0 360.5 L 148.3 355.1 L 107.2 338.6 L 71.7 312.3 L 44.2 277.3 L 26.8 236.2 L 20.5 192.0 L 25.8 147.5 L 42.4 105.6 L 68.9 68.9 L 104.1 40.9 L 145.6 23.0 L 190.5 16.0 L 235.6 21.2 L 278.0 37.9 L 315.1 64.5 L 343.6 100.3 L 361.9 142.4 L 368.5 188.0 L 363.2 233.6 L 346.3 276.6 L 319.4 314.3 L 283.1 343.3 L 240.4 362.0 L 194.0 368.5 L 147.4 363.3 L 103.3 346.4 L 64.7 319.2 L 35.1 282.6 L 15.8 239.2 L 8.5 192.0"
              />
            </defs>
            <use
              href="#mantra-spiral-deep"
              stroke="currentColor"
              strokeWidth="0.9"
              strokeOpacity="0.32"
              strokeDasharray="3 6"
            />
            <text
              className="hud-font-display"
              fill="currentColor"
              fillOpacity="0.62"
              fontSize="10"
              letterSpacing="3.2"
            >
              <textPath href="#mantra-spiral-deep" startOffset="6%">
                ॐ तत् सत् • नमो भगवते वासुदेवाय • ॐ तत् सत् • नमो भगवते वासुदेवाय • ॐ तत् सत् • नमो भगवते वासुदेवाय •
              </textPath>
            </text>
          </svg>
        </div>

        {/* Mid Plane: Encircling Golden Sanskrit Mantra Spiral */}
        <div
          className="pointer-events-none absolute w-96 h-96"
          style={{
            left: '50%',
            top: '50%',
            transform: 'translate(-50%, -50%) translateZ(16px)',
          }}
        >
          <svg
            className="w-full h-full mantra-spiral-cw"
            style={{ color: 'var(--h-primary)' }}
            viewBox="0 0 384 384"
            fill="none"
            aria-hidden="true"
          >
            <defs>
              <path
                id="mantra-spiral-path"
                d="M 352.0 192.0 L 347.1 233.5 L 331.4 272.5 L 306.2 306.2 L 273.0 332.2 L 233.9 348.7 L 192.0 354.5 L 149.9 349.3 L 110.3 333.4 L 76.0 308.0 L 49.5 274.3 L 32.7 234.7 L 26.5 192.0 L 31.6 149.0 L 47.6 108.6 L 73.2 73.2 L 107.2 46.1 L 147.2 28.8 L 190.5 22.0 L 234.0 27.0 L 275.0 43.1 L 310.8 68.8 L 338.3 103.3 L 355.9 144.0 L 362.5 188.0 L 357.3 232.0 L 341.0 273.5 L 315.1 309.9 L 280.1 337.9 L 238.9 356.0 L 194.0 362.5 L 149.0 357.4 L 106.5 341.1 L 69.2 314.8 L 40.6 279.5 L 22.0 237.6 L 15.0 192.0 L 19.7 146.1 L 35.8 102.7 L 62.1 64.5 L 97.6 35.1 L 139.9 16.0 L 186.0 8.5 L 232.5 12.8 L 276.6 28.7 L 315.6 55.2 L 345.7 91.0 L 365.4 133.9 L 373.5 180.5 L 369.5 227.6 L 353.8 272.2 L 327.3 311.7 L 291.5 342.4 L 248.6 362.7 L 202.0 371.5 L 154.4 367.8 L 109.2 352.3 L 69.2 325.8 L 38.0 289.8 L 17.2 246.5 L 8.0 199.5"
              />
            </defs>
            <use
              href="#mantra-spiral-path"
              stroke="currentColor"
              strokeWidth="1"
              strokeOpacity="0.4"
              strokeDasharray="6 4"
            />
            <circle
              cx="192"
              cy="192"
              r="186"
              stroke="#aed2ff"
              strokeWidth="0.8"
              strokeOpacity="0.28"
              strokeDasharray="3 9"
            />
            <text
              className="hud-font-display"
              fill="currentColor"
              fillOpacity="0.9"
              fontSize="10.5"
              letterSpacing="2.4"
            >
              <textPath href="#mantra-spiral-path" startOffset="0%">
                ॐ नमो भगवते वासुदेवाय • ॐ नमो भगवते वासुदेवाय • ॐ नमो भगवते वासुदेवाय • ॐ नमो भगवते वासुदेवाय • ॐ नमो भगवते वासुदेवाय • ॐ नमो भगवते वासुदेवाय • ॐ नमो भगवते वासुदेवाय • ॐ नमो भगवते वासुदेवाय •
              </textPath>
            </text>
          </svg>
        </div>

        {/* Rotating Concentric Holographic Rings */}
        <svg
          className="w-80 h-80 pointer-events-none"
          style={{ color: 'var(--h-tertiary)' }}
          viewBox="0 0 320 320"
          fill="none"
          aria-hidden="true"
        >
          <circle
            className="holo-pulse-ring"
            cx="160"
            cy="160"
            r="156"
            stroke="currentColor"
            strokeWidth="2"
            strokeOpacity="0.7"
          />
          <circle
            className="holo-pulse-ring"
            style={{ animationDelay: '1.4s', color: 'var(--h-primary)' }}
            cx="160"
            cy="160"
            r="149"
            stroke="var(--h-primary)"
            strokeWidth="1.5"
            strokeOpacity="0.65"
          />
          {state === 'listening' && (
            <circle
              className="hud-listen-ripple"
              style={{ animationDelay: '0.6s' }}
              cx="160"
              cy="160"
              r="152"
              stroke="var(--h-tertiary)"
              strokeWidth="2"
            />
          )}
          {state === 'speaking' && (
            <circle
              className="hud-speak-ripple"
              style={{ animationDelay: '0.7s' }}
              cx="160"
              cy="160"
              r="150"
              stroke="var(--h-primary)"
              strokeWidth="2.4"
            />
          )}
          <circle
            cx="160"
            cy="160"
            r="154"
            stroke="currentColor"
            strokeWidth="1"
            strokeOpacity="0.35"
          />
          <circle
            className="hud-ring-cw"
            cx="160"
            cy="160"
            r="144"
            stroke="currentColor"
            strokeWidth="2.5"
            strokeDasharray="36 18 12 18"
            strokeOpacity="0.75"
          />
          <circle
            className="hud-ring-ccw"
            cx="160"
            cy="160"
            r="130"
            stroke="var(--h-primary)"
            strokeWidth="2"
            strokeDasharray="60 24 8 24"
            strokeOpacity="0.7"
          />
          <circle
            className="hud-ring-cw"
            cx="160"
            cy="160"
            r="118"
            stroke="var(--h-secondary)"
            strokeWidth="1.5"
            strokeDasharray="16 12"
            strokeOpacity="0.6"
          />
        </svg>

        {/* Circular 3D Depth-Layered Image Portal with 0.6s cross-fade */}
        <div
          className="absolute w-64 h-64 rounded-full overflow-hidden"
          style={{
            left: '50%',
            top: '50%',
            transform: 'translate(-50%, -50%) translateZ(32px)',
            border: '2px solid rgba(174, 210, 255, 0.85)',
            boxShadow:
              '0 0 36px rgba(255, 198, 100, 0.28), inset 0 0 24px rgba(15, 13, 24, 0.35)',
            backgroundColor: 'var(--h-surface-lowest)',
          }}
        >
          {!krishnaBroken && (
            <img
              src="/assets/vedic/krishna.webp"
              alt="Sudarshana Core projection"
              className="absolute inset-0 w-full h-full object-cover"
              style={{
                objectPosition: 'center 35%',
                transform: 'scale(1.12)',
                opacity: projection === 'sudarshana' ? 1 : 0,
                transition: 'opacity 0.6s ease-in-out',
              }}
              onError={() => setKrishnaBroken(true)}
            />
          )}
          {!vishvarupaBroken && (
            <img
              src="/assets/vedic/vishvarupa.webp"
              alt="Vishvarupa Form projection"
              className="absolute inset-0 w-full h-full object-cover"
              style={{
                objectPosition: 'center 18%',
                opacity: projection === 'vishvarupa' ? 1 : 0,
                transition: 'opacity 0.6s ease-in-out',
              }}
              onError={() => setVishvarupaBroken(true)}
            />
          )}
          {activeBroken && (
            <div
              className="w-full h-full flex items-center justify-center hud-font-display text-2xl"
              style={{ color: 'var(--h-primary)' }}
            >
              {assistantName}
            </div>
          )}
          <div
            className="pointer-events-none absolute inset-0"
            style={{
              background:
                'linear-gradient(to top, rgba(15, 13, 24, 0.4), transparent 55%)',
            }}
            aria-hidden="true"
          />
        </div>

        {/* Foreground Plane: Fast-Rotating Orbital Mantra Glyphs */}
        <div
          className="pointer-events-none absolute w-80 h-80"
          style={{
            left: '50%',
            top: '50%',
            transform: 'translate(-50%, -50%) translateZ(48px)',
          }}
        >
          <svg
            className="w-full h-full mantra-orbit-cw"
            style={{ color: 'var(--h-secondary)' }}
            viewBox="0 0 320 320"
            fill="none"
            aria-hidden="true"
          >
            <circle
              cx="160"
              cy="160"
              r="138"
              stroke="currentColor"
              strokeWidth="1.2"
              strokeDasharray="18 22 4 22"
              strokeOpacity="0.55"
            />
            <text
              className="hud-font-display"
              fill="var(--h-primary)"
              fillOpacity="0.95"
              fontSize="12"
              textAnchor="middle"
              x="160"
              y="18"
            >
              ॐ
            </text>
            <text
              className="hud-font-display"
              fill="var(--h-tertiary)"
              fillOpacity="0.88"
              fontSize="10"
              textAnchor="middle"
              x="304"
              y="164"
            >
              सत्
            </text>
            <text
              className="hud-font-display"
              fill="var(--h-primary)"
              fillOpacity="0.95"
              fontSize="10"
              textAnchor="middle"
              x="160"
              y="309"
            >
              चित्
            </text>
            <text
              className="hud-font-display"
              fill="var(--h-tertiary)"
              fillOpacity="0.88"
              fontSize="10"
              textAnchor="middle"
              x="18"
              y="164"
            >
              आनन्द
            </text>
          </svg>
        </div>
      </div>
    </div>
  );
};
