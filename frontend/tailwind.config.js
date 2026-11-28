/** @type {import('tailwindcss').Config} */
// Palette and typography come from the official AFI graphic charter
// (see public/assets/brand-palette.json). Do not recolor the logo.
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        afi: {
          deep: '#17598B',
          blue: '#0A6FA9',
          teal: '#2C89AA',
          cyan: '#04B4E3',
          green: '#008D36',
          orange: '#E94E1B',
          warm: '#CE651B',
          yellow: '#FFED00',
          ice: '#E6E8F0',
          mist: '#D4DFE4',
          softcyan: '#BAD4DB',
          sage: '#E3ECD6',
          sand: '#E0CBBD',
          ink: '#0B2A42',
        },
      },
      fontFamily: {
        sans: ['Arial', 'system-ui', 'sans-serif'],
        arabic: ['"Noto Kufi Arabic"', '"Monotype Koufi Bold"', 'Arial', 'sans-serif'],
      },
      boxShadow: {
        card: '0 1px 2px rgba(11,42,66,.06), 0 8px 24px -12px rgba(11,42,66,.18)',
        lift: '0 2px 4px rgba(11,42,66,.08), 0 18px 40px -16px rgba(11,42,66,.35)',
      },
      keyframes: {
        'pulse-ring': {
          '0%': { transform: 'scale(.9)', opacity: '.7' },
          '100%': { transform: 'scale(1.6)', opacity: '0' },
        },
        'dot-bounce': {
          '0%, 80%, 100%': { transform: 'translateY(0)', opacity: '.4' },
          '40%': { transform: 'translateY(-4px)', opacity: '1' },
        },
      },
      animation: {
        'pulse-ring': 'pulse-ring 1.4s ease-out infinite',
        'dot-bounce': 'dot-bounce 1.2s ease-in-out infinite',
      },
    },
  },
  plugins: [],
};
