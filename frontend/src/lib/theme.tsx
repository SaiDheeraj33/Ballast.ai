import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type ThemePref = "light" | "dark" | "system";
type Resolved = "light" | "dark";

const KEY = "ballast.theme";

function readPref(): ThemePref {
  try {
    const v = localStorage.getItem(KEY);
    if (v === "light" || v === "dark" || v === "system") return v;
  } catch {
    /* storage blocked: fall through */
  }
  return "light";
}

function systemDark() {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches;
}

const Ctx = createContext<{ pref: ThemePref; resolved: Resolved; setPref: (p: ThemePref) => void; toggle: () => void } | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [pref, setPrefState] = useState<ThemePref>(readPref);
  const [sysDark, setSysDark] = useState<boolean>(systemDark);

  useEffect(() => {
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (!mq) return;
    const on = (e: MediaQueryListEvent) => setSysDark(e.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);

  const resolved: Resolved = pref === "system" ? (sysDark ? "dark" : "light") : pref;

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("dark", resolved === "dark");
    root.style.colorScheme = resolved;
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", resolved === "dark" ? "#0a0d14" : "#f4f6f9");
  }, [resolved]);

  const setPref = useCallback((p: ThemePref) => {
    setPrefState(p);
    try {
      localStorage.setItem(KEY, p);
    } catch {
      /* ignore */
    }
  }, []);
  const toggle = useCallback(() => setPref(resolved === "dark" ? "light" : "dark"), [resolved, setPref]);

  const value = useMemo(() => ({ pref, resolved, setPref, toggle }), [pref, resolved, setPref, toggle]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useTheme() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useTheme outside ThemeProvider");
  return v;
}

/**
 * Resolve a design-token colour (e.g. "emerald-400", "slate-500", "ink-900") to a concrete `rgb()` string
 * for places that can't use CSS variables, such as SVG attributes in charts. Re-renders on theme change.
 */
export function useTokens() {
  const { resolved } = useTheme();
  return useMemo(() => {
    const styles = getComputedStyle(document.documentElement);
    return (token: string, alpha = 1) => {
      const raw = token === "white" ? styles.getPropertyValue("--white") : styles.getPropertyValue(`--${token}`);
      const ch = raw.trim();
      if (!ch) return token;
      return alpha >= 1 ? `rgb(${ch})` : `rgb(${ch} / ${alpha})`;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resolved]);
}

/** Shared Recharts styling so every chart reads the same in both themes. */
export function useChartTheme() {
  const tc = useTokens();
  return useMemo(
    () => ({
      grid: tc("white", 0.06),
      axis: tc("slate-500"),
      tick: { fill: tc("slate-500"), fontSize: 11 },
      cursor: { fill: tc("white", 0.04) },
      tooltip: {
        contentStyle: {
          background: tc("ink-850"),
          border: "none",
          borderRadius: 8,
          fontSize: 12,
          color: tc("slate-200"),
          padding: "8px 10px",
        },
        labelStyle: { color: tc("slate-400"), marginBottom: 4 },
        itemStyle: { color: tc("slate-200"), padding: 0 },
      },
      tc,
    }),
    [tc],
  );
}
