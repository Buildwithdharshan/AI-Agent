/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        nexora: {
          bg: '#02081a',
          deep: '#040d26',
          surface: '#061233',
          card: '#0b183a',
          elevated: '#112454',
          border: '#193166',
          glow: '#082a3f',
          cyan: '#01e5d4',
          aqua: '#22d3ee',
          blue: '#5886c1',
          violet: '#774dc9',
          purple: '#8b5cf6',
        },
      },
      opacity: {
        12: '0.12',
        14: '0.14',
        16: '0.16',
        18: '0.18',
        22: '0.22',
        24: '0.24',
        78: '0.78',
        88: '0.88',
      },
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', '-apple-system', 'Segoe UI', 'Roboto', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'SFMono-Regular', 'Menlo', 'Consolas', 'monospace'],
      },
      boxShadow: {
        'nexora-cyan': 'var(--glow-cyan)',
        'nexora-violet': 'var(--glow-purple)',
        'nexora-card': 'var(--shadow-card)',
        'nexora-floating': 'var(--shadow-floating)',
        'nexora-modal': 'var(--shadow-modal)',
        'nexora-dropdown': 'var(--shadow-dropdown)',
        'nexora-hover': 'var(--shadow-hover)',
        'nexora-input': 'var(--shadow-input)',
        'nexora-btn': 'var(--shadow-button)',
      },
      animation: {
        'fade-in': 'fadeIn 0.22s cubic-bezier(0.22, 1, 0.36, 1)',
        'scale-in': 'scaleIn 0.18s cubic-bezier(0.22, 1, 0.36, 1)',
        'pulse-soft': 'pulseSoft 2s ease-in-out infinite',
      },
      keyframes: {
        fadeIn: {
          '0%': { opacity: '0', transform: 'translateY(5px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
        scaleIn: {
          '0%': { opacity: '0', transform: 'scale(0.97) translateY(4px)' },
          '100%': { opacity: '1', transform: 'scale(1) translateY(0)' },
        },
        pulseSoft: {
          '0%, 100%': { opacity: '1' },
          '50%': { opacity: '0.42' },
        },
      },
    },
  },
  plugins: [],
};
