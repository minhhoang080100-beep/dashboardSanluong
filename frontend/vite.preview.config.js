import { defineConfig } from 'vite';
import baseConfig from './vite.config.js';

// Only this optional local preview configuration restricts API writes.
// The normal Vite/build configuration and deployed application are unchanged.
export default defineConfig(async (environment) => {
  const base = typeof baseConfig === 'function' ? await baseConfig(environment) : baseConfig;
  return {
    ...base,
    plugins: [
      ...(base.plugins || []),
      {
        name: 'local-visual-preview-read-only',
        configureServer(server) {
          server.middlewares.use((request, response, next) => {
            const path = new URL(request.url, 'http://localhost').pathname;
            const method = request.method.toUpperCase();
            const sessionAction = method === 'POST'
              && ['/api/auth/login', '/api/auth/logout', '/api/login'].includes(path);
            if (!path.startsWith('/api/') || ['GET', 'HEAD', 'OPTIONS'].includes(method) || sessionAction) {
              next();
              return;
            }
            response.statusCode = 403;
            response.setHeader('Content-Type', 'application/json; charset=utf-8');
            response.setHeader('Cache-Control', 'no-store');
            response.end(JSON.stringify({ detail: {
              code: 'PREVIEW_READ_ONLY',
              message: 'Bản xem thử chỉ đọc dữ liệu. Hãy dùng dashboard chính thức để lưu thay đổi.',
            } }));
          });
        },
      },
    ],
  };
});
