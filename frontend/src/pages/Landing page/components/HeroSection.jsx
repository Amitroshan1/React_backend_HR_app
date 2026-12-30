import { useState } from "react";
import { useHeroEntrance, useInView, usePointerMotion } from "../hooks/useReveal";
import { HeroModuleStrip, HeroProductPreview } from "./HeroProductPreview";
import "../styles/HeroSection.css";

export const HeroSection = ({ onSignIn }) => {
  const ready = useHeroEntrance();
  const [storyIndex, setStoryIndex] = useState(0);
  const [heroRef, heroVisible] = useInView({ threshold: 0.05, rootMargin: "0px" });
  usePointerMotion(heroRef, heroVisible);
  const enter = ready ? "lp-hero-in" : "";

  return (
    <section className="lp-hero" ref={heroRef} data-visible={heroVisible} data-pointer-motion>
      <div className="lp-hero-bg" aria-hidden="true">
        <span className="lp-hero-blob lp-hero-blob-a" />
        <span className="lp-hero-blob lp-hero-blob-b" />
        <span className="lp-hero-blob lp-hero-blob-c" />
        <svg className="lp-hero-wave" viewBox="0 0 1440 900" preserveAspectRatio="none" focusable="false">
          <defs>
            <linearGradient id="lpHeroWaveOuter" x1="26%" y1="27%" x2="99%" y2="78%">
              <stop stopColor="#dcf8ee" />
              <stop offset=".58" stopColor="#cbf1e7" />
              <stop offset="1" stopColor="#a5e8db" />
            </linearGradient>
            <linearGradient id="lpHeroWaveInner" x1="0%" y1="80%" x2="100%" y2="43%">
              <stop stopColor="#c5f2e7" />
              <stop offset=".28" stopColor="#d7f6ed" />
              <stop offset=".56" stopColor="#d5f4f0" />
              <stop offset=".8" stopColor="#ace8de" />
              <stop offset="1" stopColor="#a5e8db" />
            </linearGradient>
            <linearGradient id="lpHeroWaveEdge" x1="20%" y1="95%" x2="100%" y2="15%">
              <stop stopColor="#c5f2e7" stopOpacity="0" />
              <stop offset=".62" stopColor="#b2eade" stopOpacity=".68" />
              <stop offset="1" stopColor="#f3fffb" stopOpacity=".75" />
            </linearGradient>
          </defs>
          <path fill="#a5e8db" opacity=".23"
            d="M1460-14 C1190 4 1030 125 943 304 C1000 218 1119 110 1460 101Z" />
          <path fill="url(#lpHeroWaveOuter)"
            d="M-40 609 C176 552 307 803 470 704 C573 641 610 488 760 561 C834 597 861 639 930 651 C1055 467 1197 534 1459 288 L1480 944 H-40Z" />
          <g className="lp-hero-wave-ribbon">
            <path fill="url(#lpHeroWaveInner)"
              d="M-45 672 C164 599 334 868 564 850 C775 834 836 658 1009 567 C1161 484 1331 434 1480 464 L1480 944 H-45Z" />
            <path fill="url(#lpHeroWaveEdge)"
              d="M659 944 C901 906 1058 896 1185 755 C1284 645 1378 588 1480 577 V944Z" />
          </g>
        </svg>
      </div>

      <div className="lp-hero-inner">
        <svg className="lp-module-route" viewBox="0 0 320 250" preserveAspectRatio="none" aria-hidden="true">
          <path d="M309 0 V59 Q309 100 252 111 L78 145 Q12 159 12 250" />
          {heroVisible && ready && (
            <path key={storyIndex} className="lp-module-route-signal" pathLength="1"
              d="M309 0 V59 Q309 100 252 111 L78 145 Q12 159 12 250" />
          )}
        </svg>
        <div className="lp-hero-top">
          <div className="lp-hero-copy">
            <h1>
              <span className={`lp-hero-line lp-hero-enter lp-hero-d1 ${enter}`} data-pointer-motion>
                All your HR work.
              </span>
              <span className={`lp-hero-accent lp-hero-enter lp-hero-d2 ${enter}`} data-pointer-motion>
                In one place.
                <svg
                  className="lp-hero-underline"
                  viewBox="0 0 180 12"
                  fill="none"
                  aria-hidden="true"
                >
                  <path
                    d="M2 8.5C38 3.5 78 2 118 3.5C142 4.5 162 6.5 178 9"
                    stroke="url(#lpHeroStroke)"
                    strokeWidth="3.2"
                    strokeLinecap="round"
                    pathLength="1"
                  />
                  <defs>
                    <linearGradient id="lpHeroStroke" x1="0" y1="0" x2="180" y2="0">
                      <stop stopColor="var(--sp-brand)" />
                      <stop offset="1" stopColor="var(--sp-violet)" />
                    </linearGradient>
                  </defs>
                </svg>
              </span>
            </h1>

            <p className={`lp-lead lp-hero-enter lp-hero-d4 ${enter}`}>
              Manage hiring, attendance, and payroll in one workspace, from the first offer
              to every payday.
            </p>

            <div className="lp-hero-actions">
              <a
                href="#contact"
                className={`lp-hero-btn-primary lp-hero-enter lp-hero-d5 ${enter}`}
                data-pointer-motion
              >
                Request Demo
                <span aria-hidden="true">→</span>
              </a>
              <button
                type="button"
                className={`lp-hero-btn-secondary lp-hero-enter lp-hero-d6 ${enter}`}
                data-pointer-motion
                onClick={onSignIn}
              >
                Sign In
              </button>
            </div>
          </div>

          <div
            className={`lp-hero-media lp-hero-enter lp-hero-media-enter lp-hero-d4 ${enter}`}
            aria-label="How SaffoPeople works"
            data-pointer-motion
          >
            <HeroProductPreview index={storyIndex} onAdvance={setStoryIndex} />
          </div>
        </div>

        <HeroModuleStrip entranceReady={ready} storyIndex={storyIndex} />
      </div>
    </section>
  );
};
