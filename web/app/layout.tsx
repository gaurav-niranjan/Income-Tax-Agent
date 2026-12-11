import type { Metadata } from "next";
import { IBM_Plex_Mono, IBM_Plex_Sans, IBM_Plex_Sans_Condensed, Spectral } from "next/font/google";
import "./globals.css";

// Downloaded at build time and served with the page: no request to Google from the visitor.
const sans = IBM_Plex_Sans({ variable: "--f-sans", subsets: ["latin"], weight: ["400", "500", "600"] });
const label = IBM_Plex_Sans_Condensed({ variable: "--f-label", subsets: ["latin"], weight: ["500", "600"] });
const mono = IBM_Plex_Mono({ variable: "--f-mono", subsets: ["latin"], weight: ["400", "500"] });
const act = Spectral({ variable: "--f-act", subsets: ["latin"], weight: "400" });

export const metadata: Metadata = {
  title: "Income Tax Act Q&A",
  description: "Ask about India's Income-tax Act, 2025. Answers cite the sections they use.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={[sans, label, mono, act].map((f) => f.variable).join(" ")}>
      <body>{children}</body>
    </html>
  );
}
