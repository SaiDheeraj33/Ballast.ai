/**
 * Ballast design tokens.
 *
 * Every colour utility resolves to a CSS variable (`rgb(var(--emerald-300) / <alpha>)`), and the
 * variables are defined twice: `:root` (light, the default) and `.dark`. Light mode mirrors each
 * chromatic scale around 500 (300 ↔ 700, 400 ↔ 600 …), so a class written for "light text on a dark
 * surface" (`text-emerald-300`) automatically becomes "dark text on a light surface" (emerald-700).
 * `white` is the *contrast* channel — white in dark mode, harbour ink in light mode — which keeps
 * hairline borders (`border-white/10`) and hover washes (`bg-white/[0.04]`) correct in both themes.
 * `paper` is literal white, for text sitting on solid brand/status fills.
 *
 * @type {import('tailwindcss').Config}
 */
import colors from "tailwindcss/colors";
import plugin from "tailwindcss/plugin";

const STEPS = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950];
const mirror = (s) => STEPS[STEPS.length - 1 - STEPS.indexOf(s)];
const rgb = (hex) => {
  const h = hex.replace("#", "");
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)).join(" ");
};

// Harbour blue: the single brand/action colour (replaces the stock purple-leaning indigo).
const harbor = {
  50: "#eef4ff", 100: "#dce7fd", 200: "#c0d3fb", 300: "#94b5f7", 400: "#6390f0", 500: "#3f6fe6",
  600: "#2b55cf", 700: "#2444a8", 800: "#223b86", 900: "#20356b", 950: "#152142",
};

// Hull neutrals: slate with a navy cast, so greys feel like they belong to the brand.
const hull = {
  50: "#f6f8fb", 100: "#eef1f6", 200: "#dfe4ec", 300: "#c3cbd8", 400: "#94a0b4", 500: "#66738a",
  600: "#4b5669", 700: "#384152", 800: "#252c3a", 900: "#161b26", 950: "#0c1018",
};
// Light-mode text ramp (dark → light). Tuned for WCAG AA on white: 500 ≈ 5.3:1, 600 ≈ 4.0:1.
const hullLight = {
  50: "#0a0f1a", 100: "#111827", 200: "#1b2333", 300: "#2e3747", 400: "#465165", 500: "#5c687c",
  600: "#6f7a8e", 700: "#9aa4b5", 800: "#c9d0db", 900: "#e2e6ed", 950: "#f1f3f7",
};

const CHROMATIC = {
  indigo: harbor, emerald: colors.emerald, rose: colors.rose, amber: colors.amber, violet: colors.violet,
  cyan: colors.cyan, orange: colors.orange, sky: colors.sky, teal: colors.teal, fuchsia: colors.fuchsia,
  blue: colors.blue, red: colors.red, green: colors.green, yellow: colors.yellow,
};

// Surfaces: canvas → card → popover → raised washes. Light: chart-paper canvas, white cards.
const SURFACES = {
  light: { 950: "#f4f6f9", 900: "#ffffff", 850: "#ffffff", 800: "#f0f3f7", 700: "#e4e8ef", 600: "#d2d8e2", 500: "#b3bccb" },
  dark: { 950: "#0a0d14", 900: "#10141d", 850: "#151a25", 800: "#1b2130", 700: "#252d3f", 600: "#343e55", 500: "#4a5570" },
};

function themeVars(mode) {
  const vars = {};
  for (const [name, scale] of Object.entries(CHROMATIC)) {
    for (const s of STEPS) vars[`--${name}-${s}`] = rgb(scale[mode === "light" ? mirror(s) : s]);
  }
  for (const s of STEPS) vars[`--slate-${s}`] = rgb(mode === "light" ? hullLight[s] : hull[s]);
  for (const [s, hex] of Object.entries(SURFACES[mode])) vars[`--ink-${s}`] = rgb(hex);
  vars["--white"] = mode === "light" ? "16 24 40" : "255 255 255";
  return vars;
}

const scaleOf = (name, steps = STEPS) =>
  Object.fromEntries(steps.map((s) => [s, `rgb(var(--${name}-${s}) / <alpha-value>)`]));

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      fontFamily: {
        sans: ['"IBM Plex Sans"', "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ['"IBM Plex Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        ...Object.fromEntries(Object.keys(CHROMATIC).map((n) => [n, scaleOf(n)])),
        slate: scaleOf("slate"),
        gray: scaleOf("slate"),
        ink: scaleOf("ink", [500, 600, 700, 800, 850, 900, 950]),
        white: "rgb(var(--white) / <alpha-value>)",
        paper: "#ffffff",
        // Fixed (non-mirrored) fills for solid surfaces carrying `text-paper`: action buttons, badges, bubbles.
        brand: harbor,
        signal: colors.orange,
        canvas: "rgb(var(--ink-950) / <alpha-value>)",
        surface: "rgb(var(--ink-900) / <alpha-value>)",
      },
      boxShadow: {
        // Layered "premium" elevation for light mode; dark mode swaps these for hairline rings in index.css.
        card: "var(--shadow-card)",
        raised: "var(--shadow-raised)",
        overlay: "var(--shadow-overlay)",
        glow: "0 1px 2px rgb(var(--indigo-900) / 0.25), 0 0 0 1px rgb(var(--indigo-600) / 0.6) inset",
      },
      borderRadius: { DEFAULT: "6px" },
      keyframes: {
        pulseRing: {
          "0%": { boxShadow: "0 0 0 0 rgb(var(--emerald-400) / .5)" },
          "70%": { boxShadow: "0 0 0 8px rgb(var(--emerald-400) / 0)" },
          "100%": { boxShadow: "0 0 0 0 rgb(var(--emerald-400) / 0)" },
        },
        fadeIn: { from: { opacity: 0, transform: "translateY(4px)" }, to: { opacity: 1, transform: "none" } },
        scaleIn: { from: { opacity: 0, transform: "scale(.97) translateY(6px)" }, to: { opacity: 1, transform: "none" } },
        shimmer: { from: { backgroundPosition: "200% 0" }, to: { backgroundPosition: "-200% 0" } },
        wave: { "0%,100%": { transform: "scaleY(.35)" }, "50%": { transform: "scaleY(1)" } },
      },
      animation: {
        pulseRing: "pulseRing 1.8s cubic-bezier(.2,0,0,1) infinite",
        fadeIn: "fadeIn .2s cubic-bezier(0,0,.2,1)",
        scaleIn: "scaleIn .22s cubic-bezier(0,0,.2,1)",
        shimmer: "shimmer 1.6s ease-in-out infinite",
        wave: "wave 1.1s ease-in-out infinite",
      },
      transitionTimingFunction: { out: "cubic-bezier(0, 0, 0.2, 1)", premium: "cubic-bezier(0.16, 1, 0.3, 1)" },
    },
  },
  plugins: [
    plugin(({ addBase }) => {
      addBase({ ":root": themeVars("light"), ".dark": themeVars("dark") });
    }),
  ],
};
