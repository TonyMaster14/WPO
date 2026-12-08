import { useEffect, useRef, useState, type ComponentProps } from 'react';
import { Sparkline } from '@/components/viz';

type Props = Omit<ComponentProps<typeof Sparkline>, 'height'> & { minHeight: number };

/** Observe the independently sized chart slot, not the canvas itself. */
export default function OverviewFitChart({ minHeight, ...props }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState(minHeight);

  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const measure = () => {
      const next = Math.max(minHeight, Math.floor(node.clientHeight));
      setHeight((prev) => prev === next ? prev : next);
    };
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [minHeight]);

  return (
    <div className="ov-fit-chart" ref={ref} style={{ minHeight }}>
      <div className="ov-fit-plot">
        <Sparkline {...props} height={Math.max(minHeight, height)} />
      </div>
    </div>
  );
}
