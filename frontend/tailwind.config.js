/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "monospace"],
      },
      colors: {
        ink: {
          950: "#070a14",
          900: "#0b1020",
          850: "#0f1529",
          800: "#141b33",
          700: "#1d2645",
          600: "#2a3560",
          500: "#3b4877",
        },
      },
      boxShadow: {
        glow: "0 0 0 1px rgba(129,140,248,.25), 0 8px 30px -8px rgba(99,102,241,.35)",
      },
      keyframes: {
        pulseRing: {
          "0%": { boxShadow: "0 0 0 0 rgba(56,189,248,.55)" },
          "70%": { boxShadow: "0 0 0 10px rgba(56,189,248,0)" },
          "100%": { boxShadow: "0 0 0 0 rgba(56,189,248,0)" },
        },
        fadeIn: { from: { opacity: 0, transform: "translateY(4px)" }, to: { opacity: 1, transform: "none" } },
      },
      animation: {
        pulseRing: "pulseRing 1.6s infinite",
        fadeIn: "fadeIn .25s ease-out",
      },
    },
  },
  plugins: [],
};
