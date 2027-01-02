import { useEffect, useRef, useState } from 'react';
import { ArrowRight } from 'lucide-react';

const PROMO_VIDEO_URL = import.meta.env.VITE_PROMO_VIDEO_URL || '/media/nexora-intro.mp4?v=2';
const PROMO_POSTER_URL = import.meta.env.VITE_PROMO_POSTER_URL || '/media/nexora-poster.jpg?v=2';

/**
 * Ultra-minimal, full-screen cinematic Nexora AI landing page.
 * Shows only the auto-playing muted looping logo introduction video
 * and a single Launch Nexora AI button.
 */
export function LandingPage({ onLaunch, onGetStarted, isAuthenticated = false }) {
  const handleLaunch = onLaunch || onGetStarted;
  const videoRef = useRef(null);
  const [videoError, setVideoError] = useState(false);
  const [prefersReducedMotion, setPrefersReducedMotion] = useState(false);

  useEffect(() => {
    const mq = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    if (!mq) return undefined;
    setPrefersReducedMotion(mq.matches);
    const onChange = (e) => setPrefersReducedMotion(e.matches);
    mq.addEventListener?.('change', onChange);
    return () => mq.removeEventListener?.('change', onChange);
  }, []);

  const tryPlay = () => {
    const vid = videoRef.current;
    if (!vid || videoError || prefersReducedMotion) return;
    vid.muted = true;
    const p = vid.play();
    if (p && typeof p.catch === 'function') {
      p.catch(() => {
        // Autoplay blocked silently; poster image stays visible
      });
    }
  };

  useEffect(() => {
    const vid = videoRef.current;
    if (!vid || videoError) return;
    if (prefersReducedMotion) {
      vid.pause();
      return;
    }
    tryPlay();
  }, [prefersReducedMotion, videoError]);

  return (
    <main
      className="relative flex h-screen w-screen flex-col items-center justify-end overflow-hidden bg-[#000924] text-white select-none"
      aria-label="Nexora AI Introduction"
    >
      {/* Full-screen Cinematic Background Video */}
      <div className="pointer-events-none absolute inset-0 overflow-hidden bg-[#000924]">
        {!videoError ? (
          <video
            ref={videoRef}
            src={PROMO_VIDEO_URL}
            poster={PROMO_POSTER_URL}
            autoPlay={!prefersReducedMotion}
            muted
            loop
            playsInline
            preload="auto"
            onCanPlay={tryPlay}
            onError={() => setVideoError(true)}
            className="h-full w-full object-contain sm:object-cover opacity-95"
            aria-label="Nexora AI introduction video"
          />
        ) : (
          <img
            src={PROMO_POSTER_URL}
            alt="Nexora AI — One AI. Endless Possibilities."
            className="h-full w-full object-contain sm:object-cover"
          />
        )}

        {/* Subtle radial & bottom vignette for button contrast */}
        <div
          className="absolute inset-0 bg-[radial-gradient(ellipse_at_center,transparent_40%,rgba(0,9,36,0.7)_100%)]"
          aria-hidden="true"
        />
        <div
          className="absolute inset-x-0 bottom-0 h-44 bg-gradient-to-t from-[#000924] via-[#000924]/70 to-transparent"
          aria-hidden="true"
        />
      </div>

      {/* Single Launch CTA */}
      <section className="relative z-10 flex w-full max-w-2xl flex-col items-center px-6 pb-12 sm:pb-16 text-center">
        <h1 className="sr-only">Nexora AI — One AI. Endless Possibilities.</h1>

        <button
          type="button"
          onClick={handleLaunch}
          className="nexora-btn-primary group inline-flex items-center gap-2.5 rounded-2xl px-8 py-3.5 text-sm sm:text-base font-bold tracking-wide text-[#000924] shadow-[0_0_32px_-4px_rgba(1,229,212,0.55)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#01e5d4] focus-visible:ring-offset-2 focus-visible:ring-offset-[#000924] transition-all duration-200 hover:scale-[1.02] active:scale-[0.99]"
          aria-label={isAuthenticated ? 'Launch Nexora AI dashboard' : 'Launch Nexora AI'}
        >
          <span>Launch Nexora AI</span>
          <ArrowRight className="h-4 w-4 sm:h-5 sm:w-5 transition-transform duration-200 group-hover:translate-x-0.5" />
        </button>
      </section>
    </main>
  );
}
