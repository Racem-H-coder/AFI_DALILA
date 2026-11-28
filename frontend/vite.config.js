import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          react: ['react', 'react-dom'],
          map: ['leaflet'],
          motion: ['gsap'],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/carte': 'http://localhost:8000',
      '/api': 'http://localhost:8000',
      '/health': 'http://localhost:8000',
      '/data': 'http://localhost:8000', // zone PDFs cited by the agent
    },
  },
});
