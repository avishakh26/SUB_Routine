"use client";

import { useEffect, useRef } from "react";

const REACH = 5; // how far a pupil can travel inside its eye, in drawing units

/** A small robot that hops in and watches the cursor. */
export function RobotBuddy({ className }: { className?: string }) {
  const svg = useRef<SVGSVGElement>(null);
  const pupils = useRef<SVGGElement>(null);

  useEffect(() => {
    function look({ clientX, clientY }: PointerEvent) {
      if (!svg.current || !pupils.current) return;
      const box = svg.current.getBoundingClientRect();
      // the eyes sit a little under half way down the drawing
      const dx = clientX - (box.left + box.width / 2);
      const dy = clientY - (box.top + box.height * 0.43);
      const distance = Math.hypot(dx, dy) || 1;
      const move = Math.min(REACH, distance / 20) / distance;
      pupils.current.style.transform = `translate(${dx * move}px, ${dy * move}px)`;
    }
    window.addEventListener("pointermove", look);
    return () => window.removeEventListener("pointermove", look);
  }, []);

  return (
    <svg ref={svg} viewBox="0 0 120 124" aria-hidden="true"
      className={`motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-10 motion-safe:zoom-in-50 motion-safe:duration-700 ${className ?? ""}`}>
      {/* antenna and ears */}
      <path d="M60 22V10" stroke="#a98aff" strokeWidth="4" strokeLinecap="round" />
      <circle cx="60" cy="8" r="6" fill="#c8bcff" className="motion-safe:animate-pulse" />
      <rect x="6" y="42" width="10" height="24" rx="5" fill="#7c5ce0" />
      <rect x="104" y="42" width="10" height="24" rx="5" fill="#7c5ce0" />
      {/* head and face */}
      <rect x="14" y="22" width="92" height="66" rx="24" fill="#a98aff" />
      <rect x="23" y="34" width="74" height="42" rx="18" fill="#15102b" />
      <circle cx="44" cy="53" r="11" fill="#f4f1ff" />
      <circle cx="76" cy="53" r="11" fill="#f4f1ff" />
      <g ref={pupils} style={{ transition: "transform 80ms ease-out" }}>
        <circle cx="44" cy="53" r="5" fill="#2a1760" />
        <circle cx="76" cy="53" r="5" fill="#2a1760" />
        <circle cx="46" cy="51" r="1.6" fill="#fff" />
        <circle cx="78" cy="51" r="1.6" fill="#fff" />
      </g>
      <path d="M52 69q8 5 16 0" fill="none" stroke="#c8bcff" strokeWidth="2.5" strokeLinecap="round" />
      {/* body */}
      <rect x="34" y="92" width="52" height="28" rx="12" fill="#7c5ce0" />
      <circle cx="60" cy="106" r="5" fill="#c8bcff" />
    </svg>
  );
}
