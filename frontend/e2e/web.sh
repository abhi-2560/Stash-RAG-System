# Started by Playwright from frontend/: the same standalone server as in the Docker image.
set -e
pnpm build
rm -rf .next/standalone/.next/static
cp -R .next/static .next/standalone/.next/static
PORT=3101 HOSTNAME=localhost exec node .next/standalone/server.js
