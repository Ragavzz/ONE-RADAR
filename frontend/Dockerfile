# ==============================================================================
# One Radar — Production Frontend Dockerfile
# Serves optimized SPA static assets via Alpine Nginx
# ==============================================================================

FROM nginx:1.27-alpine

# Set working directory to Nginx html root
WORKDIR /usr/share/nginx/html

# Clean default Nginx welcome page
RUN rm -rf ./*

# Copy pre-configured Nginx site configuration to conf.d/default.conf
# NOTE: Do NOT delete or modify main /etc/nginx/nginx.conf
COPY nginx-frontend.conf /etc/nginx/conf.d/default.conf

# Copy frontend static assets into the Nginx webroot
COPY public/ ./
COPY index.html ./

EXPOSE 80

# Native health check using 127.0.0.1 (avoids IPv6 ::1 resolution failures on Alpine)
HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
    CMD wget -q -O - http://127.0.0.1:80/healthz > /dev/null || exit 1

CMD ["nginx", "-g", "daemon off;"]

