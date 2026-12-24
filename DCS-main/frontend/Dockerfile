FROM node:20-alpine AS build
WORKDIR /app
COPY package.json ./
RUN npm install
COPY . .
# Adresse du pont CUPPS du poste ; vide = simulateur intégré (démo). Production : ws://localhost:9001/cupps
ARG VITE_CUPPS_URL=""
ENV VITE_CUPPS_URL=$VITE_CUPPS_URL
RUN npm run build
FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
HEALTHCHECK --interval=30s --timeout=5s CMD wget -q -O /dev/null http://127.0.0.1/ || exit 1
