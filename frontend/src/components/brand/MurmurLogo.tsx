import { MurmurMark } from "./MurmurMark";

/** "mur", fitted to the wordmark on the brand sheet (brand-assets/murmur-logo.pdf).
 *  The word is this shape twice. Its height is 100 units. */
const MUR =
  "M0 97.3V2.4H21.6V11.7C31.6 1.7 39.9 0 50.3 0C65.2 0 73 7.6 76.9 14.4C80.9 7.6 90.1 0 106 0C130.7 0 138.8 16.2 138.8 40.2V97.3H114.3V42.6C114.3 31.3 110.1 21.8 97.7 21.8C88.1 21.8 81.5 28.4 81.5 42.6V97.3H57.3V42.6C57.3 31.3 52.7 21.8 41.5 21.8C30.5 21.8 24.5 28.4 24.5 42.6V97.3ZM153.2 2.1H177.8V50.5C177.8 72 188.8 77.2 197.1 77.2C209.1 77.2 217.9 70.2 217.9 50.5V2.1H242.4V97.3H220.9V88.7C208.5 98.6 202.1 100.1 188.4 100.1C168.6 100.1 153.2 86.5 153.2 58ZM260.2 97.3V2.1H281.8V15.8C287.4 10.7 292.2 0.3 316.8 2.1V24.7C294.6 22.1 284.9 32.6 284.9 50.7V97.3Z";
const REPEAT = 325.9;
const WIDTH = 642.7;

/** The horizontal lockup: mark followed by the "murmur" wordmark. Drawn as paths
 *  because the brand's letterforms are not the app's typeface. Sizes and the
 *  slightly lowered wordmark follow the lockup on the brand sheet's dark panel. */
export function MurmurLogo({
  markSize = 20,
  className = "",
  showWordmark = true,
}: {
  markSize?: number;
  className?: string;
  showWordmark?: boolean;
}) {
  const height = markSize * 0.527;
  return (
    <span className={`inline-flex items-center text-[#f3f2ee] ${className}`} style={{ gap: markSize * 0.4 }}>
      {/* The mark carries an accessible name only when it stands alone, so a
          screen reader doesn't announce the brand twice. */}
      <MurmurMark size={markSize} title={showWordmark ? undefined : "Murmur"} />
      {showWordmark && (
        <svg
          role="img"
          aria-label="Murmur"
          viewBox={`0 0 ${WIDTH} 100`}
          height={height}
          width={(height * WIDTH) / 100}
          fill="currentColor"
          className="shrink-0"
          style={{ transform: `translateY(${markSize * 0.1}px)` }}
        >
          <path d={MUR} />
          <path d={MUR} transform={`translate(${REPEAT})`} />
        </svg>
      )}
    </span>
  );
}
