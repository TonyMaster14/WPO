import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';

export default defineConfig({
  plugins: [react()],
  base: '/wpp-sub/_sapphire/',
  publicDir: false,
  resolve: { alias: { '@': path.resolve(import.meta.dirname, 'src') } },
  build: {
    target: 'es2020',
    outDir: path.resolve(import.meta.dirname, '../.migration/upstream/wpo-sapphire'),
    emptyOutDir: true,
    rollupOptions: { input: {subpage:path.resolve(import.meta.dirname,'subpage.html'),panel:path.resolve(import.meta.dirname,'engine-panel.html'),login:path.resolve(import.meta.dirname,'engine-login.html')} }
  }
});
