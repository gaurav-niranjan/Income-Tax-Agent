import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // `npm run build` writes plain HTML/CSS/JS to out/, for S3. No Next.js server at run time.
  output: "export",
};

export default nextConfig;
