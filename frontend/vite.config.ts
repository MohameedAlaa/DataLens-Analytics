import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const repoRoot = path.resolve(__dirname, '..');

// https://vitejs.dev/config/
export default defineConfig(({ mode }) => {
  // Load environment variables from repository root (.env) first, then allow frontend/ overrides
  const rootEnv = loadEnv(mode, repoRoot, '');
  const localEnv = loadEnv(mode, __dirname, '');
  const env = { ...rootEnv, ...localEnv };

  const backendTarget =
    env.VITE_BACKEND_TARGET ||
    process.env.VITE_BACKEND_TARGET ||
    'http://127.0.0.1:8000';

  return {
    envDir: repoRoot,
    plugins: [react()],
    build: {
      rollupOptions: {
        output: {
          manualChunks(id) {
            if (id.includes('node_modules')) {
              if (id.includes('recharts') || id.includes('d3-') || id.includes('victory-vendor')) {
                return 'vendor-charts';
              }
              if (
                id.includes('react-markdown') ||
                id.includes('remark') ||
                id.includes('rehype') ||
                id.includes('micromark') ||
                id.includes('unist') ||
                id.includes('vfile') ||
                id.includes('mdast')
              ) {
                return 'vendor-markdown';
              }
              if (id.includes('lucide-react')) {
                return 'vendor-icons';
              }
              if (id.includes('three')) {
                return 'vendor-three';
              }
              if (id.includes('gsap')) {
                return 'vendor-gsap';
              }
              if (id.includes('framer-motion')) {
                return 'vendor-animation';
              }
              if (
                id.includes('react/') ||
                id.includes('react-dom/') ||
                id.includes('scheduler/')
              ) {
                return 'vendor-react';
              }
            }
          },
        },
      },
      chunkSizeWarningLimit: 600,
    },
    server: {
      port: 5173,
      open: true,
      proxy: {
        '/api': {
          target: backendTarget,
          changeOrigin: true,
          secure: backendTarget.startsWith('https://'),
          rewrite: (reqPath) => reqPath.replace(/^\/api/, ''),
        },
      },
    },
    preview: {
      port: 4173,
      headers: {
        'Content-Security-Policy': "default-src 'self'; script-src 'self' https://accounts.google.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://accounts.google.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob: https://*.googleusercontent.com; frame-src 'self' https://accounts.google.com; connect-src 'self' https://accounts.google.com https://datalens-backend-jt3p.onrender.com; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none';",
        'X-Content-Type-Options': 'nosniff',
        'X-Frame-Options': 'DENY',
        'Referrer-Policy': 'strict-origin-when-cross-origin',
        'Permissions-Policy': 'geolocation=(), microphone=(), camera=()',
      },
      proxy: {
        '/api': {
          target: backendTarget,
          changeOrigin: true,
          secure: backendTarget.startsWith('https://'),
          rewrite: (reqPath) => reqPath.replace(/^\/api/, ''),
        },
      },
    },
  };
});
