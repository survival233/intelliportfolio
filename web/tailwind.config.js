/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        // Brand
        brand: {
          DEFAULT: '#1FC16B',
          dark: '#0B4627',
          light: '#C2F5DA',
        },
        success: '#1DAF61',
        // Text
        ink: {
          primary: '#171717',
          secondary: '#5C5C5C',
          tertiary: '#A3A3A3',
          inverse: '#FFFFFF',
        },
        // Surfaces
        surface: {
          DEFAULT: '#FFFFFF',
          secondary: '#F7F7F7',
          dark: '#262626',
        },
        // Borders
        line: {
          light: '#EBEBEB',
          medium: '#D1D1D1',
        },
        overlay: '#2B303B',
      },
      fontFamily: {
        sans: [
          'Inter',
          'system-ui',
          '-apple-system',
          'BlinkMacSystemFont',
          'Segoe UI',
          'Roboto',
          'sans-serif',
        ],
        mono: ['Monaco', 'Courier New', 'monospace'],
      },
      fontSize: {
        // role -> [size, { lineHeight, letterSpacing, fontWeight }]
        display: ['28px', { lineHeight: '36px', letterSpacing: '-0.5px', fontWeight: '600' }],
        h1: ['24px', { lineHeight: '32px', letterSpacing: '-0.3px', fontWeight: '600' }],
        h2: ['20px', { lineHeight: '28px', letterSpacing: '-0.2px', fontWeight: '600' }],
        h3: ['16px', { lineHeight: '24px', letterSpacing: '0px', fontWeight: '500' }],
        'body-lg': ['16px', { lineHeight: '24px', letterSpacing: '0px', fontWeight: '400' }],
        body: ['14px', { lineHeight: '20px', letterSpacing: '0px', fontWeight: '400' }],
        'body-sm': ['12px', { lineHeight: '16px', letterSpacing: '0px', fontWeight: '400' }],
        button: ['14px', { lineHeight: '20px', letterSpacing: '0px', fontWeight: '500' }],
        label: ['12px', { lineHeight: '16px', letterSpacing: '0px', fontWeight: '500' }],
        caption: ['11px', { lineHeight: '16px', letterSpacing: '0.3px', fontWeight: '400' }],
        code: ['12px', { lineHeight: '16px', letterSpacing: '0px', fontWeight: '400' }],
      },
      spacing: {
        // 8px-based system
        1: '4px',
        2: '8px',
        3: '12px',
        4: '16px',
        5: '20px',
        6: '24px',
        8: '32px',
        12: '48px',
        // Layout
        sidebar: '272px',
        topbar: '64px',
      },
      borderRadius: {
        xs: '2px',
        sm: '4px',
        DEFAULT: '6px',
        md: '8px',
        lg: '12px',
        pill: '999px',
      },
      boxShadow: {
        raised: '0px 1px 2px rgba(0, 0, 0, 0.04)',
        elevated: '0px 4px 8px rgba(0, 0, 0, 0.08)',
        prominent: '0px 12px 24px rgba(0, 0, 0, 0.12)',
        sky: '0px 20px 40px rgba(0, 0, 0, 0.15)',
        'focus-brand': '0 0 0 3px rgba(31, 193, 107, 0.1)',
      },
      maxWidth: {
        content: '1280px',
        page: '1440px',
      },
    },
  },
  plugins: [],
};
