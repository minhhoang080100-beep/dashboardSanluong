import { useId, useLayoutEffect, useRef } from 'react';

// Draw along the long axis, then rotate the same outline for a vertical rail.
// Keep the same curve segments at both ends so CSS can interpolate the notch.
function outline(length, center) {
  if (center == null) {
    return `M30 0 H${length - 30} a30 30 0 0 1 0 60 H30 a30 30 0 0 1 0 -60 Z`;
  }
  const left = Math.min(30, center * .32);
  const right = Math.min(30, (length - center) * .32);
  const start = Math.max(left, center - 56);
  const end = Math.min(length - right, center + 56);
  const before = (center - start) / 2;
  const after = (end - center) / 2;
  return `M0 30 Q0 0 ${left} 0 H${start}
    C${start + before * .85} 0 ${center - before * 1.1} 16 ${center - before} 20
    C${center - before * .8} 28 ${center - before * .45} 35 ${center} 35
    C${center + after * .45} 35 ${center + after * .8} 28 ${center + after} 20
    C${center + after * 1.1} 16 ${end - after * .85} 0 ${end} 0
    H${length - right} Q${length} 0 ${length} 30
    C${length} 47 ${length - 13} 60 ${length - 30} 60
    H30 C13 60 0 47 0 30 Z`;
}

export default function SoftDock({ currentHref }) {
  const curve = useRef(null);
  const edge = useId();
  useLayoutEffect(() => {
    const path = curve.current;
    const rail = path.closest('.top-header');
    const shell = path.closest('.app-shell');
    const nav = rail.querySelector('.top-nav');
    const place = () => {
      const active = nav.querySelector('[aria-current="page"]');
      const bottom = getComputedStyle(nav).flexDirection === 'row';
      // Measure untransformed layout so a new selection can interrupt a transition.
      const center = !active ? null : bottom ? active.offsetLeft + active.offsetWidth / 2 : active.offsetTop + active.offsetHeight / 2;
      const length = bottom ? nav.offsetWidth : nav.offsetHeight;
      path.setAttribute('d', outline(length, center));
      if (!active) return;
      rail.style.setProperty('--dock-center', `${center}px`);
      shell.style.setProperty('--dock-center-y', `${rail.getBoundingClientRect().top + (bottom ? 6 : center)}px`);
    };
    place();
    const observer = new ResizeObserver(place);
    observer.observe(nav);
    window.addEventListener('resize', place);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', place);
    };
  }, [currentHref]);

  return <>
    <svg className="soft-dock-surface" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id={edge} x1="0" x2="1" y1="0" y2="1">
          <stop stopColor="#fff" stopOpacity=".7" />
          <stop offset="1" stopColor="#b5c4bf" stopOpacity=".45" />
        </linearGradient>
      </defs>
      <path ref={curve} stroke={`url(#${edge})`} />
    </svg>
    <span aria-hidden="true" className="soft-dock-indicator" />
  </>;
}
